// Package personquota is the monthly quota per person (USD per calendar month, UTC): the direction sets a default
// for everybody and exceptions per person; a department leader may set it for the people of their department up to
// a maximum the direction allows; the person gets a kind notice at 80%, new requests do not start at 100%, and
// "Pedir más a mi responsable" asks the leader (or the direction) for more for that month.
//
// The quota is the fourth limit next to the company, the department and the agent ones (application/budget.go). It is
// checked when a person STARTS something (a request or a chat message), never in the middle of a running call: what
// is already in motion is not cut. The spend counted is the ledger rows that carry the person who asked (UsageEntry
// UserID, set from the acting person of the call).
package personquota

import (
	"context"
	"errors"
	"fmt"
	"math"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
)

var (
	ErrInvalid  = errors.New("invalid")
	ErrNotFound = errors.New("not found")
)

// Config is the organization's setting. 0 = no quota / the default quota.
type Config struct {
	DefaultUSD float64 `json:"default_usd"`
	// LeaderMaxUSD is no longer used: only an administrator account sets quotas. Kept so that an old configuration still loads.
	LeaderMaxUSD float64 `json:"leader_max_usd"`
	// AlertPcts are the percentages of the quota at which the person is told (default 80 and 100). The lowest below
	// 100 is where the state turns "near".
	AlertPcts []int `json:"alert_pcts,omitempty"`
}

// Alerts is the list in force: the configured one or the default 80 / 100.
func (c Config) Alerts() []int {
	if len(c.AlertPcts) > 0 {
		return c.AlertPcts
	}
	return domain.DefaultAlertPcts
}

// nearPct is the percentage from which a person is "near" the quota: the lowest configured threshold under 100 (80 when
// there is none).
func (c Config) nearPct() float64 {
	near := 0
	for _, p := range c.Alerts() {
		if p < 100 && (near == 0 || p < near) {
			near = p
		}
	}
	if near == 0 {
		return 80
	}
	return float64(near)
}

// Request statuses.
const (
	Pending  = "pending"
	Approved = "approved"
	Denied   = "denied"
)

// Request is "Pedir más a mi responsable".
// Who a request for more is for.
const (
	ScopeAccount    = "account"    // one account, for this month
	ScopeDepartment = "department" // the monthly limit of every account of a department (asked by its leader)
)

type Request struct {
	ID         string     `json:"id"`
	Person     string     `json:"person"`
	Scope      string     `json:"scope"`     // account | department
	Note       string     `json:"note"`      // why, in the words of who asks
	OfficeID   string     `json:"office_id"` // the department of the account, or the one the request is for ("" = none)
	Month      string     `json:"month"`     // YYYY-MM
	Status     string     `json:"status"`
	ExtraUSD   float64    `json:"extra_usd"`
	MonthlyUSD float64    `json:"monthly_usd,omitempty"` // department: the new monthly limit per account
	ResolvedBy string     `json:"resolved_by,omitempty"`
	CreatedAt  time.Time  `json:"created_at"`
	ResolvedAt *time.Time `json:"resolved_at,omitempty"`
}

// Store is the persistence (memory for tests, Postgres in production).
type Store interface {
	Config(ctx context.Context, org string) (Config, error)
	SetConfig(ctx context.Context, org string, c Config) error
	// Overrides are the per-person exceptions (0 = explicitly no quota).
	Overrides(ctx context.Context, org string) (map[string]float64, error)
	SetOverride(ctx context.Context, org, person string, usd float64, by string) error
	DeleteOverride(ctx context.Context, org, person string) error
	// DeptQuotas is the monthly limit per account of each department (office id -> USD; no row = none of its own).
	DeptQuotas(ctx context.Context, org string) (map[string]float64, error)
	SetDeptQuota(ctx context.Context, org, office string, usd *float64, by string) error // nil clears it
	Extras(ctx context.Context, org, month string) (map[string]float64, error)
	AddExtra(ctx context.Context, org, person, month string, usd float64) error
	CreateRequest(ctx context.Context, org string, r Request) error
	GetRequest(ctx context.Context, org, id string) (Request, error)
	ListRequests(ctx context.Context, org, status string) ([]Request, error)
	UpdateRequest(ctx context.Context, org string, r Request) error
}

// Service holds the rules.
type Service struct {
	Store Store
	// Branches (optional) answers, for an organization, the departments an account follows: its own first, then the ones above.
	Branches func(ctx context.Context, org string) (func(person string) []string, error)
	Now      func() time.Time
	NewID    func() string
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

// MonthStart is the first instant of the calendar month of t (UTC).
func MonthStart(t time.Time) time.Time {
	n := t.UTC()
	return time.Date(n.Year(), n.Month(), 1, 0, 0, 0, 0, time.UTC)
}

// Month is the "YYYY-MM" key of the month of t.
func Month(t time.Time) string { return t.UTC().Format("2006-01") }

func validUSD(v float64) bool { return !math.IsNaN(v) && !math.IsInf(v, 0) && v >= 0 && v <= 1e6 }

// Status states.
const (
	StateNone = "none" // no quota applies
	StateOK   = "ok"
	StateNear = "near" // >= 80%
	StateOver = "over" // >= 100%
)

// Status is one person's month: base quota (their exception or the default) plus what was added this month.
type Status struct {
	Person   string  `json:"person"`
	LimitUSD float64 `json:"limit_usd"` // base + extra; 0 = no quota
	BaseUSD  float64 `json:"base_usd"`
	ExtraUSD float64 `json:"extra_usd"`
	SpentUSD float64 `json:"spent_usd"`
	UsedPct  float64 `json:"used_pct"`
	State    string  `json:"state"`
	// Custom: the person has an exception (their quota is not the default).
	Custom bool `json:"custom"`
	// From: where the base comes from: "account" (its exception), the id of a department, or "company" (the default).
	From string `json:"from"`
	// AlertPcts are the thresholds in force and ReachedPct the highest one the month has reached (0 = none yet).
	AlertPcts  []int `json:"alert_pcts,omitempty"`
	ReachedPct int   `json:"reached_pct,omitempty"`
}

// Snapshot is what is needed to compute many statuses at once.
type Snapshot struct {
	Cfg       Config
	Overrides map[string]float64
	Extras    map[string]float64
	Depts     map[string]float64
	branch    func(person string) []string
}

// Where a quota comes from when it is not a department's.
const (
	FromAccount = "account"
	FromCompany = "company"
)

// BaseQuota is the monthly limit of an account: its exception; else the strictest limit of its department's branch (chain:
// the nearest department first); else the company's default. 0 in a department is no limit of its own.
func BaseQuota(cfg Config, override *float64, dept map[string]float64, chain []string) (usd float64, from string) {
	if override != nil {
		return *override, FromAccount
	}
	for _, o := range chain {
		if v := dept[o]; v > 0 && (from == "" || v < usd) {
			usd, from = v, o
		}
	}
	if from != "" {
		return usd, from
	}
	return cfg.DefaultUSD, FromCompany
}

// Load reads the settings of the organization for the current month.
func (s *Service) Load(ctx context.Context, org string) (Snapshot, error) {
	cfg, err := s.Store.Config(ctx, org)
	if err != nil {
		return Snapshot{}, err
	}
	ov, err := s.Store.Overrides(ctx, org)
	if err != nil {
		return Snapshot{}, err
	}
	ex, err := s.Store.Extras(ctx, org, Month(s.now()))
	if err != nil {
		return Snapshot{}, err
	}
	depts, err := s.Store.DeptQuotas(ctx, org)
	if err != nil {
		return Snapshot{}, err
	}
	sn := Snapshot{Cfg: cfg, Overrides: ov, Extras: ex, Depts: depts}
	if len(depts) > 0 && s.Branches != nil {
		if sn.branch, err = s.Branches(ctx, org); err != nil {
			return Snapshot{}, err
		}
	}
	return sn, nil
}

// StatusOf computes the month of a person given what they spent.
func (sn Snapshot) StatusOf(person string, spent float64) Status {
	st := Status{Person: person, SpentUSD: spent}
	var own *float64
	if v, ok := sn.Overrides[person]; ok {
		own, st.Custom = &v, true
	}
	var chain []string
	if sn.branch != nil {
		chain = sn.branch(person)
	}
	base, from := BaseQuota(sn.Cfg, own, sn.Depts, chain)
	st.BaseUSD, st.From = base, from
	if base <= 0 {
		st.State = StateNone
		return st
	}
	st.ExtraUSD = sn.Extras[person]
	st.LimitUSD = base + st.ExtraUSD
	st.UsedPct = math.Round(spent/st.LimitUSD*1000) / 10
	st.AlertPcts, st.ReachedPct = sn.Cfg.Alerts(), domain.HighestReached(sn.Cfg.Alerts(), spent/st.LimitUSD*100)
	switch {
	case spent >= st.LimitUSD-1e-9:
		st.State = StateOver
	case spent >= sn.Cfg.nearPct()/100*st.LimitUSD-1e-9:
		st.State = StateNear
	default:
		st.State = StateOK
	}
	return st
}

// Status is the month of one person.
func (s *Service) Status(ctx context.Context, org, person string, spent float64) (Status, error) {
	sn, err := s.Load(ctx, org)
	if err != nil {
		return Status{}, err
	}
	return sn.StatusOf(person, spent), nil
}

// SetDefault sets the default quota and the most a leader may give (direction only; 0 = none / the default).
func (s *Service) SetConfig(ctx context.Context, org string, c Config) error {
	if !validUSD(c.DefaultUSD) || !validUSD(c.LeaderMaxUSD) {
		return fmt.Errorf("%w: the amounts must be between 0 and 1000000", ErrInvalid)
	}
	pcts, err := domain.NormalizeAlertPcts(c.AlertPcts)
	if err != nil {
		return fmt.Errorf("%w: the alert percentages are between 1 and %d, at most %d of them", ErrInvalid, domain.MaxAlertPct, domain.MaxAlertPcts)
	}
	c.AlertPcts = pcts
	return s.Store.SetConfig(ctx, org, c)
}

// Ceiling is the most a department leader may give a person: the maximum the direction set, else the default
// quota; 0 = no ceiling (nothing was set at all).
func (s *Service) SetPerson(ctx context.Context, org, person string, usd *float64, by string) error {
	person = strings.TrimSpace(person)
	if person == "" {
		return fmt.Errorf("%w: the person is required", ErrInvalid)
	}
	if usd == nil {
		return s.Store.DeleteOverride(ctx, org, person)
	}
	if !validUSD(*usd) {
		return fmt.Errorf("%w: the amount must be between 0 and 1000000", ErrInvalid)
	}
	return s.Store.SetOverride(ctx, org, person, *usd, by)
}

// Ask creates the request of a person for more of this month's quota. A second one while one is pending returns
// the pending one (created=false).
// SetDepartment sets the monthly limit per account of a department (nil clears it: its accounts follow the one above).
func (s *Service) SetDepartment(ctx context.Context, org, office string, usd *float64, by string) error {
	if usd != nil && !validUSD(*usd) {
		return fmt.Errorf("%w: the amount must be between 0 and 1000000", ErrInvalid)
	}
	return s.Store.SetDeptQuota(ctx, org, office, usd, by)
}

// Ask asks the administrator for more for one account this month (one pending request per account and month).
func (s *Service) Ask(ctx context.Context, org, person, office, note string) (Request, bool, error) {
	return s.ask(ctx, org, Request{Scope: ScopeAccount, Person: person, OfficeID: office, Note: note},
		func(r Request, month string) bool {
			return r.Scope != ScopeDepartment && r.Person == person && r.Month == month
		})
}

// AskDepartment asks the administrator for a higher limit for every account of a department (one pending per department).
func (s *Service) AskDepartment(ctx context.Context, org, person, office, note string) (Request, bool, error) {
	return s.ask(ctx, org, Request{Scope: ScopeDepartment, Person: person, OfficeID: office, Note: note},
		func(r Request, _ string) bool { return r.Scope == ScopeDepartment && r.OfficeID == office })
}

// maxNote is how long the reason of a request may be.
const maxNote = 500

func (s *Service) ask(ctx context.Context, org string, r Request, same func(r Request, month string) bool) (Request, bool, error) {
	if strings.TrimSpace(r.Person) == "" {
		return Request{}, false, fmt.Errorf("%w: the person is required", ErrInvalid)
	}
	r.Note = strings.TrimSpace(r.Note)
	if n := []rune(r.Note); len(n) > maxNote {
		r.Note = string(n[:maxNote])
	}
	r.Month = Month(s.now())
	open, err := s.Store.ListRequests(ctx, org, Pending)
	if err != nil {
		return Request{}, false, err
	}
	for _, o := range open {
		if same(o, r.Month) {
			return o, false, nil
		}
	}
	r.ID, r.Status, r.CreatedAt = fmt.Sprintf("pq_%d", s.now().UnixNano()), Pending, s.now()
	if s.NewID != nil {
		r.ID = s.NewID()
	}
	if err := s.Store.CreateRequest(ctx, org, r); err != nil {
		return Request{}, false, err
	}
	return r, true, nil
}

// pending returns a request nobody has answered yet, of the given scope.
func (s *Service) pending(ctx context.Context, org, id string, department bool) (Request, error) {
	r, err := s.Store.GetRequest(ctx, org, id)
	if err != nil {
		return Request{}, err
	}
	if r.Status != Pending {
		return Request{}, fmt.Errorf("%w: the request was already answered", ErrInvalid)
	}
	if (r.Scope == ScopeDepartment) != department {
		return Request{}, fmt.Errorf("%w: the request is of another kind", ErrInvalid)
	}
	return r, nil
}

func (s *Service) close(ctx context.Context, org string, r Request, status, by string) (Request, error) {
	now := s.now()
	r.Status, r.ResolvedBy, r.ResolvedAt = status, by, &now
	return r, s.Store.UpdateRequest(ctx, org, r)
}

// Resolve answers the request of an account: approving adds extraUSD to its limit of that month.
func (s *Service) Resolve(ctx context.Context, org, id string, approve bool, extraUSD float64, by string) (Request, error) {
	r, err := s.pending(ctx, org, id, false)
	if err != nil {
		return Request{}, err
	}
	if !approve {
		return s.close(ctx, org, r, Denied, by)
	}
	if !validUSD(extraUSD) || extraUSD <= 0 {
		return Request{}, fmt.Errorf("%w: say how much to add (more than 0)", ErrInvalid)
	}
	if err := s.Store.AddExtra(ctx, org, r.Person, r.Month, extraUSD); err != nil {
		return Request{}, err
	}
	r.ExtraUSD = extraUSD
	return s.close(ctx, org, r, Approved, by)
}

// ResolveDepartment answers the request of a department: approving sets the new monthly limit of each of its accounts.
func (s *Service) ResolveDepartment(ctx context.Context, org, id string, approve bool, monthlyUSD float64, by string) (Request, error) {
	r, err := s.pending(ctx, org, id, true)
	if err != nil {
		return Request{}, err
	}
	if !approve {
		return s.close(ctx, org, r, Denied, by)
	}
	if !validUSD(monthlyUSD) || monthlyUSD <= 0 {
		return Request{}, fmt.Errorf("%w: say the new monthly limit (more than 0)", ErrInvalid)
	}
	if err := s.SetDepartment(ctx, org, r.OfficeID, &monthlyUSD, by); err != nil {
		return Request{}, err
	}
	r.MonthlyUSD = monthlyUSD
	return s.close(ctx, org, r, Approved, by)
}
