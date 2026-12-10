// Package slo is the observability of the agents: per agent, per department (with its subdepartments) and for the whole
// company it measures the success rate, the latency of a task (p50 and p95), the cost per task, why tasks fail (error
// categories) and how long approvals wait. The platform administration (TI) sets the objectives (SLOs) and the package
// keeps the error budget: how much of the allowed failures of the window is already spent. When a budget burns, or a
// latency target is missed, it opens an alert (and closes it by itself when the numbers recover).
//
// The same figures leave in Prometheus format (Metrics) for the company's own monitoring. Everything is computed for
// ONE organization: no function of this package reads or writes across organizations.
package slo

import (
	"context"
	"errors"
	"fmt"
	"math"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"
)

// Scopes of a target.
const (
	ScopeOrg        = "org"
	ScopeDepartment = "department"
	ScopeAgent      = "agent"
)

// Kinds of alert.
const (
	AlertBudget  = "budget_burned"
	AlertLatency = "latency"
)

// States of an entity against its target.
const (
	StatusOK       = "ok"
	StatusAtRisk   = "at_risk" // 75 % or more of the error budget is spent
	StatusBurned   = "burned"  // the budget is spent: the objective is missed
	StatusNoData   = "no_data" // too few tasks to say anything
	StatusNoTarget = "no_target"
)

// Error categories (stable codes; the screens write them in words).
const (
	ErrTimeout   = "timeout"
	ErrRateLimit = "rate_limit"
	ErrBudget    = "budget"
	ErrPolicy    = "policy"
	ErrTool      = "tool"
	ErrModel     = "model"
	ErrOther     = "other"
)

// ErrorCategories in the order the screens show them.
var ErrorCategories = []string{ErrTimeout, ErrRateLimit, ErrBudget, ErrPolicy, ErrTool, ErrModel, ErrOther}

// Limits.
const (
	// MinSamples are the tasks an entity needs in the window before it is judged.
	MinSamples = 10
	// DefaultWindowDays of an SLO.
	DefaultWindowDays = 28
	MaxWindowDays     = 90
	AtRiskConsumed    = 0.75
)

// Errors.
var (
	ErrInvalid  = errors.New("slo: invalid")
	ErrNotFound = errors.New("slo: not found")
)

// Target is an objective.
type Target struct {
	Scope      string    `json:"scope"`
	ScopeID    string    `json:"scope_id"`
	SuccessPct float64   `json:"success_pct"` // e.g. 99.0
	P95MS      int       `json:"p95_ms"`      // 0 = no latency target
	WindowDays int       `json:"window_days"`
	UpdatedBy  string    `json:"updated_by,omitempty"`
	UpdatedAt  time.Time `json:"updated_at"`
}

// Alert is a burned budget or a missed latency.
type Alert struct {
	ID       string         `json:"id"`
	Scope    string         `json:"scope"`
	ScopeID  string         `json:"scope_id"`
	Name     string         `json:"name,omitempty"`
	Kind     string         `json:"kind"`
	State    string         `json:"state"` // open | closed
	Burn     float64        `json:"burn"`  // the share of the budget spent (budget) or the p95 over the target (latency)
	Detail   map[string]any `json:"detail,omitempty"`
	OpenedAt time.Time      `json:"opened_at"`
	ClosedAt *time.Time     `json:"closed_at,omitempty"`
}

// Store keeps the targets and the alerts.
type Store interface {
	Targets(ctx context.Context, org string) ([]Target, error)
	PutTarget(ctx context.Context, org string, t Target) error
	DeleteTarget(ctx context.Context, org, scope, scopeID string) error
	Alerts(ctx context.Context, org string, limit int) ([]Alert, error)
	// OpenAlert stores a new open alert; false when one is already open for (scope, id, kind) (it is refreshed instead).
	OpenAlert(ctx context.Context, org string, a Alert) (bool, error)
	// CloseAlert closes the open alert of (scope, id, kind); false when there was none.
	CloseAlert(ctx context.Context, org, scope, scopeID, kind string, at time.Time) (bool, error)
}

// Sample is one task that ended.
type Sample struct {
	AgentID   string
	OfficeID  string
	At        time.Time
	OK        bool
	LatencyMS int64
	CostUSD   float64
	ErrorKind string // for a failed task
}

// Wait is one approval that was decided.
type Wait struct {
	AgentID  string
	OfficeID string
	At       time.Time
	WaitMS   int64
}

// Directory says what the figures belong to.
type Directory interface {
	// Departments returns id -> {name, parent} (every department).
	Departments(ctx context.Context, org string) (map[string]Dept, error)
	// Agents returns id -> {name, office}.
	Agents(ctx context.Context, org string) (map[string]AgentRef, error)
}

// Dept is a department.
type Dept struct{ Name, ParentID string }

// AgentRef is an agent.
type AgentRef struct{ Name, OfficeID string }

// Source reads what happened in a window.
type Source interface {
	Samples(ctx context.Context, org string, since time.Time) ([]Sample, []Wait, error)
}

// Config of the service.
type Config struct {
	Store     Store
	Source    Source
	Directory Directory
	// Notify is told about every alert that opens (audit, push to the platform administration).
	Notify func(ctx context.Context, org string, a Alert)
	Now    func() time.Time
	NewID  func() string
	// CacheFor keeps a report for a while: a scrape every 15 seconds must not read every task each time.
	CacheFor time.Duration
}

// Service holds the rules.
type Service struct {
	c     Config
	mu    sync.Mutex
	cache map[string]cached
}

type cached struct {
	at  time.Time
	rep Report
}

// New builds the service.
func New(c Config) *Service {
	if c.Now == nil {
		c.Now = time.Now
	}
	if c.NewID == nil {
		var n uint64
		var mu sync.Mutex
		c.NewID = func() string {
			mu.Lock()
			defer mu.Unlock()
			n++
			return fmt.Sprintf("%x-%d", c.Now().UnixNano(), n)
		}
	}
	return &Service{c: c, cache: map[string]cached{}}
}

func (s *Service) now() time.Time { return s.c.Now().UTC() }

// ---- figures ----

// Stats are the figures of one entity in the window.
type Stats struct {
	Tasks       int            `json:"tasks"`
	Failed      int            `json:"failed"`
	SuccessRate float64        `json:"success_rate"` // 0..1; 0 with no tasks (see Tasks)
	P50MS       int64          `json:"p50_ms"`
	P95MS       int64          `json:"p95_ms"`
	CostUSD     float64        `json:"cost_usd"`
	CostPerTask float64        `json:"cost_per_task_usd"`
	Errors      map[string]int `json:"errors"`
	Approvals   int            `json:"approvals"`
	WaitP50MS   int64          `json:"approval_wait_p50_ms"`
	WaitP95MS   int64          `json:"approval_wait_p95_ms"`
}

// Row is one entity with its figures and how it stands against its objective.
type Row struct {
	Scope string `json:"scope"`
	ID    string `json:"id"`
	Name  string `json:"name"`
	// Parent is the department above (departments) or the department of the agent.
	Parent string `json:"parent,omitempty"`
	Stats
	Target *Target `json:"target,omitempty"`
	// Inherited: the target comes from the department above or the company, not from this entity.
	Inherited bool    `json:"inherited,omitempty"`
	Status    string  `json:"status"`
	Consumed  float64 `json:"budget_consumed"` // the share of the error budget spent (1 = all of it)
	// Burn24h is how fast the budget burned in the last day against the allowed pace (1 = exactly the allowed rate).
	Burn24h float64 `json:"burn_24h"`
	// LatencyOver: the p95 is over the latency target.
	LatencyOver bool `json:"latency_over"`
}

// Report is everything the panel shows.
type Report struct {
	Window      int       `json:"window_days"`
	From        time.Time `json:"from"`
	To          time.Time `json:"to"`
	Org         Row       `json:"org"`
	Departments []Row     `json:"departments"`
	Agents      []Row     `json:"agents"`
	Alerts      []Alert   `json:"alerts"`
}

func percentile(sorted []int64, p float64) int64 {
	if len(sorted) == 0 {
		return 0
	}
	i := int(math.Ceil(p*float64(len(sorted)))) - 1
	return sorted[min(max(i, 0), len(sorted)-1)]
}

func statsOf(samples []Sample, waits []Wait) Stats {
	st := Stats{Errors: map[string]int{}}
	var lat, wl []int64
	for _, x := range samples {
		st.Tasks++
		st.CostUSD += x.CostUSD
		lat = append(lat, x.LatencyMS)
		if !x.OK {
			st.Failed++
			k := x.ErrorKind
			if k == "" {
				k = ErrOther
			}
			st.Errors[k]++
		}
	}
	for _, w := range waits {
		wl = append(wl, w.WaitMS)
	}
	slices.Sort(lat)
	slices.Sort(wl)
	if st.Tasks > 0 {
		st.SuccessRate = float64(st.Tasks-st.Failed) / float64(st.Tasks)
		st.CostPerTask = st.CostUSD / float64(st.Tasks)
	}
	st.P50MS, st.P95MS = percentile(lat, 0.5), percentile(lat, 0.95)
	st.Approvals = len(wl)
	st.WaitP50MS, st.WaitP95MS = percentile(wl, 0.5), percentile(wl, 0.95)
	return st
}

// budgetConsumed is the share of the error budget the failures spent: failed / (tasks x allowed failure rate).
func budgetConsumed(failed, tasks int, successPct float64) float64 {
	if tasks == 0 {
		return 0
	}
	allowed := 1 - successPct/100
	rate := float64(failed) / float64(tasks)
	if allowed <= 0 {
		if failed > 0 {
			return math.Inf(1)
		}
		return 0
	}
	return rate / allowed
}

func finite(f float64) float64 {
	if math.IsInf(f, 0) || math.IsNaN(f) {
		return 1000
	}
	return f
}

// ---- targets ----

// Validate checks a target.
func (t Target) Validate() error {
	switch t.Scope {
	case ScopeOrg:
		if t.ScopeID != "" {
			return fmt.Errorf("%w: the company target has no scope id", ErrInvalid)
		}
	case ScopeDepartment, ScopeAgent:
		if strings.TrimSpace(t.ScopeID) == "" || len([]rune(t.ScopeID)) > 120 {
			return fmt.Errorf("%w: choose the department or agent", ErrInvalid)
		}
	default:
		return fmt.Errorf("%w: unknown scope", ErrInvalid)
	}
	if math.IsNaN(t.SuccessPct) || t.SuccessPct <= 0 || t.SuccessPct > 100 {
		return fmt.Errorf("%w: the success target must be above 0 and at most 100", ErrInvalid)
	}
	if t.P95MS < 0 || t.P95MS > 86_400_000 {
		return fmt.Errorf("%w: the latency target is out of range", ErrInvalid)
	}
	if t.WindowDays < 1 || t.WindowDays > MaxWindowDays {
		return fmt.Errorf("%w: the window is 1 to %d days", ErrInvalid, MaxWindowDays)
	}
	return nil
}

// SetTarget stores an objective. The scope id must be a real department or agent of the organization.
func (s *Service) SetTarget(ctx context.Context, org, actor string, t Target) (Target, error) {
	t.ScopeID = strings.TrimSpace(t.ScopeID)
	if t.WindowDays == 0 {
		t.WindowDays = DefaultWindowDays
	}
	t.SuccessPct = math.Round(t.SuccessPct*1000) / 1000
	if err := t.Validate(); err != nil {
		return Target{}, err
	}
	if s.c.Directory != nil && t.Scope != ScopeOrg {
		switch t.Scope {
		case ScopeDepartment:
			ds, err := s.c.Directory.Departments(ctx, org)
			if err != nil {
				return Target{}, err
			}
			if _, ok := ds[t.ScopeID]; !ok {
				return Target{}, fmt.Errorf("%w: that department does not exist", ErrNotFound)
			}
		case ScopeAgent:
			as, err := s.c.Directory.Agents(ctx, org)
			if err != nil {
				return Target{}, err
			}
			if _, ok := as[t.ScopeID]; !ok {
				return Target{}, fmt.Errorf("%w: that agent does not exist", ErrNotFound)
			}
		}
	}
	t.UpdatedBy, t.UpdatedAt = actor, s.now()
	if err := s.c.Store.PutTarget(ctx, org, t); err != nil {
		return Target{}, err
	}
	s.forget(org)
	return t, nil
}

// RemoveTarget deletes an objective (the one above applies again).
func (s *Service) RemoveTarget(ctx context.Context, org, scope, scopeID string) error {
	if err := s.c.Store.DeleteTarget(ctx, org, scope, scopeID); err != nil {
		return err
	}
	s.forget(org)
	return nil
}

func (s *Service) forget(org string) {
	s.mu.Lock()
	for k := range s.cache {
		if strings.HasPrefix(k, org+"|") {
			delete(s.cache, k)
		}
	}
	s.mu.Unlock()
}

// Targets lists the objectives.
func (s *Service) Targets(ctx context.Context, org string) ([]Target, error) {
	ts, err := s.c.Store.Targets(ctx, org)
	if ts == nil {
		ts = []Target{}
	}
	return ts, err
}

// ---- report ----

// Report computes the figures of the organization over a window (days; 0 = the window of the company target, else 28).
func (s *Service) Report(ctx context.Context, org string, days int) (Report, error) {
	targets, err := s.c.Store.Targets(ctx, org)
	if err != nil {
		return Report{}, err
	}
	if days <= 0 {
		days = DefaultWindowDays
		for _, t := range targets {
			if t.Scope == ScopeOrg {
				days = t.WindowDays
			}
		}
	}
	days = min(days, MaxWindowDays)
	key := fmt.Sprintf("%s|%d", org, days)
	now := s.now()
	if s.c.CacheFor > 0 {
		s.mu.Lock()
		c, ok := s.cache[key]
		s.mu.Unlock()
		if ok && now.Sub(c.at) < s.c.CacheFor {
			return c.rep, nil
		}
	}
	depts, err := s.c.Directory.Departments(ctx, org)
	if err != nil {
		return Report{}, err
	}
	agents, err := s.c.Directory.Agents(ctx, org)
	if err != nil {
		return Report{}, err
	}
	// the longest window any target uses is read once; each entity is judged over its own
	since := now.AddDate(0, 0, -days)
	for _, t := range targets {
		if w := now.AddDate(0, 0, -t.WindowDays); w.Before(since) {
			since = w
		}
	}
	samples, waits, err := s.c.Source.Samples(ctx, org, since)
	if err != nil {
		return Report{}, err
	}
	for i := range samples {
		if samples[i].OfficeID == "" {
			samples[i].OfficeID = agents[samples[i].AgentID].OfficeID
		}
	}
	for i := range waits {
		if waits[i].OfficeID == "" {
			waits[i].OfficeID = agents[waits[i].AgentID].OfficeID
		}
	}
	// descendants of every department (a department's figures include its subdepartments)
	kids := map[string][]string{}
	for id, d := range depts {
		kids[d.ParentID] = append(kids[d.ParentID], id)
	}
	branch := func(id string) map[string]bool {
		set := map[string]bool{}
		var walk func(string, int)
		walk = func(x string, depth int) {
			if set[x] || depth > 32 {
				return
			}
			set[x] = true
			for _, c := range kids[x] {
				walk(c, depth+1)
			}
		}
		walk(id, 0)
		return set
	}
	byScope := map[string]Target{}
	for _, t := range targets {
		byScope[t.Scope+"|"+t.ScopeID] = t
	}
	inWin := func(at time.Time, d int) bool { return !at.Before(now.AddDate(0, 0, -d)) }
	pick := func(scope, id string, d int) ([]Sample, []Wait) {
		var ss []Sample
		var ws []Wait
		var set map[string]bool
		if scope == ScopeDepartment {
			set = branch(id)
		}
		match := func(agent, office string) bool {
			switch scope {
			case ScopeAgent:
				return agent == id
			case ScopeDepartment:
				return set[office]
			}
			return true
		}
		for _, x := range samples {
			if inWin(x.At, d) && match(x.AgentID, x.OfficeID) {
				ss = append(ss, x)
			}
		}
		for _, w := range waits {
			if inWin(w.At, d) && match(w.AgentID, w.OfficeID) {
				ws = append(ws, w)
			}
		}
		return ss, ws
	}
	// the target that applies: the entity's own, else the nearest department above (an agent: its department first), else the company's
	effective := func(scope, id, office string) (*Target, bool) {
		if t, ok := byScope[scope+"|"+id]; ok {
			return &t, false
		}
		start := office
		if scope == ScopeDepartment {
			start = depts[id].ParentID
		}
		for d, hops := start, 0; d != "" && hops < 32; d, hops = depts[d].ParentID, hops+1 {
			if t, ok := byScope[ScopeDepartment+"|"+d]; ok {
				return &t, true
			}
		}
		if t, ok := byScope[ScopeOrg+"|"]; ok {
			return &t, scope != ScopeOrg
		}
		return nil, false
	}
	judge := func(scope, id, name, office string) Row {
		t, inherited := effective(scope, id, office)
		win := days
		if t != nil {
			win = t.WindowDays
		}
		ss, ws := pick(scope, id, win)
		row := Row{Scope: scope, ID: id, Name: name, Parent: office, Stats: statsOf(ss, ws), Target: t, Inherited: inherited}
		switch {
		case t == nil:
			row.Status = StatusNoTarget
		case row.Tasks < MinSamples:
			row.Status = StatusNoData
		default:
			row.Consumed = finite(budgetConsumed(row.Failed, row.Tasks, t.SuccessPct))
			row.Status = StatusOK
			if row.Consumed >= 1 {
				row.Status = StatusBurned
			} else if row.Consumed >= AtRiskConsumed {
				row.Status = StatusAtRisk
			}
			row.LatencyOver = t.P95MS > 0 && row.P95MS > int64(t.P95MS)
			ss24, _ := pick(scope, id, 1)
			f := 0
			for _, x := range ss24 {
				if !x.OK {
					f++
				}
			}
			row.Burn24h = finite(budgetConsumed(f, len(ss24), t.SuccessPct))
		}
		return row
	}
	rep := Report{Window: days, From: now.AddDate(0, 0, -days), To: now, Departments: []Row{}, Agents: []Row{}}
	rep.Org = judge(ScopeOrg, "", "", "")
	for id, d := range depts {
		row := judge(ScopeDepartment, id, d.Name, d.ParentID)
		if row.Tasks > 0 || row.Target != nil && !row.Inherited {
			rep.Departments = append(rep.Departments, row)
		}
	}
	for id, a := range agents {
		row := judge(ScopeAgent, id, a.Name, a.OfficeID)
		if row.Tasks > 0 || row.Target != nil && !row.Inherited {
			rep.Agents = append(rep.Agents, row)
		}
	}
	order := func(rows []Row) {
		sort.Slice(rows, func(i, j int) bool {
			if rows[i].Tasks != rows[j].Tasks {
				return rows[i].Tasks > rows[j].Tasks
			}
			return rows[i].ID < rows[j].ID
		})
	}
	order(rep.Departments)
	order(rep.Agents)
	alerts, err := s.c.Store.Alerts(ctx, org, 100)
	if err != nil {
		return Report{}, err
	}
	names := map[string]string{}
	for id, d := range depts {
		names[ScopeDepartment+"|"+id] = d.Name
	}
	for id, a := range agents {
		names[ScopeAgent+"|"+id] = a.Name
	}
	for i := range alerts {
		alerts[i].Name = names[alerts[i].Scope+"|"+alerts[i].ScopeID]
	}
	if alerts == nil {
		alerts = []Alert{}
	}
	rep.Alerts = alerts
	if s.c.CacheFor > 0 {
		s.mu.Lock()
		s.cache[key] = cached{at: now, rep: rep}
		s.mu.Unlock()
	}
	return rep, nil
}

// Evaluate opens the alerts of the entities that burned their budget or missed their latency, and closes the ones that
// recovered. It returns the alerts it opened now.
func (s *Service) Evaluate(ctx context.Context, org string) ([]Alert, error) {
	s.forget(org)
	rep, err := s.Report(ctx, org, 0)
	if err != nil {
		return nil, err
	}
	var opened []Alert
	rows := append(append([]Row{rep.Org}, rep.Departments...), rep.Agents...)
	now := s.now()
	for _, r := range rows {
		if r.Target == nil {
			continue
		}
		for _, kind := range []string{AlertBudget, AlertLatency} {
			bad := false
			burn := 0.0
			switch kind {
			case AlertBudget:
				bad, burn = r.Status == StatusBurned, r.Consumed
			case AlertLatency:
				bad = r.Status != StatusNoData && r.LatencyOver
				if r.Target.P95MS > 0 {
					burn = float64(r.P95MS) / float64(r.Target.P95MS)
				}
			}
			if r.Status == StatusNoData && kind == AlertBudget {
				continue // not enough tasks: leave an open alert as it is
			}
			if bad {
				a := Alert{ID: s.c.NewID(), Scope: r.Scope, ScopeID: r.ID, Kind: kind, State: "open", Burn: math.Round(burn*1000) / 1000, OpenedAt: now, Name: r.Name,
					Detail: map[string]any{"tasks": r.Tasks, "failed": r.Failed, "success_pct": r.Target.SuccessPct, "p95_ms": r.P95MS, "target_p95_ms": r.Target.P95MS}}
				created, err := s.c.Store.OpenAlert(ctx, org, a)
				if err != nil {
					return opened, err
				}
				if created {
					opened = append(opened, a)
					if s.c.Notify != nil {
						s.c.Notify(ctx, org, a)
					}
				}
			} else if _, err := s.c.Store.CloseAlert(ctx, org, r.Scope, r.ID, kind, now); err != nil {
				return opened, err
			}
		}
	}
	s.forget(org)
	return opened, nil
}

// Categorize turns the text of a failure into one of the stable categories.
func Categorize(text string) string {
	t := strings.ToLower(text)
	has := func(words ...string) bool {
		for _, w := range words {
			if strings.Contains(t, w) {
				return true
			}
		}
		return false
	}
	switch {
	case has("timeout", "timed out", "deadline", "tiempo de espera", "tardó demasiado"):
		return ErrTimeout
	case has("rate limit", "rate_limit", "429", "too many requests", "quota", "demasiadas solicitudes"):
		return ErrRateLimit
	case has("budget", "presupuesto", "spend limit", "cap reached", "tope"):
		return ErrBudget
	case has("policy", "política", "denied", "forbidden", "not allowed", "permission", "rejected", "rechaz", "kill switch", "paused", "pausad"):
		return ErrPolicy
	case has("tool", "connector", "conector", "connection", "conexión", "mcp", "http 4", "http 5", "upstream"):
		return ErrTool
	case has("model", "modelo", "provider", "proveedor", "openai", "anthropic", "overloaded", "context length", "invalid_api_key", "5xx", "status 5"):
		return ErrModel
	}
	return ErrOther
}
