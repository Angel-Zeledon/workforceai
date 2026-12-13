package application_test

import (
	"context"
	"errors"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// closedGate refuses every department except "o-open".
type closedGate struct{ asked []string }

func (g *closedGate) Check(_ context.Context, _, person, office string) error {
	g.asked = append(g.asked, person+"@"+office)
	if office == "o-open" || office == "" && person == "" {
		return nil
	}
	return domain.ErrForbidden
}

// The deployment gate sits where the work starts, so a request, a chat turn and a plan (projects, meetings) all pass it.
func TestUseGateRefusesRequestsOfAClosedDepartment(t *testing.T) {
	h := newHarness(t, &fakeRuntime{plan: onePlan("sales")}, nil)
	g := &closedGate{}
	h.orch.SetUseGate(g)
	ctx := application.WithActor(context.Background(), "ana")
	if _, err := h.orch.Submit(application.WithRequestOffice(ctx, "o-closed"), "algo"); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a request of a closed department: %v", err)
	}
	if _, err := h.orch.SubmitPlan(application.WithRequestOffice(ctx, "o-closed"), "algo", application.PlanResponse{Tasks: []application.PlannedTask{{Key: "a", AgentID: "sales", Title: "x"}}}); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a preset plan of a closed department: %v", err)
	}
	if _, err := h.orch.Submit(ctx, "algo"); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a request that does not say its office is judged by the person: %v", err)
	}
	if _, err := h.orch.Submit(application.WithRequestOffice(ctx, "o-open"), "algo"); err != nil {
		t.Fatalf("an open department: %v", err)
	}
	if len(g.asked) == 0 || g.asked[0] != "ana@o-closed" {
		t.Fatalf("the gate was asked about the person and the office: %v", g.asked)
	}
}

// The chat of the office and the chat with one agent (the assistant and the direct conversations) pass the same gate.
func TestUseGateRefusesChatOfAClosedDepartment(t *testing.T) {
	h := newHarness(t, &fakeRuntime{plan: onePlan("sales")}, nil)
	h.orch.SetUseGate(&closedGate{})
	ctx := application.WithActor(context.Background(), "ana")
	for _, conv := range []string{domain.ChatOffice, domain.ChatAgentPrefix + "sales"} {
		if _, err := h.orch.PostChat(application.WithRequestOffice(ctx, "o-closed"), conv, "hola"); !errors.Is(err, domain.ErrForbidden) {
			t.Errorf("%s: %v", conv, err)
		}
	}
}
