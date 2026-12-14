package postgres

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/mcpserver"
)

// Migration 1630: the switches of the MCP tools per organization (RLS); company and department rules; the strictest wins.
func TestMCPToolRulesStorePg(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &mcpserver.PG{DB: env.Store}
	now := time.Now().UTC()
	put := func(org string, r mcpserver.Rule) {
		t.Helper()
		r.UpdatedAt, r.UpdatedBy = now, "admin"
		if err := st.Put(ctx, org, r); err != nil {
			t.Fatal(err)
		}
	}
	put("org-a", mcpserver.Rule{Scope: mcpserver.ScopeCompany, Tool: "kill_switch", Enabled: true})
	put("org-a", mcpserver.Rule{Scope: mcpserver.ScopeOffice, ScopeID: "finanzas", Tool: "list_agents", Enabled: false})
	put("org-a", mcpserver.Rule{Scope: mcpserver.ScopeOffice, ScopeID: "finanzas", Tool: "list_agents", Enabled: false}) // upsert
	put("org-b", mcpserver.Rule{Scope: mcpserver.ScopeCompany, Tool: "list_agents", Enabled: false})
	a, err := st.List(ctx, "org-a")
	if err != nil || len(a) != 2 {
		t.Fatalf("org-a rules = %v %v", a, err)
	}
	rs := mcpserver.NewRuleset(a)
	if !rs.CompanyOn("kill_switch") || !rs.CompanyOn("list_agents") || rs.Allowed("list_agents", []string{"finanzas", "general"}) || !rs.Allowed("list_agents", []string{"ventas"}) {
		t.Fatal("the rules of org-a do not say what they should")
	}
	// organization B has its own rules and sees nothing of A's
	b, _ := st.List(ctx, "org-b")
	if len(b) != 1 || b[0].Tool != "list_agents" || mcpserver.NewRuleset(b).CompanyOn("list_agents") {
		t.Fatalf("org-b rules = %v", b)
	}
	if err := st.Delete(ctx, "org-b", mcpserver.ScopeOffice, "finanzas", "list_agents"); err != nil { // nothing to delete there
		t.Fatal(err)
	}
	if a2, _ := st.List(ctx, "org-a"); len(a2) != 2 {
		t.Fatal("org-b deleted a rule of org-a")
	}
	if err := st.Delete(ctx, "org-a", mcpserver.ScopeOffice, "finanzas", "list_agents"); err != nil {
		t.Fatal(err)
	}
	if a3, _ := st.List(ctx, "org-a"); len(a3) != 1 {
		t.Fatalf("after delete: %v", a3)
	}
}

// Migration 1631: the codes of the second confirmation: single use, bound, expiring, isolated per organization.
func TestMCPConfirmationsStorePg(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &mcpserver.PGConfirms{DB: env.Store}
	now := time.Now()
	if err := st.Put(ctx, "org-a", "h1", "u|app|kill_switch|x", now.Add(2*time.Minute)); err != nil {
		t.Fatal(err)
	}
	if ok, _ := st.Take(ctx, "org-b", "h1", "u|app|kill_switch|x", now); ok {
		t.Fatal("org-b spent a code of org-a")
	}
	if ok, _ := st.Take(ctx, "org-a", "h1", "u|app|kill_switch|OTHER", now); ok {
		t.Fatal("a code worked for other arguments")
	}
	if ok, _ := st.Take(ctx, "org-a", "h1", "u|app|kill_switch|x", now); !ok {
		t.Fatal("the right person with the right arguments could not use the code")
	}
	_ = st.Put(ctx, "org-a", "h2", "b", now.Add(2*time.Minute))
	if ok, err := st.Take(ctx, "org-a", "h2", "b", now); err != nil || !ok {
		t.Fatalf("first use = %v %v", ok, err)
	}
	if ok, _ := st.Take(ctx, "org-a", "h2", "b", now); ok {
		t.Fatal("a code worked twice")
	}
	_ = st.Put(ctx, "org-a", "h3", "b", now.Add(2*time.Minute))
	if ok, _ := st.Take(ctx, "org-a", "h3", "b", now.Add(3*time.Minute)); ok {
		t.Fatal("an expired code worked")
	}
}
