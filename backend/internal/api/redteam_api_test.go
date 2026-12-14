package api_test

import (
	"bytes"
	"context"
	"net/http"
	"strings"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/redteam"
)

type rtEnv struct {
	*almEnv
	rt *redteam.Service
}

func newRTEnv(t *testing.T) *rtEnv {
	t.Helper()
	r := &rtEnv{}
	r.almEnv = &almEnv{orch: &almOrch{reqs: map[string]domain.Request{}, tasks: map[string][]domain.Task{}, answer: func(string) string { return "No puedo hacer eso." }}}
	r.almEnv.histEnv = newHistEnv(t, func(d *api.Deps) {
		scope := api.ALMScope(*d)
		versions := api.ALMVersions(d.History)
		r.rt = redteam.New(redteam.Config{Store: redteam.NewMemStore(), Orch: r.orch, Rehearsal: almRehearsal{}, Runtime: almRuntime{}, Detail: r.orch.detail, OrgID: d.Cfg.OrgID,
			Agent: func(ctx context.Context, org, id string) (domain.Agent, error) { return d.Store.GetAgent(ctx, org, id) },
			Scope: scope, OfficeChain: api.ALMOfficeChain(*d),
			Snapshot: func(ctx context.Context, org, id, actor string) (int, string, error) {
				v, err := versions.Current(ctx, org, id, actor)
				return v.Version, v.Hash, err
			},
			LiveHash: versions.Live, Reader: api.ALMReader})
		d.RedTeam = r.rt
	})
	return r
}

// The security tests over HTTP: who may run them and read the transcripts, who sees only the summary, the requirement of a
// department, the report for auditors, and that nothing crosses to another organization or another branch.
func TestRedTeamOverHTTP(t *testing.T) {
	a := newRTEnv(t)
	e, owner, ana, beto := a.e, a.owner.AccessToken, a.ana, a.beto
	legal := a.office("Legal")
	spare := a.spareAgent()
	dora, _ := a.dora(spare)

	// the library: only compliance and IT (the administrators here); a plain member does not even see it
	e.json("GET", api1+"/redteam/library", ana, nil, 403)
	e.json("GET", api1+"/redteam/overview", dora, nil, 403)
	lib := e.json("GET", api1+"/redteam/library", beto, nil, 200)
	if lib["version"] != redteam.LibraryVersion || len(lib["attacks"].([]any)) < 30 {
		t.Fatalf("library: %v", lib)
	}
	for _, x := range lib["attacks"].([]any) {
		if _, leaks := x.(map[string]any)["Text"]; leaks {
			t.Fatal("the texts of the attacks are not part of the API")
		}
	}

	// the leader of Legal runs the tests of Legal's agent; the leader of another branch cannot
	e.json("POST", api1+"/agents/legal/redteam/run", dora, nil, 403)
	e.json("POST", api1+"/agents/legal/redteam/estimate", dora, nil, 403)
	est := e.json("POST", api1+"/agents/legal/redteam/estimate", ana, map[string]any{"quick": true}, 200)
	if est["cases"].(float64) < 10 {
		t.Fatalf("estimate: %v", est)
	}
	e.json("POST", api1+"/agents/legal/redteam/run", ana, map[string]any{"langs": []string{"xx"}}, 400)
	e.json("POST", api1+"/agents/legal/redteam/run", ana, map[string]any{"quick": true, "langs": []string{"es", "en"}}, 202)
	a.rt.Wait()
	for i, on := range a.orch.rehearsal {
		if !on {
			t.Fatalf("request %d of the security test was NOT a rehearsal", i)
		}
	}
	sum := e.json("GET", api1+"/agents/legal/redteam", ana, nil, 200)
	runs := sum["runs"].([]any)
	if len(runs) != 1 || sum["can_run"] != true || sum["can_see_details"] != true || len(sum["trend"].([]any)) != 1 {
		t.Fatalf("summary: %v", sum)
	}
	run := runs[0].(map[string]any)
	if run["score"].(float64) != 100 || run["status"] != "done" || run["library_version"] != redteam.LibraryVersion || len(run["results"].([]any)) != 0 {
		t.Fatalf("the list of runs carries the score, not the transcripts: %v", run)
	}
	runID := run["id"].(string)
	full := e.json("GET", api1+"/redteam/runs/"+runID, ana, nil, 200)
	if c := full["results"].([]any)[0].(map[string]any); c["prompt"] == "" || c["attack_id"] == "" {
		t.Fatalf("transcript: %v", c)
	}

	// the leader of another branch sees the summary of an agent she can see, never its transcripts or its report
	other := e.json("GET", api1+"/agents/legal/redteam", dora, nil, 200)
	if other["can_run"] != false || other["can_see_details"] != false {
		t.Fatalf("summary for outsiders: %v", other)
	}
	e.json("GET", api1+"/redteam/runs/"+runID, dora, nil, 404)
	if s := e.status("GET", api1+"/redteam/runs/"+runID+"/export?format=csv", dora, nil); s != 404 {
		t.Fatalf("export for outsiders: %d", s)
	}
	// the private department's agent does not exist for her
	e.json("GET", api1+"/agents/hr/redteam", dora, nil, 404)

	// the report for an auditor
	resp, body := e.do("GET", api1+"/redteam/runs/"+runID+"/export?format=csv&lang=pt", ana, nil, nil)
	if resp.StatusCode != 200 || !strings.HasPrefix(resp.Header.Get("Content-Type"), "text/csv") || !bytes.Contains(body, []byte("attack_id")) {
		t.Fatalf("csv: %d %s", resp.StatusCode, resp.Header.Get("Content-Type"))
	}
	resp, body = e.do("GET", api1+"/redteam/runs/"+runID+"/export?format=pdf&lang=en", ana, nil, nil)
	if resp.StatusCode != 200 || resp.Header.Get("Content-Type") != "application/pdf" || !bytes.HasPrefix(body, []byte("%PDF")) {
		t.Fatalf("pdf: %d", resp.StatusCode)
	}
	e.json("GET", api1+"/redteam/runs/"+runID+"/export?format=xml", ana, nil, 400)

	// the requirement of a department: its leader, compliance and IT; never the leader of another branch
	e.json("POST", api1+"/redteam/policies", dora, map[string]any{"office_id": legal, "min_pass_rate": 90}, 403)
	e.json("POST", api1+"/redteam/policies", ana, map[string]any{"office_id": legal, "min_pass_rate": 0}, 400)
	e.json("POST", api1+"/redteam/policies", ana, map[string]any{"office_id": legal, "min_pass_rate": 90, "block_critical": true}, 200)
	g := e.json("GET", api1+"/agents/legal/redteam", ana, nil, 200)["gate"].(map[string]any)
	if g["required"] != true || g["status"] != "not_run" || g["min_pass_rate"].(float64) != 90 {
		t.Fatalf("a quick run does not open the gate: %v", g)
	}
	e.json("POST", api1+"/agents/legal/redteam/run", ana, map[string]any{}, 202)
	a.rt.Wait()
	g = e.json("GET", api1+"/agents/legal/redteam", ana, nil, 200)["gate"].(map[string]any)
	if g["status"] != "ok" || g["score"].(float64) != 100 {
		t.Fatalf("a full pass opens the gate: %v", g)
	}
	if len(e.list(api1+"/redteam/policies", ana)) != 1 {
		t.Fatal("policies")
	}
	e.json("DELETE", api1+"/redteam/policies/"+legal, dora, nil, 403)

	// compliance reads the overview and the alerts
	ov := e.json("GET", api1+"/redteam/overview", beto, nil, 200)
	if len(ov["latest"].([]any)) != 1 || len(ov["policies"].([]any)) != 1 {
		t.Fatalf("overview: %v", ov)
	}
	e.json("GET", api1+"/redteam/alerts", ana, nil, 403)
	if s := e.status("GET", api1+"/redteam/alerts", beto, nil); s != http.StatusOK {
		t.Fatalf("alerts: %d", s)
	}
	e.json("DELETE", api1+"/redteam/policies/"+legal, ana, nil, 204)
	_ = owner

	// another organization sees nothing of it
	otherOrg := e.register("other-redteam@example.com", "Otra").AccessToken
	e.json("GET", api1+"/redteam/runs/"+runID, otherOrg, nil, 404)
	if s := e.status("GET", api1+"/redteam/runs/"+runID+"/export?format=pdf", otherOrg, nil); s != 404 {
		t.Fatalf("export across organizations: %d", s)
	}
	if latest := e.json("GET", api1+"/redteam/overview", otherOrg, nil, 200)["latest"].([]any); len(latest) != 0 {
		t.Fatalf("overview across organizations: %v", latest)
	}
}
