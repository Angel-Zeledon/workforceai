package agentcatalog

import (
	"context"
	"errors"
	"slices"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/employeetest"
)

func passing() []employeetest.Run {
	return []employeetest.Run{{ID: "r1", Status: employeetest.RunDone, Passed: 3, Score: 100, FinishedAt: time.Now()}}
}

// Changing the agent after it was approved puts it in review; a new proposal and another person's approval bring it back.
func TestConfigChangePutsPublishedEntryInReview(t *testing.T) {
	agent := domain.Agent{ID: "a", Name: "Ana", Role: "legal", Title: "Legal", Tools: []string{"b", "a"}, Autonomy: "approve_each"}
	runs := passing()
	s := New(Config{Store: NewMemStore(), OrgID: "o",
		Agent: func(context.Context, string, string) (domain.Agent, error) { return agent, nil },
		Runs:  func(context.Context, string, int) ([]employeetest.Run, error) { return runs, nil }})
	ctx := context.Background()
	e, err := s.Propose(ctx, "leader", "a", "legal", "")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.Approve(ctx, "leader", e.ID, ""); CodeOf(err) != CodeSelfApproval || !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("self approval: %v", err)
	}
	if _, err := s.Approve(ctx, "boss", e.ID, ""); err != nil {
		t.Fatal(err)
	}
	agent.Tools = []string{"a", "b"} // same set, other order: not a change
	if v, _ := s.Get(ctx, e.ID); v.Status != StatusPublished {
		t.Fatalf("reordering tools: %s", v.Status)
	}
	agent.Autonomy = "autonomous"
	v, _ := s.Get(ctx, e.ID)
	if v.Status != StatusInReview || !slices.Equal(v.Reasons, []string{CodeConfigChanged}) {
		t.Fatalf("after a change: %s %v", v.Status, v.Reasons)
	}
	if _, err := s.CheckUsable(ctx, e.ID); CodeOf(err) != CodeNotUsable {
		t.Fatalf("usable in review: %v", err)
	}
	if _, err := s.Resubmit(ctx, "leader", e.ID, ""); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Approve(ctx, "boss", e.ID, ""); err != nil {
		t.Fatal(err)
	}
	if v, _ := s.Get(ctx, e.ID); v.Status != StatusPublished {
		t.Fatalf("after the new approval: %s", v.Status)
	}
	runs = nil // the test disappears
	if v, _ := s.Get(ctx, e.ID); v.Status != StatusInReview || v.Reasons[0] != CodeTestMissing {
		t.Fatalf("without a test: %s %v", v.Status, v.Reasons)
	}
}
