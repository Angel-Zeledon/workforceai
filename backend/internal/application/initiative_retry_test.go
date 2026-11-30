package application_test

import (
	"context"
	"testing"
	"time"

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

// An approval nobody answered in time blocks the task like a rejection, but nobody decided against it: the task
// gets a suggestion whose Reintentar asks for the approval again. A person's rejection raises nothing.
func TestAnExpiredApprovalLeavesARetryableSuggestion(t *testing.T) {
	for _, expire := range []bool{true, false} {
		h := newHarness(t, sendProposalRuntime(proposalPlan()), func(c *application.Config) {
			if expire {
				c.ApprovalTimeout = 400 * time.Millisecond
			}
		})
		svc := &application.InitiativeService{Store: h.store, Submit: h.orch, Cfg: application.DefaultConfig()}
		svc.SetAction(application.SignalTaskFailed, h.orch.RetryFailedTask)
		h.orch.SetInitiative(svc)
		reqID, _ := h.orch.Submit(context.Background(), "enviar propuesta")
		ap := h.awaitApproval()
		if !expire {
			if _, err := h.appr.Decide(context.Background(), ap.ID, "reject", "no"); err != nil {
				t.Fatal(err)
			}
		}
		h.orch.Wait()
		if st := h.tasks(reqID)["Preparar propuesta"].Status; st != domain.TaskBlocked {
			t.Fatalf("expire=%v task = %s, want blocked", expire, st)
		}
		list, _ := svc.List(context.Background(), application.InitiativePending, 0)
		if !expire {
			if len(list) != 0 {
				t.Fatalf("a person's rejection must not raise a suggestion: %+v", list)
			}
			continue
		}
		if len(list) != 1 || list[0].Signal != application.SignalTaskFailed {
			t.Fatalf("suggestions = %+v", list)
		}
		if _, err := svc.Accept(application.WithActor(context.Background(), "alice"), list[0].ID); err != nil {
			t.Fatalf("accept: %v", err)
		}
		h.awaitApproval() // asked again
	}
}
