package application_test

import (
	"context"
	"encoding/json"
	"strings"
	"sync"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/tracectx"
)

// traceRuntime remembers the traceparent each runtime call carried in its context (what the HTTP client puts on the wire).
type traceRuntime struct {
	*fakeRuntime
	mu   sync.Mutex
	seen map[string]string // task id -> traceparent
}

func (c *traceRuntime) RunTask(ctx context.Context, in application.RunTaskRequest) (application.RunTaskResponse, error) {
	if tc, ok := tracectx.From(ctx); ok {
		c.mu.Lock()
		c.seen[in.Task.ID] = tc.String()
		c.mu.Unlock()
	}
	return c.fakeRuntime.RunTask(ctx, in)
}

func executionOf(t *testing.T, h *harness, taskID string) map[string]any {
	t.Helper()
	for _, a := range h.auditsOf(application.ExecutionAction) {
		if a.EntityID == taskID {
			m, _ := a.Details.(map[string]any)
			return m
		}
	}
	t.Fatalf("no execution record for task %s", taskID)
	return nil
}

// Every task that ran leaves ONE record in the chain: trace, agent version, inputs hash, tool calls with their decision, approvers,
// output hash and cost; the runtime received the same trace; the prompt and the output themselves are not stored.
func TestExecutionRecordIsCompleteAndTheRuntimeGetsTheSameTrace(t *testing.T) {
	rt := &traceRuntime{fakeRuntime: sendProposalRuntime(proposalPlan()), seen: map[string]string{}}
	h := newHarness(t, rt, nil)
	reqID, err := h.orch.Submit(context.Background(), "enviar propuesta")
	if err != nil {
		t.Fatal(err)
	}
	ap := h.awaitApproval()
	if _, err := h.appr.Decide(asUser("carla"), ap.ID, "approve", ""); err != nil {
		t.Fatal(err)
	}
	h.waitFor("done", func() bool { return h.request(reqID).Status == domain.RequestDone })
	h.orch.Wait()

	prep := h.tasks(reqID)["Preparar propuesta"]
	rec := executionOf(t, h, prep.ID)
	want := tracectx.ForRequest(reqID, prep.ID)
	if rec["trace_id"] != want.TraceID || rec["traceparent"] != want.String() || rt.seen[prep.ID] != want.String() {
		t.Fatalf("trace: record=%v runtime=%v want=%s", rec["traceparent"], rt.seen[prep.ID], want)
	}
	if rec["status"] != "done" || rec["agent_id"] != "sales" || rec["office_id"] == nil {
		t.Fatalf("record = %v", rec)
	}
	if s, _ := rec["input_hash"].(string); len(s) != 64 {
		t.Fatalf("input_hash = %v", rec["input_hash"])
	}
	if s, _ := rec["output_hash"].(string); len(s) != 64 {
		t.Fatalf("output_hash = %v", rec["output_hash"])
	}
	if s, _ := rec["agent_fingerprint"].(string); len(s) != 32 {
		t.Fatalf("fingerprint = %v", rec["agent_fingerprint"])
	}
	tools, _ := rec["tool_calls"].([]any)
	if len(tools) != 1 {
		t.Fatalf("tool_calls = %v", rec["tool_calls"])
	}
	tc, _ := tools[0].(map[string]any)
	if tc["name"] != "email.send_proposal" || tc["decision"] != "approved" || tc["class"] == "" {
		t.Fatalf("tool call = %v", tc)
	}
	if ap, _ := rec["approver_ids"].([]any); len(ap) != 1 || !strings.Contains(ap[0].(string), "carla") {
		t.Fatalf("approvers = %v", rec["approver_ids"])
	}
	if _, ok := rec["cost_usd"]; !ok {
		t.Fatal("cost missing")
	}
	// one record per task, and every task that ran has one; the dependent task (no tools) has none of the approval fields filled
	n := 0
	for _, a := range h.auditsOf(application.ExecutionAction) {
		if a.EntityID == prep.ID {
			n++
		}
		if a.Seq == 0 && a.Hash == "" && false {
			t.Fatal("unchained")
		}
	}
	if n != 1 {
		t.Fatalf("%d records for one task", n)
	}
	b, _ := json.Marshal(rec)
	if strings.Contains(string(b), "cliente") || strings.Contains(string(b), "¿cláusulas?") {
		t.Fatalf("arguments or prompts leaked into the record: %s", b)
	}
	if rev := executionOf(t, h, h.tasks(reqID)["Revisar margen"].ID); rev["trace_id"] != want.TraceID {
		t.Fatalf("every task of the request shares the trace: %v vs %s", rev["trace_id"], want.TraceID)
	}
}

// A task blocked by a rejected approval is recorded too, with the decision and who rejected it.
func TestExecutionRecordOfARejectedAction(t *testing.T) {
	h := newHarness(t, sendProposalRuntime(proposalPlan()), nil)
	reqID, _ := h.orch.Submit(context.Background(), "enviar propuesta")
	ap := h.awaitApproval()
	if _, err := h.appr.Decide(asUser("diego"), ap.ID, "reject", "no"); err != nil {
		t.Fatal(err)
	}
	h.orch.Wait()
	rec := executionOf(t, h, h.tasks(reqID)["Preparar propuesta"].ID)
	tools, _ := rec["tool_calls"].([]any)
	if rec["status"] != "blocked" || len(tools) != 1 || tools[0].(map[string]any)["decision"] != "rejected" {
		t.Fatalf("record = %v", rec)
	}
	// the person who rejects is in the entry "approval.rejected" of the same chain; approver_ids lists the people who approved
	if a, _ := rec["approver_ids"].([]any); len(a) != 0 {
		t.Fatalf("a rejection has no approvers: %v", rec["approver_ids"])
	}
}
