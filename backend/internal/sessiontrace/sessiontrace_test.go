package sessiontrace

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/audit"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/memory"
)

const org = "org-1"

func seed(t *testing.T) (*memory.Store, *Builder) {
	t.Helper()
	ctx := context.Background()
	st := memory.New()
	t0 := time.Date(2026, 12, 9, 9, 0, 0, 0, time.UTC)
	parent := "t-1"
	must := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
	}
	must(st.CreateRequest(ctx, org, domain.Request{ID: "r-1", Text: "Paga la factura de Juan, su CURP es BADD110313HCMLNS09 y su correo juan@acme.com", Status: domain.RequestDone, CreatedAt: t0, OfficeID: "of-fin"}))
	fin := t0.Add(40 * time.Second)
	must(st.CreateTask(ctx, org, domain.Task{ID: "t-1", RequestID: "r-1", Title: "Pagar", AgentID: "ana", Status: domain.TaskDone, CreatedAt: t0.Add(time.Second), FinishedAt: &fin,
		AssignedReason: "Cuentas por pagar es quien paga facturas", Output: &domain.StructuredOutput{Summary: "Pagada. IBAN ES9121000418450200051332 confirmado", Confidence: 0.9, Findings: []string{"a", "b"}}}))
	must(st.CreateTask(ctx, org, domain.Task{ID: "t-2", RequestID: "r-1", Title: "Revisar contrato", AgentID: "leo", ParentTaskID: &parent, Status: domain.TaskDone, CreatedAt: t0.Add(5 * time.Second)}))
	must(st.AddTrace(ctx, org, application.Trace{ID: "tr-1", AgentID: "ana", TaskID: "t-1", RequestID: "r-1", CreatedAt: t0.Add(2 * time.Second), Provider: "openai", Model: "gpt-x", InputTokens: 1000,
		OutputTokens: 200, CostUSD: 0.05, LatencyMS: 1500, Status: "ok", Rationale: "Pago a juan@acme.com",
		ToolRequests: []application.TraceTool{{Tool: "erp", Action: "pay_invoice", Risk: "high", Decision: "require_approval", ApprovalStatus: "approved"}}}))
	must(st.AddTrace(ctx, org, application.Trace{ID: "tr-2", AgentID: "leo", TaskID: "t-2", RequestID: "r-1", CreatedAt: t0.Add(6 * time.Second), Model: "gpt-x", InputTokens: 10, OutputTokens: 5,
		CostUSD: 0.01, LatencyMS: 500, Status: "error", Error: "401 Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123456789"}))
	must(st.AddTrace(ctx, org, application.Trace{ID: "tr-x", AgentID: "ana", TaskID: "t-9", RequestID: "r-OTHER", CreatedAt: t0, Model: "other"}))
	res := t0.Add(30 * time.Second)
	must(st.CreateApproval(ctx, org, domain.Approval{ID: "ap-1", TaskID: "t-1", AgentID: "ana", Action: "pay_invoice", Title: "Pagar 1,200", Risk: "high", Status: domain.ApprovalApproved, CreatedAt: t0.Add(10 * time.Second),
		ResolvedAt: &res, Decisions: []domain.ApprovalDecision{{By: "u-2", ByName: "Marta"}}}))
	b := &Builder{Store: st, Traces: st,
		Requester:  func(context.Context, string, string) string { return "u-1" },
		PersonName: func(_ context.Context, _, id string) string { return map[string]string{"u-1": "Pedro"}[id] },
		AgentName:  func(_ context.Context, _, id string) string { return map[string]string{"ana": "Ana", "leo": "Leo"}[id] },
		OfficeName: func(context.Context, string, string) string { return "Finanzas" }}
	return st, b
}

func TestBuildTellsTheWholeStory(t *testing.T) {
	_, b := seed(t)
	s, err := b.Build(context.Background(), org, "r-1")
	if err != nil {
		t.Fatal(err)
	}
	if s.AskedBy.Name != "Pedro" || s.OfficeName != "Finanzas" || s.Status != "done" || s.FinishedAt == nil {
		t.Fatalf("header = %+v", s)
	}
	kinds := map[string]int{}
	for _, st := range s.Steps {
		kinds[st.Kind]++
	}
	want := map[string]int{StepRequest: 1, StepRoute: 2, StepHandoff: 1, StepModelCall: 2, StepToolCall: 1, StepApproval: 1, StepDeliverable: 1}
	for k, n := range want {
		if kinds[k] != n {
			t.Errorf("%s steps = %d, want %d (%v)", k, kinds[k], n, kinds)
		}
	}
	if s.Totals.ModelCalls != 2 || s.Totals.InputTokens != 1010 || s.Totals.Errors != 1 || s.Totals.Approvals != 1 || s.Totals.Handoffs != 1 || s.Totals.LatencyMS != 2000 {
		t.Fatalf("totals = %+v", s.Totals)
	}
	if d := s.Totals.CostUSD; d < 0.0599 || d > 0.0601 {
		t.Fatalf("cost = %v", d)
	}
	for i := 1; i < len(s.Steps); i++ {
		if s.Steps[i].At.Before(s.Steps[i-1].At) {
			t.Fatalf("steps not in order at %d", i)
		}
	}
	if s.Steps[0].Kind != StepRequest || s.Steps[len(s.Steps)-1].Kind != StepDeliverable {
		t.Fatalf("first/last = %s/%s", s.Steps[0].Kind, s.Steps[len(s.Steps)-1].Kind)
	}
	var route Step
	for _, st := range s.Steps {
		if st.Kind == StepRoute && st.TaskID == "t-1" {
			route = st
		}
	}
	if route.Agent != "Ana" || !strings.Contains(route.Text, "Cuentas por pagar") {
		t.Fatalf("route = %+v", route)
	}
	if s.Deliverable == nil || s.Deliverable.Agent != "Ana" || s.Deliverable.Findings != 2 {
		t.Fatalf("deliverable = %+v", s.Deliverable)
	}
}

func TestOnlyThisRequestsCallsAppear(t *testing.T) {
	_, b := seed(t)
	s, _ := b.Build(context.Background(), org, "r-1")
	raw, _ := json.Marshal(s)
	if strings.Contains(string(raw), `"other"`) {
		t.Fatal("the model call of another request is in the trace")
	}
}

func TestNoPersonalDataNorSecretsInTheTrace(t *testing.T) {
	_, b := seed(t)
	s, _ := b.Build(context.Background(), org, "r-1")
	raw, _ := json.Marshal(s)
	csv := CSV(s)
	for _, leak := range []string{"BADD110313HCMLNS09", "juan@acme.com", "ES9121000418450200051332", "abcdefghijklmnopqrstuvwxyz0123456789"} {
		if strings.Contains(string(raw), leak) || strings.Contains(csv, leak) {
			t.Errorf("the trace leaks %q", leak)
		}
	}
	if !s.Redacted {
		t.Error("redacted flag")
	}
}

func TestRedactCases(t *testing.T) {
	for in, leak := range map[string]string{
		"mi CURP BADD110313HCMLNS09 ok":                           "BADD110313HCMLNS09",
		"RFC XAXX010101000 listo":                                 "XAXX010101000",
		"escribe a ana.perez+x@empresa.com.mx":                    "ana.perez+x@empresa.com.mx",
		"tarjeta 4111 1111 1111 1111":                             "4111 1111 1111 1111",
		"CLABE 012345678901234567":                                "012345678901234567",
		"DNI 12345678Z del cliente":                               "12345678Z",
		"NSS: 12345678901":                                        "12345678901",
		"password: hunter2hunter2":                                "hunter2hunter2",
		"token eyJhbGciOiJFZERTQSJ9.eyJzdWIiOiJ4In0.AbCdEfGhIjKl": "eyJhbGciOiJFZERTQSJ9",
		"diagnóstico J45.9 del paciente":                          "J45.9",
	} {
		if out := Redact(in); strings.Contains(out, leak) {
			t.Errorf("Redact(%q) = %q leaks %q", in, out, leak)
		}
	}
	long := strings.Repeat("palabra ", 200)
	if r := []rune(Redact(long)); len(r) > MaxText+1 {
		t.Errorf("not bounded: %d", len(r))
	}
}

func TestCSVDefusesFormulas(t *testing.T) {
	s := Session{Steps: []Step{{At: time.Now(), Kind: StepToolCall, Agent: "=HYPERLINK(\"http://x\")", Text: "+cmd|' /C calc'!A0"}}}
	out := CSV(s)
	if strings.Contains(out, `,"=HYPERLINK`) || strings.Contains(out, `,"+cmd`) {
		t.Fatalf("a formula reaches the spreadsheet: %s", out)
	}
}

func TestStepsCarryTheVersionOfTheAgentThatRan(t *testing.T) {
	st, b := seed(t)
	ctx := context.Background()
	rec := func(task string, v int) {
		if err := st.AddAudit(ctx, org, domain.AuditLog{ID: "ex-" + task, TS: time.Date(2026, 12, 9, 9, 1, 0, 0, time.UTC), Action: audit.ExecutionAction, Entity: "task", EntityID: task,
			RequestID: "r-1", Details: map[string]any{"agent_id": "x", "agent_version": v, "trace_id": "abc"}}); err != nil {
			t.Fatal(err)
		}
	}
	rec("t-1", 4) // t-2 has no record (or one without a version): its steps carry none
	rec("t-2", 0)
	s, err := b.Build(ctx, org, "r-1")
	if err != nil {
		t.Fatal(err)
	}
	var withV, without int
	for _, step := range s.Steps {
		switch {
		case step.TaskID == "t-1" && step.AgentID != "":
			if step.AgentVersion != 4 {
				t.Errorf("%s step of t-1 has version %d, want 4", step.Kind, step.AgentVersion)
			}
			withV++
		case step.TaskID == "t-2", step.Kind == StepRequest:
			if step.AgentVersion != 0 {
				t.Errorf("%s step has version %d, want none", step.Kind, step.AgentVersion)
			}
			without++
		}
	}
	if withV < 3 || without == 0 {
		t.Fatalf("steps with version = %d, without = %d", withV, without)
	}
	raw, _ := json.Marshal(s.Steps[0])
	if strings.Contains(string(raw), "agent_version") {
		t.Fatalf("a step without version must not send the field: %s", raw)
	}
}

func TestUnknownRequest(t *testing.T) {
	_, b := seed(t)
	if _, err := b.Build(context.Background(), org, "nope"); !errors.Is(err, ErrNotFound) {
		t.Fatalf("err = %v", err)
	}
}

func TestPartialWhenTheAuditWasPurged(t *testing.T) {
	st, _ := seed(t)
	b := &Builder{Store: st, Traces: st}
	if _, err := st.PurgeTraces(context.Background(), org, time.Now()); err != nil {
		t.Fatal(err)
	}
	s, err := b.Build(context.Background(), org, "r-1")
	if err != nil || !s.Partial || s.Totals.ModelCalls != 0 {
		t.Fatalf("partial = %v %v %+v", s.Partial, err, s.Totals)
	}
}
