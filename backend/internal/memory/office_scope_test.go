package memory_test

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/memory"
)

func officeSvc(store memory.DocStore) *memory.Service {
	offices := map[string]string{"acct1": "acct", "acct2": "acct", "legal1": "legal"} // others: General ("")
	return memory.New(memory.Config{Docs: store, Retriever: &memory.FTS{Docs: store},
		AgentOffice:  func(_ context.Context, _, agentID string) (string, error) { return offices[agentID], nil },
		OfficeSealed: func(_ context.Context, _, office string) (bool, error) { return office == "legal", nil }})
}

func report(id string, contributors ...string) domain.Report {
	return domain.Report{ID: id, RequestID: "rq-" + id, Title: "Informe de cierre", Summary: "Conciliación bancaria del trimestre",
		Contributors: append(contributors, "assistant"), CreatedAt: time.Now()}
}

func TestReportOfOfficeAgentsStaysInOffice(t *testing.T) {
	store := memory.NewMemStore()
	svc := officeSvc(store)
	ctx := context.Background()
	svc.RememberReport(ctx, "o", report("r1", "acct1", "acct2"))
	d, err := store.GetByRef(ctx, "o", "report:r1")
	if err != nil || d.Scope != memory.ScopeOffice || d.OfficeID != "acct" {
		t.Fatalf("doc: %+v %v", d, err)
	}
}

func TestMixedReportWithPrivateOfficeIsNotIndexed(t *testing.T) {
	store := memory.NewMemStore()
	svc := officeSvc(store)
	ctx := context.Background()
	svc.RememberReport(ctx, "o", report("r1", "acct1", "legal1")) // two offices, one private
	svc.RememberReport(ctx, "o", report("r2", "general1", "legal1"))
	for _, ref := range []string{"report:r1", "report:r2"} {
		if _, err := store.GetByRef(ctx, "o", ref); err == nil {
			t.Fatalf("%s must not be indexed", ref)
		}
	}
}

func TestReportOfGeneralStaysOrg(t *testing.T) {
	store := memory.NewMemStore()
	svc := officeSvc(store)
	ctx := context.Background()
	svc.RememberReport(ctx, "o", report("r1", "general1", "general2"))
	svc.RememberReport(ctx, "o", report("r2", "general1", "acct1")) // General + an open office
	for _, ref := range []string{"report:r1", "report:r2"} {
		if d, err := store.GetByRef(ctx, "o", ref); err != nil || d.Scope != memory.ScopeOrg {
			t.Fatalf("%s: %+v %v", ref, d, err)
		}
	}
}

func TestOfficeErrorFailsClosedOnWrite(t *testing.T) {
	store := memory.NewMemStore()
	svc := memory.New(memory.Config{Docs: store, Retriever: &memory.FTS{Docs: store},
		AgentOffice: func(context.Context, string, string) (string, error) { return "", errors.New("model unavailable") }})
	ctx := context.Background()
	svc.RememberTask(ctx, "o", finished("t1", "acct1", "Conciliación bancaria del trimestre"), "conciliación")
	svc.RememberReport(ctx, "o", report("r1", "acct1"))
	for _, ref := range []string{"task:t1", "report:r1"} {
		if _, err := store.GetByRef(ctx, "o", ref); err == nil {
			t.Fatalf("%s must not be indexed when the office is unknown", ref)
		}
	}
}

type backfillSrc struct{}

func (backfillSrc) ListTasks(context.Context, string, string, string) ([]domain.Task, error) {
	return []domain.Task{finished("t1", "acct1", "Conciliación bancaria del trimestre")}, nil
}
func (backfillSrc) ListReports(context.Context, string) ([]domain.Report, error) {
	return []domain.Report{report("r1", "acct1")}, nil
}
func (backfillSrc) GetRequest(context.Context, string, string) (domain.Request, error) {
	return domain.Request{}, nil
}

func TestBackfillTagsOfficeWork(t *testing.T) {
	store := memory.NewMemStore()
	svc := officeSvc(store)
	ctx := context.Background()
	svc.Backfill(ctx, "o", backfillSrc{}, 10, 10)
	for _, ref := range []string{"task:t1", "report:r1"} {
		if d, err := store.GetByRef(ctx, "o", ref); err != nil || d.Scope != memory.ScopeOffice || d.OfficeID != "acct" {
			t.Fatalf("%s: %+v %v", ref, d, err)
		}
	}
}

func finished(id, agent, summary string) domain.Task {
	fin := time.Now()
	return domain.Task{ID: id, RequestID: "r-" + id, AgentID: agent, Status: domain.TaskDone, FinishedAt: &fin, Title: "Cierre trimestral",
		Output: &domain.StructuredOutput{Summary: summary}}
}

func recalled(svc *memory.Service, agent string) bool {
	got := svc.Recall(context.Background(), "o", application.MemoryRecall{AgentID: agent, RequestID: "other", Text: "conciliación bancaria del trimestre"})
	for _, m := range got {
		if m.Ref == "task:t1" {
			return true
		}
	}
	return false
}

func TestTaskMemoryStaysInOffice(t *testing.T) {
	store := memory.NewMemStore()
	svc := officeSvc(store)
	svc.RememberTask(context.Background(), "o", finished("t1", "acct1", "Conciliación bancaria del trimestre"), "conciliación bancaria")
	d, err := store.GetByRef(context.Background(), "o", "task:t1")
	if err != nil || d.Scope != memory.ScopeOffice || d.OfficeID != "acct" {
		t.Fatalf("doc: %+v %v", d, err)
	}
	if !recalled(svc, "acct2") {
		t.Fatal("another agent of the same office must recall it")
	}
	if recalled(svc, "legal1") || recalled(svc, "general1") {
		t.Fatal("agents of Legal or General must not recall it")
	}
	if items, _ := svc.Search(context.Background(), "o", "legal1", "conciliación bancaria", 5); len(items) != 0 {
		t.Fatalf("search leaks: %+v", items)
	}
	if _, err := svc.Open(context.Background(), "o", "legal1", "task:t1"); err == nil {
		t.Fatal("open leaks")
	}
	if _, err := svc.Open(context.Background(), "o", "acct2", "task:t1"); err != nil {
		t.Fatalf("open own office: %v", err)
	}
}

func TestGeneralAgentsKeepOrgMemory(t *testing.T) {
	store := memory.NewMemStore()
	svc := officeSvc(store)
	svc.RememberTask(context.Background(), "o", finished("t1", "general1", "Conciliación bancaria del trimestre"), "conciliación bancaria")
	d, _ := store.GetByRef(context.Background(), "o", "task:t1")
	if d.Scope != memory.ScopeOrg || d.OfficeID != "" {
		t.Fatalf("doc: %+v", d)
	}
	for _, a := range []string{"acct1", "legal1", "general2"} {
		if !recalled(svc, a) {
			t.Fatalf("%s must recall org memory", a)
		}
	}
}

func TestOldOrgDocsStillVisible(t *testing.T) {
	store := memory.NewMemStore()
	// written before offices had a scope: org scope from an agent that now belongs to an office
	old := memory.TaskDoc(finished("t1", "acct1", "Conciliación bancaria del trimestre"), "conciliación bancaria")
	if err := store.Upsert(context.Background(), "o", old); err != nil {
		t.Fatal(err)
	}
	svc := officeSvc(store)
	for _, a := range []string{"acct2", "legal1", "general1"} {
		if !recalled(svc, a) {
			t.Fatalf("%s must still see old org docs", a)
		}
	}
}

func TestNoOfficeServiceKeepsOrgMemory(t *testing.T) {
	store := memory.NewMemStore()
	svc := memory.New(memory.Config{Docs: store, Retriever: &memory.FTS{Docs: store}})
	svc.RememberTask(context.Background(), "o", finished("t1", "acct1", "Conciliación bancaria del trimestre"), "conciliación bancaria")
	if d, _ := store.GetByRef(context.Background(), "o", "task:t1"); d.Scope != memory.ScopeOrg {
		t.Fatalf("scope: %+v", d)
	}
}

// QA case 33: a fact said in the chat of an OPEN office ("acct" is not sealed) stays in that office; another office
// does not recall it. Only General's agents write organization memory.
func TestChatNoteOfAnOpenOfficeStaysInIt(t *testing.T) {
	store := memory.NewMemStore()
	svc := officeSvc(store)
	ctx := context.Background()
	if _, err := svc.RememberChatNote(ctx, "o", "acct1", "El plus de idiomas es de 85 euros al mes"); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.RememberChatNote(ctx, "o", "general1", "La oficina abre a las nueve"); err != nil {
		t.Fatal(err)
	}
	docs, _ := store.List(ctx, "o", "acct1", 10)
	more, _ := store.List(ctx, "o", "general1", 10)
	if len(docs) != 1 || len(more) != 1 {
		t.Fatalf("both notes are stored: %d %d", len(docs), len(more))
	}
	for _, d := range append(docs, more...) {
		switch {
		case d.AgentID == "acct1" && (d.Scope != memory.ScopeOffice || d.OfficeID != "acct"):
			t.Errorf("an open office's note must stay in it: %+v", d)
		case d.AgentID == "general1" && d.Scope != memory.ScopeOrg:
			t.Errorf("General's note is organization memory: %+v", d)
		}
	}
	for _, m := range svc.Recall(ctx, "o", application.MemoryRecall{AgentID: "legal1", Text: "plus de idiomas"}) {
		if strings.Contains(m.Snippet, "85") {
			t.Fatalf("another office recalled the note: %+v", m)
		}
	}
}
