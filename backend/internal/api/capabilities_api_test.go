package api_test

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/capkits"
	"aiworkforce/backend/internal/offices"
)

type capDir struct{ svc *offices.Service }

func (c capDir) OfficeChain(ctx context.Context, org, office string) ([]capkits.Named, error) {
	m, err := c.svc.Model(ctx, org)
	if err != nil {
		return nil, err
	}
	up := m.Ancestors(office)
	out := []capkits.Named{}
	for i := len(up) - 1; i >= 0; i-- {
		if o, ok := m.Office(up[i]); ok {
			out = append(out, capkits.Named{ID: o.ID, Name: o.Name})
		}
	}
	if o, ok := m.Office(office); ok {
		out = append(out, capkits.Named{ID: o.ID, Name: o.Name})
	}
	return out, nil
}

func (c capDir) AgentOffice(ctx context.Context, org, agent string) (string, error) {
	m, err := c.svc.Model(ctx, org)
	if err != nil {
		return "", err
	}
	return m.Agent(agent).OfficeID, nil
}

// Capabilities: the company, a department and an agent turn skills, tools and connections off; a lock above can never be
// lifted from below, a leader only touches their own department, and an agent's choice is part of its history.
func TestCapabilitiesInheritanceAndLocks(t *testing.T) {
	p := newOfficeApprovals(t, func(o *opts) {
		o.skills = true
		o.deps = func(d *api.Deps) {
			d.Caps = capkits.New(capkits.Config{Store: capkits.NewMemStore(), Directory: capDir{svc: d.Offices}})
		}
	})
	owner := p.owner.AccessToken
	legal, fin := officeIDByName(t, p, "Legal"), officeIDByName(t, p, "Finanzas")
	rule := func(kind, id, mode string) map[string]any { return map[string]any{"kind": kind, "id": id, "mode": mode} }
	state := func(agent, key string) map[string]any {
		for _, x := range p.e.json("GET", api1+"/agents/"+agent+"/capabilities", owner, nil, 200)["items"].([]any) {
			m := x.(map[string]any)
			if m["kind"].(string)+":"+m["id"].(string) == key {
				return m
			}
		}
		t.Fatalf("%s has no %s: %v", agent, key, p.e.json("GET", api1+"/agents/"+agent+"/capabilities", owner, nil, 200))
		return nil
	}

	// the kit of the legal agent is there, everything on
	if st := state("legal", "tool:docs"); st["enabled"] != true {
		t.Fatalf("%v", st)
	}
	// a member cannot set company policy
	p.e.json("PUT", api1+"/capabilities/company", p.ana, rule("tool", "docs", "forbid"), 403)
	// the company forbids a tool for everything below
	p.e.json("PUT", api1+"/capabilities/company", owner, rule("tool", "docs", "forbid"), 200)
	if st := state("legal", "tool:docs"); st["enabled"] != false || st["forbidden"] != true {
		t.Fatalf("the lock did not reach the agent: %v", st)
	}
	// ATTACK: the leader of the department turns it back on, the owner turns it on in the agent
	p.e.json("PUT", api1+"/offices/"+legal+"/capabilities", p.ana, rule("tool", "docs", "on"), 409)
	p.e.json("PUT", api1+"/agents/legal/capabilities", owner, rule("tool", "docs", "on"), 409)
	// a leader only sees and changes their own department
	p.e.json("PUT", api1+"/offices/"+fin+"/capabilities", p.ana, rule("tool", "contract_review", "forbid"), 404)
	p.e.json("PUT", api1+"/offices/"+legal+"/capabilities", p.ana, rule("tool", "contract_review", "forbid"), 200)
	if st := state("legal", "tool:contract_review"); st["enabled"] != false || st["by"] == "" {
		t.Fatalf("%v", st)
	}
	// the agent turns a skill of its kit off: it is part of its history (a draft until promoted)
	kit, _ := capkits.KitFor("legal")
	skill := kit.SkillsForRole("legal")[0]
	p.e.json("PUT", api1+"/agents/legal/capabilities", owner, rule("skill", skill, "off"), 200)
	if st := state("legal", "skill:"+skill); st["enabled"] != false {
		t.Fatalf("%v", st)
	}
	// bulk view of the department
	rows := p.e.json("GET", api1+"/offices/"+legal+"/capabilities/agents", p.ana, nil, 200)["agents"].([]any)
	if len(rows) == 0 || len(rows[0].(map[string]any)["off"].([]any)) < 3 {
		t.Fatalf("%v", rows)
	}
	// the catalog answers with concrete profiles and a class per tool
	cat := p.e.json("GET", api1+"/capabilities/catalog?profession=accounting&lang=es", owner, nil, 200)["entries"].([]any)
	if len(cat) == 0 {
		t.Fatal("empty catalog")
	}
}
