package postgres

import (
	"context"
	"os"
	"testing"
	"time"

	"aiworkforce/backend/internal/status"
)

// Migration 1440: the public status page's incidents live in a platform-wide table the application role may read, insert
// and update; resolving closes an incident; the down migration removes the table.
func TestPGStatusIncidents(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	owner := env.owner(t)
	pg := &status.PG{Pool: env.Store.Pool()}
	svc := &status.Service{Store: pg, Probes: []status.Probe{{ID: "api"}, {ID: "database"}}}

	if _, err := svc.Open(ctx, "inc_1", "Lentitud en el API", "Investigamos.", "major", []string{"api"}); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.Open(ctx, "inc_1", "duplicado", "", "minor", nil); err == nil {
		t.Fatal("a duplicate id must be refused")
	}
	got := svc.Snapshot(ctx)
	if len(got.Incidents) != 1 || got.Incidents[0].Components[0] != "api" || got.Overall != status.Degraded {
		t.Fatalf("open incident: %+v", got)
	}
	in, err := svc.Progress(ctx, "inc_1", "resolved", "Resuelto.")
	if err != nil || in.ResolvedAt == nil || in.Body != "Resuelto." {
		t.Fatalf("resolve: %+v %v", in, err)
	}
	if _, err := svc.Progress(ctx, "nope", "resolved", ""); err != status.ErrNotFound {
		t.Fatalf("missing incident: %v", err)
	}
	// An old resolved incident falls out of the window; an old open one stays.
	old := time.Now().UTC().AddDate(-1, 0, 0)
	if err := pg.Create(ctx, status.Incident{ID: "inc_old", Title: "viejo", Impact: "minor", State: "resolved", Components: []string{}, StartedAt: old}); err != nil {
		t.Fatal(err)
	}
	if err := pg.Create(ctx, status.Incident{ID: "inc_open", Title: "abierto", Impact: "minor", State: "investigating", Components: []string{}, StartedAt: old}); err != nil {
		t.Fatal(err)
	}
	list, err := pg.List(ctx, time.Now().UTC().AddDate(0, 0, -90), 50)
	if err != nil || len(list) != 2 {
		t.Fatalf("list = %d %v", len(list), err)
	}

	down, err := os.ReadFile("../../../migrations/down/1440_status_incidents_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := owner.Exec(ctx, string(down)); err != nil {
		t.Fatalf("down: %v", err)
	}
	var n int
	if err := owner.QueryRow(ctx, `SELECT count(*) FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = 'status_incidents'`).Scan(&n); err != nil || n != 0 {
		t.Fatalf("table after down: %d %v", n, err)
	}
	up, err := migrationsFS.ReadFile("migrations/1440_status_incidents.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := owner.Exec(ctx, string(up)); err != nil {
		t.Fatalf("up again: %v", err)
	}
}
