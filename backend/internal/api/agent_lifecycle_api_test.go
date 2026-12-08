package api_test

import (
	"context"
	"errors"
	"slices"
	"testing"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/legalhold"
	longmem "aiworkforce/backend/internal/memory"
)

// Retiring and rehiring an agent (P8): who may, the three decisions (memory, files, pending work), that a retired agent
// disappears and is given no work, and that the rehire brings it back.
func TestAgentRetireAndRehire(t *testing.T) {
	docs := longmem.NewMemStore()
	var mem *longmem.Service
	p := &posEnv{}
	p.officeApprovals = newOfficeApprovals(t, func(o *opts) {
		o.v2 = true // the audit recorder
		o.deps = func(d *api.Deps) {
			withPositions(d)
			d.Memory = longmem.New(longmem.Config{Docs: docs, Retriever: &longmem.FTS{Docs: docs}})
			mem = d.Memory
		}
	})
	e, tok := p.e, p.owner.AccessToken
	legal := p.office("Legal")
	eva := e.member(p.owner, "eva-rt@example.com", auth.RoleMember)
	ctx := application.WithOrg(context.Background(), p.org)

	hire := func(office string) string {
		out := e.json("POST", api1+"/agents/from-template", tok, map[string]any{"template_id": "data_analyst", "office_id": office}, 201)
		return out["agent"].(map[string]any)["id"].(string)
	}
	note := func(id, agent, text string) {
		t.Helper()
		now := time.Now().UTC()
		if err := docs.Upsert(ctx, p.org, longmem.Doc{ID: "n-" + id, Kind: longmem.KindNote, Ref: "memory:" + id + ".1", Title: text, Body: text,
			AgentID: agent, Scope: longmem.ScopeAgent, CreatedAt: now, UpdatedAt: now}); err != nil {
			t.Fatal(err)
		}
	}
	notesOf := func(agent string) int {
		ds, _ := docs.List(ctx, p.org, agent, 50)
		n := 0
		for _, d := range ds {
			if d.Kind == longmem.KindNote {
				n++
			}
		}
		return n
	}
	task := func(id, agent string, st domain.TaskStatus) {
		t.Helper()
		if err := e.store.CreateTask(ctx, p.org, domain.Task{ID: id, RequestID: "r-" + id, Title: "trabajo " + id, AgentID: agent, Status: st,
			DependsOn: []string{}, CreatedAt: time.Now().UTC()}); err != nil {
			t.Fatal(err)
		}
	}
	taskOf := func(id string) domain.Task {
		t.Helper()
		got, err := e.store.GetTask(ctx, p.org, id)
		if err != nil {
			t.Fatal(err)
		}
		return got
	}
	inList := func(token, agent string) bool { return slices.Contains(e.agentIDs(token), agent) }
	retire := func(token, agent string, body map[string]any, want int) map[string]any {
		t.Helper()
		return e.json("POST", api1+"/agents/"+agent+"/retire", token, body, want)
	}
	retiredIDs := func(token string) []string {
		out := []string{}
		for _, x := range e.json("GET", api1+"/agents/retired", token, nil, 200)["agents"].([]any) {
			out = append(out, x.(map[string]any)["id"].(string))
		}
		return out
	}

	a1 := hire(legal)
	acc := "accounting" // Finanzas
	note("old", "legal", "el cliente prefiere correos cortos")
	note("new", a1, "nota de la nueva")
	task("t-pending", "legal", domain.TaskPending)
	task("t-running", "legal", domain.TaskRunning)
	if !inList(tok, "legal") {
		t.Fatal("legal is not listed before")
	}
	used := func() int { return len(e.agentIDs(tok)) } // what the plan counts (plan.go uses the same list)
	before := used()

	// who may: the direction and the leader of the agent's department; nobody else
	retire(eva, "legal", map[string]any{}, 403)
	retire(p.ana, acc, map[string]any{}, 403) // she leads Legal, not Finanzas
	retire(tok, "hr", map[string]any{"memory": map[string]any{"choice": "bogus"}}, 400)
	e.json("GET", api1+"/agents/hr/retire-preview", eva, nil, 404) // a private department: not even found
	retire(eva, "hr", map[string]any{}, 404)

	// the dialog: open tasks and who can take the memory and the work (only agents of the same department)
	pv := e.json("GET", api1+"/agents/legal/retire-preview", p.ana, nil, 200)
	if pv["open_tasks"].(float64) != 2 || pv["office_id"] != legal {
		t.Fatalf("preview = %v", pv)
	}
	if got := pv["candidates"].([]any); len(got) != 1 || got[0].(map[string]any)["id"] != a1 {
		t.Fatalf("candidates = %v", got)
	}
	// the decisions are checked
	retire(p.ana, "legal", map[string]any{"memory": map[string]any{"choice": "handover"}}, 400)                // to whom?
	retire(p.ana, "legal", map[string]any{"memory": map[string]any{"choice": "handover", "to": acc}}, 400)     // another department
	retire(p.ana, "legal", map[string]any{"tasks": map[string]any{"choice": "reassign", "to": "legal"}}, 400)  // itself
	retire(p.ana, "legal", map[string]any{"tasks": map[string]any{"choice": "reassign", "to": "nobody"}}, 400) // unknown
	if !inList(tok, "legal") || notesOf("legal") != 1 || taskOf("t-pending").AgentID != "legal" {
		t.Fatal("a refused retirement changed something")
	}

	// the leader retires it: its notes pass to a1, its pending work too (a running task cannot move: it is cancelled)
	out := retire(p.ana, "legal", map[string]any{"note": "ya no hace falta",
		"memory": map[string]any{"choice": "handover", "to": a1}, "tasks": map[string]any{"choice": "reassign", "to": a1}}, 200)
	if out["memory"] != "handover" || out["tasks_moved"].(float64) != 1 || out["tasks_cancelled"].(float64) != 1 || out["memory_skipped"] != false {
		t.Fatalf("retired = %v", out)
	}
	if notesOf("legal") != 0 || notesOf(a1) != 2 {
		t.Fatalf("notes: legal %d, a1 %d", notesOf("legal"), notesOf(a1))
	}
	if got := taskOf("t-pending"); got.AgentID != a1 || got.Status != domain.TaskPending {
		t.Fatalf("pending task = %+v", got)
	}
	if got := taskOf("t-running"); got.Status != domain.TaskBlocked {
		t.Fatalf("running task = %+v", got)
	}

	// it disappears: lists, detail, chat, the plan's count
	for _, token := range []string{tok, p.ana} {
		if inList(token, "legal") {
			t.Fatalf("a retired agent is still listed to %s", token[:6])
		}
	}
	e.json("GET", api1+"/agents/legal", tok, nil, 404)
	e.json("POST", api1+"/messages", tok, map[string]any{"conversation": "agent:legal", "text": "hola"}, 409) // no work for it
	if after := used(); after != before-1 {
		t.Fatalf("agents counted %v -> %v, want one less", before, after)
	}
	if got := retiredIDs(p.ana); !slices.Equal(got, []string{"legal"}) {
		t.Fatalf("Dados de baja (leader) = %v", got)
	}
	if got := retiredIDs(eva); len(got) != 0 {
		t.Fatalf("a member sees the retired list: %v", got)
	}
	if got := retiredIDs(tok); !slices.Equal(got, []string{"legal"}) {
		t.Fatalf("Dados de baja (direction) = %v", got)
	}
	retire(tok, "legal", map[string]any{}, 404) // already retired

	// rehire: it comes back, nobody else may
	e.json("POST", api1+"/agents/legal/rehire", eva, nil, 403)
	e.json("POST", api1+"/agents/legal/rehire", p.ana, nil, 200)
	if !inList(tok, "legal") || len(retiredIDs(tok)) != 0 {
		t.Fatal("rehire did not bring it back")
	}
	e.json("POST", api1+"/agents/legal/rehire", p.ana, nil, 404) // not retired

	// archived memory comes back with it; deleted memory does not
	note("old2", "legal", "otra nota")
	retire(p.ana, "legal", map[string]any{"memory": map[string]any{"choice": "archive"}}, 200)
	if notesOf("legal") != 1 {
		t.Fatalf("archive changed the notes: %d", notesOf("legal"))
	}
	if r := e.json("POST", api1+"/agents/legal/rehire", p.ana, nil, 200); r["memory_kept"] != true || notesOf("legal") != 1 {
		t.Fatalf("rehire = %v, notes %d", r, notesOf("legal"))
	}
	retire(p.ana, "legal", map[string]any{"memory": map[string]any{"choice": "delete"}, "tasks": map[string]any{"choice": "cancel"}}, 200)
	if notesOf("legal") != 0 {
		t.Fatalf("delete left %d notes", notesOf("legal"))
	}
	if r := e.json("POST", api1+"/agents/legal/rehire", p.ana, nil, 200); r["memory_kept"] != false {
		t.Fatalf("rehire after delete = %v", r)
	}

	// a legal hold covers the agent: deleting its memory is skipped, it is archived instead and the answer says so
	note("held", "legal", "nota bajo conservación legal")
	holds := &legalhold.Service{Store: legalhold.NewMemoryStore()}
	mem.SetLegalHolds(holds)
	if _, err := holds.Open(ctx, p.org, "owner", legalhold.OpenInput{Scope: legalhold.ScopePerson, Target: "legal", Reason: "investigación"}); err != nil {
		t.Fatal(err)
	}
	if out := retire(p.ana, "legal", map[string]any{"memory": map[string]any{"choice": "delete"}}, 200); out["memory_skipped"] != true || out["memory"] != "archive" {
		t.Fatalf("retired under a hold = %v", out)
	}
	if notesOf("legal") != 1 {
		t.Fatalf("a held memory was deleted: %d notes", notesOf("legal"))
	}
	if _, err := mem.ForgetNotes(ctx, p.org, "legal", "ana"); !errors.Is(err, legalhold.ErrHeld) {
		t.Fatalf("ForgetNotes under a hold = %v", err)
	}
	e.json("POST", api1+"/agents/legal/rehire", p.ana, nil, 200)

	// its position: freed on retirement, given back on rehire
	pos := e.json("POST", api1+"/offices/"+legal+"/positions", p.ana, map[string]any{"name": "Analista de Legal", "template": "assistant"}, 201)["id"].(string)
	e.json("PUT", api1+"/agents/"+a1+"/position", p.ana, map[string]any{"position_id": pos}, 200)
	retire(p.ana, a1, map[string]any{}, 200)
	e.json("GET", api1+"/agents/"+a1+"/position", p.ana, nil, 404)
	if r := e.json("POST", api1+"/agents/"+a1+"/rehire", p.ana, nil, 200); r["position_back"] != true {
		t.Fatalf("rehire = %v", r)
	}
	if got := e.json("GET", api1+"/agents/"+a1+"/position", p.ana, nil, 200); got["position"] == nil {
		t.Fatalf("position after rehire = %v", got)
	}

	// the audit trail has it
	audits := e.json("GET", api1+"/audit?limit=200", tok, nil, 200)
	seen := map[string]bool{}
	for _, it := range audits["items"].([]any) {
		seen[it.(map[string]any)["action"].(string)] = true
	}
	for _, want := range []string{"agent.retired", "agent.rehired"} {
		if !seen[want] {
			t.Fatalf("audit lacks %s: %v", want, seen)
		}
	}

	// hiring the same specialty after a retirement gets a new id: the retired agent keeps its own (found in production:
	// «agent data_analyst_2 already exists»)
	x := hire(legal)
	retire(tok, x, map[string]any{"memory": map[string]any{"choice": "archive"}, "tasks": map[string]any{"choice": "cancel"}}, 200)
	y := hire(legal)
	if y == x {
		t.Fatalf("the new hire reused the retired agent's id %s", x)
	}
	if !slices.Contains(retiredIDs(tok), x) {
		t.Fatalf("the retired agent %s is no longer retired: %v", x, retiredIDs(tok))
	}
}

// The spy hides the optional interfaces of the store; retiring needs this one.
func (s *orgSpy) RetireAgent(ctx context.Context, org string, r application.Retirement) error {
	return s.Store.(application.AgentRetirer).RetireAgent(ctx, org, r)
}
func (s *orgSpy) ReinstateAgent(ctx context.Context, org, id string) error {
	return s.Store.(application.AgentRetirer).ReinstateAgent(ctx, org, id)
}
func (s *orgSpy) ListRetiredAgents(ctx context.Context, org string) ([]application.RetiredAgent, error) {
	return s.Store.(application.AgentRetirer).ListRetiredAgents(ctx, org)
}
func (s *orgSpy) GetRetiredAgent(ctx context.Context, org, id string) (application.RetiredAgent, error) {
	return s.Store.(application.AgentRetirer).GetRetiredAgent(ctx, org, id)
}
