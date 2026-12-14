package postgres

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/capkits"
)

func TestCapabilityRulesPostgres(t *testing.T) {
	env := testStore(t)
	st := env.Store.Capabilities()
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	now := time.Now().UTC().Truncate(time.Microsecond)
	tool := capkits.Ref{Kind: capkits.KindTool, ID: "email"}

	if err := st.Put(ctx, "org-a", capkits.Stored{Scope: capkits.ScopeCompany, Rule: capkits.Rule{Ref: tool, Mode: capkits.ModeForbid, Reason: "no email"}, By: "u1", At: now}); err != nil {
		t.Fatal(err)
	}
	// the same item again updates it
	if err := st.Put(ctx, "org-a", capkits.Stored{Scope: capkits.ScopeCompany, Rule: capkits.Rule{Ref: tool, Mode: capkits.ModeOff}, By: "u2", At: now}); err != nil {
		t.Fatal(err)
	}
	got, err := st.ListScope(ctx, "org-a", capkits.ScopeCompany)
	if err != nil || len(got) != 1 || got[0].Rule.Mode != capkits.ModeOff || got[0].By != "u2" {
		t.Fatalf("%+v %v", got, err)
	}
	// another organization sees nothing (Row-Level Security)
	if other, _ := st.ListAll(ctx, "org-b"); len(other) != 0 {
		t.Fatalf("org-b sees org-a rules: %+v", other)
	}
	// a mode that does not exist is refused by the database
	if err := st.Put(ctx, "org-a", capkits.Stored{Scope: "agent:x", Rule: capkits.Rule{Ref: tool, Mode: "bogus"}}); err == nil {
		t.Fatal("an unknown mode was stored")
	}
	if err := st.Delete(ctx, "org-a", capkits.ScopeCompany, tool); err != nil {
		t.Fatal(err)
	}
	if all, _ := st.ListAll(ctx, "org-a"); len(all) != 0 {
		t.Fatalf("not deleted: %+v", all)
	}
}
