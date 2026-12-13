package main

import (
	"testing"

	"aiworkforce/backend/internal/agenthistory"
)

// The snapshot of a version is what shapes the work (prompt, tone, tools, responsibilities) and nothing that is a control.
func TestPinOfCarriesWhatShapesTheWork(t *testing.T) {
	v := agenthistory.Version{Version: 4, Config: agenthistory.Config{Name: "Elena", Title: "Legal", Role: "legal", Instructions: "SÉ BREVE", Creativity: "low",
		Tags: []string{"contratos"}, Tone: "mx", Tools: []string{"web"}, Autonomy: "autonomous", Paused: true, BudgetUSD: 5,
		Job: &agenthistory.Job{Responsibilities: []string{"revisar contratos"}}}}
	p := pinOf(v)
	if p.Version != 4 || p.Name != "Elena" || p.Instructions != "SÉ BREVE" || p.Tone != "mx" || len(p.Tools) != 1 || !p.HasJob || p.Responsibilities[0] != "revisar contratos" || p.Skills[0] != "contratos" {
		t.Fatalf("%+v", p)
	}
	if q := pinOf(agenthistory.Version{Config: agenthistory.Config{Name: "X"}}); q.HasJob {
		t.Fatalf("a snapshot without a job must not erase the live responsibilities: %+v", q)
	}
}
