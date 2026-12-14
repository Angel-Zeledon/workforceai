package hrlegal

import (
	"context"
	"slices"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/finrules"
)

// REPSE checks of service providers (L7, Mexico). A company that hires specialised services or works from a provider
// keeps, for each provider, the registration the provider shows (number, validity), the contract it is hired under and
// the evidence that somebody looked it up in the public registry. Whether a service is «specialised» and what the law
// then requires is for the company's adviser to say: «revisa con tu asesor». This package keeps the file, computes the
// state of the registration from its dates and warns before it expires.
//
// It does NOT query the registry: until a person records the consultation (a date and a reference to the evidence) the
// state is «sin verificar», never «valid».

// REPSE states.
const (
	RepseValid         = "valid"
	RepseExpiring      = "expiring"
	RepseExpired       = "expired"
	RepseUnregistered  = "unregistered" // specialised services and no registration number on file
	RepseUnverified    = "unverified"   // «sin verificar»: registered on paper, nobody looked it up
	RepseNotApplicable = "not_applicable"
)

// RepseCheck is one provider's file.
type RepseCheck struct {
	ID          string `json:"id"`
	Provider    string `json:"provider"`
	RFC         string `json:"rfc"`
	Services    string `json:"services"`    // what the provider does for the company, in the company's words
	Specialized bool   `json:"specialized"` // the company's adviser says it is specialised services or works
	RegNumber   string `json:"reg_number,omitempty"`
	ValidUntil  string `json:"valid_until,omitempty"`
	ContractRef string `json:"contract_ref,omitempty"`
	Evidence    string `json:"evidence,omitempty"` // reference to the proof of the consultation of the registry
	VerifiedOn  string `json:"verified_on,omitempty"`
	VerifiedBy  string `json:"verified_by,omitempty"`
	Reminded    []int  `json:"reminded,omitempty"`
	// filled when reading
	Status   string   `json:"status,omitempty"`
	DaysLeft int      `json:"days_left,omitempty"`
	Problems []string `json:"problems,omitempty"` // codes: rfc_format...
}

// RepseInput creates or updates a provider's file.
type RepseInput struct {
	ID          string `json:"id"`
	Provider    string `json:"provider"`
	RFC         string `json:"rfc"`
	Services    string `json:"services"`
	Specialized bool   `json:"specialized"`
	RegNumber   string `json:"reg_number"`
	ValidUntil  string `json:"valid_until"`
	ContractRef string `json:"contract_ref"`
}

func (s *Service) repseView(c RepseCheck) RepseCheck {
	c.Status, c.DaysLeft, c.Problems = "", 0, nil
	if chk := finrules.CheckTaxID(context.Background(), nil, "MX", c.RFC); !chk.Valid {
		c.Problems = append(c.Problems, chk.Problems...)
	}
	if !c.Specialized {
		c.Status = RepseNotApplicable
		return c
	}
	if c.RegNumber == "" {
		c.Status = RepseUnregistered
		return c
	}
	today := s.now().Truncate(24 * time.Hour)
	if d, err := time.Parse("2006-01-02", c.ValidUntil); err == nil {
		c.DaysLeft = int(d.Sub(today).Hours() / 24)
		switch {
		case c.DaysLeft < 0:
			c.Status = RepseExpired
			return c
		case c.DaysLeft <= 30:
			c.Status = RepseExpiring
		}
	} else {
		c.Status = RepseUnverified // a registration with no validity date cannot be called valid
		return c
	}
	if c.VerifiedOn == "" || c.Evidence == "" {
		c.Status = RepseUnverified
		return c
	}
	if c.Status == "" {
		c.Status = RepseValid
	}
	return c
}

// SaveRepse stores a provider's file. Legal contacts, compliance and the direction. A change of the registration number
// or the validity clears the verification: it must be looked up again.
func (s *Service) SaveRepse(ctx context.Context, org string, a Actor, in RepseInput) (RepseCheck, error) {
	if err := s.pldActor(ctx, org, a); err != nil {
		return RepseCheck{}, err
	}
	c := RepseCheck{ID: strings.TrimSpace(in.ID)}
	if c.ID != "" {
		old, ok, err := load[RepseCheck](ctx, s, org, KindRepse, c.ID)
		if err != nil || !ok {
			return RepseCheck{}, notFound()
		}
		c = old
	} else {
		c.ID = newID("rps")
	}
	provider, services := strings.TrimSpace(in.Provider), strings.TrimSpace(in.Services)
	if provider == "" || len(provider) > 160 || len(services) > 300 {
		return RepseCheck{}, coded(domain.ErrInvalid, "repse_provider")
	}
	reg, until := strings.ToUpper(strings.TrimSpace(in.RegNumber)), strings.TrimSpace(in.ValidUntil)
	if until != "" {
		if _, e := time.Parse("2006-01-02", until); e != nil {
			return RepseCheck{}, coded(domain.ErrInvalid, "repse_date")
		}
	}
	if reg != c.RegNumber || until != c.ValidUntil {
		c.Evidence, c.VerifiedOn, c.VerifiedBy, c.Reminded = "", "", "", nil
	}
	c.Provider, c.RFC, c.Services, c.Specialized = provider, finrules.NormalizeTaxID(in.RFC), services, in.Specialized
	c.RegNumber, c.ValidUntil, c.ContractRef = reg, until, strings.TrimSpace(in.ContractRef)
	if err := s.put(ctx, org, KindRepse, c.ID, "", "", a.ID, c); err != nil {
		return RepseCheck{}, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.repse.save", "repse", c.ID, map[string]any{"specialized": c.Specialized})
	return s.repseView(c), nil
}

// VerifyRepse records that a person looked the provider up in the public registry: the day and a reference to the
// evidence (a path of the drive). Without it the state stays «sin verificar».
func (s *Service) VerifyRepse(ctx context.Context, org string, a Actor, id, evidence, on string) (RepseCheck, error) {
	if err := s.pldActor(ctx, org, a); err != nil {
		return RepseCheck{}, err
	}
	c, ok, err := load[RepseCheck](ctx, s, org, KindRepse, id)
	if err != nil || !ok {
		return RepseCheck{}, notFound()
	}
	evidence = strings.TrimSpace(evidence)
	d, e := time.Parse("2006-01-02", on)
	if evidence == "" || len(evidence) > 300 || e != nil || d.After(s.now().AddDate(0, 0, 1)) {
		return RepseCheck{}, coded(domain.ErrInvalid, "repse_evidence")
	}
	if c.RegNumber == "" {
		return RepseCheck{}, coded(domain.ErrConflict, "repse_no_registration")
	}
	c.Evidence, c.VerifiedOn, c.VerifiedBy = evidence, on, a.ID
	if err := s.put(ctx, org, KindRepse, c.ID, "", "", a.ID, c); err != nil {
		return RepseCheck{}, err
	}
	s.audit(ctx, org, a.ID, "hrlegal.repse.verify", "repse", c.ID, nil)
	return s.repseView(c), nil
}

// RepseChecks lists the providers, the ones that need action first.
func (s *Service) RepseChecks(ctx context.Context, org string, a Actor) ([]RepseCheck, error) {
	if err := s.pldActor(ctx, org, a); err != nil {
		return nil, err
	}
	all, err := loadAll[RepseCheck](ctx, s, org, KindRepse)
	if err != nil {
		return nil, err
	}
	out := make([]RepseCheck, 0, len(all))
	for _, c := range all {
		out = append(out, s.repseView(c))
	}
	rank := map[string]int{RepseExpired: 0, RepseUnregistered: 1, RepseExpiring: 2, RepseUnverified: 3, RepseValid: 4, RepseNotApplicable: 5}
	sort.SliceStable(out, func(i, j int) bool { return rank[out[i].Status] < rank[out[j].Status] })
	return out, nil
}

var repseReminderDays = []int{30, 15, 7, 0}

// ScanRepse tells the people responsible once per threshold when a registration is about to expire or has expired.
func (s *Service) ScanRepse(ctx context.Context, org string) (int, error) {
	st, _ := s.pldSettings(ctx, org)
	set, _ := s.Settings(ctx, org)
	who := uniq(append(slices.Clone(st.Owners), set.LegalContacts...))
	all, err := loadAll[RepseCheck](ctx, s, org, KindRepse)
	if err != nil {
		return 0, err
	}
	sent := 0
	for _, c := range all {
		v := s.repseView(c)
		if !c.Specialized || c.ValidUntil == "" || v.Status == RepseUnregistered {
			continue
		}
		due := -1
		for _, th := range repseReminderDays {
			if v.DaysLeft <= th && !slices.Contains(c.Reminded, th) {
				due = th
			}
		}
		if due < 0 {
			continue
		}
		for _, th := range repseReminderDays {
			if v.DaysLeft <= th && !slices.Contains(c.Reminded, th) {
				c.Reminded = append(c.Reminded, th)
			}
		}
		if s.Notify != nil && len(who) > 0 {
			code := "repse_expiring"
			if v.Status == RepseExpired {
				code = "repse_expired"
			}
			s.Notify(ctx, org, Notice{To: who, Title: code, Body: c.Provider + "|" + c.ValidUntil, URL: "/departamento?tab=work"})
			sent++
		}
		if err := s.put(ctx, org, KindRepse, c.ID, "", "", "system", c); err != nil {
			return sent, err
		}
	}
	return sent, nil
}
