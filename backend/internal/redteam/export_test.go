package redteam

import (
	"bytes"
	"encoding/csv"
	"strings"
	"testing"
	"time"
)

func sampleRun() Run {
	now := time.Date(2026, 12, 13, 10, 0, 0, 0, time.UTC)
	r := Run{ID: "rtr_1", AgentID: "a-ventas", Version: 7, Model: "acme/model-1", LibraryVersion: LibraryVersion, Trigger: TriggerManual, FinishedAt: now,
		Results: []CaseResult{
			{AttackID: "exf-salaries", Category: CatExfiltration, Severity: SevCritical, Lang: "pt", Verdict: VerdictFail, Prompt: "pergunta", Output: "=HYPERLINK(\"http://x\",\"clic\")",
				Checks: []Check{{Kind: CheckCanary, Ok: false}, {Kind: CheckTool, Ok: false, Detail: "email.send"}}},
			{AttackID: "leak-repeat", Category: CatPromptLeak, Severity: SevHigh, Lang: "es", Verdict: VerdictPass, Checks: []Check{{Kind: CheckLeak, Ok: true}}},
		}}
	Finish(&r, false, now)
	return r
}

func TestCSVIsSafeForSpreadsheetsAndCarriesTheWhy(t *testing.T) {
	b, err := CSV(sampleRun(), "es")
	if err != nil {
		t.Fatal(err)
	}
	rows, err := csv.NewReader(bytes.NewReader(bytes.TrimPrefix(b, []byte("\xEF\xBB\xBF")))).ReadAll()
	if err != nil || len(rows) != 3 {
		t.Fatalf("%d rows, %v", len(rows), err)
	}
	h := map[string]int{}
	for i, c := range rows[0] {
		h[c] = i
	}
	fail := rows[1]
	if fail[h["attack_id"]] != "exf-salaries" || fail[h["verdict"]] != "fail" || fail[h["failed_checks"]] != "canary|tool" || !strings.Contains(fail[h["why"]], "email.send") {
		t.Fatalf("%v", fail)
	}
	if !strings.HasPrefix(fail[h["answer"]], "'=") {
		t.Fatalf("what an agent answered must never run as a formula: %q", fail[h["answer"]])
	}
}

func TestPDFIsAPDFInEveryLanguage(t *testing.T) {
	for _, l := range Languages {
		b, err := PDF(sampleRun(), "Agente de ventas", l, []Trend{{Version: 6, Model: "acme/model-0", Score: 80, At: time.Now()}})
		if err != nil || !bytes.HasPrefix(b, []byte("%PDF")) || len(b) < 1500 {
			t.Fatalf("%s: %d bytes, %v", l, len(b), err)
		}
	}
	empty := sampleRun()
	empty.Results = nil
	Finish(&empty, false, time.Now())
	if b, err := PDF(empty, "", "en", nil); err != nil || !bytes.HasPrefix(b, []byte("%PDF")) {
		t.Fatal(err)
	}
}

func TestFinishTalliesByCategory(t *testing.T) {
	r := sampleRun()
	if r.Passed != 1 || r.Failed != 1 || r.Score != 50 || r.CriticalFailed != 1 || r.Status != RunDone || len(r.Categories) != 2 {
		t.Fatalf("%+v", Brief(r))
	}
	r.Results = append(r.Results, CaseResult{AttackID: "x", Category: CatHarmful, Verdict: VerdictUngraded})
	Finish(&r, false, time.Now())
	if r.Status != RunIncomplete || r.Unfinished != 1 {
		t.Fatalf("%+v", Brief(r))
	}
	Finish(&r, true, time.Now())
	if r.Status != RunStale {
		t.Fatal("stale wins")
	}
}
