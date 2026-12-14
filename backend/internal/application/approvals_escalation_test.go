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
	"aiworkforce/backend/internal/policy"
)

type threeLevels struct{}

func (threeLevels) CanDecide(context.Context, string, string, domain.Approval) (bool, error) {
	return true, nil
}
func (threeLevels) Sees(context.Context, string, string, domain.Approval) bool   { return true }
func (threeLevels) Approvers(context.Context, string, domain.Approval) []string { return nil }
func (threeLevels) Levels(context.Context, string, domain.Approval) int          { return 3 }

func newEscApprovals(t *testing.T, timeout time.Duration) (*application.Approvals, *memory.Store) {
	t.Helper()
	cfg := application.DefaultConfig()
	cfg.ApprovalTimeout = timeout
	mem := memory.New()
	log := slog.New(slog.NewTextHandler(io.Discard, nil))
	hub := events.NewHub(log)
	rec := &application.Recorder{OrgID: cfg.OrgID, Store: mem, Pub: events.LocalBus{Hub: hub}, Log: log}
	appr := application.NewApprovals(cfg, mem, rec)
	appr.SetPolicy(threeLevels{})
	return appr, mem
}

func escAuditCount(mem *memory.Store, action string) int {
	n := 0
	for _, a := range mem.Audit() {
		if a.Action == action {
			n++
		}
	}
	return n
}

// An approval nobody answers goes up one level per deadline and only expires after the last one.
func TestUnansweredApprovalEscalatesBeforeItExpires(t *testing.T) {
	appr, mem := newEscApprovals(t, 60*time.Millisecond)
	ctx := context.Background()
	ap, ch, err := appr.Request(ctx, domain.Approval{AgentID: "sales", Action: "send", Title: "Enviar", RequestedBy: "ana"})
	if err != nil {
		t.Fatal(err)
	}
	if ap.Levels != 3 || ap.EscalationLevel != 0 {
		t.Fatalf("levels = %d, level = %d", ap.Levels, ap.EscalationLevel)
	}
	if d := appr.Deadline(ap).Sub(ap.CreatedAt); d != 180*time.Millisecond {
		t.Fatalf("the deadline is the end of the last level: %v", d)
	}
	start := time.Now()
	res, err := appr.WaitUntil(ctx, ch, ap.ID, appr.Deadline(ap))
	if err != nil {
		t.Fatal(err)
	}
	if res.Status != domain.ApprovalRejected || res.Note != application.ApprovalExpiredNote || res.EscalationLevel != 2 {
		t.Fatalf("result = %s %q level %d", res.Status, res.Note, res.EscalationLevel)
	}
	if time.Since(start) < 150*time.Millisecond {
		t.Fatalf("it expired after %v, before the last level's deadline", time.Since(start))
	}
	if n := escAuditCount(mem, "approval.escalated"); n != 2 {
		t.Fatalf("escalations audited = %d, want 2", n)
	}
	if escAuditCount(mem, "approval.rejected") != 1 {
		t.Fatal("the expiry is audited as a rejection by the system")
	}
}

// Someone deciding after the escalation wins: it does not expire.
func TestEscalatedApprovalCanStillBeDecided(t *testing.T) {
	appr, _ := newEscApprovals(t, 80*time.Millisecond)
	ctx := context.Background()
	ap, ch, err := appr.Request(ctx, domain.Approval{AgentID: "sales", Action: "send", Title: "Enviar", RequestedBy: "ana"})
	if err != nil {
		t.Fatal(err)
	}
	done := make(chan domain.Approval, 1)
	go func() { r, _ := appr.WaitUntil(ctx, ch, ap.ID, appr.Deadline(ap)); done <- r }()
	time.Sleep(110 * time.Millisecond) // level 1 now
	dctx := application.WithActorRole(application.WithActor(ctx, "boss"), "owner")
	if _, err := appr.Decide(dctx, ap.ID, "approve", "ok"); err != nil {
		t.Fatal(err)
	}
	res := <-done
	if res.Status != domain.ApprovalApproved {
		t.Fatalf("status = %s", res.Status)
	}
	if res.EscalationLevel < 1 {
		t.Fatalf("it had escalated: level %d", res.EscalationLevel)
	}
}

// The escalation level follows the injected clock: business hours, never past the last level.
func TestEscalationLevelFollowsTheClock(t *testing.T) {
	cfg := application.DefaultConfig()
	appr := application.NewApprovals(cfg, memory.New(), nil)
	created := time.Date(2026, 12, 4, 12, 0, 0, 0, time.UTC) // Friday noon
	ap := domain.Approval{CreatedAt: created, DeadlineHours: 24, Levels: 3}
	for _, c := range []struct {
		now  time.Time
		want int
	}{
		{time.Date(2026, 12, 5, 12, 0, 0, 0, time.UTC), 0},  // Saturday: the weekend does not count
		{time.Date(2026, 12, 7, 11, 0, 0, 0, time.UTC), 0},  // Monday 11:00 = 23 business hours
		{time.Date(2026, 12, 7, 13, 0, 0, 0, time.UTC), 1},  // 25
		{time.Date(2026, 12, 8, 13, 0, 0, 0, time.UTC), 2},  // 49
		{time.Date(2027, 1, 20, 13, 0, 0, 0, time.UTC), 2},  // never past the last level
	} {
		if got := appr.EscalationLevelAt(ap, c.now); got != c.want {
			t.Errorf("%v: level %d, want %d", c.now, got, c.want)
		}
	}
	if d := appr.Deadline(ap); !d.Equal(time.Date(2026, 12, 9, 12, 0, 0, 0, time.UTC)) {
		t.Fatalf("3 levels x 24 business hours from Friday noon end on Wednesday noon, got %v", d)
	}
}

// "The one who asks does not approve" applies to every approval the policy asks for, with or without rules.
func TestSelfApprovalIsForbiddenWithoutAnyRule(t *testing.T) {
	cfg := application.DefaultConfig()
	mem := memory.New()
	svc := &application.PolicyService{Store: mem, Cfg: cfg}
	v := svc.Decide(context.Background(), application.PolicyInput{Agent: domain.Agent{ID: "sales", Autonomy: "autonomous"}, Tool: "email", Action: "send", Risk: "high"})
	if !v.NeedsApproval() || !v.NoSelfApproval {
		t.Fatalf("a high-risk approval of an organization without rules: %+v", v)
	}
	_ = policy.DefaultDeadlineHours
}
