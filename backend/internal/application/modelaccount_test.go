package application_test

import (
	"context"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// The account whose rules apply is the one that asks; work without a person has none.
func TestModelAccountFrom(t *testing.T) {
	ctx := context.Background()
	for actor, want := range map[string]string{"u1": "u1", "scheduler": "", "xreq:9": "", "": ""} {
		if got := application.ModelAccountFrom(application.WithActor(ctx, actor)); got != want {
			t.Errorf("%q -> %q", actor, got)
		}
	}
	if got := application.ModelAccountFrom(application.WithActor(application.WithModelAccount(ctx, "u1"), "system")); got != "u1" {
		t.Errorf("a system step inside a person's work keeps the person: %q", got)
	}
}

// A schedule keeps who created it (an edit by someone else does not change that) and its request runs under that account.
func TestScheduleKeepsItsCreatorAccount(t *testing.T) {
	h := newCfgHarness(t, &fakeRuntime{})
	ctx := application.WithActor(context.Background(), "u-ventas")
	sc, err := h.svc.CreateSchedule(ctx, application.ScheduleInput{Hour: 7, Timezone: "UTC"})
	if err != nil || sc.CreatedBy != "u-ventas" {
		t.Fatalf("created_by = %q %v", sc.CreatedBy, err)
	}
	up, err := h.svc.UpdateSchedule(application.WithActor(context.Background(), "u-otro"), sc.ID, application.ScheduleInput{Hour: 8, Timezone: "UTC"})
	if err != nil || up.CreatedBy != "u-ventas" {
		t.Fatalf("after an edit: %q %v", up.CreatedBy, err)
	}
	got, err := h.store.GetSchedule(ctx, domain.DemoOrgID, sc.ID)
	if err != nil || got.CreatedBy != "u-ventas" {
		t.Fatalf("stored: %q %v", got.CreatedBy, err)
	}
	*h.now = h.now.Add(90 * time.Minute)
	if n := h.svc.RunDue(context.Background(), []string{domain.DemoOrgID}); n != 1 {
		t.Fatalf("ran %d", n)
	}
	rs, _ := h.store.ListRequests(ctx, domain.DemoOrgID)
	if len(rs) != 1 {
		t.Fatalf("requests = %d", len(rs))
	}
	h.orch.Wait()
	if m, err := h.store.GetRunMeta(ctx, domain.DemoOrgID, rs[0].ID); err != nil || m.ModelAccount != "u-ventas" {
		t.Fatalf("the request of the schedule runs under %q %v", m.ModelAccount, err)
	}
}

// accountRuntime notes whose account each task ran under.
type accountRuntime struct {
	*fakeRuntime
	mu   sync.Mutex
	seen []string
}

func (r *accountRuntime) RunTask(ctx context.Context, in application.RunTaskRequest) (application.RunTaskResponse, error) {
	r.mu.Lock()
	r.seen = append(r.seen, application.ModelAccountFrom(ctx))
	r.mu.Unlock()
	return r.fakeRuntime.RunTask(ctx, in)
}

func (r *accountRuntime) only(t *testing.T, want string) {
	t.Helper()
	r.mu.Lock()
	defer r.mu.Unlock()
	if len(r.seen) == 0 {
		t.Fatal("no task ran")
	}
	for _, a := range r.seen {
		if a != want {
			t.Fatalf("a task ran under %q, want %q (%v)", a, want, r.seen)
		}
	}
}

// Every task of a request runs under the account that asked, and still does after a restart.
func TestTasksRunUnderTheAccountThatAsked(t *testing.T) {
	store, pub := newStore(t), &capture{}
	first := &accountRuntime{fakeRuntime: sendProposalRuntime(proposalPlan())}
	p1 := startProcess(t, store, pub, first, nil)
	if _, err := p1.orch.Submit(actingAs("u-ventas"), "enviar propuesta de $50,000"); err != nil {
		t.Fatal(err)
	}
	ap := p1.awaitApproval()
	p1.stop()
	first.only(t, "u-ventas")

	second := &accountRuntime{fakeRuntime: sendProposalRuntime(proposalPlan())}
	p2 := startProcess(t, store, pub, second, nil)
	if n, err := p2.orch.Recover(context.Background(), nil); err != nil || n != 1 {
		t.Fatalf("recover = %d %v", n, err)
	}
	p2.waitFor("agent waiting again", func() bool { return p2.agent("sales").State == domain.StateAwaitingApproval })
	if _, err := p2.appr.Decide(context.Background(), ap.ID, "approve", "ok"); err != nil {
		t.Fatal(err)
	}
	p2.orch.Wait()
	second.only(t, "u-ventas")
}
