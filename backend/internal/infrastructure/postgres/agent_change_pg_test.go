package postgres

import (
	"context"
	"os"
	"testing"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/agentchange"
)

// Migration 990 and the Postgres store of "Pedir un cambio a mi agente": a request round-trips, is answered once with
// its note, is marked as read, an organization never sees another's rows, and the migration can run twice (needs
// TEST_DATABASE_URL).
func TestAgentChangeStore(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")

	sql, err := os.ReadFile("migrations/990_agent_change_requests.sql")
	if err != nil {
		t.Fatal(err)
	}
	admin, err := pgx.Connect(ctx, env.rawURL)
	if err != nil {
		t.Fatal(err)
	}
	defer admin.Close(ctx)
	if _, err := admin.Exec(ctx, string(sql)); err != nil { // already applied by Open: a second run changes nothing
		t.Fatalf("idempotent: %v", err)
	}

	svc := &agentchange.Service{Store: &agentchange.PgStore{DB: env.Store}}
	r, err := svc.Ask(ctx, "org-a", "beto", "legal", "dept_x", "  que responda más corto  ")
	if err != nil || r.Status != agentchange.Pending || r.Text != "que responda más corto" {
		t.Fatalf("ask: %+v %v", r, err)
	}
	if _, err := svc.Ask(ctx, "org-b", "beto", "legal", "", "otra empresa"); err != nil {
		t.Fatal(err)
	}
	if got, _ := svc.Store.List(ctx, "org-a", agentchange.Pending, ""); len(got) != 1 || got[0].ID != r.ID || got[0].OfficeID != "dept_x" {
		t.Fatalf("pending of org-a: %+v", got)
	}
	if _, err := svc.Store.Get(ctx, "org-b", r.ID); err != agentchange.ErrNotFound {
		t.Fatalf("an organization reads another's request: %v", err)
	}
	if _, err := svc.Resolve(ctx, "org-a", r.ID, false, " ", "lead"); err == nil {
		t.Fatal("declined without a reason")
	}
	out, err := svc.Resolve(ctx, "org-a", r.ID, false, "No se puede: es solo de socios.", "lead")
	if err != nil || out.Status != agentchange.Declined || out.ResolvedAt == nil {
		t.Fatalf("resolve: %+v %v", out, err)
	}
	if _, err := svc.Resolve(ctx, "org-a", r.ID, true, "", "lead"); err == nil {
		t.Fatal("answered twice")
	}
	if got, _ := svc.Store.Get(ctx, "org-a", r.ID); got.Note != "No se puede: es solo de socios." || got.ResolvedBy != "lead" || got.Seen {
		t.Fatalf("stored answer: %+v", got)
	}
	if n, err := svc.Store.MarkSeen(ctx, "org-a", "beto"); err != nil || n != 1 {
		t.Fatalf("seen: %d %v", n, err)
	}
	if n, _ := svc.Store.MarkSeen(ctx, "org-a", "beto"); n != 0 {
		t.Fatalf("seen twice: %d", n)
	}
	if n, _ := svc.Store.MarkSeen(ctx, "org-b", "beto"); n != 0 { // a pending request is not "an answer"
		t.Fatalf("seen across organizations or pending: %d", n)
	}
}
