package application_test

import (
	"context"
	"strings"
	"sync"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// writeGW serves fs writes as RouteWrite: a document whose "bad" arg is true fails, anything else succeeds.
type writeGW struct {
	mu    sync.Mutex
	calls []map[string]any
}

func (g *writeGW) Route(context.Context, string, string, string, string) application.GatewayRoute {
	return application.RouteWrite
}
func (g *writeGW) Execute(_ context.Context, c application.GatewayCall) application.GatewayOutcome {
	g.mu.Lock()
	g.calls = append(g.calls, c.Args)
	g.mu.Unlock()
	if bad, _ := c.Args["bad"].(bool); bad {
		return application.GatewayOutcome{Decision: "allowed", Status: "failed", Summary: "invalid_args: formula D2 is not allowed"}
	}
	return application.GatewayOutcome{Decision: "allowed", Status: "succeeded", Summary: "saved"}
}
func (g *writeGW) RegisterApproval(string, application.GatewayPending) {}
func (g *writeGW) ApprovalResolved(string, bool)                       {}

// A file the agent asked to save and that failed gets one corrected try with the error; if that fails too, the
// task's result says the file was not saved (QA 2026-12-01).
func TestFailedFileWriteGetsOneCorrection(t *testing.T) {
	for _, fixable := range []bool{true, false} {
		var mu sync.Mutex
		var descs []string
		rt := &fakeRuntime{
			plan: func(application.PlanRequest) (application.PlanResponse, error) {
				return application.PlanResponse{Tasks: []application.PlannedTask{{Key: "a", Title: "Excel", AgentID: "accounting"}}}, nil
			},
			runTask: func(in application.RunTaskRequest) (application.RunTaskResponse, error) {
				mu.Lock()
				descs = append(descs, in.Task.Description)
				retry := strings.Contains(in.Task.Description, "INTENTO ANTERIOR")
				mu.Unlock()
				r := okResult("hoja preparada")
				r.ToolRequests = []application.ToolRequest{{Tool: "fs", Action: "write_document", Risk: "low",
					Args: map[string]any{"path": "/Agents/accounting/flujo.xlsx", "bad": !(retry && fixable)}}}
				if retry {
					r.ToolRequests = append(r.ToolRequests, application.ToolRequest{Tool: "email", Action: "send", Risk: "high",
						Args: map[string]any{"to": "x@y.com"}}) // never executed from a correction round
				}
				return r, nil
			},
		}
		h := newHarness(t, rt, nil)
		gw := &writeGW{}
		h.orch.SetConnections(nil, gw, nil)
		reqID, _ := h.orch.Submit(context.Background(), "hazme un excel")
		h.orch.Wait()
		task := h.tasks(reqID)["Excel"]
		if task.Status != domain.TaskDone {
			t.Fatalf("fixable=%v task = %s", fixable, task.Status)
		}
		mu.Lock()
		n := len(descs)
		last := descs[n-1]
		mu.Unlock()
		if n != 2 || !strings.Contains(last, "formula D2 is not allowed") {
			t.Fatalf("fixable=%v runtime calls = %d, last description %q", fixable, n, last)
		}
		gw.mu.Lock()
		calls := len(gw.calls)
		gw.mu.Unlock()
		if calls != 2 {
			t.Fatalf("fixable=%v gateway calls = %d, want 2 (the write and its correction; the send of the correction is dropped)", fixable, calls)
		}
		saidMissing := task.Output != nil && strings.Contains(strings.Join(task.Output.Findings, " "), "No se pudo guardar el archivo /Agents/accounting/flujo.xlsx")
		if saidMissing == fixable {
			t.Fatalf("fixable=%v findings = %v", fixable, task.Output.Findings)
		}
	}
}
