package postgres

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/mcpserver"
)

// Migration 1660: the tier ceiling of each department, isolated per organization.
func TestDeptTierCapsStorePg(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := env.Store
	if err := st.PutDeptTierCap(ctx, "org-a", "fin", "standard", "ti"); err != nil {
		t.Fatal(err)
	}
	if err := st.PutDeptTierCap(ctx, "org-a", "fin", "small", "ti"); err != nil { // replaces
		t.Fatal(err)
	}
	if err := st.PutDeptTierCap(ctx, "org-b", "fin", "large", "ti"); err != nil {
		t.Fatal(err)
	}
	a, err := st.ListDeptTierCaps(ctx, "org-a")
	if err != nil || len(a) != 1 || a["fin"] != "small" {
		t.Fatalf("org-a = %v %v", a, err)
	}
	if b, _ := st.ListDeptTierCaps(ctx, "org-b"); len(b) != 1 || b["fin"] != "large" {
		t.Fatalf("org-b = %v", b)
	}
	if err := st.PutDeptTierCap(ctx, "org-a", "x", "huge", "ti"); err == nil {
		t.Fatal("an invalid tier was stored")
	}
	if err := st.DeleteDeptTierCap(ctx, "org-a", "fin"); err != nil {
		t.Fatal(err)
	}
	if a, _ := st.ListDeptTierCaps(ctx, "org-a"); len(a) != 0 {
		t.Fatalf("after delete: %v", a)
	}
	if b, _ := st.ListDeptTierCaps(ctx, "org-b"); len(b) != 1 {
		t.Fatal("deleting in org-a touched org-b")
	}
}

// Migration 1661: the confirmations on screen: only the person decides, once, before they expire; isolated per organization.
func TestMCPPendingStorePg(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &mcpserver.PGPending{DB: env.Store}
	now := time.Now().UTC().Truncate(time.Millisecond)
	mk := func(id, user, hash, binding string) mcpserver.Pending {
		return mcpserver.Pending{ID: id, Org: "org-a", UserID: user, AppID: "app", AppName: "Claude Desktop", Tool: "stop_department", OfficeID: "ventas",
			Args: map[string]any{"office_id": "ventas", "reason": "x"}, Scopes: []string{"mcp:write"}, AppOffices: []string{}, RPM: 60,
			TokenHash: hash, Binding: binding, Status: mcpserver.PendingOpen, CreatedAt: now, ExpiresAt: now.Add(10 * time.Minute)}
	}
	if err := st.Create(ctx, mk("p1", "u1", "h1", "b1")); err != nil {
		t.Fatal(err)
	}
	got, ok, err := st.Get(ctx, "org-a", "p1")
	if err != nil || !ok || got.Args["office_id"] != "ventas" || got.Scopes[0] != "mcp:write" || got.RPM != 60 || got.AppName != "Claude Desktop" {
		t.Fatalf("round trip = %+v %v %v", got, ok, err)
	}
	if _, ok, _ := st.Get(ctx, "org-b", "p1"); ok {
		t.Fatal("org-b read a confirmation of org-a")
	}
	if l, _ := st.ListMine(ctx, "org-a", "u2", now); len(l) != 0 {
		t.Fatal("another person lists it")
	}
	if l, _ := st.ListMine(ctx, "org-a", "u1", now); len(l) != 1 {
		t.Fatalf("the person does not list it: %v", l)
	}
	if l, _ := st.ListMine(ctx, "org-a", "u1", now.Add(11*time.Minute)); len(l) != 0 {
		t.Fatal("an expired one is listed")
	}
	// the decision: only the person, only once, only before it expires
	if _, won, _ := st.Decide(ctx, "org-a", "p1", "u2", mcpserver.PendingConfirmed, now); won {
		t.Fatal("another person decided it")
	}
	if _, won, _ := st.Decide(ctx, "org-b", "p1", "u1", mcpserver.PendingConfirmed, now); won {
		t.Fatal("another organization decided it")
	}
	if _, won, _ := st.Decide(ctx, "org-a", "p1", "u1", mcpserver.PendingConfirmed, now.Add(11*time.Minute)); won {
		t.Fatal("an expired one was decided")
	}
	if _, won, err := st.Decide(ctx, "org-a", "p1", "u1", mcpserver.PendingConfirmed, now); err != nil || !won {
		t.Fatalf("the person could not decide: %v %v", won, err)
	}
	if _, won, _ := st.Decide(ctx, "org-a", "p1", "u1", mcpserver.PendingRejected, now); won {
		t.Fatal("it was decided twice")
	}
	// the repeat of the client with the code: first wins; a code with no confirmation (issued before the screen existed) passes
	if err := st.Create(ctx, mk("p2", "u1", "h2", "b2")); err != nil {
		t.Fatal(err)
	}
	if ok, _ := st.Claim(ctx, "org-a", "h2", now); !ok {
		t.Fatal("the code of an open confirmation was refused")
	}
	if ok, _ := st.Claim(ctx, "org-a", "h2", now); ok {
		t.Fatal("the code was claimed twice")
	}
	if ok, _ := st.Claim(ctx, "org-a", "h-legacy", now); !ok {
		t.Fatal("a code with no confirmation must still work")
	}
	if err := st.Create(ctx, mk("p3", "u1", "h3", "b3")); err != nil {
		t.Fatal(err)
	}
	if _, won, _ := st.Decide(ctx, "org-a", "p3", "u1", mcpserver.PendingRejected, now); !won {
		t.Fatal("reject")
	}
	if ok, _ := st.Claim(ctx, "org-a", "h3", now); ok {
		t.Fatal("a rejected confirmation's code was claimed")
	}
	// the same call made again supersedes the open one
	if err := st.Create(ctx, mk("p4", "u1", "h4", "same")); err != nil {
		t.Fatal(err)
	}
	if err := st.Create(ctx, mk("p5", "u1", "h5", "same")); err != nil {
		t.Fatal(err)
	}
	if l, _ := st.ListMine(ctx, "org-a", "u1", now); len(l) != 1 || l[0].ID != "p5" {
		t.Fatalf("one open per call: %v", l)
	}
	if err := st.SetStatus(ctx, "org-a", "p5", mcpserver.PendingFailed); err != nil {
		t.Fatal(err)
	}
}
