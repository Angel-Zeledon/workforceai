package application_test

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// A held agent (its ficha is not approved) works only in test: the send is recorded as «would have done» and nothing
// is sent, with no switch of a person involved; once the hold is lifted the same agent works for real.
func TestHeldAgentRunsOnlyInTest(t *testing.T) {
	w := wire(t, sendRuntime("sales"))
	svc := withRehearsal(w)
	held := true
	svc.SetHold(func(_ context.Context, _, agentID string) (bool, error) { return held && agentID == "sales", nil })
	write := w.conn("Gmail escritura", "mail.send")
	w.grant(write, "sales", "mail.send")

	if on, _ := svc.AgentSwitch(context.Background(), org, "sales"); on {
		t.Fatal("the hold is not a person's switch")
	}
	reqID, _ := w.orch.Submit(context.Background(), "envía la propuesta")
	approvePlanIfAsked(w, reqID)
	w.waitFor("request done", func() bool { return w.request(reqID).Status == domain.RequestDone })
	w.now.Add(10 * time.Minute)
	w.gw.ProcessDue(context.Background())
	if n := len(w.gm.FakeFor(write.ID).SentMessages()); n != 0 {
		t.Fatalf("a held agent sent %d message(s)", n)
	}
	if as := w.rehearsed(reqID); len(as) != 1 || as[0].Scope != application.RehearsalScopeAgent {
		t.Fatalf("rehearsed actions = %+v", as)
	}
	if _, ok := w.pendingApproval(); ok {
		t.Fatal("a held agent must not wait for approvals forever")
	}

	// lifted: asking the hold again gives a clean answer (the orchestrator reads it on every request)
	held = false
	if on, err := svc.AgentEnabled(context.Background(), org, "sales"); on || err != nil {
		t.Fatalf("after approval AgentEnabled = %v %v", on, err)
	}
}
