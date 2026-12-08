package trust_test

import (
	"context"
	"errors"
	"fmt"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/trust"
)

type shadowFixture struct {
	t     *testing.T
	svc   *trust.ShadowService
	clk   *clock
	seeds []trust.ShadowSeed
	on    bool
	ctx   context.Context
}

func newShadow(t *testing.T) *shadowFixture {
	sf := &shadowFixture{t: t, clk: &clock{t: time.Date(2026, 12, 1, 9, 0, 0, 0, time.UTC)}}
	st := trust.NewMemStore()
	sf.svc = trust.NewShadow(trust.ShadowConfig{Store: st, OrgID: "o1", Now: sf.clk.now,
		Source: func(context.Context, string, string) ([]trust.ShadowSeed, error) { return sf.seeds, nil },
		Switch: func(_ context.Context, _, _ string, on bool, _ string) error { sf.on = on; return nil },
		Agent:  func(_ context.Context, _, id string) (domain.Agent, error) { return domain.Agent{ID: id}, nil }})
	sf.ctx = application.WithActor(application.WithOrg(context.Background(), "o1"), "ana")
	return sf
}

func (sf *shadowFixture) seed(n int) {
	for i := 0; i < n; i++ {
		sf.seeds = append(sf.seeds, trust.ShadowSeed{Key: fmt.Sprintf("t%d", i), TaskID: fmt.Sprintf("t%d", i), Prompt: fmt.Sprintf("Answer the supplier %d", i),
			Actions: []trust.ShadowAction{{Tool: "email", Action: "send"}}, At: sf.clk.now().Add(time.Minute)})
	}
}

// Rule 2: the person decides alone first; the proposal stays hidden until their answer is locked.
func TestShadowModeBlindThenReveal(t *testing.T) {
	sf := newShadow(t)
	st, err := sf.svc.Start(sf.ctx, "ag", 0)
	if err != nil || !sf.on || st.Mode == nil || st.Mode.Target != trust.DefaultShadowTasks {
		t.Fatalf("start: %+v %v", st, err)
	}
	sf.seed(3)
	if n, _ := sf.svc.Pull(sf.ctx, "ag"); n != 3 {
		t.Fatalf("pulled %d", n)
	}
	if n, _ := sf.svc.Pull(sf.ctx, "ag"); n != 0 {
		t.Fatalf("a task enters once, pulled %d again", n)
	}
	// the listing never carries the proposal of an open case
	st, _ = sf.svc.Status(sf.ctx, "ag")
	for _, c := range st.Cases {
		if len(c.Proposal) != 0 || c.Summary != "" {
			t.Fatalf("the proposal leaked: %+v", c)
		}
	}
	c, err := sf.svc.Next(sf.ctx, "ag")
	if err != nil || c == nil || len(c.Proposal) != 0 {
		t.Fatalf("next must be blind: %+v %v", c, err)
	}
	// answering before opening is impossible: a blind answer needs the clock started by Next
	sf.clk.add(30 * time.Second)
	rev, err := sf.svc.Answer(sf.ctx, c.ID, "I would write to the supplier and ask for the invoice")
	if err != nil || rev.Status != trust.ShadowAnswered || rev.Hasty || len(rev.Proposal) != 1 {
		t.Fatalf("answer reveals: %+v %v", rev, err)
	}
	if _, err := sf.svc.Answer(sf.ctx, c.ID, "changed my mind"); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("the answer is locked: %v", err)
	}
	// only who answered compares
	if _, err := sf.svc.Compare(application.WithActor(sf.ctx, "pedro"), c.ID, true); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("another person compares: %v", err)
	}
	if _, err := sf.svc.Compare(sf.ctx, c.ID, true); err != nil {
		t.Fatal(err)
	}
	ev, _ := sf.svc.Evidence(sf.ctx, "o1", "ag", time.Time{}, trust.Settings{})
	if ev.Done != 1 || ev.Agreed != 1 || ev.Open != 2 || ev.Target != 20 {
		t.Fatalf("evidence: %+v", ev)
	}
}

func TestShadowRubberStampsDoNotCount(t *testing.T) {
	sf := newShadow(t)
	_, _ = sf.svc.Start(sf.ctx, "ag", 0)
	sf.seed(1)
	_, _ = sf.svc.Pull(sf.ctx, "ag")
	c, _ := sf.svc.Next(sf.ctx, "ag")
	sf.clk.add(2 * time.Second) // under the 5 s threshold
	rev, err := sf.svc.Answer(sf.ctx, c.ID, "ok same thing")
	if err != nil || !rev.Hasty {
		t.Fatalf("flagged: %+v %v", rev, err)
	}
	_, _ = sf.svc.Compare(sf.ctx, c.ID, true)
	if ev, _ := sf.svc.Evidence(sf.ctx, "o1", "ag", time.Time{}, trust.Settings{}); ev.Done != 0 || ev.Hasty != 1 {
		t.Fatalf("a hasty answer is kept but not counted: %+v", ev)
	}
}

func TestShadowIsForPeopleAndNeverBelowTheFloor(t *testing.T) {
	sf := newShadow(t)
	agent := application.WithActor(sf.ctx, "agent:ag")
	if _, err := sf.svc.Start(agent, "ag", 0); !errors.Is(err, trust.ErrHumansOnly) {
		t.Fatalf("an agent starts shadow mode: %v", err)
	}
	if st, _ := sf.svc.Start(sf.ctx, "ag", 3); st.Mode.Target != trust.DefaultShadowTasks {
		t.Fatalf("the target cannot go under the organization's: %d", st.Mode.Target)
	}
	sf.seed(2)
	_, _ = sf.svc.Pull(sf.ctx, "ag")
	c, _ := sf.svc.Next(sf.ctx, "ag")
	if _, err := sf.svc.Answer(agent, c.ID, "anything at all"); !errors.Is(err, trust.ErrHumansOnly) {
		t.Fatalf("an agent answers: %v", err)
	}
	// stopping gives the agent its behaviour back
	if _, err := sf.svc.Stop(sf.ctx, "ag"); err != nil || sf.on {
		t.Fatalf("stop: %v on=%v", err, sf.on)
	}
}

// Tasks from before shadow mode started are not evidence.
func TestShadowIgnoresOlderWork(t *testing.T) {
	sf := newShadow(t)
	sf.seeds = []trust.ShadowSeed{{Key: "old", Prompt: "old task", Actions: []trust.ShadowAction{{Tool: "email", Action: "send"}}, At: sf.clk.now().Add(-time.Hour)}}
	_, _ = sf.svc.Start(sf.ctx, "ag", 0)
	if n, _ := sf.svc.Pull(sf.ctx, "ag"); n != 0 {
		t.Fatalf("old work pulled: %d", n)
	}
}
