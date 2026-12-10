package pilots

import (
	"context"
	"errors"
	"time"

	"aiworkforce/backend/internal/legalhold"
)

// What «end» does with the data, as the contract records it (Pilot.DataHandling and Pilot.KeepDays):
//
//	delete              the organization is scheduled for deletion at the earliest date the platform allows (its cancellation window);
//	export_then_delete  the customer's administrators can download the export package (GET /org/export) and the deletion is
//	                    scheduled KeepDays after the decision;
//	keep_per_contract   the data is kept KeepDays after the decision and then deleted.
//
// The deletion itself is the existing one (internal/tenantdata): a scheduled deletion that the purge janitor carries out and the
// owner can cancel during the window. A legal hold always wins: while one is open nothing is scheduled, and the janitor and the
// purge refuse to erase a held organization. Converted and extended pilots never touch the data.

// Inspection is what the lifecycle says about an organization before a deletion is scheduled.
type Inspection struct {
	Held    bool      // a legal hold is open
	Pending bool      // a deletion is already scheduled
	At      time.Time // when the pending deletion happens, or the earliest date a new one asked now with this delay would happen
}

// DataEnder is the part of the organization lifecycle the pilots use (tenantdata.Service through an adapter).
type DataEnder interface {
	Inspect(ctx context.Context, org string, after time.Duration) (Inspection, error)
	// Schedule schedules the deletion no sooner than after from now (and never sooner than the cancellation window). It returns
	// when it will happen; legalhold.ErrHeld when a hold is open. Idempotent: an already pending deletion is kept.
	Schedule(ctx context.Context, org, by string, after time.Duration) (time.Time, error)
}

func (p Pilot) dataDelay() time.Duration {
	if p.DataHandling == DataDelete {
		return 0
	}
	return time.Duration(p.KeepDays) * 24 * time.Hour
}

// EndPreview says what ending this pilot would do with the data, without doing anything.
func (s *Service) EndPreview(ctx context.Context, org, id string) (EndPlan, error) {
	p, err := s.Store.Get(ctx, org, id)
	if err != nil {
		return EndPlan{}, err
	}
	if !p.Open() {
		return EndPlan{}, ErrNotOpen
	}
	return s.plan(ctx, org, p), nil
}

func (s *Service) plan(ctx context.Context, org string, p Pilot) EndPlan {
	pl := EndPlan{Handling: p.DataHandling, KeepDays: p.KeepDays, Export: p.DataHandling != DataDelete}
	if s.Data == nil {
		return pl
	}
	in, err := s.Data.Inspect(ctx, org, p.dataDelay())
	if err != nil {
		return pl
	}
	pl.Available, pl.Held, pl.AlreadyPending, pl.DeleteAt = true, in.Held, in.Pending, in.At
	return pl
}

// endData carries out the contract's data handling for a pilot that has just ended. It never fails the decision: a problem is
// recorded in the result (and the audit) so the administrators can finish by hand.
func (s *Service) endData(ctx context.Context, org, actor string, p Pilot) DataResult {
	res := DataResult{EndPlan: s.plan(ctx, org, p)}
	switch {
	case s.Data == nil || !res.Available:
		// nothing can be scheduled here (demo without database): the contract is shown, not executed
	case res.Held:
		// legal hold: nothing is scheduled; the administrators are told, Compliance closes the hold first
	case res.AlreadyPending:
		// the owner already scheduled a deletion: it stays as it is
	default:
		at, err := s.Data.Schedule(ctx, org, actor, p.dataDelay())
		switch {
		case err == nil:
			res.Scheduled, res.DeleteAt = true, at
		case errors.Is(err, legalhold.ErrHeld):
			res.Held = true
		default:
			res.Error = "the deletion could not be scheduled"
			s.log().Error("pilots: scheduling the deletion failed", "org", org, "pilot", p.ID, "err", err)
		}
	}
	s.audit(ctx, org, actor, "pilot.data_handling", p.ID, map[string]any{"handling": res.Handling, "keep_days": res.KeepDays, "scheduled": res.Scheduled,
		"delete_at": res.DeleteAt, "held": res.Held, "already_pending": res.AlreadyPending, "export": res.Export, "error": res.Error})
	return res
}
