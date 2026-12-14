package api_test

import (
	"bytes"
	"context"
	"encoding/base64"
	"strings"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/capkits"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/connections/mcp"
	longmem "aiworkforce/backend/internal/memory"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/vault"
)

// P7: change several agents at once (POST /agents/bulk) and clone an agent (POST /agents/{id}/clone).
//
// The offices of the fixture: Legal (open, led by ana, a plain member) with the agent legal; Finanzas (open, no
// responsible) with accounting; Privada (private, led by carla) with hr; sales stays in General. beto is an admin
// outside every office. Seed agents work at "important" (rules) and their ceiling is the same.

type bulkEnv struct {
	*officeApprovals
	legal, fin string
	mem        *longmem.Service
}

func newBulkEnv(t *testing.T) *bulkEnv {
	t.Helper()
	b := &bulkEnv{}
	p := newOfficeApprovals(t, func(o *opts) {
		o.v2, o.skills, o.trust = true, true, true
		o.deps = func(d *api.Deps) {
			cs := d.Profiles.Tones
			d.OrgConfig = &application.OrgConfig{Cfg: d.Cfg, Store: cs, Core: d.Store, Orch: d.Orch, Rec: d.Rec, Log: d.Log}
			svc := d.Offices
			d.Permissions = &application.PermissionsService{Store: cs, Agents: d.Store, Rec: d.Rec, OrgID: d.Cfg.OrgID, Log: d.Log,
				SetLevel: d.Trust.ChooseLevel,
				IsTeamLead: func(ctx context.Context, org, user, agent string) bool {
					m, err := svc.Model(ctx, org)
					id := m.Agent(agent).OfficeID
					return err == nil && id != offices.GeneralID && m.IsLead(user, id)
				}}
			withPlans(d) // the agent limit comes from the plan (Free); an organization without a plan has none
			docs := longmem.NewMemStore()
			d.Memory = longmem.New(longmem.Config{Docs: docs, Retriever: &longmem.FTS{Docs: docs}})
			b.mem = d.Memory
			kw, _ := vault.NewEnvKeyWrapper(base64.StdEncoding.EncodeToString(bytes.Repeat([]byte{5}, 32)))
			cn, err := connections.NewService(connections.Config{Store: connections.NewMemStore(), Vault: vault.New(vault.NewMemRepo(), kw),
				AdminCount: func(context.Context, string) int { return 3 }})
			if err != nil {
				t.Fatal(err)
			}
			cn.AgentOffice = func(ctx context.Context, org, agent string) (string, error) {
				m, err := svc.Model(ctx, org)
				if err != nil {
					return "", err
				}
				if id := m.Agent(agent).OfficeID; id != offices.GeneralID {
					return id, nil
				}
				return "", nil
			}
			if mp, err := mcp.New(); err == nil && cn.Providers != nil {
				cn.Providers[connections.MCPProvider] = mp
			}
			d.Conns = cn
			d.Caps = capkits.New(capkits.Config{Store: capkits.NewMemStore(), Directory: capDir{svc: d.Offices}})
		}
	})
	b.officeApprovals = p
	b.legal, b.fin = officeIDByName(t, p, "Legal"), officeIDByName(t, p, "Finanzas")
	return b
}

// bulk calls POST /agents/bulk and answers per agent: "<status>" and per change "<field>[:item]=<status>[/reason]".
func (b *bulkEnv) bulk(token string, ids []string, changes map[string]any, dry any) (map[string][]string, map[string]string) {
	b.e.t.Helper()
	body := map[string]any{"agent_ids": ids, "changes": changes}
	if dry != nil {
		body["dry_run"] = dry
	}
	m := b.e.json("POST", api1+"/agents/bulk", token, body, 200)
	statuses, changesOf := map[string]string{}, map[string][]string{}
	for _, x := range m["agents"].([]any) {
		a := x.(map[string]any)
		id := a["id"].(string)
		statuses[id] = a["status"].(string)
		for _, c := range a["changes"].([]any) {
			cm := c.(map[string]any)
			s := cm["field"].(string)
			if it, _ := cm["item"].(string); it != "" {
				s += ":" + it
			}
			s += "=" + cm["status"].(string)
			if r, _ := cm["reason"].(string); r != "" {
				s += "/" + r
			}
			changesOf[id] = append(changesOf[id], s)
		}
	}
	return changesOf, statuses
}

func (b *bulkEnv) level(agent, token string) string {
	b.e.t.Helper()
	return b.e.json("GET", api1+"/agents/"+agent+"/permissions", token, nil, 200)["level"].(string)
}

func (b *bulkEnv) tone(agent string) string {
	b.e.t.Helper()
	return b.e.json("GET", api1+"/agents/"+agent+"/profile", b.owner.AccessToken, nil, 200)["tone"].(string)
}

func (b *bulkEnv) cap(agent string) float64 {
	b.e.t.Helper()
	caps, err := b.e.store.ListBudgetCaps(context.Background(), b.org)
	if err != nil {
		b.e.t.Fatal(err)
	}
	for _, c := range caps {
		if string(c.Scope) == "agent" && c.ScopeID == agent {
			return c.CapUSD
		}
	}
	return 0
}

func (b *bulkEnv) audits(action string) int {
	b.e.t.Helper()
	m := b.e.json("GET", api1+"/audit?type="+action+"&limit=200", b.owner.AccessToken, nil, 200)
	for _, k := range []string{"items", "entries", "logs"} {
		if l, ok := m[k].([]any); ok {
			return len(l)
		}
	}
	b.e.t.Fatalf("audit answer: %v", m)
	return 0
}

func eq(t *testing.T, what string, got, want any) {
	t.Helper()
	if got != want {
		t.Fatalf("%s = %v, want %v", what, got, want)
	}
}

// The preview changes nothing; applying does; the same call again finds nothing left to change; every applied agent
// leaves one audit entry.
func TestBulkPreviewThenApply(t *testing.T) {
	b := newBulkEnv(t)
	owner := b.owner.AccessToken
	ids := []string{"legal", "accounting", "sales"}
	change := map[string]any{"tone": "mx", "level": "ask_all", "monthly_budget_usd": 40}

	// no dry_run at all is a preview, and so is dry_run=true
	for _, dry := range []any{nil, true} {
		ch, st := b.bulk(owner, ids, change, dry)
		for _, id := range ids {
			eq(t, id+" status", st[id], "change")
			eq(t, id+" changes", strings.Join(ch[id], " "), "tone=change level=change budget=change")
		}
	}
	for _, id := range ids {
		eq(t, id+" level after preview", b.level(id, owner), "important")
		eq(t, id+" tone after preview", b.tone(id), "")
		eq(t, id+" cap after preview", b.cap(id), 0.0)
	}
	eq(t, "audit after preview", b.audits("agent.bulk_changed"), 0)

	_, st := b.bulk(owner, ids, change, false)
	for _, id := range ids {
		eq(t, id+" applied", st[id], "change")
		eq(t, id+" level", b.level(id, owner), "ask_all")
		eq(t, id+" tone", b.tone(id), "mx")
		eq(t, id+" cap", b.cap(id), 40.0)
	}
	eq(t, "one audit entry per agent", b.audits("agent.bulk_changed"), 3)

	ch, st := b.bulk(owner, ids, change, false)
	for _, id := range ids {
		eq(t, id+" again", st[id], "same")
		eq(t, id+" again changes", strings.Join(ch[id], " "), "tone=same level=same budget=same")
	}

	// the same rules as the single-agent route: the specialty's ceiling refuses "alone" in the preview and in the apply
	ch, st = b.bulk(owner, []string{"legal"}, map[string]any{"level": "alone", "tone": "co"}, true)
	eq(t, "preview with a ceiling", strings.Join(ch["legal"], " "), "tone=change level=refused/ceiling")
	eq(t, "preview status", st["legal"], "partial")
	ch, _ = b.bulk(owner, []string{"legal"}, map[string]any{"level": "alone", "tone": "co"}, false)
	eq(t, "apply with a ceiling", strings.Join(ch["legal"], " "), "tone=change level=refused/ceiling")
	eq(t, "level kept", b.level("legal", owner), "ask_all")
	eq(t, "the rest went ahead", b.tone("legal"), "co")
	if c := b.e.status("PUT", api1+"/agents/legal/permissions/level", owner, map[string]string{"level": "alone"}); c != 403 {
		t.Fatalf("the single-agent route says %d, the bulk said ceiling", c)
	}

	// what is invalid is a 400 for the whole call
	for name, body := range map[string]map[string]any{
		"no agents":  {"agent_ids": []string{}, "changes": map[string]any{"tone": "mx"}},
		"no changes": {"agent_ids": []string{"legal"}, "changes": map[string]any{}},
		"bad tone":   {"agent_ids": []string{"legal"}, "changes": map[string]any{"tone": "klingon"}},
		"bad level":  {"agent_ids": []string{"legal"}, "changes": map[string]any{"level": "yolo"}},
		"negative":   {"agent_ids": []string{"legal"}, "changes": map[string]any{"monthly_budget_usd": -1}},
		"no conn id": {"agent_ids": []string{"legal"}, "changes": map[string]any{"connections_add": []map[string]any{{"capabilities": []string{"db.read"}}}}},
	} {
		if c := b.e.status("POST", api1+"/agents/bulk", owner, body); c != 400 {
			t.Fatalf("%s = %d, want 400", name, c)
		}
	}
	if c := b.e.status("POST", api1+"/agents/bulk", "", map[string]any{"agent_ids": []string{"legal"}, "changes": map[string]any{"tone": "mx"}}); c != 401 {
		t.Fatalf("anonymous = %d", c)
	}
}

// Agent by agent: what the person may not manage is refused with a reason, what they cannot see answers "not found",
// and a responsible only lowers the level and the spend.
func TestBulkRefusalsAndLeaderRestrictions(t *testing.T) {
	b := newBulkEnv(t)
	owner, ana := b.owner.AccessToken, b.ana
	// an analyst in Legal: its ceiling is higher than the seed agents', so a responsible could try to raise it
	hired := b.e.json("POST", api1+"/agents/from-template", owner, map[string]any{"template_id": "analyst", "office_id": b.legal}, 201)["agent"].(map[string]any)["id"].(string)
	b.bulk(owner, []string{hired}, map[string]any{"level": "ask_all"}, false)

	// ana leads Legal: her agents change, the rest is refused agent by agent; Privada (a private office she is not in)
	// answers like a missing agent
	ch, st := b.bulk(ana, []string{"legal", hired, "accounting", "sales", "hr", "ghost"}, map[string]any{"tone": "ar"}, false)
	eq(t, "legal", st["legal"], "change")
	eq(t, "hired", st[hired], "change")
	for _, id := range []string{"accounting", "sales"} {
		eq(t, id, strings.Join(ch[id], " "), "all=refused/no_rights")
		eq(t, id+" status", st[id], "refused")
	}
	for _, id := range []string{"hr", "ghost"} {
		eq(t, id, strings.Join(ch[id], " "), "all=refused/not_found")
	}
	eq(t, "legal tone", b.tone("legal"), "ar")
	eq(t, "accounting untouched", b.tone("accounting"), "")
	eq(t, "hr untouched", b.tone("hr"), "")

	// a responsible lowers the level, never raises it
	eq(t, "start", b.level(hired, owner), "ask_all")
	ch, _ = b.bulk(ana, []string{hired}, map[string]any{"level": "important"}, true)
	eq(t, "raise in the preview", strings.Join(ch[hired], " "), "level=refused/lead_raise")
	ch, st = b.bulk(ana, []string{hired}, map[string]any{"level": "important"}, false)
	eq(t, "raise", strings.Join(ch[hired], " "), "level=refused/lead_raise")
	eq(t, "raise status", st[hired], "refused")
	eq(t, "still", b.level(hired, owner), "ask_all")
	ch, _ = b.bulk(ana, []string{hired}, map[string]any{"level": "suggest"}, false)
	eq(t, "lower", strings.Join(ch[hired], " "), "level=change")
	eq(t, "lowered", b.level(hired, owner), "suggest")
	// the direction raises it
	ch, _ = b.bulk(owner, []string{hired}, map[string]any{"level": "important"}, false)
	eq(t, "the direction raises", strings.Join(ch[hired], " "), "level=change")
	eq(t, "raised", b.level(hired, owner), "important")
	// the same rule on the single route would also say no to a plain employee
	if c := b.e.status("PUT", api1+"/agents/accounting/permissions/level", ana, map[string]string{"level": "ask_all"}); c != 403 {
		t.Fatalf("ana changes the level of another department's agent = %d", c)
	}

	// spend: from nothing to something is lowering; more, or no cap at all, is raising
	ch, _ = b.bulk(ana, []string{"legal"}, map[string]any{"monthly_budget_usd": 50}, false)
	eq(t, "first cap", strings.Join(ch["legal"], " "), "budget=change")
	for _, usd := range []float64{80, 0} {
		ch, _ = b.bulk(ana, []string{"legal"}, map[string]any{"monthly_budget_usd": usd}, false)
		eq(t, "raise spend", strings.Join(ch["legal"], " "), "budget=refused/lead_raise")
		eq(t, "cap kept", b.cap("legal"), 50.0)
	}
	ch, _ = b.bulk(ana, []string{"legal"}, map[string]any{"monthly_budget_usd": 20}, false)
	eq(t, "lower spend", strings.Join(ch["legal"], " "), "budget=change")
	eq(t, "lowered", b.cap("legal"), 20.0)
	b.bulk(owner, []string{"legal"}, map[string]any{"monthly_budget_usd": 0}, false)
	eq(t, "the direction removes the cap", b.cap("legal"), 0.0)

	// a plain employee who leads nothing, and the beto admin outside the office (an admin is the direction)
	plain := b.e.member(b.owner, "plain-bulk@example.com", "member")
	ch, _ = b.bulk(plain, []string{"legal"}, map[string]any{"tone": "cl"}, false)
	eq(t, "an employee", strings.Join(ch["legal"], " "), "all=refused/no_rights")
	ch, _ = b.bulk(b.beto, []string{"legal", "accounting"}, map[string]any{"tone": "cl"}, false)
	eq(t, "beto legal", strings.Join(ch["legal"], " "), "tone=change")
	// a viewer reads but changes nothing
	viewer := b.e.member(b.owner, "viewer-bulk@example.com", "viewer")
	ch, _ = b.bulk(viewer, []string{"legal"}, map[string]any{"tone": "cl"}, false)
	eq(t, "a viewer", strings.Join(ch["legal"], " "), "all=refused/no_rights")
	// the private office's agent is not even named to someone outside: carla's own office works for carla
	ch, _ = b.bulk(b.carla, []string{"hr"}, map[string]any{"tone": "mx"}, false)
	eq(t, "carla in her office", strings.Join(ch["hr"], " "), "tone=change")
	ch, _ = b.bulk(owner, []string{"hr"}, map[string]any{"tone": "co"}, false)
	// the direction manages the configuration of a private department's agents (structure), though it is not in it
	eq(t, "the owner is not in Privada", strings.Join(ch["hr"], " "), "tone=change")
}

func (b *bulkEnv) starterSkills(token string) []string {
	b.e.t.Helper()
	var out []string
	for _, s := range b.e.list(api1+"/skills", token) {
		if s["status"] == "active" && (s["office_id"] == nil || s["office_id"] == "") {
			out = append(out, s["id"].(string))
		}
	}
	return out
}

func TestBulkSkills(t *testing.T) {
	b := newBulkEnv(t)
	owner := b.owner.AccessToken
	starters := b.starterSkills(owner)
	if len(starters) < 2 {
		t.Fatalf("starter skills: %v", starters)
	}
	// one that the agent has by itself and one it does not
	have := map[string]string{}
	for _, s := range b.e.list(api1+"/agents/legal/skills", owner) {
		have[s["id"].(string)] = s["via"].(string)
	}
	var free, inherited string
	for _, id := range starters {
		if _, ok := have[id]; !ok && free == "" {
			free = id
		}
		if have[id] == "role" && inherited == "" {
			inherited = id
		}
	}
	if free == "" {
		t.Fatalf("no free starter skill for legal: %v %v", starters, have)
	}

	ch, _ := b.bulk(owner, []string{"legal", "sales"}, map[string]any{"skills_add": []string{free, "no-such-skill"}}, true)
	eq(t, "preview", strings.Join(ch["legal"], " "), "skill_add:"+free+"=change skill_add:no-such-skill=refused/unknown_item")
	for _, s := range b.e.list(api1+"/agents/legal/skills", owner) {
		if s["id"] == free {
			t.Fatal("the preview assigned the skill")
		}
	}
	b.bulk(owner, []string{"legal", "sales"}, map[string]any{"skills_add": []string{free}}, false)
	for _, id := range []string{"legal", "sales"} {
		found := false
		for _, s := range b.e.list(api1+"/agents/"+id+"/skills", owner) {
			found = found || s["id"] == free && s["via"] == "agent"
		}
		if !found {
			t.Fatalf("%s did not get the skill", id)
		}
	}
	ch, _ = b.bulk(owner, []string{"legal"}, map[string]any{"skills_add": []string{free}}, false)
	eq(t, "again", strings.Join(ch["legal"], " "), "skill_add:"+free+"=same")

	// a responsible adds skills to their own agents only
	ch, _ = b.bulk(b.ana, []string{"legal", "sales"}, map[string]any{"skills_remove": []string{free}}, false)
	eq(t, "ana removes from hers", strings.Join(ch["legal"], " "), "skill_remove:"+free+"=change")
	eq(t, "ana on sales", strings.Join(ch["sales"], " "), "all=refused/no_rights")
	ch, _ = b.bulk(owner, []string{"legal"}, map[string]any{"skills_remove": []string{free}}, false)
	eq(t, "already gone", strings.Join(ch["legal"], " "), "skill_remove:"+free+"=same")
	if inherited != "" { // what the specialty gives is not taken away here
		ch, _ = b.bulk(owner, []string{"legal"}, map[string]any{"skills_remove": []string{inherited}}, false)
		eq(t, "inherited", strings.Join(ch["legal"], " "), "skill_remove:"+inherited+"=refused/inherited")
	}
}

func (b *bulkEnv) newConn(token, label, office string) string {
	b.e.t.Helper()
	body := map[string]any{"provider": connections.DatabaseProvider, "label": label, "mode": "simulated",
		"database": map[string]any{"host": "db.example.test", "user": "reader"}}
	if office != "" {
		body["office_id"] = office
	}
	return b.e.json("POST", api1+"/connections", token, body, 201)["id"].(string)
}

func (b *bulkEnv) grants(agent, token string) []string {
	b.e.t.Helper()
	var out []string
	for _, x := range b.e.list(api1+"/agents/"+agent+"/connections", token) {
		out = append(out, x["connection"].(map[string]any)["id"].(string))
	}
	return out
}

func TestBulkConnectionGrants(t *testing.T) {
	b := newBulkEnv(t)
	owner := b.owner.AccessToken
	shared := b.newConn(owner, "Base común", "")
	own := b.newConn(b.ana, "Base de Legal", b.legal)

	// the direction grants a company connection to agents of two departments; the preview does nothing
	ch, _ := b.bulk(owner, []string{"legal", "accounting"}, map[string]any{"connections_add": []map[string]any{{"connection_id": shared}}}, true)
	eq(t, "preview", strings.Join(ch["legal"], " "), "connection_add:"+shared+"=change")
	if g := b.grants("legal", owner); len(g) != 0 {
		t.Fatalf("the preview granted: %v", g)
	}
	b.bulk(owner, []string{"legal", "accounting"}, map[string]any{"connections_add": []map[string]any{{"connection_id": shared, "capabilities": []string{"db.read"}}}}, false)
	for _, id := range []string{"legal", "accounting"} {
		if g := b.grants(id, owner); len(g) != 1 || g[0] != shared {
			t.Fatalf("%s grants = %v", id, g)
		}
	}
	ch, _ = b.bulk(owner, []string{"legal"}, map[string]any{"connections_add": []map[string]any{{"connection_id": shared, "capabilities": []string{"db.read"}}}}, false)
	eq(t, "again", strings.Join(ch["legal"], " "), "connection_add:"+shared+"=same")

	// a connection of Legal goes to Legal's agents only; one of another department is refused for that agent
	ch, _ = b.bulk(owner, []string{"legal", "accounting"}, map[string]any{"connections_add": []map[string]any{{"connection_id": own}}}, false)
	eq(t, "own connection to its office", strings.Join(ch["legal"], " "), "connection_add:"+own+"=change")
	eq(t, "own connection to another office", strings.Join(ch["accounting"], " "), "connection_add:"+own+"=refused/other_department")
	if g := b.grants("accounting", owner); len(g) != 1 {
		t.Fatalf("accounting grants = %v", g)
	}
	// an unknown connection
	ch, _ = b.bulk(owner, []string{"legal"}, map[string]any{"connections_add": []map[string]any{{"connection_id": "nope"}}}, true)
	eq(t, "unknown", strings.Join(ch["legal"], " "), "connection_add:nope=refused/unknown_item")

	// the responsible of Legal: her own connection yes, the company's no (that is the direction's)
	ch, _ = b.bulk(b.ana, []string{"legal"}, map[string]any{"connections_remove": []string{own}}, false)
	eq(t, "ana removes her grant", strings.Join(ch["legal"], " "), "connection_remove:"+own+"=change")
	ch, _ = b.bulk(b.ana, []string{"legal"}, map[string]any{"connections_remove": []string{shared}}, false)
	eq(t, "ana on the company's", strings.Join(ch["legal"], " "), "connection_remove:"+shared+"=refused/no_rights")
	ch, _ = b.bulk(b.ana, []string{"legal"}, map[string]any{"connections_add": []map[string]any{{"connection_id": own}}}, false)
	eq(t, "ana grants hers", strings.Join(ch["legal"], " "), "connection_add:"+own+"=change")

	// remove: change, then nothing left
	ch, _ = b.bulk(owner, []string{"legal", "accounting"}, map[string]any{"connections_remove": []string{shared}}, false)
	eq(t, "remove", strings.Join(ch["accounting"], " "), "connection_remove:"+shared+"=change")
	ch, _ = b.bulk(owner, []string{"legal", "accounting"}, map[string]any{"connections_remove": []string{shared}}, false)
	eq(t, "removed again", strings.Join(ch["accounting"], " "), "connection_remove:"+shared+"=same")
	if g := b.grants("accounting", owner); len(g) != 0 {
		t.Fatalf("accounting grants = %v", g)
	}
}

func (b *bulkEnv) clone(token, id string, body map[string]any, want int) map[string]any {
	b.e.t.Helper()
	return b.e.json("POST", api1+"/agents/"+id+"/clone", token, body, want)
}

func TestCloneAgent(t *testing.T) {
	b := newBulkEnv(t)
	owner := b.owner.AccessToken
	e := b.e
	shared := b.newConn(owner, "Base común", "")
	skill := b.starterSkills(owner)[0]

	// the original: its own tone, level, spend, instructions, a skill, a grant, and memory it keeps to itself
	b.bulk(owner, []string{"legal"}, map[string]any{"tone": "mx", "level": "ask_all", "monthly_budget_usd": 30,
		"skills_add": []string{skill}, "connections_add": []map[string]any{{"connection_id": shared}}}, false)
	e.json("PUT", api1+"/agents/legal/profile", owner, map[string]any{"instructions": "Responde siempre con la cláusula citada.", "creativity": "low", "skills": []string{"contratos"}, "tone": "mx"}, 200)
	if err := b.mem.RememberNote(context.Background(), b.org, "legal", "El cliente Aguirre prefiere correo."); err != nil {
		t.Fatal(err)
	}
	if got := e.list(api1+"/agents/legal/memory", owner); len(got) == 0 {
		t.Fatalf("the original has no memory: %v", got)
	}

	got := b.clone(owner, "legal", map[string]any{"name": "Elena Segunda"}, 201)
	a := got["agent"].(map[string]any)
	id := a["id"].(string)
	if id == "legal" || a["name"] != "Elena Segunda" || a["role"] != "legal" || got["cloned_from"] != "legal" {
		t.Fatalf("clone: %v", got)
	}
	if sk := got["skipped"].([]any); len(sk) != 0 {
		t.Fatalf("skipped: %v", sk)
	}
	eq(t, "level", b.level(id, owner), "ask_all")
	eq(t, "tone", b.tone(id), "mx")
	eq(t, "cap", b.cap(id), 30.0)
	prof := e.json("GET", api1+"/agents/"+id+"/profile", owner, nil, 200)
	eq(t, "instructions", prof["instructions"], "Responde siempre con la cláusula citada.")
	eq(t, "creativity", prof["creativity"], "low")
	if g := b.grants(id, owner); len(g) != 1 || g[0] != shared {
		t.Fatalf("grants = %v", g)
	}
	found := false
	for _, s := range e.list(api1+"/agents/"+id+"/skills", owner) {
		found = found || s["id"] == skill && s["via"] == "agent"
	}
	if !found {
		t.Fatal("the clone lacks the skill")
	}
	// it is its own agent: no memory, no conversations, and the original is untouched
	if m := e.list(api1+"/agents/"+id+"/memory", owner); len(m) != 0 {
		t.Fatalf("the clone remembers: %v", m)
	}
	eq(t, "original level", b.level("legal", owner), "ask_all")
	if b.audits("agent.cloned") != 1 {
		t.Fatal("the clone is not audited")
	}
	// no name: one of the specialty's own
	other := b.clone(owner, "legal", nil, 201)["agent"].(map[string]any)
	if other["name"] == "" || other["name"] == "Elena Segunda" || other["name"] == a["name"] {
		t.Fatalf("auto name: %v", other["name"])
	}

	// a clone of an agent of a private department by the direction is allowed (structure: no memory, no files are
	// copied); of an unknown one a 404
	b.clone(owner, "hr", nil, 201)
	b.clone(owner, "ghost", nil, 404)
	// a viewer and a plain employee do not clone; neither does a responsible while hiring is not delegated
	viewer := e.member(b.owner, "viewer-clone@example.com", "viewer")
	b.clone(viewer, "legal", nil, 403)
	b.clone(b.ana, "legal", nil, 403)
	e.json("PUT", api1+"/org/delegation", owner, map[string]any{"leads_invite": false, "leads_hire": true}, 200)
	mine := b.clone(b.ana, "legal", nil, 201)
	eq(t, "the responsible's clone stays in her department", e.json("GET", api1+"/agents/"+mine["agent"].(map[string]any)["id"].(string)+"/access", owner, nil, 200)["office_id"], b.legal)
	b.clone(b.ana, "legal", map[string]any{"office_id": b.fin}, 403)
	b.clone(b.ana, "accounting", nil, 403) // another department's agent: hiring there is not hers
	// the direction may clone into another department
	moved := b.clone(owner, "legal", map[string]any{"office_id": b.fin}, 201)
	eq(t, "moved", e.json("GET", api1+"/agents/"+moved["agent"].(map[string]any)["id"].(string)+"/access", owner, nil, 200)["office_id"], b.fin)
	if sk := moved["skipped"].([]any); len(sk) != 0 {
		t.Fatalf("a company skill and a company connection travel to another department: %v", sk)
	}

	// the office limit
	n := 0
	for ; n < 40; n++ {
		if c := e.status("POST", api1+"/agents/legal/clone", owner, nil); c != 201 {
			eq(t, "limit answer", c, 409)
			break
		}
	}
	if n == 0 || n >= 40 {
		t.Fatalf("the limit never came: %d", n)
	}
}
