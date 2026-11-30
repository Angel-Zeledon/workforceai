package application_test

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// emailToolRuntime asks for one tool call straight away (no external content read first), so the only thing that can make
// the call need a human is how the REQUEST was started.
func emailToolRuntime(action string, args map[string]any) *spyRuntime {
	rt := &fakeRuntime{plan: onePlan("sales")}
	rt.runTask = func(in application.RunTaskRequest) (application.RunTaskResponse, error) {
		res := okResult("hecho")
		res.ToolRequests = []application.ToolRequest{{Tool: "email", Action: action, Risk: "low", Args: args}}
		return res, nil
	}
	return &spyRuntime{fakeRuntime: rt}
}

// startAndApprovePlan submits text under ctx and approves the plan review the write connection triggers.
func (w *wired) startAndApprovePlan(ctx context.Context, text string) string {
	w.t.Helper()
	reqID, err := w.orch.Submit(ctx, text)
	if err != nil {
		w.t.Fatal(err)
	}
	w.waitFor("plan review", func() bool { _, err := w.gw.PlanGet(org, reqID); return err == nil })
	if _, err := w.gw.PlanDecide(context.Background(), org, reqID, "u1", true); err != nil {
		w.t.Fatal(err)
	}
	return reqID
}

// A request started by an inbox trigger is tainted from its first task: a reversible draft that an autonomous
// agent writes freely in a normal request needs a human when the request comes from third-party content.
func TestTaintedRequestHoldsDraftOfAutonomousAgent(t *testing.T) {
	args := map[string]any{"to": "laura@acme.com", "subject": "Re: lead", "body": "Hola"}
	w := wire(t, emailToolRuntime("draft", args))
	if err := w.store.SetAgentAutonomy(context.Background(), org, "sales", "autonomous"); err != nil {
		t.Fatal(err)
	}
	write := w.conn("Gmail escritura", "mail.draft")
	w.grant(write, "sales", "mail.draft")

	// Control: the same request, not tainted, runs the draft without anyone approving.
	normal := w.startAndApprovePlan(context.Background(), "responde al lead")
	w.waitFor("normal request done", func() bool { return w.request(normal).Status == domain.RequestDone })
	if got := len(w.gm.FakeFor(write.ID).DraftMessages()); got != 1 {
		t.Fatalf("control: autonomous agent, clean request: %d drafts, want 1", got)
	}
	if _, ok := w.pendingApproval(); ok {
		t.Fatal("control: a clean request must not need an approval")
	}

	// Tainted request (what an inbox trigger submits): the same call is held.
	tainted := w.startAndApprovePlan(application.WithTaintedRequest(context.Background(), true), "responde al lead")
	var ap domain.Approval
	w.waitFor("approval for the tainted draft", func() bool { var ok bool; ap, ok = w.pendingApproval(); return ok })
	if ap.Context["tainted"] != true {
		t.Fatalf("approval card must say the request is tainted: %v", ap.Context)
	}
	time.Sleep(50 * time.Millisecond)
	if got := len(w.gm.FakeFor(write.ID).DraftMessages()); got != 1 {
		t.Fatalf("a tainted request wrote a draft without approval: %d drafts", got)
	}
	if w.request(tainted).Status == domain.RequestDone {
		t.Fatal("the tainted request finished without a human decision")
	}
}

// The external send of a triggered request is held for approval and nothing leaves until a person decides, even with
// an autonomous agent.
func TestTaintedRequestHoldsExternalSendOfAutonomousAgent(t *testing.T) {
	args := map[string]any{"to": "cliente@acme.com", "subject": "Gracias", "body": "Recibimos tu consulta"}
	w := wire(t, emailToolRuntime("send", args))
	if err := w.store.SetAgentAutonomy(context.Background(), org, "sales", "autonomous"); err != nil {
		t.Fatal(err)
	}
	write := w.conn("Gmail escritura", "mail.send")
	w.grant(write, "sales", "mail.send")

	w.startAndApprovePlan(application.WithTaintedRequest(context.Background(), true), "responde al lead")
	var ap domain.Approval
	w.waitFor("approval for the tainted send", func() bool { var ok bool; ap, ok = w.pendingApproval(); return ok })
	if ap.Action != "send" || ap.Context["tainted"] != true {
		t.Fatalf("approval: %+v", ap)
	}
	time.Sleep(50 * time.Millisecond)
	if got := w.gm.FakeFor(write.ID).SentMessages(); len(got) != 0 {
		t.Fatalf("mail left before any human approval: %v", got)
	}
}
