package pilots

import (
	"context"
	"errors"
	"strings"
	"time"

	"aiworkforce/backend/internal/legalhold"
)

// What «end» does with the data, as the contract records it (Pilot.DataHandling and Pilot.KeepDays). The default is to KEEP:
//
//	keep_per_contract   nothing is deleted; the data stays as the contract says (the default);
//	export_then_delete  the customer's administrators can download the export package (GET /org/export) and the deletion is
//	                    scheduled KeepDays after the decision;
//	delete              the organization is scheduled for deletion at the earliest date the platform allows (its cancellation window).
//
// Deleting is the dangerous half, so it needs ALL of this, checked on the server before the pilot is even ended:
//
//	(a) the pilot's data handling is one of the two delete options, chosen explicitly (never the default);
//	(b) the OWNER of the company ends it (an administrator cannot) and types the exact name of the company;
//	(c) the company has no other use outside the pilot: another pilot, a converted pilot, a paid plan or departments outside
//	    the pilot that are in use. Otherwise it is refused with the reasons (BlockedError).
//
// The deletion itself is the existing one (internal/tenantdata): a scheduled deletion that the purge janitor carries out, that the
// owner can cancel during the window, and that never touches an organization under a legal hold. Converted and extended pilots
// never touch the data.

// Reasons the deletion of the company's data is refused (BlockedError.Reasons).
const (
	BlockConverted   = "converted_pilot"   // a pilot of this company became a contract
	BlockOtherPilot  = "other_pilot"       // another pilot is still open
	BlockPaidPlan    = "paid_plan"         // the company has a paid plan
	BlockDepartments = "other_departments" // departments outside the pilot are in use
	BlockUnverified  = "unverified"        // it could not be checked, so it is not assumed to be safe
)

// BlockedError says that ending the pilot with deletion is refused because the company is in use beyond the pilot.
type BlockedError struct{ Reasons []string }

func (e *BlockedError) Error() string {
	return "the company is in use outside the pilot: " + strings.Join(e.Reasons, ", ")
}
func (e *BlockedError) Unwrap() error { return ErrConflict }

// ErrOwnerOnly: only the owner of the company can end a pilot whose data is deleted.
var ErrOwnerOnly = errors.New("pilots: only the owner can end a pilot with deletion")

// ErrNameMismatch: the owner did not type the exact name of the company.
var ErrNameMismatch = errors.New("pilots: the typed name is not the name of the company")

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

// Deletes reports whether the pilot's data handling deletes data when it ends.
func (p Pilot) Deletes() bool {
	return p.DataHandling == DataDelete || p.DataHandling == DataExportDelete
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
	pl := EndPlan{Handling: p.DataHandling, KeepDays: p.KeepDays, Deletes: p.Deletes(), Export: p.DataHandling != DataDelete}
	if s.Data == nil {
		return pl
	}
	in, err := s.Data.Inspect(ctx, org, p.dataDelay())
	if err != nil {
		return pl
	}
	pl.Available, pl.Held, pl.AlreadyPending = true, in.Held, in.Pending
	if pl.Deletes {
		pl.DeleteAt = in.At
		pl.Blockers = s.blockers(ctx, org, p)
	}
	return pl
}

// blockers lists why the company's data must not be deleted: it is used beyond this pilot.
func (s *Service) blockers(ctx context.Context, org string, p Pilot) []string {
	var out []string
	add := func(r string) {
		for _, x := range out {
			if x == r {
				return
			}
		}
		out = append(out, r)
	}
	ps, err := s.Store.List(ctx, org)
	if err != nil {
		return []string{BlockUnverified}
	}
	for _, q := range ps {
		switch {
		case q.ID == p.ID:
		case q.Status == StatusConverted:
			add(BlockConverted)
		case q.Open():
			add(BlockOtherPilot)
		}
	}
	if s.OtherUse == nil {
		add(BlockUnverified)
		return out
	}
	more, err := s.OtherUse(ctx, org, p)
	if err != nil {
		add(BlockUnverified)
	}
	for _, r := range more {
		add(r)
	}
	return out
}

// guardDelete runs before the pilot is ended: the three conditions of deleting. Nothing is changed when it refuses.
func (s *Service) guardDelete(ctx context.Context, org string, p Pilot, in DecideInput) error {
	if s.Data == nil || !p.Deletes() {
		return nil // nothing would be deleted
	}
	if !in.ByOwner {
		return ErrOwnerOnly
	}
	name := ""
	if s.OrgName != nil {
		name, _ = s.OrgName(ctx, org)
	}
	if name == "" || strings.TrimSpace(in.ConfirmName) != name {
		return ErrNameMismatch
	}
	if b := s.blockers(ctx, org, p); len(b) > 0 {
		return &BlockedError{Reasons: b}
	}
	return nil
}

// endData carries out the contract's data handling for a pilot that has just ended. It never fails the decision: a problem is
// recorded in the result (and the audit) so the administrators can finish by hand. A pilot that keeps its data schedules nothing.
func (s *Service) endData(ctx context.Context, org, actor string, p Pilot) DataResult {
	res := DataResult{EndPlan: s.plan(ctx, org, p)}
	switch {
	case !p.Deletes():
		// the data is kept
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
	s.audit(ctx, org, actor, "pilot.data_handling", p.ID, map[string]any{"handling": res.Handling, "keep_days": res.KeepDays, "deletes": res.Deletes, "scheduled": res.Scheduled,
		"delete_at": res.DeleteAt, "held": res.Held, "already_pending": res.AlreadyPending, "export": res.Export, "error": res.Error})
	return res
}
