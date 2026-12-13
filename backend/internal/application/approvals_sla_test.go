package application_test

import (
	"context"
	"io"
	"log/slog"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/events"
	"aiworkforce/backend/internal/infrastructure/memory"
)

type slaLevels struct{ n int }

func (slaLevels) CanDecide(context.Context, string, string, domain.Approval) (bool, error) {
	return true, nil
}
func (slaLevels) Sees(context.Context, string, string, domain.Approval) bool  { return true }
func (slaLevels) Approvers(context.Context, string, domain.Approval) []string { return nil }
func (l slaLevels) Levels(context.Context, string, domain.Approval) int       { return l.n }

func slaApprovals(t *testing.T) *application.Approvals {
	t.Helper()
	cfg := application.DefaultConfig()
	mem := memory.New()
	log := slog.New(slog.NewTextHandler(io.Discard, nil))
	rec := &application.Recorder{OrgID: cfg.OrgID, Store: mem, Pub: events.LocalBus{Hub: events.NewHub(log)}, Log: log}
	a := application.NewApprovals(cfg, mem, rec)
	a.SetPolicy(slaLevels{n: 3})
	return a
}

func TestConfiguredPlazoGoesToTheApprovalAndTheStrictestWins(t *testing.T) {
	a := slaApprovals(t)
	a.SetSLA(func(context.Context, string, domain.Approval) (int, int) { return 8, 4 })
	ctx := context.Background()
	ap, _, err := a.Request(ctx, domain.Approval{AgentID: "x", Action: "send", Title: "t", RequestedBy: "ana"})
	if err != nil || ap.DeadlineHours != 8 {
		t.Fatalf("the organization's plazo applies: %+v %v", ap, err)
	}
	ap2, _, _ := a.Request(ctx, domain.Approval{AgentID: "x", Action: "send", Title: "t", RequestedBy: "ana", DeadlineHours: 4})
	if ap2.DeadlineHours != 4 {
		t.Fatalf("the rule's own plazo is stricter and stays: %d", ap2.DeadlineHours)
	}
	ap3, _, _ := a.Request(ctx, domain.Approval{AgentID: "x", Action: "send", Title: "t", RequestedBy: "ana", DeadlineHours: 48})
	if ap3.DeadlineHours != 8 {
		t.Fatalf("the organization's plazo is stricter than the rule's: %d", ap3.DeadlineHours)
	}
	a.SetSLA(nil)
	ap4, _, _ := a.Request(ctx, domain.Approval{AgentID: "x", Action: "send", Title: "t", RequestedBy: "ana"})
	if ap4.DeadlineHours != 0 {
		t.Fatalf("without a configured plazo the default stays: %d", ap4.DeadlineHours)
	}
}

func TestRemindersComeBeforeEachEscalationAndStopAtExpiry(t *testing.T) {
	a := slaApprovals(t)
	// created on a Monday at 09:00; every level waits 8 business hours; reminded every 4
	created := time.Date(2027, 3, 1, 9, 0, 0, 0, time.UTC)
	ap := domain.Approval{CreatedAt: created, DeadlineHours: 8, Levels: 3}
	var got []time.Time
	now := created
	for i := 0; i < 20; i++ {
		at, n := application.ApprovalNextReminder(a, ap, 4, now)
		if n == 0 {
			break
		}
		got = append(got, at)
		now = at
	}
	// 3 levels x 8h = 24 business hours, reminders every 4h: at 4, 8, 12, 16, 20 (the 24th is the expiry itself)
	if len(got) != 5 {
		t.Fatalf("reminders = %v", got)
	}
	if got[0] != created.Add(4*time.Hour) || got[1] != created.Add(8*time.Hour) {
		t.Fatalf("first reminders: %v", got[:2])
	}
	if end := a.Deadline(ap); !got[len(got)-1].Before(end) {
		t.Fatalf("a reminder after the expiry: %v >= %v", got[len(got)-1], end)
	}
	if _, n := application.ApprovalNextReminder(a, ap, 0, created); n != 0 {
		t.Fatal("no reminders when the plazo says so")
	}
	// the weekend does not count: created on a Friday at 17:00
	fri := domain.Approval{CreatedAt: time.Date(2027, 3, 5, 17, 0, 0, 0, time.UTC), DeadlineHours: 8, Levels: 2}
	at, _ := application.ApprovalNextReminder(a, fri, 4, fri.CreatedAt)
	if at.Weekday() != time.Friday && at.Weekday() != time.Monday {
		t.Fatalf("a reminder on a weekend: %v", at)
	}
}

func TestEscalationNeverLoopsAtTheTopLevel(t *testing.T) {
	a := slaApprovals(t)
	ap := domain.Approval{CreatedAt: time.Now().Add(-1000 * time.Hour), DeadlineHours: 1, Levels: 3, EscalationLevel: 1}
	if lvl := a.EscalationLevelAt(ap, time.Now()); lvl != 2 {
		t.Fatalf("it stops at the last level (direction) and never goes past or back: %d", lvl)
	}
	one := domain.Approval{CreatedAt: time.Now().Add(-1000 * time.Hour), DeadlineHours: 1, Levels: 1}
	if lvl := a.EscalationLevelAt(one, time.Now()); lvl != 0 {
		t.Fatalf("a single level (the root) has nowhere to go: %d", lvl)
	}
}
