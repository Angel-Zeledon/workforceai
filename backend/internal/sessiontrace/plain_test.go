package sessiontrace

import (
	"context"
	"encoding/json"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/memory"
)

func plainSeed(t *testing.T) (*memory.Store, *Builder) {
	t.Helper()
	ctx := context.Background()
	st := memory.New()
	t0 := time.Date(2026, 12, 12, 9, 0, 0, 0, time.UTC)
	must := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
	}
	must(st.CreateRequest(ctx, org, domain.Request{ID: "r-1", Text: "Analiza las ventas de octubre y manda el resumen a juan@acme.com", Status: domain.RequestDone, CreatedAt: t0, OfficeID: "of-fin"}))
	must(st.CreateRequest(ctx, org, domain.Request{ID: "r-rh", Text: "Nómina de RR. HH.", Status: domain.RequestDone, CreatedAt: t0, OfficeID: "of-rh"}))
	fin := t0.Add(40 * time.Second)
	now := t0.Add(5 * time.Second)
	must(st.CreateTask(ctx, org, domain.Task{ID: "t-1", RequestID: "r-1", Title: "Ventas", AgentID: "ana", Status: domain.TaskDone, CreatedAt: t0.Add(time.Second), FinishedAt: &fin,
		AssignedReason: "Análisis de ventas",
		Output: &domain.StructuredOutput{Summary: "Octubre cerró con $48,500.", Confidence: 0.9,
			Sources: []domain.OutputSource{
				{Kind: domain.SourceKindFile, Path: "/Finanzas/Ventas/octubre.xlsx", Version: 3, ReadAt: &now},
				{Kind: domain.SourceKindFile, Path: "/Finanzas/Ventas/septiembre.xlsx", Version: 1, ReadAt: &now},
				{Kind: domain.SourceKindConn, Provider: "google_gmail", Tool: "email", Query: "factura octubre", Items: 4, ReadAt: &now}},
			Citations: []domain.Citation{{Value: "24%", Ref: "calc:48500/200000", Kind: "calc", Status: domain.CitationVerified}},
			Method:    []string{"Me quedé con las ventas de octubre", "Sumé el importe por producto"},
			Signals:   &domain.ReviewSignals{Sourced: 2, Calculated: 1, Unsupported: 1, Banner: true}}}))
	must(st.AddTrace(ctx, org, application.Trace{ID: "tr-1", AgentID: "ana", TaskID: "t-1", RequestID: "r-1", CreatedAt: t0.Add(2 * time.Second), Provider: "openai", Model: "gpt-x",
		InputTokens: 1000, OutputTokens: 200, CostUSD: 0.05, LatencyMS: 1500, Status: "ok",
		ToolRequests: []application.TraceTool{
			{Tool: "fs", Action: "read", Risk: "low", Decision: "allow"},
			{Tool: "fs", Action: "read", Risk: "low", Decision: "allow"},
			{Tool: "email", Action: "search", Risk: "low", Decision: "allow"},
			{Tool: "email", Action: "send", Risk: "high", Decision: "require_approval", ApprovalStatus: "approved"},
			{Tool: "erp", Action: "delete_invoice", Risk: "high", Decision: "deny"},
		}}))
	must(st.AddTrace(ctx, org, application.Trace{ID: "tr-2", AgentID: "ana", TaskID: "t-1", RequestID: "r-1", CreatedAt: t0.Add(3 * time.Second), Model: "gpt-x", Status: "error", Error: "boom"}))
	res := t0.Add(30 * time.Second)
	must(st.CreateApproval(ctx, org, domain.Approval{ID: "ap-1", TaskID: "t-1", AgentID: "ana", Action: "send", Title: "Enviar el resumen a juan@acme.com", Risk: "high", Status: domain.ApprovalApproved,
		CreatedAt: t0.Add(10 * time.Second), ResolvedAt: &res, Decisions: []domain.ApprovalDecision{{By: "u-2", ByName: "Marta"}}}))
	b := &Builder{Store: st, Traces: st,
		Requester:  func(context.Context, string, string) string { return "u-1" },
		PersonName: func(_ context.Context, _, id string) string { return map[string]string{"u-1": "Pedro"}[id] },
		AgentName:  func(_ context.Context, _, id string) string { return map[string]string{"ana": "Ana"}[id] },
		OfficeName: func(context.Context, string, string) string { return "Finanzas" }}
	return st, b
}

func TestPlainTellsWhatTheAgentDid(t *testing.T) {
	_, b := plainSeed(t)
	s, err := b.Build(context.Background(), org, "r-1")
	if err != nil {
		t.Fatal(err)
	}
	p := Plain(s)
	var kinds []string
	for i, st := range p.Steps {
		if st.N != i+1 {
			t.Fatalf("steps are numbered from 1 in order: %+v", st)
		}
		kinds = append(kinds, st.Kind)
	}
	want := []string{PlainAsked, PlainAssigned, PlainThought, PlainRead, PlainRead, PlainSearch, PlainSend, PlainBlocked, PlainFailed, PlainApproval, PlainCalculate, PlainMethod, PlainMethod, PlainAnswer}
	if strings.Join(kinds, ",") != strings.Join(want, ",") {
		t.Fatalf("kinds:\n got %v\nwant %v", kinds, want)
	}
	if st := p.Steps[3]; st.Subject != "octubre.xlsx" || st.Version != 3 || st.What != "file" {
		t.Fatalf("first read names its file and version: %+v", st)
	}
	if st := p.Steps[4]; st.Subject != "septiembre.xlsx" {
		t.Fatalf("second read: %+v", st)
	}
	if st := p.Steps[5]; st.Subject != "email factura octubre" || st.Items != 4 || st.What != "conn" {
		t.Fatalf("search in a platform: %+v", st)
	}
	if st := p.Steps[7]; st.Kind != PlainBlocked || st.Subject != "erp" {
		t.Fatalf("a refused action is told as refused: %+v", st)
	}
	ap := p.Steps[9]
	if ap.Status != "approved" || len(ap.By) != 1 || ap.By[0] != "Marta" || ap.WaitMS != 20000 {
		t.Fatalf("approval: %+v", ap)
	}
	if strings.Contains(ap.Subject, "juan@acme.com") || !strings.Contains(p.Title, "[REDACTED:email]") {
		t.Fatalf("personal data must be masked in the plain view too: %q / %q", ap.Subject, p.Title)
	}
	if c := p.Steps[10]; c.Subject != "24% = 48500/200000" || c.Origin != OriginPlatform {
		t.Fatalf("calculation: %+v", c)
	}
	if m := p.Steps[11]; m.Origin != OriginAgent || m.Subject != "Me quedé con las ventas de octubre" {
		t.Fatalf("a declared method step says it was declared by the agent: %+v", m)
	}
	if a := p.Steps[13]; a.Sourced != 2 || a.Calculated != 1 || a.Unsupported != 1 {
		t.Fatalf("the answer says how its figures stand: %+v", a)
	}
	// the technical detail travels (collapsed on screen) but never raw secrets
	raw, _ := json.Marshal(p)
	for _, leak := range []string{"boom", "juan@acme.com"} {
		if strings.Contains(string(raw), leak) {
			t.Fatalf("%q leaked into the plain trace", leak)
		}
	}
	if p.Steps[2].Technical == nil || p.Steps[2].Technical.Model != "gpt-x" || p.Steps[2].Technical.InputTokens != 1000 {
		t.Fatalf("technical detail: %+v", p.Steps[2].Technical)
	}
}

func TestPlainOfAnotherOfficeIsAnotherRequest(t *testing.T) {
	// the plain view is built from one request only: nothing of another office's request can appear in it
	_, b := plainSeed(t)
	s, err := b.Build(context.Background(), org, "r-1")
	if err != nil {
		t.Fatal(err)
	}
	raw, _ := json.Marshal(Plain(s))
	if strings.Contains(string(raw), "Nómina") || strings.Contains(string(raw), "r-rh") {
		t.Fatalf("another request leaked: %s", raw)
	}
	if _, err := b.Build(context.Background(), org, "r-nope"); err == nil {
		t.Fatal("an unknown request must not build a trace")
	}
}

func TestClassifyToolNeverHidesAChangeAsARead(t *testing.T) {
	cases := map[[2]string]string{
		{"fs", "read"}: PlainRead, {"fs", "recent"}: PlainRead, {"fs", "search"}: PlainSearch, {"fs", "write"}: PlainWrite, {"fs", "move"}: PlainWrite,
		{"email", "send"}: PlainSend, {"erp", "pay_invoice"}: PlainSend, {"crm", "update_contact"}: PlainWrite, {"code", "run"}: PlainCalculate,
		{"email", "reply"}: PlainSend, {"drive", "delete_file"}: PlainWrite, {"x", "weird"}: PlainRead,
	}
	for in, want := range cases {
		if got := classifyTool(in[0], in[1]); got != want {
			t.Errorf("%v: %s, want %s", in, got, want)
		}
	}
}
