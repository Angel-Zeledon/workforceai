package application

import (
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
)

func TestBuildSourcesFilesKeepVersionAndHashAndStayOrdered(t *testing.T) {
	rs := &run{}
	at := time.Date(2026, 12, 9, 10, 0, 0, 0, time.UTC)
	rs.recordSources("t1", []ReadSource{
		{Kind: SourceFile, FileID: "f2", Path: "/finanzas/b.xlsx", Version: 3, Hash: "bbb"},
		{Kind: SourceFile, FileID: "f1", Path: "/finanzas/a.csv", Version: 1, Hash: "aaa"},
		{Kind: SourceFile, FileID: "f1", Path: "/finanzas/a.csv", Version: 1, Hash: "aaa"}, // read twice: one source
		{Kind: SourceFile, FileID: "f1", Path: "/finanzas/a.csv", Version: 2, Hash: "a2"},  // another version: another source
		{Kind: SourceConn, Tool: "email", Provider: "google_gmail", ItemID: "m1", Query: "q=factura"},
		{Kind: SourceConn, Tool: "email", Provider: "google_gmail", ItemID: "m2", Query: "q=factura"},
		{Kind: SourceRecall, Ref: "memory:m9", Title: "Política de pagos"},
	}, at)
	rs.recordSources("t2", []ReadSource{{Kind: SourceFile, FileID: "otra-oficina", Path: "/rrhh/nomina.xlsx", Version: 1, Hash: "zzz"}}, at)

	got := buildSources(rs.seenOf("t1"), RunTaskRequest{Context: RunContext{DependencyOutputs: []DependencyOutput{{TaskID: "prev", Title: "Paso previo"}}}}, nil)
	if len(got) != 6 {
		t.Fatalf("sources: %+v", got)
	}
	if got[0].Path != "/finanzas/a.csv" || got[0].Version != 1 || got[0].SHA256 != "aaa" || got[1].Version != 2 || got[1].SHA256 != "a2" || got[2].Path != "/finanzas/b.xlsx" {
		t.Fatalf("files: %+v", got[:3])
	}
	if c := got[3]; c.Kind != domain.SourceKindConn || c.Items != 2 || c.Query != "q=factura" || c.Tool != "email" {
		t.Fatalf("connector group: %+v", c)
	}
	if got[4].Kind != domain.SourceKindMemory || got[5].Kind != domain.SourceKindTask || got[5].Ref != "task:prev" {
		t.Fatalf("memory and task: %+v", got[4:])
	}
	for _, s := range got {
		if s.Path == "/rrhh/nomina.xlsx" || s.FileID == "otra-oficina" {
			t.Fatalf("what another task read leaked: %+v", s)
		}
	}
	// stable
	again := buildSources(rs.seenOf("t1"), RunTaskRequest{Context: RunContext{DependencyOutputs: []DependencyOutput{{TaskID: "prev", Title: "Paso previo"}}}}, nil)
	for i := range got {
		if got[i].Ref != again[i].Ref || got[i].Version != again[i].Version {
			t.Fatal("the order of the sources is stable")
		}
	}
}

func TestBuildSourcesIsBounded(t *testing.T) {
	rs := &run{}
	var srcs []ReadSource
	for i := 0; i < 300; i++ {
		srcs = append(srcs, ReadSource{Kind: SourceFile, FileID: "f" + string(rune('a'+i%26)) + string(rune('a'+i/26)), Path: "/x", Version: i, Hash: "h"})
		srcs = append(srcs, ReadSource{Kind: SourceRecall, Ref: "memory:" + string(rune('a'+i%26)) + string(rune('a'+i/26)), Title: "m"})
	}
	rs.recordSources("t", srcs, time.Now())
	if got := buildSources(rs.seenOf("t"), RunTaskRequest{}, nil); len(got) > maxOutputSources {
		t.Fatalf("too many sources: %d", len(got))
	}
}

func TestSignersNeverIncludeAgentsOrTheSystem(t *testing.T) {
	ap := domain.Approval{Decisions: []domain.ApprovalDecision{{By: "agent:accounting"}, {By: "system"}, {By: "link:abc"}, {By: "ana"}, {By: "ana"}}}
	got := signers(ap)
	if len(got) != 1 || got[0] != "ana" {
		t.Fatalf("signers = %v", got)
	}
}

func TestIsFinancialDeliverable(t *testing.T) {
	dept := "Cuentas por pagar"
	cases := []struct {
		a    domain.Agent
		task string
		want bool
	}{
		{domain.Agent{ID: "accounting", Role: "Contabilidad"}, "Tarea", true},
		{domain.Agent{ID: "x", Role: "Analista", Department: &dept}, "Tarea", true},
		{domain.Agent{ID: "x", Role: "Ventas"}, "Preparar la factura del cliente", true},
		{domain.Agent{ID: "x", Role: "Ventas"}, "Resumen de la reunión", false},
	}
	for _, c := range cases {
		if got := isFinancialDeliverable(c.a, domain.Task{Title: c.task}); got != c.want {
			t.Errorf("%+v %q: %v", c.a, c.task, got)
		}
	}
}
