package application_test

import (
	"context"
	"errors"
	"sync/atomic"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// blockingRuntime: every task blocks until its context ends (a call in the middle of its work). It counts the tasks
// that came back with a result, which must stay zero for a cancelled request.
type blockingRuntime struct {
	*fakeRuntime
	started  atomic.Int32
	finished atomic.Int32
}

func newBlockingRuntime(plan []application.PlannedTask) *blockingRuntime {
	return &blockingRuntime{fakeRuntime: &fakeRuntime{plan: func(application.PlanRequest) (application.PlanResponse, error) {
		return application.PlanResponse{Tasks: plan}, nil
	}}}
}

func (b *blockingRuntime) RunTask(ctx context.Context, in application.RunTaskRequest) (application.RunTaskResponse, error) {
	b.started.Add(1)
	select {
	case <-ctx.Done():
		return application.RunTaskResponse{}, ctx.Err()
	case <-time.After(30 * time.Second):
		b.finished.Add(1)
		return okResult("hecho: " + in.Task.Title), nil
	}
}

func cancelPlan() []application.PlannedTask {
	return []application.PlannedTask{
		{Key: "a", Title: "Analizar", AgentID: "analyst"},
		{Key: "b", Title: "Resumir", AgentID: "analyst", DependsOn: []string{"a"}},
		{Key: "c", Title: "Paralela", AgentID: "sales"},
	}
}

func TestCancelRequestStopsRunningAndCancelsPendingTasks(t *testing.T) {
	rt := newBlockingRuntime(cancelPlan())
	h := newHarness(t, rt, nil)
	reqID, _ := h.orch.Submit(context.Background(), "analiza")
	h.waitFor("two tasks running", func() bool { return rt.started.Load() == 2 })

	res, err := h.orch.CancelRequest(context.Background(), reqID, "me equivoqué")
	if err != nil {
		t.Fatal(err)
	}
	if res.StoppedTasks != 3 || res.RunningTasks != 2 || res.Already || res.Status != "cancelled" {
		t.Fatalf("result: %+v", res)
	}
	h.orch.Wait() // the run ends: nothing keeps working for a cancelled request
	if got := h.request(reqID); got.Status != domain.RequestCancelled || got.ReportID != nil {
		t.Fatalf("request: %+v", got)
	}
	for title, task := range h.tasks(reqID) {
		if task.Status != domain.TaskBlocked || task.Output == nil || task.Output.Metrics["cancelled"] != true {
			t.Fatalf("task %s: %s %+v", title, task.Status, task.Output)
		}
	}
	if rt.finished.Load() != 0 || h.pub.count(domain.EvRequestCompleted) != 0 || h.auditCount("request.status.done") != 0 {
		t.Fatal("nothing may complete after the cancellation")
	}
	if !h.hasAudit("request.cancelled") || h.pub.count(domain.EvRequestCancelled) != 1 {
		t.Fatal("the cancellation must be audited and announced once")
	}
	for _, id := range []string{"analyst", "sales"} {
		if st := h.agent(id).State; st != domain.StateIdle {
			t.Fatalf("agent %s is %s: its slot must be free", id, st)
		}
	}
	// Idempotent: the second one changes nothing.
	again, err := h.orch.CancelRequest(context.Background(), reqID, "")
	if err != nil || !again.Already || again.StoppedTasks != 0 {
		t.Fatalf("second cancel: %+v %v", again, err)
	}
	if h.auditCount("request.cancelled") != 1 {
		t.Fatal("the second cancel must not be audited again")
	}
}

func TestCancelRequestRefusesAnAgentAndAFinishedRequest(t *testing.T) {
	rt := newBlockingRuntime(cancelPlan())
	h := newHarness(t, rt, nil)
	reqID, _ := h.orch.Submit(context.Background(), "analiza")
	h.waitFor("running", func() bool { return rt.started.Load() == 2 })
	for _, actor := range []string{"agent:sales", "system", "orchestrator"} {
		if _, err := h.orch.CancelRequest(application.WithActor(context.Background(), actor), reqID, ""); !errors.Is(err, domain.ErrForbidden) {
			t.Fatalf("actor %s: %v", actor, err)
		}
	}
	if h.request(reqID).Status == domain.RequestCancelled {
		t.Fatal("a refused cancellation must change nothing")
	}
	if _, err := h.orch.CancelRequest(context.Background(), "no-existe", ""); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("unknown request: %v", err)
	}
	// A finished request is a conflict.
	h2 := newHarness(t, &fakeRuntime{plan: singleTaskPlan()}, nil)
	done, _ := h2.orch.Submit(context.Background(), "analiza")
	h2.orch.Wait()
	if _, err := h2.orch.CancelRequest(context.Background(), done, ""); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("finished request: %v", err)
	}
}

func TestCancelRequestWithdrawsApprovalAndNothingRunsAfter(t *testing.T) {
	h := newHarness(t, sendProposalRuntime(proposalPlan()), nil)
	reqID, _ := h.orch.Submit(context.Background(), "enviar propuesta")
	ap := h.awaitApproval()

	res, err := h.orch.CancelRequest(context.Background(), reqID, "")
	if err != nil {
		t.Fatal(err)
	}
	if res.CancelledApprovals != 1 || res.StoppedTasks != 2 {
		t.Fatalf("result: %+v", res)
	}
	h.orch.Wait()
	got, err := h.store.GetApproval(context.Background(), domain.DemoOrgID, ap.ID)
	if err != nil || got.Status != domain.ApprovalRejected || got.Note != application.RequestCancelNote {
		t.Fatalf("approval: %+v %v", got, err)
	}
	if h.request(reqID).Status != domain.RequestCancelled || h.request(reqID).ReportID != nil {
		t.Fatalf("request: %+v", h.request(reqID))
	}
	// Deciding it afterwards does nothing: it is closed.
	if _, err := h.appr.Decide(context.Background(), ap.ID, "approve", ""); err == nil {
		t.Fatal("a withdrawn approval must not be decidable")
	}
	for _, task := range h.tasks(reqID) {
		if task.Status == domain.TaskDone {
			t.Fatalf("task %s completed after the cancellation", task.Title)
		}
	}
}

func TestCancelRequestClosesOpenQuestion(t *testing.T) {
	var log helpLog
	h := newHarness(t, helpRuntime(helpPlan(), "Llamar", false, &log), nil)
	withQuestions(h)
	reqID, _ := h.orch.Submit(context.Background(), "contactar clientes")
	h.openQuestion()
	res, err := h.orch.CancelRequest(context.Background(), reqID, "")
	if err != nil {
		t.Fatal(err)
	}
	if res.CancelledQuestions != 1 {
		t.Fatalf("result: %+v", res)
	}
	h.orch.Wait()
	if qs, _ := h.store.ListQuestions(context.Background(), domain.DemoOrgID, application.QuestionOpen); len(qs) != 0 {
		t.Fatalf("open questions left: %d", len(qs))
	}
	if log.n("Resumir") != 0 {
		t.Fatal("the dependent task must not run")
	}
	if h.request(reqID).Status != domain.RequestCancelled {
		t.Fatalf("request: %s", h.request(reqID).Status)
	}
}
