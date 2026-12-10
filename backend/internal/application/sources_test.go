package application_test

import (
	"context"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

func (h *harness) auditsOf(action string) []domain.AuditLog {
	var out []domain.AuditLog
	for _, a := range h.store.Audit() {
		if a.Action == action {
			out = append(out, a)
		}
	}
	return out
}

// The sources of a deliverable come from what the run saw: the previous task it received is listed, and a financial
// deliverable that read nothing carries the «sin fuentes» mark. A runtime that writes its own sources is ignored.
func TestDeliverableSourcesComeFromWhatTheRunSawAndRuntimeCannotForgeThem(t *testing.T) {
	rt := &fakeRuntime{plan: func(application.PlanRequest) (application.PlanResponse, error) {
		return application.PlanResponse{Tasks: []application.PlannedTask{
			{Key: "a", Title: "Conciliar pagos", AgentID: "accounting"},
			{Key: "b", Title: "Informe", AgentID: "analyst", DependsOn: []string{"a"}},
			{Key: "c", Title: "Resumen amable", AgentID: "assistant"},
		}}, nil
	}}
	rt.runTask = func(in application.RunTaskRequest) (application.RunTaskResponse, error) {
		res := okResult("listo")
		// the runtime pretends the deliverable has sources and is not missing any
		res.Output.Sources = []domain.OutputSource{{Kind: "file", Path: "/finanzas/secreto.xlsx", Version: 9, SHA256: "forged"}}
		res.Output.NoSources = false
		return res, nil
	}
	h := newHarness(t, rt, nil)
	id, err := h.orch.Submit(context.Background(), "concilia los pagos")
	if err != nil {
		t.Fatal(err)
	}
	h.waitFor("done", func() bool { return h.request(id).Status == domain.RequestDone })
	ts := h.tasks(id)
	conc := ts["Conciliar pagos"].Output
	if len(conc.Sources) != 0 || !conc.NoSources {
		t.Fatalf("a financial deliverable that read nothing is marked without sources, and forged sources are dropped: %+v", conc)
	}
	inf := ts["Informe"].Output
	if inf.NoSources || len(inf.Sources) != 1 || inf.Sources[0].Kind != domain.SourceKindTask || inf.Sources[0].Ref != "task:"+ts["Conciliar pagos"].ID {
		t.Fatalf("the previous task is a source: %+v", inf.Sources)
	}
	for _, s := range inf.Sources {
		if s.SHA256 == "forged" || strings.Contains(s.Path, "secreto") {
			t.Fatalf("forged source kept: %+v", s)
		}
	}
	if res := ts["Resumen amable"].Output; res.NoSources || len(res.Sources) != 0 {
		t.Fatalf("a non-financial deliverable without reads is not flagged: %+v", res)
	}
	var flagged int
	for _, a := range h.auditsOf("evidence.sources_recorded") {
		if m, _ := a.Details.(map[string]any); m != nil && m["no_sources"] == true {
			flagged++
		}
	}
	if flagged != 1 {
		t.Fatalf("the audit trail carries the missing sources of the financial deliverable: %d", flagged)
	}
}

// A connector read becomes a source with its tool, provider and the number of items; another task of the same
// request that read nothing never inherits it.
func TestConnectorReadsAreSourcesOnlyOfTheTaskThatMadeThem(t *testing.T) {
	spy := &spyRuntime{fakeRuntime: &fakeRuntime{plan: func(application.PlanRequest) (application.PlanResponse, error) {
		return application.PlanResponse{Tasks: []application.PlannedTask{
			{Key: "a", Title: "Responder correos", AgentID: "sales"},
			{Key: "b", Title: "Otra cosa", AgentID: "assistant"},
		}}, nil
	}}}
	spy.fakeRuntime.runTask = func(in application.RunTaskRequest) (application.RunTaskResponse, error) {
		res := okResult("revisado")
		if in.Task.Title == "Responder correos" && len(in.ExternalContent) == 0 {
			res.ToolRequests = []application.ToolRequest{{Tool: "email", Action: "search", Args: map[string]any{"q": ""}, Risk: "low"}}
		}
		return res, nil
	}
	w := wire(t, spy)
	read := w.conn("Gmail lectura", "mail.read")
	w.grant(read, "sales", "mail.read")
	id, err := w.orch.Submit(context.Background(), "revisa el correo del banco")
	if err != nil {
		t.Fatal(err)
	}
	w.waitFor("done", func() bool { return w.request(id).Status == domain.RequestDone })
	ts := w.tasks(id)
	got := ts["Responder correos"].Output.Sources
	if len(got) != 1 || got[0].Kind != domain.SourceKindConn || got[0].Tool != "email" || got[0].Provider != "google_gmail" || got[0].Items < 1 || got[0].ReadAt == nil {
		t.Fatalf("connector source: %+v", got)
	}
	if other := ts["Otra cosa"].Output; len(other.Sources) != 0 {
		t.Fatalf("another task never inherits the reads of this one: %+v", other.Sources)
	}
}

// An agent cannot sign: the reviewers of a signed-off deliverable are the people of the decision, and a signature
// lands on the deliverable that was presented, with the note.
func TestSignOffLeavesTheReviewerOnTheDeliverable(t *testing.T) {
	var runs atomic.Int32
	h := newHarness(t, signOffRuntime(&runs), nil)
	id, err := h.orch.SubmitPlan(application.WithActor(context.Background(), "u1"), "cierre", signOffPlan())
	if err != nil {
		t.Fatal(err)
	}
	ap := h.awaitApproval()
	if _, err := h.appr.Decide(application.WithActor(context.Background(), "agent:accounting"), ap.ID, "approve", "firmo yo"); err == nil {
		t.Fatal("an agent never signs")
	}
	if _, err := h.appr.Decide(application.WithActor(context.Background(), "ana"), ap.ID, "approve", "cuadra con el auxiliar"); err != nil {
		t.Fatal(err)
	}
	h.waitFor("done", func() bool { return h.request(id).Status == domain.RequestDone })
	ts := h.tasks(id)
	for _, title := range []string{"Preparar ajustes", "Aprobar ajustes"} {
		o := ts[title].Output
		if o == nil || len(o.ReviewedBy) != 1 {
			t.Fatalf("%s: reviewers = %+v", title, o)
		}
		r := o.ReviewedBy[0]
		if r.Kind != "signoff" || len(r.By) != 1 || r.By[0] != "ana" || r.Note != "cuadra con el auxiliar" || r.At.IsZero() || r.At.After(time.Now().Add(time.Minute)) {
			t.Fatalf("%s: reviewer = %+v", title, r)
		}
	}
	if o := ts["Informe"].Output; o != nil && len(o.ReviewedBy) != 0 {
		t.Fatalf("the report after the signature was not presented for signing: %+v", o.ReviewedBy)
	}
}

// A rejected signature signs nothing.
func TestRejectedSignOffLeavesNoReviewer(t *testing.T) {
	var runs atomic.Int32
	h := newHarness(t, signOffRuntime(&runs), nil)
	id, err := h.orch.SubmitPlan(application.WithActor(context.Background(), "u1"), "cierre", signOffPlan())
	if err != nil {
		t.Fatal(err)
	}
	ap := h.awaitApproval()
	if _, err := h.appr.Decide(application.WithActor(context.Background(), "ana"), ap.ID, "reject", "falta soporte"); err != nil {
		t.Fatal(err)
	}
	h.waitFor("blocked", func() bool { return h.tasks(id)["Aprobar ajustes"].Status == domain.TaskBlocked })
	if o := h.tasks(id)["Preparar ajustes"].Output; o != nil && len(o.ReviewedBy) != 0 {
		t.Fatalf("nobody signed: %+v", o.ReviewedBy)
	}
}
