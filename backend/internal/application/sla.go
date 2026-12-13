package application

import (
	"context"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

// SLAFunc is the plazo the organization configured (internal/approvalsla) for an approval: how many business hours each
// level waits before the approval goes up to the next one, and every how many business hours the level in course is
// reminded. 0 means "not configured". The strictest plazo of the department, the ones above it and the organization wins.
type SLAFunc func(ctx context.Context, org string, ap domain.Approval) (levelHours, remindHours int)

// SetSLA installs the configured plazos (nil removes them: the rule's own deadline, else 24 business hours).
func (a *Approvals) SetSLA(f SLAFunc) { a.sla = f }

// SetApprovalSLA installs the configured plazos on the orchestrator's approvals.
func (o *Orchestrator) SetApprovalSLA(f SLAFunc) { o.approvals.SetSLA(f) }

func (a *Approvals) slaOf(ctx context.Context, ap domain.Approval) (levelHours, remindHours int) {
	if a.sla == nil {
		return 0, 0
	}
	return a.sla(ctx, a.org(ctx), ap)
}

// nextReminder is the instant of the first reminder after now (every `every` business hours since the approval was
// created) and its ordinal; n = 0 when there is none before the approval expires.
func (a *Approvals) nextReminder(ap domain.Approval, every int, now time.Time) (time.Time, int) {
	if every <= 0 {
		return time.Time{}, 0
	}
	_, business := a.levelSpan(ap)
	end := a.levelStart(ap, max(ap.Levels, 1))
	for k := 1; k <= 2000; k++ {
		step := time.Duration(k*every) * time.Hour
		var t time.Time
		if business {
			t = policy.AddBusiness(ap.CreatedAt, step)
		} else {
			t = ap.CreatedAt.Add(step)
		}
		if !t.Before(end) {
			return time.Time{}, 0
		}
		if t.After(now) {
			return t, k
		}
	}
	return time.Time{}, 0
}
