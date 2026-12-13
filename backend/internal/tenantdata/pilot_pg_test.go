package tenantdata_test

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/legalhold"
	"aiworkforce/backend/internal/tenantdata"
)

// The deletion a pilot schedules when it ends (Service.Inspect and ScheduleAfter): never before the cancellation window, kept when
// already pending, refused under a legal hold (also when the hold is opened after the date was set: the purge waits), and never
// for the demo organization.
func TestPGScheduleAfterForPilots(t *testing.T) {
	e := setup(t)
	ctx := context.Background()
	a := e.register(t, "alice@example.com", "Acme Uno")
	b := e.register(t, "bob@example.com", "Beta Dos")

	in, err := e.td.Inspect(ctx, a.org, 0)
	if err != nil || in.Held || in.Pending || in.At.Before(time.Now().Add(6*24*time.Hour)) {
		t.Fatalf("inspect: %+v %v (a deletion asked now waits at least the grace period)", in, err)
	}
	at, err := e.td.ScheduleAfter(ctx, a.org, "boss", 0)
	if err != nil || at.Before(time.Now().Add(6*24*time.Hour)) || at.After(time.Now().Add(8*24*time.Hour)) {
		t.Fatalf("grace: %v %v", at, err)
	}
	if again, err := e.td.ScheduleAfter(ctx, a.org, "boss", 90*24*time.Hour); err != nil || !again.Equal(at) {
		t.Fatalf("a pending deletion is kept: %v %v (was %v)", again, err, at)
	}
	if in, _ := e.td.Inspect(ctx, a.org, 0); !in.Pending || !in.At.Equal(at) {
		t.Fatalf("pending: %+v", in)
	}
	if st, _ := e.td.Status(ctx, a.org); !st.Pending || st.RequestedBy != "boss" {
		t.Fatalf("status: %+v", st)
	}
	// the owner can still cancel it
	if st, err := e.td.CancelDeletion(ctx, a.org); err != nil || st.Pending {
		t.Fatalf("cancel: %+v %v", st, err)
	}
	// a longer agreed period is respected
	long, err := e.td.ScheduleAfter(ctx, a.org, "boss", 45*24*time.Hour)
	if err != nil || long.Before(time.Now().Add(44*24*time.Hour)) {
		t.Fatalf("45 days: %v %v", long, err)
	}
	if _, err := e.td.CancelDeletion(ctx, a.org); err != nil {
		t.Fatal(err)
	}

	// legal hold: nothing is scheduled
	if _, err := e.owner.Exec(ctx, `INSERT INTO legal_holds (org_id, id, scope, target, reason, opened_by) VALUES ($1, 'lh1', 'org', '', 'investigación interna', 'legal')`, b.org); err != nil {
		t.Fatal(err)
	}
	if in, _ := e.td.Inspect(ctx, b.org, 0); !in.Held {
		t.Fatalf("hold not seen: %+v", in)
	}
	if _, err := e.td.ScheduleAfter(ctx, b.org, "boss", 0); !errors.Is(err, legalhold.ErrHeld) {
		t.Fatalf("held: %v", err)
	}
	if st, _ := e.td.Status(ctx, b.org); st.Pending {
		t.Fatal("nothing was scheduled for a held organization")
	}
	// a hold opened after the date was set stops the purge: the janitor leaves the organization alone
	if _, err := e.owner.Exec(ctx, `UPDATE legal_holds SET closed_at = now() WHERE org_id = $1`, b.org); err != nil {
		t.Fatal(err)
	}
	if _, err := e.td.ScheduleAfter(ctx, b.org, "boss", 0); err != nil {
		t.Fatal(err)
	}
	if _, err := e.owner.Exec(ctx, `INSERT INTO legal_holds (org_id, id, scope, target, reason, opened_by) VALUES ($1, 'lh2', 'org', '', 'otra investigación', 'legal')`, b.org); err != nil {
		t.Fatal(err)
	}
	if _, err := e.owner.Exec(ctx, `UPDATE organizations SET deletion_at = now() - interval '1 hour' WHERE id = $1`, b.org); err != nil {
		t.Fatal(err)
	}
	res, err := e.janitor.RunOnce(ctx)
	if err != nil || len(res.PurgedOrgs) != 0 {
		t.Fatalf("the janitor purged a held organization: %+v %v", res, err)
	}
	if n := e.rowsOf(t, b.org)["organizations"]; n != 1 {
		t.Fatalf("organization gone: %d", n)
	}

	if _, err := e.td.ScheduleAfter(ctx, domain.DemoOrgID, "boss", 0); !errors.Is(err, tenantdata.ErrProtected) {
		t.Fatalf("demo: %v", err)
	}
	if _, err := e.td.Inspect(ctx, domain.DemoOrgID, 0); !errors.Is(err, tenantdata.ErrProtected) {
		t.Fatalf("demo inspect: %v", err)
	}
}
