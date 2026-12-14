package application

import (
	"context"
	"fmt"
	"log/slog"
	"math"
	"slices"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Budget enforces hard spending caps by reserving before each runtime call and
// reconciling with the real usage afterwards (docs/architecture/07-seguridad-costos.md 5.2).
//
// Three scopes are checked, in this order of explainability:
//   - request: budget_cap_usd of the request (store cap "request/<id>")
//   - agent:   monthly cap of the agent (store cap "agent/<id>", else Config.AgentBudgetCapUSD), tightened by the
//     cap of its position (PositionLimits): the strictest wins
//   - org:     Config.BudgetUSD (not resumable from here: it is the account limit)
//
// A call may start only if spent + reserved + estimate <= cap in every scope.
// Reservations live in memory (they only exist while a call is in flight); the
// spent amounts come from the persisted ledger, so they survive restarts.
type Budget struct {
	cfg   Config
	store Store
	rec   *Recorder
	log   *slog.Logger

	mu        sync.Mutex
	reserved  map[string]float64 // org|scope|id -> USD in flight
	pauses    map[string]*PauseInfo
	warned    map[string]bool
	wake      chan struct{} // closed (and replaced) whenever a cap changes
	confirm   map[string]chan Confirmation
	estimates map[string]domain.CostEstimate // org|request id
	// observer (optional) receives every recorded cost (anomaly detection).
	observer AnomalyObserver
	// groups (optional) holds the temporary helper groups: their hard cap is checked on every reservation and their
	// real spend is added to them on every recorded call (helpers_run.go).
	groups HelperStore
	// onHelperSpend (optional) tells the orchestrator a group spent, so its live view is refreshed (coalesced).
	onHelperSpend func(ctx context.Context, org, groupID string)
	// spend is the incremental org spend counter (spend.go).
	spend spendCounter
	// OrgCapFor (optional) returns a stricter HARD cap for one organization, 0 = none: the free plan
	// (internal/notify). The strictest positive of it and Config.BudgetUSD applies.
	OrgCapFor func(ctx context.Context, org string) float64
	// DepartmentLimitsFor (optional) returns the monthly spend limit per department tag (governance
	// department_limits). Like an agent cap, a department over its limit pauses its agents' calls until the
	// limit is raised; when an agent has both caps the strictest one wins (budget_dept.go).
	DepartmentLimitsFor func(ctx context.Context, org string) map[string]float64
	// DepartmentOf (optional) is the real department (office) name of an agent. nil = its department tag.
	DepartmentOf func(ctx context.Context, org string, a domain.Agent) string
	// DepartmentAudience (optional) lists the people to warn about a department budget (its leads and the
	// direction); the warning then reaches only them. nil = the event goes to the whole organization.
	DepartmentAudience func(ctx context.Context, org, dept string) []string
	// PositionLimits (optional) gives the monthly cap of the position an agent holds; it joins the agent's own cap and
	// the strictest one applies (position_limits.go).
	PositionLimits PositionLimitsFunc
	// Caps (optional) gives the mode, the period and the approved extras of the department and agent caps
	// (budget_modes.go). nil = monthly and every cap stops.
	Caps CapPolicy
	// ContractPoolFor (optional) is the AI pool of the organization's contract in the model's cost (ok=false: no pool).
	// It is checked like a cap whose mode comes from the contract's overage rule (budget_modes.go).
	ContractPoolFor func(ctx context.Context, org string) (ContractPool, bool)
}

// NewBudget builds the manager. Config zero values disable the optional caps.
func NewBudget(cfg Config, store Store, rec *Recorder, log *slog.Logger) *Budget {
	groups, _ := store.(HelperStore)
	return &Budget{cfg: cfg, store: store, rec: rec, log: log, groups: groups,
		reserved: map[string]float64{}, pauses: map[string]*PauseInfo{}, warned: map[string]bool{},
		wake: make(chan struct{}), confirm: map[string]chan Confirmation{}, estimates: map[string]domain.CostEstimate{}}
}

func bkey(org string, scope domain.BudgetScope, id string) string {
	return org + "|" + string(scope) + "|" + id
}

func (b *Budget) org(ctx context.Context) string { return OrgFrom(ctx, b.cfg.OrgID) }

// orgCap is the organization-wide cap in force: Config.BudgetUSD, tightened by the plan of the organization.
func (b *Budget) orgCap(ctx context.Context, org string) float64 {
	c := b.cfg.BudgetUSD
	if b.OrgCapFor != nil {
		if p := b.OrgCapFor(ctx, org); p > 0 && (c <= 0 || p < c) {
			c = p
		}
	}
	return c
}

// OrgCap exposes the organization cap in force (0 = none).
func (b *Budget) OrgCap(ctx context.Context) float64 { return b.orgCap(ctx, b.org(ctx)) }

// Exceeded describes the limit that blocked a reservation. It is the data
// behind the budget.exceeded event and the user-facing explanation.
type Exceeded struct {
	Scope       domain.BudgetScope `json:"scope"`
	ScopeID     string             `json:"scope_id"`
	RequestID   string             `json:"request_id"`
	AgentID     string             `json:"agent_id"`
	TaskID      string             `json:"task_id,omitempty"`
	CapUSD      float64            `json:"cap_usd"`
	SpentUSD    float64            `json:"spent_usd"`
	ReservedUSD float64            `json:"reserved_usd"`
	NeededUSD   float64            `json:"needed_usd"` // spent + reserved + the estimate of the blocked call
	// Mode is what the cap does when reached (department and agent caps; the others always stop).
	Mode domain.CapMode `json:"mode,omitempty"`
	// PeriodStart and ExtraUSD (approve mode) are the period the cap counts over and the extra amount to ask for.
	PeriodStart time.Time `json:"period_start,omitempty"`
	ExtraUSD    float64   `json:"extra_usd,omitempty"`
}

// Resumable reports whether raising a cap through the API can unblock it.
func (e *Exceeded) Resumable() bool {
	return e.Scope != domain.ScopeOrg && e.Scope != domain.ScopeHelperGroup // the cap of a helper group is final: what is left is stopped
}

func (e *Exceeded) Error() string {
	return fmt.Sprintf("budget cap reached (%s %s): needs $%.4f, cap $%.4f", e.Scope, e.ScopeID, e.NeededUSD, e.CapUSD)
}

// PauseInfo is one active pause (a request or an agent waiting for a higher cap).
type PauseInfo struct {
	Scope     domain.BudgetScope `json:"scope"`
	ScopeID   string             `json:"scope_id"`
	RequestID string             `json:"request_id"`
	Since     time.Time          `json:"since"`
	CapUSD    float64            `json:"cap_usd"`
	SpentUSD  float64            `json:"spent_usd"`
	NeededUSD float64            `json:"needed_usd"`
	Waiters   int                `json:"waiters"`
}

// Reservation holds budget for one in-flight call until Release.
type Reservation struct {
	b    *Budget
	keys []string
	usd  float64
	once sync.Once
}

// Release returns the held amount. Safe to call more than once and on nil.
func (r *Reservation) Release() {
	if r == nil {
		return
	}
	r.once.Do(func() {
		r.b.mu.Lock()
		defer r.b.mu.Unlock()
		for _, k := range r.keys {
			r.b.reserved[k] -= r.usd
			if r.b.reserved[k] < 1e-12 {
				delete(r.b.reserved, k)
			}
		}
	})
}

// PeriodStart is the beginning of the agent budget period (calendar month, UTC).
func PeriodStart(now time.Time) time.Time {
	n := now.UTC()
	return time.Date(n.Year(), n.Month(), 1, 0, 0, 0, 0, time.UTC)
}

func capsMap(caps []domain.BudgetCap) map[string]float64 {
	m := make(map[string]float64, len(caps))
	for _, c := range caps {
		m[string(c.Scope)+"/"+c.ScopeID] = c.CapUSD
	}
	return m
}

// agentCap resolves the cap of an agent: its own (explicit cap, else the default; 0 = none) or the one of its
// position, whichever is stricter.
func (b *Budget) agentCap(ctx context.Context, org string, caps map[string]float64, agentID string) float64 {
	own := b.cfg.AgentBudgetCapUSD
	if v, ok := caps["agent/"+agentID]; ok {
		own = v
	}
	return b.PositionLimits.SpendCap(ctx, org, agentID, own)
}

func agentSpend(usage []domain.UsageEntry, agentID string, since time.Time) float64 {
	var s float64
	for _, u := range usage {
		if u.AgentID == agentID && !u.TS.Before(since) {
			s += u.CostUSD
		}
	}
	return s
}

// Reserve checks every scope and, when the call fits, holds `estimate` USD for
// it. When a limit blocks the call it returns (nil, *Exceeded, nil): the caller
// decides whether to fail or to pause. Errors are infrastructure errors.
func (b *Budget) Reserve(ctx context.Context, requestID, agentID string, estimate float64) (*Reservation, *Exceeded, error) {
	res, ex, err := b.reserve(ctx, requestID, agentID, estimate)
	if ex != nil && ex.Mode == domain.CapModeApprove {
		b.askOverage(ctx, b.org(ctx), ex) // outside the lock: the request goes to the people who approve the extra
	}
	return res, ex, err
}

func (b *Budget) reserve(ctx context.Context, requestID, agentID string, estimate float64) (*Reservation, *Exceeded, error) {
	org := b.org(ctx)
	if estimate < 0 {
		estimate = 0
	}
	// Everything below runs under the lock: the spent amounts and the in-flight
	// reservations must be read atomically, or two parallel calls could both
	// pass against a stale snapshot (record + release happen in that order).
	b.mu.Lock()
	defer b.mu.Unlock()
	capList, err := b.store.ListBudgetCaps(ctx, org)
	if err != nil {
		return nil, nil, err
	}
	caps := capsMap(capList)
	used, err := b.OrgSpent(ctx, org)
	if err != nil {
		return nil, nil, err
	}
	var reqSpent float64
	if req, err := b.store.GetRequest(ctx, org, requestID); err == nil {
		reqSpent = req.CostUSD
	}
	var agSpent float64
	since := b.periodStart(ctx, org)
	agCap := b.withExtra(ctx, org, domain.ScopeAgent, agentID, b.agentCap(ctx, org, caps, agentID), since)
	if agCap > 0 {
		usage, err := b.store.ListUsage(ctx, org)
		if err != nil {
			return nil, nil, err
		}
		agSpent = agentSpend(usage, agentID, since)
	}

	type check struct {
		scope            domain.BudgetScope
		id               string
		cap, spent       float64
		requestID, agent string
		mode             domain.CapMode
	}
	checks := []check{
		{domain.ScopeRequest, requestID, caps["request/"+requestID], reqSpent, requestID, agentID, domain.CapModeStop},
		{domain.ScopeAgent, agentID, agCap, agSpent, requestID, agentID, b.capMode(ctx, org, domain.ScopeAgent, agentID)},
		{domain.ScopeOrg, org, b.orgCap(ctx, org), used, requestID, agentID, domain.CapModeStop},
	}
	if dcs, err := b.departmentChecks(ctx, org, agentID); err != nil {
		return nil, nil, err
	} else {
		for _, dc := range dcs { // the department and every one above it that has a limit: the strictest blocks first
			checks = append(checks, check{domain.ScopeDepartment, dc.name, dc.limit, dc.spent, requestID, agentID, dc.mode})
		}
	}
	// The AI pool of the organization's contract: «aprobar» asks for an extra for new work, «avisar» never blocks.
	var poolSince time.Time
	if p, pcap, ok := b.contractCheck(ctx, org); ok {
		poolSince = p.PeriodStart
		checks = append(checks, check{domain.ScopeContract, org, pcap, p.SpentUSD, requestID, agentID, p.Mode})
	}
	// The hard cap of a helper group (only for the parts, never for the joining task: it must run with what exists).
	if hc := helperCtxFrom(ctx); hc != nil && hc.enforce && b.groups != nil {
		g, err := b.groups.GetHelperGroup(ctx, org, hc.groupID)
		if err != nil {
			return nil, nil, fmt.Errorf("helper group %s: %w", hc.groupID, err) // fail closed: no cap known, no call
		}
		checks = append(checks, check{domain.ScopeHelperGroup, g.ID, helperCapOf(g), g.SpentUSD, requestID, agentID, domain.CapModeStop})
	}
	var keys []string
	var blocked *Exceeded
	blockedRoom := 0.0
	for _, c := range checks {
		if c.cap <= 0 {
			continue
		}
		k := bkey(org, c.scope, c.id)
		held := b.reserved[k]
		// Tolerance: float noise must not flip a call that fits exactly.
		if c.spent+held+estimate > c.cap+1e-9 {
			if c.mode == domain.CapModeWarn || (c.mode == domain.CapModeApprove && requestID != "" && reqSpent > 0) {
				// «avisar» keeps working; in «aprobar» the request that already started is never cut (new work asks).
				keys = append(keys, k)
				continue
			}
			// Several limits may block the same call: the strictest one (least room left) is the one reported.
			if room := c.cap - c.spent - held; blocked == nil || room < blockedRoom {
				blocked, blockedRoom = &Exceeded{Scope: c.scope, ScopeID: c.id, RequestID: requestID, AgentID: agentID,
					CapUSD: c.cap, SpentUSD: c.spent, ReservedUSD: held, NeededUSD: c.spent + held + estimate, Mode: c.mode, PeriodStart: since}, room
				if c.scope == domain.ScopeContract {
					blocked.PeriodStart = poolSince
				}
				if c.mode == domain.CapModeApprove {
					blocked.ExtraUSD = SuggestExtra(c.cap, blocked.NeededUSD)
				}
			}
			continue
		}
		keys = append(keys, k)
	}
	if blocked != nil {
		return nil, blocked, nil
	}
	for _, k := range keys {
		b.reserved[k] += estimate
	}
	return &Reservation{b: b, keys: keys, usd: estimate}, nil, nil
}

// Record writes the reconciled cost of a finished call to the request/task
// totals and to the ledger, then raises 80% warnings. The recorded cost is the
// greater of the runtime's number and the backend's own recalculation.
func (b *Budget) Record(ctx context.Context, requestID string, u domain.UsageEntry, runtimeCost float64) (float64, error) {
	org := b.org(ctx)
	cost := math.Max(runtimeCost, recalcCostCached(u.Model, u.InputTokens, u.CachedTokens, u.OutputTokens))
	u.ID, u.RequestID, u.CostUSD = newID(), requestID, cost
	if u.UserID == "" {
		u.UserID = PersonFrom(ctx) // E0: the person whose message or action started the call ("" = nobody)
	}
	if u.TS.IsZero() {
		u.TS = time.Now().UTC()
	}
	if u.Tools == nil {
		u.Tools = []string{}
	}
	ctx = context.WithoutCancel(ctx)
	if err := b.store.AddCost(ctx, org, requestID, u.TaskID, cost); err != nil {
		return cost, err
	}
	b.spend.add(org, cost)
	if hc := helperCtxFrom(ctx); hc != nil && b.groups != nil && cost > 0 { // real spend of the group (parts and joining task)
		if err := b.groups.AddHelperSpend(ctx, org, hc.groupID, cost); err != nil {
			b.log.Warn("helper spend", "group", hc.groupID, "err", err)
		} else if b.onHelperSpend != nil {
			b.onHelperSpend(ctx, org, hc.groupID)
		}
	}
	if u.OfficeID == "" {
		u.OfficeID = RequestOfficeFrom(ctx) // the cost is the office's that asked, not the agent's base office
	}
	if err := b.store.AddUsage(ctx, org, u); err != nil {
		return cost, err
	}
	b.checkWarnings(ctx, org, requestID, u.AgentID)
	if b.observer != nil {
		b.observer.ObserveSpend(ctx, org, cost)
	}
	return cost, nil
}

// checkWarnings emits budget.warning once per scope and cap when spend crosses 80%.
func (b *Budget) checkWarnings(ctx context.Context, org, requestID, agentID string) {
	capList, err := b.store.ListBudgetCaps(ctx, org)
	if err != nil {
		return
	}
	caps := capsMap(capList)
	type w struct {
		scope      domain.BudgetScope
		id         string
		cap, spent float64
		mode       domain.CapMode
	}
	since := b.periodStart(ctx, org)
	var ws []w
	if c := caps["request/"+requestID]; c > 0 {
		if r, err := b.store.GetRequest(ctx, org, requestID); err == nil {
			ws = append(ws, w{domain.ScopeRequest, requestID, c, r.CostUSD, domain.CapModeStop})
		}
	}
	if c := b.withExtra(ctx, org, domain.ScopeAgent, agentID, b.agentCap(ctx, org, caps, agentID), since); c > 0 {
		if usage, err := b.store.ListUsage(ctx, org); err == nil {
			ws = append(ws, w{domain.ScopeAgent, agentID, c, agentSpend(usage, agentID, since), b.capMode(ctx, org, domain.ScopeAgent, agentID)})
		}
	}
	if dcs, err := b.departmentChecks(ctx, org, agentID); err == nil {
		for _, dc := range dcs {
			ws = append(ws, w{domain.ScopeDepartment, dc.name, dc.limit, dc.spent, dc.mode})
		}
	}
	if oc := b.orgCap(ctx, org); oc > 0 {
		if used, err := b.OrgSpent(ctx, org); err == nil {
			ws = append(ws, w{domain.ScopeOrg, org, oc, used, domain.CapModeStop})
		}
	}
	if p, pcap, ok := b.contractCheck(ctx, org); ok {
		ws = append(ws, w{domain.ScopeContract, org, pcap, p.SpentUSD, p.Mode})
	}
	for _, x := range ws {
		pct := x.spent / x.cap * 100
		level := b.alertLevel(ctx, org, x.scope, x.id, x.mode, pct)
		if level == 0 {
			continue
		}
		// once per threshold AND period (a new period tells again), and once across instances (the ledger)
		period := since
		switch x.scope {
		case domain.ScopeRequest:
			period = time.Time{}
		case domain.ScopeContract:
			if p, _, ok := b.contractCheck(ctx, org); ok {
				period = p.PeriodStart
			}
		}
		key := fmt.Sprintf("%s#%.6f#%d#%d", bkey(org, x.scope, x.id), x.cap, level, period.UTC().Unix())
		if !b.claimAlert(ctx, org, key) {
			continue
		}
		act := Action{Type: domain.EvBudgetWarning, AgentID: agentID, Entity: "budget", EntityID: x.id,
			Payload: map[string]any{"scope": x.scope, "scope_id": x.id, "request_id": requestID, "agent_id": agentID,
				"spent_usd": x.spent, "cap_usd": x.cap, "pct": math.Round(pct*10) / 10},
			Text: fmt.Sprintf("Aviso de presupuesto: %.0f%% del tope (%s)", pct, x.scope)}
		if x.scope == domain.ScopeContract { // the pool is told in percent: its amounts are in the contract's currency, not our cost
			act.Text = fmt.Sprintf("La bolsa de consumo de tu contrato va en el %.0f%%.", pct)
			if level >= 100 {
				act.Text = fmt.Sprintf("Pasaste la bolsa de consumo de tu contrato (%.0f%%). El trabajo que ya corre sigue.", pct)
			}
			act.Payload = map[string]any{"scope": x.scope, "scope_id": x.id, "pct": math.Round(pct*10) / 10}
		}
		if x.scope == domain.ScopeDepartment {
			act.Text = fmt.Sprintf("El departamento %s va en el %.0f%% de su presupuesto del periodo ($%.2f de $%.2f).", x.id, pct, x.spent, x.cap)
			if level >= 100 && x.mode == domain.CapModeWarn {
				act.Text = fmt.Sprintf("El departamento %s superó su presupuesto del periodo: lleva $%.2f de $%.2f (%.0f%%). El trabajo sigue.", x.id, x.spent, x.cap, pct)
			}
			if b.DepartmentAudience != nil {
				act.Audience = b.DepartmentAudience(ctx, org, x.id)
			}
		}
		b.rec.Emit(ctx, act)
	}
}

// SetCap changes (or, with capUSD <= 0, removes) the cap of an agent or a
// request, audits it, and wakes every call paused on a cap so it can re-check:
// this is the "raise the cap and continue" action.
func (b *Budget) SetCap(ctx context.Context, scope domain.BudgetScope, id string, capUSD float64) error {
	if scope != domain.ScopeAgent && scope != domain.ScopeRequest {
		return fmt.Errorf("%w: only agent and request caps can be changed", domain.ErrInvalid)
	}
	if math.IsNaN(capUSD) || math.IsInf(capUSD, 0) || capUSD < 0 || capUSD > 1e6 {
		return fmt.Errorf("%w: cap must be between 0 and 1000000 USD", domain.ErrInvalid)
	}
	org := b.org(ctx)
	switch scope {
	case domain.ScopeAgent:
		if _, err := b.store.GetAgent(ctx, org, id); err != nil {
			return err
		}
	case domain.ScopeRequest:
		if _, err := b.store.GetRequest(ctx, org, id); err != nil {
			return err
		}
	}
	if err := b.store.SetBudgetCap(ctx, org, scope, id, capUSD); err != nil {
		return err
	}
	b.rec.Audit(ctx, domain.AuditLog{Actor: ActorFrom(ctx, "user"), Action: "budget.cap_changed", Entity: string(scope), EntityID: id,
		Details: map[string]any{"cap_usd": capUSD}})
	b.mu.Lock()
	close(b.wake)
	b.wake = make(chan struct{})
	b.mu.Unlock()
	return nil
}

// WakeChan returns a channel closed on the next cap change. Fetch it BEFORE
// calling Reserve so a change in between is never missed.
func (b *Budget) WakeChan() <-chan struct{} {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.wake
}

// enterPause registers a waiter on a pause; first is true for a new episode.
func (b *Budget) enterPause(org string, ex *Exceeded) (first bool) {
	b.mu.Lock()
	defer b.mu.Unlock()
	k := bkey(org, ex.Scope, ex.ScopeID)
	p, ok := b.pauses[k]
	if !ok {
		p = &PauseInfo{Scope: ex.Scope, ScopeID: ex.ScopeID, RequestID: ex.RequestID, Since: time.Now().UTC()}
		b.pauses[k] = p
	}
	p.Waiters++
	p.CapUSD, p.SpentUSD, p.NeededUSD = ex.CapUSD, ex.SpentUSD, ex.NeededUSD
	return !ok
}

// leavePause unregisters a waiter; last is true when the episode ended.
func (b *Budget) leavePause(org string, ex *Exceeded) (last bool) {
	b.mu.Lock()
	defer b.mu.Unlock()
	k := bkey(org, ex.Scope, ex.ScopeID)
	p, ok := b.pauses[k]
	if !ok {
		return false
	}
	p.Waiters--
	if p.Waiters <= 0 {
		delete(b.pauses, k)
		return true
	}
	return false
}

// ---- cost estimates and confirmation ----

// Confirmation is the user's answer to a cost estimate that needs approval.
type Confirmation struct {
	Proceed bool
	CapUSD  float64 // optional new cap for the request (0 = unchanged)
}

func (b *Budget) setEstimate(org string, e domain.CostEstimate) {
	b.mu.Lock()
	b.estimates[org+"|"+e.RequestID] = e
	b.mu.Unlock()
}

// Estimate returns the stored estimate of a request.
func (b *Budget) Estimate(ctx context.Context, requestID string) (domain.CostEstimate, bool) {
	b.mu.Lock()
	defer b.mu.Unlock()
	e, ok := b.estimates[b.org(ctx)+"|"+requestID]
	return e, ok
}

func (b *Budget) awaitConfirmation(org, requestID string) chan Confirmation {
	ch := make(chan Confirmation, 1)
	b.mu.Lock()
	b.confirm[org+"|"+requestID] = ch
	b.mu.Unlock()
	return ch
}

func (b *Budget) dropConfirmation(org, requestID string) {
	b.mu.Lock()
	delete(b.confirm, org+"|"+requestID)
	b.mu.Unlock()
}

// Confirm answers a request waiting in awaiting_confirmation. A positive capUSD
// replaces the request cap before the run continues.
func (b *Budget) Confirm(ctx context.Context, requestID string, proceed bool, capUSD float64) error {
	org := b.org(ctx)
	if _, err := b.store.GetRequest(ctx, org, requestID); err != nil {
		return err
	}
	if capUSD < 0 || math.IsNaN(capUSD) || math.IsInf(capUSD, 0) || capUSD > 1e6 {
		return fmt.Errorf("%w: invalid budget_cap_usd", domain.ErrInvalid)
	}
	b.mu.Lock()
	ch, ok := b.confirm[org+"|"+requestID]
	if ok {
		delete(b.confirm, org+"|"+requestID)
	}
	b.mu.Unlock()
	if !ok {
		return fmt.Errorf("%w: the request is not waiting for confirmation", domain.ErrConflict)
	}
	if proceed && capUSD > 0 {
		if err := b.SetCap(ctx, domain.ScopeRequest, requestID, capUSD); err != nil {
			b.mu.Lock()
			b.confirm[org+"|"+requestID] = ch // let the user retry
			b.mu.Unlock()
			return err
		}
	}
	b.rec.Audit(ctx, domain.AuditLog{Actor: ActorFrom(ctx, "user"), Action: "cost.estimate_answered", Entity: "request", EntityID: requestID,
		Details: map[string]any{"proceed": proceed, "cap_usd": capUSD}})
	ch <- Confirmation{Proceed: proceed, CapUSD: capUSD}
	return nil
}

// reset drops all in-memory state (demo reset).
func (b *Budget) reset() {
	b.mu.Lock()
	defer b.mu.Unlock()
	b.reserved = map[string]float64{}
	b.pauses = map[string]*PauseInfo{}
	b.warned = map[string]bool{}
	b.spend.reset()
	b.confirm = map[string]chan Confirmation{}
	b.estimates = map[string]domain.CostEstimate{}
	close(b.wake)
	b.wake = make(chan struct{})
}

// ---- status ----

// AgentBudget is the budget state of one agent.
type AgentBudget struct {
	AgentID     string  `json:"agent_id"`
	CapUSD      float64 `json:"cap_usd"` // 0 = no cap
	SpentUSD    float64 `json:"spent_usd"`
	ReservedUSD float64 `json:"reserved_usd"`
	Paused      bool    `json:"paused"`
	// Mode and ExtraUSD: what the cap does at 100 % and the extra approved for this period (already in CapUSD).
	Mode     domain.CapMode `json:"mode"`
	ExtraUSD float64        `json:"extra_usd"`
}

// BudgetStatus is GET /budget.
type BudgetStatus struct {
	Org struct {
		BudgetUSD   float64 `json:"budget_usd"`
		UsedUSD     float64 `json:"used_usd"`
		ReservedUSD float64 `json:"reserved_usd"`
	} `json:"org"`
	Defaults struct {
		RequestCapUSD       float64   `json:"request_cap_usd"`
		AgentCapUSD         float64   `json:"agent_cap_usd"`
		ConfirmThresholdUSD float64   `json:"confirm_threshold_usd"`
		PeriodStart         time.Time `json:"period_start"`
	} `json:"defaults"`
	Agents []AgentBudget `json:"agents"`
	// Departments (additive) is the month state of each department with a limit or with agents tagged to it.
	Departments []DepartmentBudget `json:"departments"`
	Pauses      []PauseInfo        `json:"pauses"`
	// Period is the span the caps of departments and agents count over (month or fiscal year).
	Period PeriodInfo `json:"period"`
}

// PeriodInfo is the budget period in force, as the screens show it.
type PeriodInfo struct {
	Kind       domain.BudgetPeriodKind `json:"kind"`
	StartMonth int                     `json:"start_month"`
	Start      time.Time               `json:"start"`
	End        time.Time               `json:"end"`
}

// Status reports limits, spend, reservations and active pauses.
func (b *Budget) Status(ctx context.Context) (BudgetStatus, error) {
	org := b.org(ctx)
	var st BudgetStatus
	agents, err := b.store.ListAgents(ctx, org)
	if err != nil {
		return st, err
	}
	capList, err := b.store.ListBudgetCaps(ctx, org)
	if err != nil {
		return st, err
	}
	caps := capsMap(capList)
	usage, err := b.store.ListUsage(ctx, org)
	if err != nil {
		return st, err
	}
	used, err := b.store.OrgCost(ctx, org)
	if err != nil {
		return st, err
	}
	since := b.periodStart(ctx, org)
	per := b.period(ctx, org)
	st.Period = PeriodInfo{Kind: per.Kind, StartMonth: per.StartMonth, Start: since, End: per.End(time.Now())}
	st.Org.BudgetUSD, st.Org.UsedUSD = b.orgCap(ctx, org), used
	st.Defaults.RequestCapUSD, st.Defaults.AgentCapUSD = b.cfg.RequestBudgetCapUSD, b.cfg.AgentBudgetCapUSD
	st.Defaults.ConfirmThresholdUSD, st.Defaults.PeriodStart = b.cfg.ConfirmThresholdUSD, since
	st.Agents, st.Pauses = []AgentBudget{}, []PauseInfo{}
	b.mu.Lock()
	defer b.mu.Unlock()
	st.Departments = b.departmentStatus(ctx, org, agents, usage, since)
	st.Org.ReservedUSD = b.reserved[bkey(org, domain.ScopeOrg, org)]
	for _, a := range agents {
		_, paused := b.pauses[bkey(org, domain.ScopeAgent, a.ID)]
		base := b.agentCap(ctx, org, caps, a.ID)
		eff := b.withExtra(ctx, org, domain.ScopeAgent, a.ID, base, since)
		st.Agents = append(st.Agents, AgentBudget{AgentID: a.ID, CapUSD: eff, ExtraUSD: eff - base, Mode: b.capMode(ctx, org, domain.ScopeAgent, a.ID),
			SpentUSD: agentSpend(usage, a.ID, since), ReservedUSD: b.reserved[bkey(org, domain.ScopeAgent, a.ID)], Paused: paused})
	}
	for k, p := range b.pauses {
		if len(k) > len(org) && k[:len(org)+1] == org+"|" {
			cur := *p
			// Refresh the spend: other calls may have recorded cost since the pause began.
			var spent float64
			switch p.Scope {
			case domain.ScopeRequest:
				if r, err := b.store.GetRequest(ctx, org, p.ScopeID); err == nil {
					spent = r.CostUSD
				}
			case domain.ScopeAgent:
				spent = agentSpend(usage, p.ScopeID, since)
			case domain.ScopeDepartment:
				spent = deptSpend(usage, b.agentsOfDept(ctx, org, agents, p.ScopeID), since)
			}
			if spent > 0 {
				cur.NeededUSD += spent - cur.SpentUSD
				cur.SpentUSD = spent
			}
			st.Pauses = append(st.Pauses, cur)
		}
	}
	slices.SortFunc(st.Pauses, func(a, c PauseInfo) int { return a.Since.Compare(c.Since) })
	return st, nil
}
