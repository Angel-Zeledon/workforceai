package application

import (
	"context"
	"math"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Mode and period of the caps (owner decision 2026-12-07: at 100 % the service is not cut by default).
//
// The cap of a department and the cap of an agent (the cap of its position included: it inherits the agent's mode)
// each have a mode: warn, approve (default) or stop. The organization cap of the plan, the cap of a request and the
// cap of a helper group always stop. The span they count over is the budget period of the organization: the month,
// or a fiscal year; the ledger stays per call, the period only decides what is added up.

// OverageAsk is what a cap in «approve» mode hands to the people who approve the extra amount.
type OverageAsk struct {
	Scope       domain.BudgetScope // department | agent
	ScopeID     string             // department name | agent id
	AgentID     string             // the agent whose call hit the cap
	RequestID   string
	PeriodStart time.Time
	CapUSD      float64 // the cap in force (base + extras already approved)
	SpentUSD    float64
	NeededUSD   float64
	// SuggestedUSD is the extra the request states: enough for the blocked call, at least 10 % of the cap.
	SuggestedUSD float64
}

// CapPolicy gives the budget the mode, the period and the approved extras of the caps. nil keeps the old behaviour
// (monthly, every cap stops), which the unit tests of the budget rely on.
type CapPolicy interface {
	Mode(ctx context.Context, org string, scope domain.BudgetScope, id string) domain.CapMode
	Period(ctx context.Context, org string) domain.BudgetPeriod
	// Extra is the sum of the extras approved for the cap in the period that starts at periodStart.
	Extra(ctx context.Context, org string, scope domain.BudgetScope, id string, periodStart time.Time) float64
	// AskOverage files (once per cap and period) the request for an extra amount.
	AskOverage(ctx context.Context, org string, ask OverageAsk)
}

// ContractPool is the committed AI pool of a contract for the period in force, in the model's cost (the contract's
// currency is converted by whoever builds it). Mode is warn («se factura el excedente»: the work goes on and the
// pool only notifies) or approve («se avisa y se pide aprobación»: new work asks for an extra amount).
type ContractPool struct {
	CapUSD, SpentUSD float64
	Mode             domain.CapMode
	PeriodStart      time.Time
}

// contractCheck is the pool check of an organization (ok=false: no contract pool). The approved extras raise it.
func (b *Budget) contractCheck(ctx context.Context, org string) (ContractPool, float64, bool) {
	if b.ContractPoolFor == nil {
		return ContractPool{}, 0, false
	}
	p, ok := b.ContractPoolFor(ctx, org)
	if !ok || p.CapUSD <= 0 {
		return ContractPool{}, 0, false
	}
	p.Mode = domain.NormalCapMode(p.Mode)
	return p, b.withExtra(ctx, org, domain.ScopeContract, org, p.CapUSD, p.PeriodStart), true
}

// SuggestExtra is the extra amount a request states: what the blocked call needs above the cap, at least 10 % of the
// cap, rounded up to whole dollars (at least 1).
func SuggestExtra(capUSD, neededUSD float64) float64 {
	x := math.Max(neededUSD-capUSD, capUSD*0.10)
	return math.Max(1, math.Ceil(x-1e-9))
}

func (b *Budget) period(ctx context.Context, org string) domain.BudgetPeriod {
	if b.Caps == nil {
		return domain.BudgetPeriod{Kind: domain.PeriodMonthly, StartMonth: 1}
	}
	return b.Caps.Period(ctx, org).Normal()
}

// periodStart is the start of the budget period in force for the caps of departments and agents.
func (b *Budget) periodStart(ctx context.Context, org string) time.Time {
	return b.period(ctx, org).Start(time.Now())
}

// capMode is the mode of a department or agent cap; without a policy every cap stops.
func (b *Budget) capMode(ctx context.Context, org string, scope domain.BudgetScope, id string) domain.CapMode {
	if b.Caps == nil || (scope != domain.ScopeDepartment && scope != domain.ScopeAgent) {
		return domain.CapModeStop
	}
	return domain.NormalCapMode(b.Caps.Mode(ctx, org, scope, id))
}

// withExtra adds what was approved for this period to a positive cap.
func (b *Budget) withExtra(ctx context.Context, org string, scope domain.BudgetScope, id string, capUSD float64, since time.Time) float64 {
	if capUSD <= 0 || b.Caps == nil {
		return capUSD
	}
	return capUSD + b.Caps.Extra(ctx, org, scope, id, since)
}

// askOverage files the request of a blocked call in approve mode (outside the budget lock).
func (b *Budget) askOverage(ctx context.Context, org string, ex *Exceeded) {
	if b.Caps == nil || ex == nil || ex.Mode != domain.CapModeApprove {
		return
	}
	b.Caps.AskOverage(ctx, org, OverageAsk{Scope: ex.Scope, ScopeID: ex.ScopeID, AgentID: ex.AgentID, RequestID: ex.RequestID,
		PeriodStart: ex.PeriodStart, CapUSD: ex.CapUSD, SpentUSD: ex.SpentUSD, NeededUSD: ex.NeededUSD, SuggestedUSD: ex.ExtraUSD})
}

// AlertPolicy (optional, implemented by the same CapPolicy) gives the alert thresholds of a cap: the percentages at which
// the people who answer for it are told. ok=false = nobody configured the cap (the legacy notice applies).
type AlertPolicy interface {
	Alerts(ctx context.Context, org string, scope domain.BudgetScope, id string) (pcts []int, ok bool)
}

// AlertLedger (optional, implemented by the same CapPolicy) is the shared record of the notices already sent. ClaimAlert
// is atomic across instances: of all the callers with the same key exactly one gets true.
type AlertLedger interface {
	ClaimAlert(ctx context.Context, org, key string) (bool, error)
}

// alertLevel is the notice level a spend has reached for one cap: 0 = none. A cap with a configured list tells exactly
// at the highest of its thresholds that the spend reached (a jump from 40 % to 100 % is one notice, not three); a cap
// nobody configured keeps the legacy levels (warnLevel).
func (b *Budget) alertLevel(ctx context.Context, org string, scope domain.BudgetScope, id string, mode domain.CapMode, pct float64) int {
	if ap, ok := b.Caps.(AlertPolicy); ok && b.Caps != nil {
		if pcts, custom := ap.Alerts(ctx, org, scope, id); custom {
			return domain.HighestReached(pcts, pct)
		}
	}
	level := warnLevel(pct)
	if mode != domain.CapModeWarn && level > 80 {
		level = 80 // only a cap in «avisar» mode keeps telling at 100 % and every +10 %
	}
	return level
}

// claimAlert is true when this process must send the notice: not sent before by it and not by another instance either.
// The in-memory set is the fast path; the shared ledger (when there is one) makes it once for the whole deployment. A
// ledger that cannot be read does not silence the notice: it is sent once per process, like before.
func (b *Budget) claimAlert(ctx context.Context, org, key string) bool {
	b.mu.Lock()
	seen := b.warned[key]
	b.warned[key] = true
	b.mu.Unlock()
	if seen {
		return false
	}
	if l, ok := b.Caps.(AlertLedger); ok && b.Caps != nil {
		first, err := l.ClaimAlert(context.WithoutCancel(ctx), org, key)
		if err != nil {
			b.log.Warn("alert ledger", "err", err)
			return true
		}
		return first
	}
	return true
}

// warnLevel is the notice level of a spend: 0 below 80 %, 80, 100, 110, 120... (every +10 % above the cap).
func warnLevel(pct float64) int {
	switch {
	case pct < 80:
		return 0
	case pct < 100:
		return 80
	}
	return 100 + int(math.Floor((pct-100)/10))*10
}
