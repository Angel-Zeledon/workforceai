package application_test

import (
	"context"
	"encoding/json"
	"strings"
	"sync/atomic"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// signOffPlan: an agent prepares, a person signs, an agent reports.
func signOffPlan() application.PlanResponse {
	return application.PlanResponse{Tasks: []application.PlannedTask{
		{Key: "prep", Title: "Preparar ajustes", AgentID: "accounting"},
		{Key: "sign", Title: "Aprobar ajustes", Description: "Una persona aprueba los ajustes.", AgentID: "accounting", DependsOn: []string{"prep"}, SignOff: true},
		{Key: "report", Title: "Informe", AgentID: "assistant", DependsOn: []string{"sign"}},
	}}
}

func signOffRuntime(runs *atomic.Int32) *fakeRuntime {
	return &fakeRuntime{plan: proposalPlan(), runTask: func(in application.RunTaskRequest) (application.RunTaskResponse, error) {
		runs.Add(1)
		return okResult("asientos propuestos: devengo de nómina 120.000"), nil
	}}
}

func TestSignOffStepWaitsForAPersonAndNeverRunsTheAgent(t *testing.T) {
	var runs atomic.Int32
	h := newHarness(t, signOffRuntime(&runs), nil)
	id, err := h.orch.SubmitPlan(application.WithActor(context.Background(), "u1"), "cierre", signOffPlan())
	if err != nil {
		t.Fatal(err)
	}
	ap := h.awaitApproval()
	if ap.Action != application.SignOffAction || ap.Risk != "high" || !ap.NoSelfApproval {
		t.Fatalf("sign-off approval = %+v", ap)
	}
	if !strings.Contains(ap.Details, "devengo de nómina") {
		t.Fatalf("the person must see what they sign: %q", ap.Details)
	}
	if got := runs.Load(); got != 1 {
		t.Fatalf("only the preparing step ran before the signature, runs = %d", got)
	}
	if h.tasks(id)["Informe"].Status != domain.TaskPending {
		t.Fatal("the report waits for the signature")
	}
	if _, err := h.appr.Decide(application.WithActor(context.Background(), "u1"), ap.ID, "approve", ""); err == nil {
		t.Fatal("whoever asked for the work cannot sign it")
	}
	if _, err := h.appr.Decide(application.WithActor(context.Background(), "ana"), ap.ID, "approve", "cuadra con el auxiliar"); err != nil {
		t.Fatal(err)
	}
	h.waitFor("request done", func() bool { return h.request(id).Status == domain.RequestDone })
	ts := h.tasks(id)
	sign := ts["Aprobar ajustes"]
	if sign.Status != domain.TaskDone || !sign.SignOff || sign.Output == nil || !strings.Contains(sign.Output.Summary, "cuadra con el auxiliar") {
		t.Fatalf("signed step = %+v", sign)
	}
	if ts["Informe"].Status != domain.TaskDone {
		t.Fatal("the report runs after the signature")
	}
	if got := runs.Load(); got != 2 {
		t.Fatalf("the agent never runs a sign-off step, runs = %d", got)
	}
	if !h.hasAudit("task.signed_off") {
		t.Fatal("the signature is audited")
	}
}

func TestRejectedSignOffStopsWhatDependsOnIt(t *testing.T) {
	var runs atomic.Int32
	h := newHarness(t, signOffRuntime(&runs), nil)
	id, err := h.orch.SubmitPlan(application.WithActor(context.Background(), "u1"), "cierre", signOffPlan())
	if err != nil {
		t.Fatal(err)
	}
	ap := h.awaitApproval()
	if _, err := h.appr.Decide(application.WithActor(context.Background(), "ana"), ap.ID, "reject", "falta soporte del devengo"); err != nil {
		t.Fatal(err)
	}
	h.waitFor("sign-off blocked", func() bool { return h.tasks(id)["Aprobar ajustes"].Status == domain.TaskBlocked })
	h.waitFor("request settled", func() bool {
		st := h.request(id).Status
		return st != domain.RequestRunning && st != domain.RequestAwaitingApproval
	})
	if st := h.tasks(id)["Informe"].Status; st == domain.TaskDone || st == domain.TaskRunning {
		t.Fatalf("the report must not run after a rejected signature: %s", st)
	}
	if got := runs.Load(); got != 1 {
		t.Fatalf("runs = %d", got)
	}
	if !h.hasAudit("task.signoff_rejected") {
		t.Fatal("the rejection is audited")
	}
}

// A planner cannot add or remove a signature: the flag is not part of the runtime's JSON.
func TestPlannerCannotSetSignOff(t *testing.T) {
	var pt application.PlannedTask
	if err := json.Unmarshal([]byte(`{"key":"a","title":"A","agent_id":"sales","signoff":true}`), &pt); err != nil {
		t.Fatal(err)
	}
	if pt.SignOff {
		t.Fatal("signoff must never come from the runtime")
	}
}
