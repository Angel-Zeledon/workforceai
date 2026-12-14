// Package treasuryops is the work of Tesorería (docs/auditoria-negocio/2026-12-14-completitud-por-departamento.md, T1 to
// T6): the register of bank accounts with who may sign what and until when, the beneficiaries with the verification of a
// changed bank account, the preparation of payment batches with three different people (prepares, approves, releases),
// the 13-week cash forecast, the unusual movements of a statement and the exposure to foreign currencies.
//
// Like the rest of the product it prepares and checks; a person decides, and NOTHING here writes to a bank: releasing a
// batch records that the bank's own channel released it. Every record belongs to one department (bizrec.Guard): another
// department does not read it, does not use it and does not find it.
package treasuryops

import (
	"context"
	"regexp"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

// Kinds of record.
const (
	KindAccount     = "tre_account"
	KindBeneficiary = "tre_beneficiary"
	KindBatch       = "tre_batch"
	KindForecast    = "tre_forecast"
	KindScan        = "tre_scan"
)

// Scopes of a power of signature.
const (
	ScopeAll           = ""
	ScopePayments      = "payments"
	ScopeTransfers     = "transfers"
	ScopeInternational = "international"
)

// Service holds the rules of the treasury over one record store.
type Service struct{ bizrec.Core }

// New builds the service.
func New(core bizrec.Core) *Service { return &Service{Core: core} }

const day = "2006-01-02"

func parseDay(s string) (time.Time, bool) {
	t, err := time.Parse(day, strings.TrimSpace(s))
	return t, err == nil
}

var digits = regexp.MustCompile(`[0-9]`)

// last4 keeps only the last four digits of an account number: the full number is never stored.
func last4(s string) string {
	d := strings.Join(digits.FindAllString(s, -1), "")
	if len(d) > 4 {
		d = d[len(d)-4:]
	}
	return d
}

// Signatory is one person with a power of signature on an account.
type Signatory struct {
	PersonID  string `json:"person_id"`
	Name      string `json:"name,omitempty"`
	Class     string `json:"class,omitempty"`      // A, B... as the bank's signature card says
	Scope     string `json:"scope,omitempty"`      // "" = every payment | payments | transfers | international
	MaxAmount int64  `json:"max_amount,omitempty"` // cents; with Unlimited false it must be positive
	Unlimited bool   `json:"unlimited,omitempty"`
	From      string `json:"from,omitempty"`   // YYYY-MM-DD
	Until     string `json:"until,omitempty"`  // YYYY-MM-DD, "" = no end date (the register warns)
	Source    string `json:"source,omitempty"` // the power of attorney or card that gives it: «Poder 4521» (revisa con tu asesor)
}

// Holds reports whether the person may sign an amount of a scope on a date.
func (s Signatory) Holds(person string, amount int64, scope string, on time.Time) bool {
	if s.PersonID == "" || s.PersonID != person {
		return false
	}
	if s.Scope != ScopeAll && s.Scope != scope {
		return false
	}
	if !s.Unlimited && amount > s.MaxAmount {
		return false
	}
	if f, ok := parseDay(s.From); ok && on.Before(f) {
		return false
	}
	if u, ok := parseDay(s.Until); ok && on.After(u.AddDate(0, 0, 1).Add(-time.Second)) {
		return false
	}
	return true
}

// Account is a bank account of the company.
type Account struct {
	bizrec.Meta
	Bank        string      `json:"bank"`
	Alias       string      `json:"alias"`
	Currency    string      `json:"currency"`
	Last4       string      `json:"last4"`
	Purpose     string      `json:"purpose,omitempty"`
	JointOver   int64       `json:"joint_over,omitempty"` // cents: above it two different signatories approve (0 = one is enough)
	Signatories []Signatory `json:"signatories"`
}

// Powers of the account that expire in the next days (or already did), for the register.
type PowerAlert struct {
	AccountID string `json:"account_id"`
	Alias     string `json:"alias"`
	PersonID  string `json:"person_id"`
	Name      string `json:"name,omitempty"`
	Until     string `json:"until"`
	Expired   bool   `json:"expired"`
}

// AccountInput is what a leader sends to register or change an account.
type AccountInput struct {
	OfficeID    string      `json:"office_id"`
	Bank        string      `json:"bank"`
	Alias       string      `json:"alias"`
	Currency    string      `json:"currency"`
	AccountRef  string      `json:"account_ref"` // only the last four digits are kept
	Purpose     string      `json:"purpose"`
	JointOver   int64       `json:"joint_over"`
	Signatories []Signatory `json:"signatories"`
}

func (s *Service) cleanSignatories(in []Signatory) ([]Signatory, error) {
	if len(in) > 30 {
		return nil, bizrec.BadInput("ofi_too_many")
	}
	out := make([]Signatory, 0, len(in))
	for _, g := range in {
		g.PersonID = strings.TrimSpace(g.PersonID)
		if g.PersonID == "" {
			return nil, bizrec.BadInput("ofi_required")
		}
		switch g.Scope {
		case ScopeAll, ScopePayments, ScopeTransfers, ScopeInternational:
		default:
			return nil, bizrec.BadInput("tre_bad_scope")
		}
		if !g.Unlimited && g.MaxAmount <= 0 {
			return nil, bizrec.BadInput("tre_power_limit")
		}
		for _, d := range []string{g.From, g.Until} {
			if d != "" {
				if _, ok := parseDay(d); !ok {
					return nil, bizrec.BadInput("ofi_bad_date")
				}
			}
		}
		if f, ok := parseDay(g.From); ok {
			if u, ok := parseDay(g.Until); ok && u.Before(f) {
				return nil, bizrec.BadInput("ofi_bad_date")
			}
		}
		var err error
		if g.Name, err = s.Text(g.Name, 80, false); err != nil {
			return nil, err
		}
		if g.Source, err = s.Text(g.Source, 120, false); err != nil {
			return nil, err
		}
		if g.Class, err = s.Text(g.Class, 4, false); err != nil {
			return nil, err
		}
		out = append(out, g)
	}
	return out, nil
}

func (s *Service) cleanAccount(a *Account, in AccountInput) error {
	var err error
	if a.Bank, err = s.Text(in.Bank, 80, true); err != nil {
		return err
	}
	if a.Alias, err = s.Text(in.Alias, 80, true); err != nil {
		return err
	}
	if a.Purpose, err = s.Text(in.Purpose, 200, false); err != nil {
		return err
	}
	cur := strings.ToUpper(strings.TrimSpace(in.Currency))
	if len(cur) != 3 {
		return bizrec.BadInput("tre_bad_currency")
	}
	a.Currency = cur
	if l := last4(in.AccountRef); len(l) == 4 {
		a.Last4 = l
	} else if a.Last4 == "" {
		return bizrec.BadInput("tre_bad_account")
	}
	if in.JointOver < 0 {
		return bizrec.BadInput("ofi_bad_amount")
	}
	a.JointOver = in.JointOver
	if a.Signatories, err = s.cleanSignatories(in.Signatories); err != nil {
		return err
	}
	return nil
}

// SaveAccount registers an account (id "") or changes one. Only the leader of the department does it: the signature card
// is not something a member edits.
func (s *Service) SaveAccount(ctx context.Context, org string, a bizrec.Actor, id string, in AccountInput) (Account, error) {
	var acc Account
	if id == "" {
		v, err := s.RequireOffice(ctx, org, a, in.OfficeID)
		if err != nil {
			return acc, err
		}
		if !v.Lead(a, in.OfficeID) {
			return acc, bizrec.NotAllowed("ofi_leader_only")
		}
		acc.Meta = s.NewMeta(a, in.OfficeID, "active")
	} else {
		var v bizrec.View
		var err error
		if acc, v, err = bizrec.ReadTyped[Account](ctx, s.Core, org, a, KindAccount, id); err != nil {
			return acc, err
		}
		if !v.Lead(a, acc.OfficeID) {
			return acc, bizrec.NotAllowed("ofi_leader_only")
		}
	}
	if err := s.cleanAccount(&acc, in); err != nil {
		return acc, err
	}
	if err := s.Save(ctx, org, KindAccount, &acc); err != nil {
		return acc, err
	}
	s.Log(ctx, org, a, "treasury.account_saved", acc.ID, map[string]any{"office": acc.OfficeID, "signatories": len(acc.Signatories), "joint_over": acc.JointOver})
	return acc, nil
}

// Accounts lists the accounts of the departments the actor belongs to.
func (s *Service) Accounts(ctx context.Context, org string, a bizrec.Actor, office string) ([]Account, error) {
	all, _, err := bizrec.ListTyped[Account](ctx, s.Core, org, a, KindAccount)
	if err != nil {
		return nil, err
	}
	return inOffice(all, office, func(x Account) string { return x.OfficeID }), nil
}

func inOffice[T any](all []T, office string, of func(T) string) []T {
	out := make([]T, 0, len(all))
	for _, x := range all {
		if office == "" || of(x) == office {
			out = append(out, x)
		}
	}
	return out
}

// PowerAlerts lists the powers that end within `within` days or already ended.
func (s *Service) PowerAlerts(ctx context.Context, org string, a bizrec.Actor, office string, within int) ([]PowerAlert, error) {
	accs, err := s.Accounts(ctx, org, a, office)
	if err != nil {
		return nil, err
	}
	now := s.Clock()
	out := []PowerAlert{}
	for _, acc := range accs {
		for _, g := range acc.Signatories {
			u, ok := parseDay(g.Until)
			if !ok {
				continue
			}
			if u.AddDate(0, 0, 1).Before(now) || u.Before(now.AddDate(0, 0, within)) {
				out = append(out, PowerAlert{AccountID: acc.ID, Alias: acc.Alias, PersonID: g.PersonID, Name: g.Name, Until: g.Until, Expired: u.AddDate(0, 0, 1).Before(now)})
			}
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Until < out[j].Until })
	return out, nil
}

// ---- beneficiaries ----

// Beneficiary statuses.
const (
	BenPending  = "pending" // new or with a changed bank account: nobody is paid before a person verified it by call
	BenVerified = "verified"
	BenBlocked  = "blocked"
)

// BankChange is one change of the bank account of a beneficiary.
type BankChange struct {
	At       time.Time `json:"at"`
	By       string    `json:"by"`
	OldLast4 string    `json:"old_last4,omitempty"`
	NewLast4 string    `json:"new_last4"`
}

// Callback is the verification by call to a number already known (never the one on the invoice or the e-mail).
type Callback struct {
	Contact string `json:"contact"` // who was called
	Via     string `json:"via"`     // phone | in_person | known_channel
	Note    string `json:"note,omitempty"`
}

// Beneficiary is somebody the company pays.
type Beneficiary struct {
	bizrec.Meta
	Name       string       `json:"name"`
	Bank       string       `json:"bank"`
	Currency   string       `json:"currency"`
	Last4      string       `json:"last4"`
	ChangedBy  string       `json:"changed_by"` // who registered or changed the bank account last
	ChangedAt  time.Time    `json:"changed_at"`
	VerifiedBy string       `json:"verified_by,omitempty"`
	VerifiedAt *time.Time   `json:"verified_at,omitempty"`
	Callback   *Callback    `json:"callback,omitempty"`
	History    []BankChange `json:"history,omitempty"`
}

// BeneficiaryInput registers or changes a beneficiary.
type BeneficiaryInput struct {
	OfficeID   string `json:"office_id"`
	Name       string `json:"name"`
	Bank       string `json:"bank"`
	Currency   string `json:"currency"`
	AccountRef string `json:"account_ref"`
}

// SaveBeneficiary registers a beneficiary (id "") or changes its bank account. A new or changed account is NOT payable
// until another person verifies it: the one who registered or changed it never verifies it (duties of the matrix).
func (s *Service) SaveBeneficiary(ctx context.Context, org string, a bizrec.Actor, id string, in BeneficiaryInput) (Beneficiary, error) {
	var b Beneficiary
	now := s.Clock()
	name, err := s.Text(in.Name, 120, true)
	if err != nil {
		return b, err
	}
	bank, err := s.Text(in.Bank, 80, true)
	if err != nil {
		return b, err
	}
	cur := strings.ToUpper(strings.TrimSpace(in.Currency))
	l4 := last4(in.AccountRef)
	if len(cur) != 3 || len(l4) != 4 {
		return b, bizrec.BadInput("tre_bad_account")
	}
	if id == "" {
		if _, err := s.RequireOffice(ctx, org, a, in.OfficeID); err != nil {
			return b, err
		}
		b.Meta = s.NewMeta(a, in.OfficeID, BenPending)
	} else {
		var v bizrec.View
		if b, v, err = bizrec.ReadTyped[Beneficiary](ctx, s.Core, org, a, KindBeneficiary, id); err != nil {
			return b, err
		}
		if !v.Member(a, b.OfficeID) {
			return b, bizrec.NotAllowed("ofi_other_office")
		}
		if b.Status == BenBlocked {
			return b, bizrec.Clash("tre_blocked_beneficiary")
		}
	}
	if b.Last4 != l4 || b.Currency != cur || b.Bank != bank {
		b.History = append(b.History, BankChange{At: now, By: a.ID, OldLast4: b.Last4, NewLast4: l4})
		if len(b.History) > 20 {
			b.History = b.History[len(b.History)-20:]
		}
		b.Status, b.ChangedBy, b.ChangedAt, b.VerifiedBy, b.VerifiedAt, b.Callback = BenPending, a.ID, now, "", nil, nil
	}
	b.Name, b.Bank, b.Currency, b.Last4 = name, bank, cur, l4
	if err := s.Save(ctx, org, KindBeneficiary, &b); err != nil {
		return b, err
	}
	s.Log(ctx, org, a, "treasury.beneficiary_saved", b.ID, map[string]any{"office": b.OfficeID, "status": b.Status, "changes": len(b.History)})
	return b, nil
}

// VerifyBeneficiary records the verification by call. Whoever registered or changed the bank account cannot verify it.
func (s *Service) VerifyBeneficiary(ctx context.Context, org string, a bizrec.Actor, id string, cb Callback) (Beneficiary, error) {
	b, v, err := bizrec.ReadTyped[Beneficiary](ctx, s.Core, org, a, KindBeneficiary, id)
	if err != nil {
		return b, err
	}
	if !v.Member(a, b.OfficeID) {
		return b, bizrec.NotAllowed("ofi_other_office")
	}
	if b.Status != BenPending {
		return b, bizrec.Clash("ofi_bad_state")
	}
	if a.ID == "" || a.ID == b.ChangedBy {
		return b, bizrec.NotAllowed("tre_sod")
	}
	if cb.Contact, err = s.Text(cb.Contact, 120, true); err != nil {
		return b, err
	}
	if cb.Note, err = s.Text(cb.Note, 300, false); err != nil {
		return b, err
	}
	switch cb.Via {
	case "phone", "in_person", "known_channel":
	default:
		return b, bizrec.BadInput("tre_bad_callback")
	}
	now := s.Clock()
	b.Status, b.VerifiedBy, b.VerifiedAt, b.Callback = BenVerified, a.ID, &now, &cb
	if err := s.Save(ctx, org, KindBeneficiary, &b); err != nil {
		return b, err
	}
	s.Log(ctx, org, a, "treasury.beneficiary_verified", b.ID, map[string]any{"office": b.OfficeID, "via": cb.Via})
	return b, nil
}

// BlockBeneficiary stops payments to a beneficiary (the leader, or whoever suspects fraud, with a reason kept in the audit).
func (s *Service) BlockBeneficiary(ctx context.Context, org string, a bizrec.Actor, id string) (Beneficiary, error) {
	b, v, err := bizrec.ReadTyped[Beneficiary](ctx, s.Core, org, a, KindBeneficiary, id)
	if err != nil {
		return b, err
	}
	if !v.Member(a, b.OfficeID) {
		return b, bizrec.NotAllowed("ofi_other_office")
	}
	b.Status = BenBlocked
	if err := s.Save(ctx, org, KindBeneficiary, &b); err != nil {
		return b, err
	}
	s.Log(ctx, org, a, "treasury.beneficiary_blocked", b.ID, map[string]any{"office": b.OfficeID})
	return b, nil
}

// Beneficiaries lists the beneficiaries of the departments of the actor.
func (s *Service) Beneficiaries(ctx context.Context, org string, a bizrec.Actor, office string) ([]Beneficiary, error) {
	all, _, err := bizrec.ListTyped[Beneficiary](ctx, s.Core, org, a, KindBeneficiary)
	if err != nil {
		return nil, err
	}
	return inOffice(all, office, func(x Beneficiary) string { return x.OfficeID }), nil
}
