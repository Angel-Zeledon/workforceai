// Package holding groups several companies (organizations) under one direction.
//
// What a holding can do:
//   - see CONSOLIDATED figures of its companies (cost, usage, agents, compliance posture): counters, never content;
//   - share approved agent/department templates DOWNWARD: a company receives a copy into its own library and decides
//     whether to install it;
//   - set a FLOOR policy every company must at least apply (zero retention, data regions): a company can be stricter, never looser.
//
// What it can never do: read a company's files, memory or conversations, or act inside a company. Nothing here reaches company
// data, and a holding director is not given any role in a company: inside a company they are exactly who that company made them
// (a person of the holding who belongs to several companies has one membership per company and switches between them).
//
// A company joins only when ITS owner redeems a single-use, expiring code made by the holding's direction: nobody can be pulled
// in. Either side can leave.
package holding

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Errors.
var (
	// ErrNotDirector: the caller is not part of the holding's direction.
	ErrNotDirector = fmt.Errorf("%w: not part of the holding's direction", domain.ErrForbidden)
	// ErrBadCode: the join code does not exist, expired or was used (one answer for all, so codes cannot be probed).
	ErrBadCode = fmt.Errorf("%w: that code is not valid", domain.ErrNotFound)
	// ErrAlreadyInHolding: the company belongs to a holding already.
	ErrAlreadyInHolding = fmt.Errorf("%w: the company already belongs to a holding", domain.ErrConflict)
)

// MaxCompanies bounds a holding's size.
const MaxCompanies = 200

// CodeTTL is how long a join code lasts.
const CodeTTL = 7 * 24 * time.Hour

// Holding is a group of companies.
type Holding struct {
	ID        string    `json:"id"`
	Name      string    `json:"name"`
	CreatedBy string    `json:"created_by,omitempty"`
	CreatedAt time.Time `json:"created_at"`
}

// Company is a member of a holding.
type Company struct {
	OrgID    string    `json:"org_id"`
	JoinedBy string    `json:"joined_by,omitempty"`
	JoinedAt time.Time `json:"joined_at"`
}

// Template is an approved template the direction shares downward (an officetemplates document).
type Template struct {
	ID        string          `json:"id"`
	HoldingID string          `json:"holding_id"`
	Name      string          `json:"name"`
	Body      json.RawMessage `json:"body,omitempty"`
	CreatedBy string          `json:"created_by,omitempty"`
	CreatedAt time.Time       `json:"created_at"`
	RetiredAt *time.Time      `json:"retired_at,omitempty"`
}

// Policy is the floor of the holding.
type Policy struct {
	ZeroRetention bool       `json:"zero_retention_required"`
	DataRegions   []string   `json:"data_regions"`
	UpdatedBy     string     `json:"updated_by,omitempty"`
	UpdatedAt     *time.Time `json:"updated_at,omitempty"`
}

// Store is the persistence (memory, or Postgres: migration 1281). Its tables are not tenant tables.
type Store interface {
	CreateHolding(ctx context.Context, h Holding, director string) error
	GetHolding(ctx context.Context, id string) (Holding, error)
	HoldingOfOrg(ctx context.Context, org string) (string, bool, error)
	HoldingsOfDirector(ctx context.Context, user string) ([]Holding, error)
	IsDirector(ctx context.Context, holding, user string) (bool, error)
	Directors(ctx context.Context, holding string) ([]string, error)
	AddDirector(ctx context.Context, holding, user, by string, at time.Time) error
	// RemoveDirector refuses to remove the last one (domain.ErrConflict).
	RemoveDirector(ctx context.Context, holding, user string) error
	Companies(ctx context.Context, holding string) ([]Company, error)
	AddCompany(ctx context.Context, holding, org, by string, at time.Time) error
	RemoveCompany(ctx context.Context, holding, org string) error
	PutCode(ctx context.Context, hash, holding, by string, expires time.Time, at time.Time) error
	// RedeemCode marks the code used by org, once: ErrBadCode when unknown, expired or used.
	RedeemCode(ctx context.Context, hash, org string, now time.Time) (holding string, err error)
	PutTemplate(ctx context.Context, t Template) error
	ListTemplates(ctx context.Context, holding string, withBody bool) ([]Template, error)
	GetTemplate(ctx context.Context, id string) (Template, error)
	RetireTemplate(ctx context.Context, holding, id string, at time.Time) error
	GetPolicy(ctx context.Context, holding string) (Policy, error)
	PutPolicy(ctx context.Context, holding string, p Policy) error
}

// Users resolves people by e-mail (the auth store).
type Users interface {
	UserIDByEmail(ctx context.Context, email string) (string, bool, error)
}

// CompanyFigures are the counters of one company (never its content).
type CompanyFigures struct {
	OrgID             string  `json:"org_id"`
	Name              string  `json:"name"`
	Agents            int     `json:"agents"`
	MonthSpendUSD     float64 `json:"month_spend_usd"`
	Tasks             int     `json:"tasks"`
	LegalHolds        int     `json:"legal_holds"`
	ZeroRetention     bool    `json:"zero_retention"`
	HomeRegion        string  `json:"home_region"`
	OwnKey            bool    `json:"own_key"`
	ExternalAgents    int     `json:"external_agents"`
	FigureUnavailable bool    `json:"unavailable,omitempty"`
}

// Totals add the companies up.
type Totals struct {
	Companies          int     `json:"companies"`
	Agents             int     `json:"agents"`
	MonthSpendUSD      float64 `json:"month_spend_usd"`
	Tasks              int     `json:"tasks"`
	LegalHolds         int     `json:"legal_holds"`
	ZeroRetention      int     `json:"zero_retention_companies"`
	WithRegion         int     `json:"companies_with_region"`
	OwnKey             int     `json:"companies_with_own_key"`
	ExternalAgents     int     `json:"external_agents"`
	CompliantCompanies int     `json:"compliant_companies"`
}

// Figures are what the direction sees.
type Figures struct {
	Holding   Holding          `json:"holding"`
	Companies []CompanyFigures `json:"companies"`
	Totals    Totals           `json:"totals"`
	Policy    Policy           `json:"policy"`
}

// FiguresSource reads the counters of one company. The caller has already decided the company belongs to the holding.
type FiguresSource interface {
	Company(ctx context.Context, org string) (CompanyFigures, error)
}

// Service holds the rules.
type Service struct {
	Store   Store
	Users   Users
	Figures FiguresSource
	Now     func() time.Time
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func newID(prefix string) string {
	b := make([]byte, 12)
	_, _ = rand.Read(b)
	return prefix + hex.EncodeToString(b)
}

// HashCode is what is stored of a join code.
func HashCode(code string) string {
	sum := sha256.Sum256([]byte(strings.TrimSpace(code)))
	return hex.EncodeToString(sum[:])
}

func newCode() string {
	b := make([]byte, 24)
	_, _ = rand.Read(b)
	return "hld_" + base64.RawURLEncoding.EncodeToString(b)
}

func (s *Service) director(ctx context.Context, holding, user string) error {
	if user == "" {
		return ErrNotDirector
	}
	ok, err := s.Store.IsDirector(ctx, holding, user)
	if err != nil {
		return err
	}
	if !ok {
		return ErrNotDirector
	}
	return nil
}

// Create makes a holding; the creator is its first director.
func (s *Service) Create(ctx context.Context, user, name string) (Holding, error) {
	name = strings.TrimSpace(name)
	if user == "" || name == "" || len([]rune(name)) > 120 {
		return Holding{}, fmt.Errorf("%w: a name of up to 120 characters is required", domain.ErrInvalid)
	}
	h := Holding{ID: newID("hld_"), Name: name, CreatedBy: user, CreatedAt: s.now()}
	return h, s.Store.CreateHolding(ctx, h, user)
}

// Mine are the holdings the user directs.
func (s *Service) Mine(ctx context.Context, user string) ([]Holding, error) {
	return s.Store.HoldingsOfDirector(ctx, user)
}

// InviteCode makes a single-use code for a company's owner to redeem. The plain code is returned once.
func (s *Service) InviteCode(ctx context.Context, user, holding string) (code string, expires time.Time, err error) {
	if err := s.director(ctx, holding, user); err != nil {
		return "", time.Time{}, err
	}
	cs, err := s.Store.Companies(ctx, holding)
	if err != nil {
		return "", time.Time{}, err
	}
	if len(cs) >= MaxCompanies {
		return "", time.Time{}, fmt.Errorf("%w: a holding can group up to %d companies", domain.ErrInvalid, MaxCompanies)
	}
	code = newCode()
	expires = s.now().Add(CodeTTL)
	return code, expires, s.Store.PutCode(ctx, HashCode(code), holding, user, expires, s.now())
}

// Join puts the company in the holding of the code. The caller (api) has checked that the user is an OWNER of the company.
func (s *Service) Join(ctx context.Context, org, user, code string) (Holding, error) {
	if cur, ok, err := s.Store.HoldingOfOrg(ctx, org); err != nil {
		return Holding{}, err
	} else if ok && cur != "" {
		return Holding{}, ErrAlreadyInHolding
	}
	id, err := s.Store.RedeemCode(ctx, HashCode(code), org, s.now())
	if err != nil {
		return Holding{}, err
	}
	if err := s.Store.AddCompany(ctx, id, org, user, s.now()); err != nil {
		return Holding{}, err
	}
	return s.Store.GetHolding(ctx, id)
}

// HoldingOf is the holding a company belongs to ("" when none).
func (s *Service) HoldingOf(ctx context.Context, org string) (Holding, bool, error) {
	id, ok, err := s.Store.HoldingOfOrg(ctx, org)
	if err != nil || !ok {
		return Holding{}, false, err
	}
	h, err := s.Store.GetHolding(ctx, id)
	return h, err == nil, err
}

// Leave takes a company out of its holding (its owner's decision; the api checks it).
func (s *Service) Leave(ctx context.Context, org string) (string, error) {
	id, ok, err := s.Store.HoldingOfOrg(ctx, org)
	if err != nil {
		return "", err
	}
	if !ok {
		return "", fmt.Errorf("%w: the company is not in a holding", domain.ErrNotFound)
	}
	return id, s.Store.RemoveCompany(ctx, id, org)
}

// Expel takes a company out on the direction's side.
func (s *Service) Expel(ctx context.Context, user, holding, org string) error {
	if err := s.director(ctx, holding, user); err != nil {
		return err
	}
	cur, ok, err := s.Store.HoldingOfOrg(ctx, org)
	if err != nil {
		return err
	}
	if !ok || cur != holding {
		return fmt.Errorf("%w: company", domain.ErrNotFound)
	}
	return s.Store.RemoveCompany(ctx, holding, org)
}

// AddDirector names another person of the direction by e-mail (they must already have an account).
func (s *Service) AddDirector(ctx context.Context, user, holding, email string) (string, error) {
	if err := s.director(ctx, holding, user); err != nil {
		return "", err
	}
	id, ok, err := s.Users.UserIDByEmail(ctx, strings.ToLower(strings.TrimSpace(email)))
	if err != nil {
		return "", err
	}
	if !ok {
		return "", fmt.Errorf("%w: no account has that e-mail", domain.ErrNotFound)
	}
	return id, s.Store.AddDirector(ctx, holding, id, user, s.now())
}

// RemoveDirector takes a person out of the direction (never the last one).
func (s *Service) RemoveDirector(ctx context.Context, user, holding, target string) error {
	if err := s.director(ctx, holding, user); err != nil {
		return err
	}
	return s.Store.RemoveDirector(ctx, holding, target)
}

// Directors lists the direction (user ids).
func (s *Service) Directors(ctx context.Context, user, holding string) ([]string, error) {
	if err := s.director(ctx, holding, user); err != nil {
		return nil, err
	}
	return s.Store.Directors(ctx, holding)
}

// Consolidated are the figures of every company, for the direction only. A company whose counters cannot be read is listed as
// unavailable and left out of the totals (never guessed).
func (s *Service) Consolidated(ctx context.Context, user, holding string) (Figures, error) {
	if err := s.director(ctx, holding, user); err != nil {
		return Figures{}, err
	}
	h, err := s.Store.GetHolding(ctx, holding)
	if err != nil {
		return Figures{}, err
	}
	cs, err := s.Store.Companies(ctx, holding)
	if err != nil {
		return Figures{}, err
	}
	pol, err := s.Store.GetPolicy(ctx, holding)
	if err != nil {
		return Figures{}, err
	}
	out := Figures{Holding: h, Companies: []CompanyFigures{}, Policy: pol}
	for _, c := range cs {
		f, err := s.Figures.Company(ctx, c.OrgID)
		if err != nil {
			f = CompanyFigures{OrgID: c.OrgID, Name: c.OrgID, FigureUnavailable: true}
			out.Companies = append(out.Companies, f)
			out.Totals.Companies++
			continue
		}
		f.OrgID = c.OrgID
		out.Companies = append(out.Companies, f)
		t := &out.Totals
		t.Companies++
		t.Agents += f.Agents
		t.MonthSpendUSD += f.MonthSpendUSD
		t.Tasks += f.Tasks
		t.LegalHolds += f.LegalHolds
		t.ExternalAgents += f.ExternalAgents
		if f.ZeroRetention {
			t.ZeroRetention++
		}
		if f.HomeRegion != "" {
			t.WithRegion++
		}
		if f.OwnKey {
			t.OwnKey++
		}
		if (!pol.ZeroRetention || f.ZeroRetention) && (len(pol.DataRegions) == 0 || f.HomeRegion != "") {
			t.CompliantCompanies++
		}
	}
	sort.Slice(out.Companies, func(i, j int) bool { return out.Companies[i].Name < out.Companies[j].Name })
	return out, nil
}

// Policy is the floor of a holding (any director).
func (s *Service) Policy(ctx context.Context, user, holding string) (Policy, error) {
	if err := s.director(ctx, holding, user); err != nil {
		return Policy{}, err
	}
	return s.Store.GetPolicy(ctx, holding)
}

// SetPolicy changes the floor. It returns the old and the new one for the audit.
func (s *Service) SetPolicy(ctx context.Context, user, holding string, zdr bool, regions []string) (old, now Policy, err error) {
	if err := s.director(ctx, holding, user); err != nil {
		return Policy{}, Policy{}, err
	}
	rs := []string{}
	for _, r := range regions {
		r = strings.ToLower(strings.TrimSpace(r))
		if r != "" && !slices.Contains(rs, r) {
			rs = append(rs, r)
		}
	}
	sort.Strings(rs)
	if old, err = s.Store.GetPolicy(ctx, holding); err != nil {
		return Policy{}, Policy{}, err
	}
	t := s.now()
	now = Policy{ZeroRetention: zdr, DataRegions: rs, UpdatedBy: user, UpdatedAt: &t}
	return old, now, s.Store.PutPolicy(ctx, holding, now)
}

// FloorFor is the floor that applies to a company (the zero Policy when it belongs to no holding). It is what dataguard adds to a
// company's own rules.
func (s *Service) FloorFor(ctx context.Context, org string) (Policy, error) {
	id, ok, err := s.Store.HoldingOfOrg(ctx, org)
	if err != nil || !ok {
		return Policy{}, err
	}
	return s.Store.GetPolicy(ctx, id)
}

// ShareTemplate publishes an approved template (already validated by the caller) to every company of the holding.
func (s *Service) ShareTemplate(ctx context.Context, user, holding, name string, body json.RawMessage) (Template, error) {
	if err := s.director(ctx, holding, user); err != nil {
		return Template{}, err
	}
	name = strings.TrimSpace(name)
	if name == "" || len([]rune(name)) > 120 || !json.Valid(body) || len(body) > 1<<20 {
		return Template{}, fmt.Errorf("%w: a name and a valid template of up to 1 MB are required", domain.ErrInvalid)
	}
	t := Template{ID: newID("hlt_"), HoldingID: holding, Name: name, Body: body, CreatedBy: user, CreatedAt: s.now()}
	return t, s.Store.PutTemplate(ctx, t)
}

// RetireTemplate stops offering a template (copies already received stay in the companies).
func (s *Service) RetireTemplate(ctx context.Context, user, holding, id string) error {
	if err := s.director(ctx, holding, user); err != nil {
		return err
	}
	return s.Store.RetireTemplate(ctx, holding, id, s.now())
}

// TemplatesFor lists what the holding offers to a company (names only), or, for the direction, what it published.
func (s *Service) TemplatesFor(ctx context.Context, org string) ([]Template, error) {
	id, ok, err := s.Store.HoldingOfOrg(ctx, org)
	if err != nil || !ok {
		return []Template{}, err
	}
	all, err := s.Store.ListTemplates(ctx, id, false)
	if err != nil {
		return nil, err
	}
	out := []Template{}
	for _, t := range all {
		if t.RetiredAt == nil {
			out = append(out, t)
		}
	}
	return out, nil
}

// TemplatesOf lists what the direction published (names, retired included).
func (s *Service) TemplatesOf(ctx context.Context, user, holding string) ([]Template, error) {
	if err := s.director(ctx, holding, user); err != nil {
		return nil, err
	}
	return s.Store.ListTemplates(ctx, holding, false)
}

// TemplateForCompany is a template to copy into a company: it must belong to the company's own holding and not be retired.
func (s *Service) TemplateForCompany(ctx context.Context, org, id string) (Template, error) {
	hid, ok, err := s.Store.HoldingOfOrg(ctx, org)
	if err != nil {
		return Template{}, err
	}
	if !ok {
		return Template{}, fmt.Errorf("%w: template", domain.ErrNotFound)
	}
	t, err := s.Store.GetTemplate(ctx, id)
	if err != nil || t.HoldingID != hid || t.RetiredAt != nil {
		return Template{}, fmt.Errorf("%w: template", domain.ErrNotFound) // another holding's template answers like a missing one
	}
	return t, nil
}

// SwitchEntry is one company in a person's switcher.
type SwitchEntry struct {
	OrgID   string `json:"org_id"`
	Role    string `json:"role,omitempty"`
	Current bool   `json:"current"`
	// CanSwitch: the person belongs to the company (a membership). A director of the holding without one sees it in the figures
	// but cannot enter.
	CanSwitch bool `json:"can_switch"`
}

// SwitchGroup are the companies of ONE holding the person can see, in the order of their memberships.
type SwitchGroup struct {
	Holding   Holding       `json:"holding"`
	Director  bool          `json:"director"`
	Companies []SwitchEntry `json:"companies"`
}

// Member is one membership of the person (auth.OrgRef reduced to what the switcher needs).
type Member struct{ OrgID, Role string }

// Switcher lists, per holding, the companies the person belongs to. Companies of the holding that the person does not belong to
// are NOT listed (a director sees them in the consolidated figures, not here), and companies outside any holding are not listed
// either: the plain switcher already shows them.
func (s *Service) Switcher(ctx context.Context, user, current string, mine []Member) ([]SwitchGroup, error) {
	groups := map[string]*SwitchGroup{}
	order := []string{}
	for _, m := range mine {
		id, ok, err := s.Store.HoldingOfOrg(ctx, m.OrgID)
		if err != nil {
			return nil, err
		}
		if !ok {
			continue
		}
		g := groups[id]
		if g == nil {
			h, err := s.Store.GetHolding(ctx, id)
			if err != nil {
				return nil, err
			}
			dir, err := s.Store.IsDirector(ctx, id, user)
			if err != nil {
				return nil, err
			}
			g = &SwitchGroup{Holding: h, Director: dir, Companies: []SwitchEntry{}}
			groups[id] = g
			order = append(order, id)
		}
		g.Companies = append(g.Companies, SwitchEntry{OrgID: m.OrgID, Role: m.Role, Current: m.OrgID == current, CanSwitch: true})
	}
	out := []SwitchGroup{}
	for _, id := range order {
		out = append(out, *groups[id])
	}
	return out, nil
}

// ---- memory store ----

// MemStore is the in-memory Store (tests and the demo without a database).
type MemStore struct {
	mu        sync.Mutex
	holdings  map[string]Holding
	companies map[string]map[string]Company // holding -> org
	orgHold   map[string]string
	directors map[string]map[string]time.Time
	codes     map[string]memCode
	templates map[string]Template
	policies  map[string]Policy
}

type memCode struct {
	holding string
	expires time.Time
	used    bool
}

func NewMemStore() *MemStore {
	return &MemStore{holdings: map[string]Holding{}, companies: map[string]map[string]Company{}, orgHold: map[string]string{},
		directors: map[string]map[string]time.Time{}, codes: map[string]memCode{}, templates: map[string]Template{}, policies: map[string]Policy{}}
}

func (m *MemStore) CreateHolding(_ context.Context, h Holding, director string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.holdings[h.ID] = h
	m.directors[h.ID] = map[string]time.Time{director: h.CreatedAt}
	m.companies[h.ID] = map[string]Company{}
	return nil
}

func (m *MemStore) GetHolding(_ context.Context, id string) (Holding, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	h, ok := m.holdings[id]
	if !ok {
		return Holding{}, fmt.Errorf("%w: holding", domain.ErrNotFound)
	}
	return h, nil
}

func (m *MemStore) HoldingOfOrg(_ context.Context, org string) (string, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	id, ok := m.orgHold[org]
	return id, ok, nil
}

func (m *MemStore) HoldingsOfDirector(_ context.Context, user string) ([]Holding, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Holding{}
	for id, ds := range m.directors {
		if _, ok := ds[user]; ok {
			out = append(out, m.holdings[id])
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt.Before(out[j].CreatedAt) })
	return out, nil
}

func (m *MemStore) IsDirector(_ context.Context, holding, user string) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	_, ok := m.directors[holding][user]
	return ok, nil
}

func (m *MemStore) Directors(_ context.Context, holding string) ([]string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []string{}
	for u := range m.directors[holding] {
		out = append(out, u)
	}
	sort.Strings(out)
	return out, nil
}

func (m *MemStore) AddDirector(_ context.Context, holding, user, _ string, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.holdings[holding]; !ok {
		return fmt.Errorf("%w: holding", domain.ErrNotFound)
	}
	if _, ok := m.directors[holding][user]; !ok {
		m.directors[holding][user] = at
	}
	return nil
}

func (m *MemStore) RemoveDirector(_ context.Context, holding, user string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.directors[holding][user]; !ok {
		return fmt.Errorf("%w: director", domain.ErrNotFound)
	}
	if len(m.directors[holding]) <= 1 {
		return fmt.Errorf("%w: a holding keeps at least one director", domain.ErrConflict)
	}
	delete(m.directors[holding], user)
	return nil
}

func (m *MemStore) Companies(_ context.Context, holding string) ([]Company, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Company{}
	for _, c := range m.companies[holding] {
		out = append(out, c)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].OrgID < out[j].OrgID })
	return out, nil
}

func (m *MemStore) AddCompany(_ context.Context, holding, org, by string, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.orgHold[org]; ok {
		return ErrAlreadyInHolding
	}
	m.orgHold[org] = holding
	m.companies[holding][org] = Company{OrgID: org, JoinedBy: by, JoinedAt: at}
	return nil
}

func (m *MemStore) RemoveCompany(_ context.Context, holding, org string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.orgHold[org] != holding {
		return fmt.Errorf("%w: company", domain.ErrNotFound)
	}
	delete(m.orgHold, org)
	delete(m.companies[holding], org)
	return nil
}

func (m *MemStore) PutCode(_ context.Context, hash, holding, _ string, expires, _ time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.codes[hash] = memCode{holding: holding, expires: expires}
	return nil
}

func (m *MemStore) RedeemCode(_ context.Context, hash, _ string, now time.Time) (string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	c, ok := m.codes[hash]
	if !ok || c.used || !now.Before(c.expires) {
		return "", ErrBadCode
	}
	c.used = true
	m.codes[hash] = c
	return c.holding, nil
}

func (m *MemStore) PutTemplate(_ context.Context, t Template) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.templates[t.ID] = t
	return nil
}

func (m *MemStore) ListTemplates(_ context.Context, holding string, withBody bool) ([]Template, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Template{}
	for _, t := range m.templates {
		if t.HoldingID == holding {
			if !withBody {
				t.Body = nil
			}
			out = append(out, t)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt.After(out[j].CreatedAt) })
	return out, nil
}

func (m *MemStore) GetTemplate(_ context.Context, id string) (Template, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	t, ok := m.templates[id]
	if !ok {
		return Template{}, fmt.Errorf("%w: template", domain.ErrNotFound)
	}
	return t, nil
}

func (m *MemStore) RetireTemplate(_ context.Context, holding, id string, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	t, ok := m.templates[id]
	if !ok || t.HoldingID != holding {
		return fmt.Errorf("%w: template", domain.ErrNotFound)
	}
	t.RetiredAt = &at
	m.templates[id] = t
	return nil
}

func (m *MemStore) GetPolicy(_ context.Context, holding string) (Policy, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	p := m.policies[holding]
	if p.DataRegions == nil {
		p.DataRegions = []string{}
	}
	return p, nil
}

func (m *MemStore) PutPolicy(_ context.Context, holding string, p Policy) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.policies[holding] = p
	return nil
}
