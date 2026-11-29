package application_test

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// A failed-task suggestion, accepted, runs the task again (and what was blocked behind it) in its own request,
// instead of submitting a new request that asks why it failed.
func TestAcceptingAFailedTaskSuggestionRetriesTheTask(t *testing.T) {
	for _, legacy := range []bool{false, true} {
		h, reqID, broken := failedChain(t, nil)
		svc := &application.InitiativeService{Store: h.store, Submit: h.orch, Cfg: application.DefaultConfig()}
		svc.SetAction(application.SignalTaskFailed, h.orch.RetryFailedTask)
		a := h.tasks(reqID)["A"]
		in := application.RaiseInput{AgentID: a.AgentID, Signal: application.SignalTaskFailed, SignalKey: a.AgentID + ":" + a.Title,
			Title: "La tarea \"A\" falló", Prompt: "Revisa por qué falló"}
		if !legacy { // suggestions stored before params existed name the task by agent and title only
			in.Params = map[string]string{"task_id": a.ID, "request_id": reqID}
		}
		out, err := svc.Raise(context.Background(), in)
		if err != nil || !out.Raised {
			t.Fatalf("raise = %+v %v", out, err)
		}
		all0, _ := h.store.ListRequests(context.Background(), "")
		before := len(all0)
		broken.Store(false)
		it, err := svc.Accept(application.WithActor(context.Background(), "alice"), out.Initiative.ID)
		if err != nil {
			t.Fatalf("legacy=%v accept: %v", legacy, err)
		}
		if it.RequestID != reqID {
			t.Fatalf("legacy=%v accepted into request %q, want the failed one %q", legacy, it.RequestID, reqID)
		}
		h.orch.Wait()
		for title, task := range h.tasks(reqID) {
			if task.Status != domain.TaskDone {
				t.Fatalf("legacy=%v task %s = %s after accepting", legacy, title, task.Status)
			}
		}
		all1, _ := h.store.ListRequests(context.Background(), "")
		if after := len(all1); after != before {
			t.Fatalf("legacy=%v accepting submitted a new request (%d -> %d)", legacy, before, after)
		}
	}
}
