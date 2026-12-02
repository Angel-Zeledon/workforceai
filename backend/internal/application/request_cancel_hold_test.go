package application_test

import (
	"context"
	"sync/atomic"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/domain"
)

// holdThenBlockRuntime: "Enviar" asks to send an email (a gateway approval, then a held send); "Esperar" blocks until
// its context ends, so the request is still running after the send was approved.
func holdThenBlockRuntime(finished *atomic.Int32) *fakeRuntime {
	return &fakeRuntime{
		plan: func(application.PlanRequest) (application.PlanResponse, error) {
			return application.PlanResponse{Tasks: []application.PlannedTask{
				{Key: "a", Title: "Enviar", AgentID: "sales"},
				{Key: "b", Title: "Esperar", AgentID: "analyst"},
			}}, nil
		},
		runTask: func(in application.RunTaskRequest) (application.RunTaskResponse, error) {
			if in.Task.Title == "Enviar" {
				res := okResult("hecho")
				res.ToolRequests = []application.ToolRequest{{Tool: "email", Action: "send", Risk: "low",
					Args: map[string]any{"to": "laura@acme.com", "subject": "Propuesta", "body": "Adjunto."}}}
				return res, nil
			}
			return okResult("hecho"), nil
		},
	}
}

// waitingRuntime wraps a runtime so "Esperar" blocks on its context.
type waitingRuntime struct {
	*fakeRuntime
	finished *atomic.Int32
}

func (w waitingRuntime) RunTask(ctx context.Context, in application.RunTaskRequest) (application.RunTaskResponse, error) {
	if in.Task.Title == "Esperar" {
		<-ctx.Done()
		return application.RunTaskResponse{}, ctx.Err()
	}
	return w.fakeRuntime.RunTask(ctx, in)
}

func TestCancelRequestCancelsTheHeldSendOfAnApprovedApproval(t *testing.T) {
	w := newWorld(t)
	var finished atomic.Int32
	p := w.start(t, waitingRuntime{holdThenBlockRuntime(&finished), &finished}, nil)
	p.writeConn(t, "sales")
	reqID, err := p.orch.Submit(context.Background(), "enviar propuesta")
	if err != nil {
		t.Fatal(err)
	}
	p.waitFor("plan review", func() bool { _, err := p.gw.PlanGet(org, reqID); return err == nil })
	_, _ = p.gw.PlanDecide(context.Background(), org, reqID, "u1", true)
	ap := p.awaitApproval()
	if _, err := p.appr.Decide(context.Background(), ap.ID, "approve", ""); err != nil {
		t.Fatal(err)
	}
	p.waitFor("send held", func() bool { return len(p.holds(t)) == 1 })
	if hs := p.holds(t); hs[0].Status != connections.HoldHeld {
		t.Fatalf("hold: %+v", hs[0])
	}

	res, err := p.orch.CancelRequest(context.Background(), reqID, "")
	if err != nil {
		t.Fatal(err)
	}
	if res.CancelledHolds != 1 || res.StoppedTasks < 1 {
		t.Fatalf("result: %+v", res)
	}
	if hs := p.holds(t); len(hs) != 1 || hs[0].Status != connections.HoldCancelled {
		t.Fatalf("the held send must be cancelled: %+v", hs)
	}
	// Even when its window ends, nothing goes out.
	p.now.t = p.now.t.AddDate(0, 0, 1)
	if n := p.gw.ProcessDue(context.Background()); n != 0 {
		t.Fatalf("a send went out after the cancellation: %d", n)
	}
	p.orch.Wait()
	if got := p.request(reqID); got.Status != domain.RequestCancelled || got.ReportID != nil {
		t.Fatalf("request: %+v", got)
	}
}

func TestCancelledRequestIsNotResumedAfterRestart(t *testing.T) {
	w := newWorld(t)
	var finished atomic.Int32
	p := w.start(t, waitingRuntime{holdThenBlockRuntime(&finished), &finished}, nil)
	p.writeConn(t, "sales")
	reqID, _ := p.orch.Submit(context.Background(), "enviar propuesta")
	p.waitFor("plan review", func() bool { _, err := p.gw.PlanGet(org, reqID); return err == nil })
	_, _ = p.gw.PlanDecide(context.Background(), org, reqID, "u1", true)
	p.awaitApproval()
	if _, err := p.orch.CancelRequest(context.Background(), reqID, ""); err != nil {
		t.Fatal(err)
	}
	p.stop()

	p2 := w.start(t, waitingRuntime{holdThenBlockRuntime(&finished), &finished}, nil)
	if n, err := p2.orch.Recover(context.Background(), nil); err != nil || n != 0 {
		t.Fatalf("recover = %d, %v: a cancelled request must not resume", n, err)
	}
	p2.orch.Wait()
	if got := p2.request(reqID); got.Status != domain.RequestCancelled {
		t.Fatalf("request after restart: %s", got.Status)
	}
	if hs := p2.holds(t); len(hs) != 0 {
		t.Fatalf("nothing may be sent: %+v", hs)
	}
}
