// Package budgetcaps holds what decides what a spending cap does when it is reached (owner decision 2026-12-07: at
// 100 % the service is not cut by default): the mode of each department and agent cap (warn | approve | stop), the
// budget period of the organization (month or fiscal year) and the extra amounts approved for one period. It
// implements application.CapPolicy for the budget guard and keeps the requests for an extra amount, which reach the
// budget owner (the leader of the department, else the direction) in «Te necesitan».
//
// An approved extra raises the cap for the period it was asked in and for nothing else: the next period starts again
// from the base cap. Work that already runs is never cut.
package budgetcaps

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

var (
	ErrInvalid  = errors.New("invalid")
	ErrNotFound = errors.New("not found")
)

// Request statuses.
const (
	Pending  = "pending"
	Approved = "approved"
	Denied   = "denied"
)

// Overage is one request for an extra amount for a cap in a period.
type Overage struct {
	ID      string             `json:"id"`
	Scope   domain.BudgetScope `json:"scope"`    // department | agent
	ScopeID string             `json:"scope_id"` // office id | agent id
	Label   string             `json:"label"`    // department name | agent id, as the guard knows it
	OfficeID string            `json:"office_id"` // the department that decides ("" = the direction)
	AgentID string             `json:"agent_id,omitempty"`
	PeriodStart time.Time      `json:"period_start"`
	CapUSD       float64       `json:"cap_usd"`
	SpentUSD     float64       `json:"spent_usd"`
	NeededUSD    float64       `json:"needed_usd"`
	SuggestedUSD float64       `json:"suggested_usd"`
	ExtraUSD     float64       `json:"extra_usd"` // what was approved
	Status       string        `json:"status"`
	ResolvedBy   string        `json:"resolved_by,omitempty"`
	CreatedAt    time.Time     `json:"created_at"`
	ResolvedAt   *time.Time    `json:"resolved_at,omitempty"`
}

// Snapshot is everything the guard needs, read at once.
type Snapshot struct {
	Modes  map[string]domain.CapMode // "scope/id"
	Period domain.BudgetPeriod
	Extras map[string]float64 // "scope/id/periodStartUnix"
	// Alerts are the configured alert thresholds of the caps that have a list ("scope/id"); a cap without one keeps the
	// notice at 80 %.
	Alerts map[string][]int
}

func modeKey(scope domain.BudgetScope, id string) string { return string(scope) + "/" + id }
func extraKey(scope domain.BudgetScope, id string, since time.Time) string {
	return fmt.Sprintf("%s/%s/%d", scope, id, since.UTC().Unix())
}

// Store is the persistence (memory for tests, Postgres in production).
type Store interface {
	Load(ctx context.Context, org string) (Snapshot, error)
	SetMode(ctx context.Context, org string, scope domain.BudgetScope, id string, mode domain.CapMode, by string) error
	SetPeriod(ctx context.Context, org string, p domain.BudgetPeriod, by string) error
	// SetAlerts stores the alert thresholds of a cap (empty = back to the default notice).
	SetAlerts(ctx context.Context, org string, scope domain.BudgetScope, id string, pcts []int, by string) error
	// ClaimAlert records that a notice is being sent and says whether the caller is the first: of all the instances
	// that see the same threshold in the same period, exactly one gets true.
	ClaimAlert(ctx context.Context, org, key string) (bool, error)
	CreateOverage(ctx context.Context, org string, o Overage) error
	GetOverage(ctx context.Context, org, id string) (Overage, error)
	ListOverages(ctx context.Context, org, status string) ([]Overage, error)
	UpdateOverage(ctx context.Context, org string, o Overage) error
}

// Service holds the rules.
type Service struct {
	Store Store
	Now   func() time.Time
	NewID func() string
	// Dept maps the department name the guard speaks in to the id of its office ("" = unknown). nil = the name is the id.
	Dept func(ctx context.Context, org, name string) string
	// OfficeOfAgent is the office that decides for an agent ("" = the direction).
	OfficeOfAgent func(ctx context.Context, org, agentID string) string
	// OnChange is called after a mode, the period or an extra changed (the calls paused on a cap wake up).
	OnChange func()
	// Audit (optional) records the decisions.
	Audit func(ctx context.Context, org, action, entity, id string, details map[string]any)
	// Notify (optional) tells the deciding people a request was filed.
	Notify func(ctx context.Context, org string, o Overage)

	mu    sync.Mutex
	cache map[string]cached
}

type cached struct {
	at time.Time
	sn Snapshot
}

const cacheTTL = 5 * time.Second

var _ application.CapPolicy = (*Service)(nil)

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) audit(ctx context.Context, org, action, entity, id string, d map[string]any) {
	if s.Audit != nil {
		s.Audit(ctx, org, action, entity, id, d)
	}
}

func (s *Service) drop(org string) {
	s.mu.Lock()
	delete(s.cache, org)
	s.mu.Unlock()
	if s.OnChange != nil {
		s.OnChange()
	}
}

// Snapshot is the (briefly cached) state of the organization; on a read error the defaults apply (approve, month).
func (s *Service) Snapshot(ctx context.Context, org string) Snapshot {
	s.mu.Lock()
	if c, ok := s.cache[org]; ok && time.Since(c.at) < cacheTTL {
		s.mu.Unlock()
		return c.sn
	}
	s.mu.Unlock()
	sn, err := s.Store.Load(ctx, org)
	if err != nil {
		return Snapshot{Period: domain.BudgetPeriod{Kind: domain.PeriodMonthly, StartMonth: 1}}
	}
	sn.Period = sn.Period.Normal()
	s.mu.Lock()
	if s.cache == nil {
		s.cache = map[string]cached{}
	}
	s.cache[org] = cached{at: time.Now(), sn: sn}
	s.mu.Unlock()
	return sn
}

func (s *Service) deptID(ctx context.Context, org, name string) string {
	if s.Dept != nil {
		if id := s.Dept(ctx, org, name); id != "" {
			return id
		}
	}
	return name
}

// stable turns the key the guard uses (department name) into the stored one (office id).
func (s *Service) stable(ctx context.Context, org string, scope domain.BudgetScope, id string) string {
	if scope == domain.ScopeDepartment {
		return s.deptID(ctx, org, id)
	}
	return id
}

// ModeOf is the mode of a cap by its stored id (default: approve).
func (s *Service) ModeOf(ctx context.Context, org string, scope domain.BudgetScope, id string) domain.CapMode {
	return domain.NormalCapMode(s.Snapshot(ctx, org).Modes[modeKey(scope, id)])
}

// Mode implements application.CapPolicy (the guard speaks department names).
func (s *Service) Mode(ctx context.Context, org string, scope domain.BudgetScope, id string) domain.CapMode {
	return s.ModeOf(ctx, org, scope, s.stable(ctx, org, scope, id))
}

// Period implements application.CapPolicy.
func (s *Service) Period(ctx context.Context, org string) domain.BudgetPeriod {
	return s.Snapshot(ctx, org).Period
}

// Extra implements application.CapPolicy.
func (s *Service) Extra(ctx context.Context, org string, scope domain.BudgetScope, id string, since time.Time) float64 {
	return s.Snapshot(ctx, org).Extras[extraKey(scope, s.stable(ctx, org, scope, id), since)]
}

// SetMode changes the mode of a cap (id: office id or agent id).
func (s *Service) SetMode(ctx context.Context, org string, scope domain.BudgetScope, id string, mode domain.CapMode, by string) error {
	if (scope != domain.ScopeDepartment && scope != domain.ScopeAgent) || strings.TrimSpace(id) == "" || !mode.Valid() {
		return fmt.Errorf("%w: choose a department or agent and a mode", ErrInvalid)
	}
	if err := s.Store.SetMode(ctx, org, scope, id, mode, by); err != nil {
		return err
	}
	s.audit(ctx, org, "budget.cap_mode_set", string(scope), id, map[string]any{"mode": mode})
	s.drop(org)
	return nil
}

// Alerts implements application.AlertPolicy: the configured thresholds of a cap (the guard speaks department names).
// ok=false means nobody configured the cap (the legacy notice applies).
func (s *Service) Alerts(ctx context.Context, org string, scope domain.BudgetScope, id string) ([]int, bool) {
	p := s.Snapshot(ctx, org).Alerts[modeKey(scope, s.stable(ctx, org, scope, id))]
	return p, len(p) > 0
}

// AlertsOf is the configured list by stored id (nil when none).
func (s *Service) AlertsOf(ctx context.Context, org string, scope domain.BudgetScope, id string) []int {
	return s.Snapshot(ctx, org).Alerts[modeKey(scope, id)]
}

// SetAlerts sets the alert thresholds of a department or agent cap (id: office id or agent id). An empty list goes back
// to the default notice.
func (s *Service) SetAlerts(ctx context.Context, org string, scope domain.BudgetScope, id string, pcts []int, by string) ([]int, error) {
	if (scope != domain.ScopeDepartment && scope != domain.ScopeAgent) || strings.TrimSpace(id) == "" {
		return nil, fmt.Errorf("%w: choose a department or an agent", ErrInvalid)
	}
	norm, err := domain.NormalizeAlertPcts(pcts)
	if err != nil {
		return nil, fmt.Errorf("%w: %v", ErrInvalid, err)
	}
	if err := s.Store.SetAlerts(ctx, org, scope, id, norm, by); err != nil {
		return nil, err
	}
	s.audit(ctx, org, "budget.alerts_set", string(scope), id, map[string]any{"pcts": norm})
	s.drop(org)
	return norm, nil
}

// ClaimAlert implements application.AlertLedger: true for the one instance that sends this notice.
func (s *Service) ClaimAlert(ctx context.Context, org, key string) (bool, error) {
	return s.Store.ClaimAlert(ctx, org, key)
}

// SetPeriod changes the budget period of the organization.
func (s *Service) SetPeriod(ctx context.Context, org string, p domain.BudgetPeriod, by string) error {
	if !p.Valid() {
		return fmt.Errorf("%w: the period is a month or a fiscal year starting in month 1 to 12", ErrInvalid)
	}
	p = p.Normal()
	if err := s.Store.SetPeriod(ctx, org, p, by); err != nil {
		return err
	}
	s.audit(ctx, org, "budget.period_set", "org", org, map[string]any{"kind": p.Kind, "start_month": p.StartMonth})
	s.drop(org)
	return nil
}

// AskOverage implements application.CapPolicy: one request per cap and period while it is pending or was denied
// (a denial stands until the next period); after an approval that is not enough, a new one may be filed.
func (s *Service) AskOverage(ctx context.Context, org string, ask application.OverageAsk) {
	id := s.stable(ctx, org, ask.Scope, ask.ScopeID)
	list, err := s.Store.ListOverages(ctx, org, "")
	if err != nil {
		return
	}
	for _, o := range list {
		if o.Scope == ask.Scope && o.ScopeID == id && o.PeriodStart.Equal(ask.PeriodStart) && (o.Status == Pending || o.Status == Denied) {
			return
		}
	}
	office := ""
	switch ask.Scope {
	case domain.ScopeDepartment:
		office = id
	case domain.ScopeAgent:
		if s.OfficeOfAgent != nil {
			office = s.OfficeOfAgent(ctx, org, ask.ScopeID)
		}
	}
	rid := fmt.Sprintf("ov_%d", s.now().UnixNano())
	if s.NewID != nil {
		rid = s.NewID()
	}
	o := Overage{ID: rid, Scope: ask.Scope, ScopeID: id, Label: ask.ScopeID, OfficeID: office, AgentID: ask.AgentID, PeriodStart: ask.PeriodStart.UTC(),
		CapUSD: ask.CapUSD, SpentUSD: ask.SpentUSD, NeededUSD: ask.NeededUSD, SuggestedUSD: ask.SuggestedUSD, Status: Pending, CreatedAt: s.now()}
	if err := s.Store.CreateOverage(ctx, org, o); err != nil {
		return
	}
	s.audit(ctx, org, "budget.overage_requested", string(ask.Scope), id, map[string]any{"request_id": o.ID, "cap_usd": o.CapUSD, "suggested_usd": o.SuggestedUSD, "period_start": o.PeriodStart})
	if s.Notify != nil {
		s.Notify(ctx, org, o)
	}
}

// Resolve answers a request: approve with extraUSD (> 0) added to the cap for the period it was asked in, or deny.
func (s *Service) Resolve(ctx context.Context, org, id string, approve bool, extraUSD float64, by string) (Overage, error) {
	o, err := s.Store.GetOverage(ctx, org, id)
	if err != nil {
		return Overage{}, err
	}
	if o.Status != Pending {
		return Overage{}, fmt.Errorf("%w: the request was already answered", ErrInvalid)
	}
	now := s.now()
	o.ResolvedBy, o.ResolvedAt = by, &now
	if !approve {
		o.Status = Denied
	} else {
		if extraUSD <= 0 || extraUSD > 1e9 || extraUSD != extraUSD {
			return Overage{}, fmt.Errorf("%w: say how much to add (more than 0)", ErrInvalid)
		}
		o.Status, o.ExtraUSD = Approved, extraUSD
	}
	if err := s.Store.UpdateOverage(ctx, org, o); err != nil {
		return Overage{}, err
	}
	s.audit(ctx, org, "budget.overage_"+o.Status, string(o.Scope), o.ScopeID, map[string]any{"request_id": o.ID, "extra_usd": o.ExtraUSD, "period_start": o.PeriodStart})
	s.drop(org)
	return o, nil
}
