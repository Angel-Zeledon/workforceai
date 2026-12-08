package postgres

import (
	"context"
	"errors"
	"os"
	"testing"
	"time"

	"aiworkforce/backend/internal/intake"
)

// Migration 1040 (agent_intake): the store round-trips, another organization sees nothing, the migration runs twice
// without harm and the down migration drops the table. Needs TEST_DATABASE_URL.
func TestPGIntakeStoreRLSAndMigration(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &IntakeStore{S: env.Store}
	now := time.Now().UTC().Truncate(time.Millisecond)

	c := intake.Card{AgentID: "a1", Data: []string{}, Status: intake.StatusPending, CreatedBy: "ana", CreatedAt: now, UpdatedAt: now}
	if err := st.Put(ctx, "org-a", c); err != nil {
		t.Fatal(err)
	}
	c.Registered = true
	c.Purpose, c.Data, c.Status, c.Fingerprint, c.SubmittedAt, c.DecidedAt, c.DecidedBy = "Concilia facturas", []string{intake.DataFinancial}, intake.StatusApproved, "financial|send", now, now, "luis"
	if err := st.Put(ctx, "org-a", c); err != nil {
		t.Fatalf("upsert: %v", err)
	}
	got, err := st.Get(ctx, "org-a", "a1")
	if err != nil || got.Purpose != "Concilia facturas" || len(got.Data) != 1 || got.Status != intake.StatusApproved || got.Fingerprint != "financial|send" || got.DecidedBy != "luis" || !got.Registered || got.SubmittedAt.IsZero() {
		t.Fatalf("get = %+v %v", got, err)
	}
	if _, err := st.Get(ctx, "org-b", "a1"); !errors.Is(err, intake.ErrNotFound) {
		t.Fatalf("another organization must not see the ficha: %v", err)
	}
	if l, _ := st.List(ctx, "org-b"); len(l) != 0 {
		t.Fatalf("another organization lists fichas: %+v", l)
	}
	if l, _ := st.List(ctx, "org-a"); len(l) != 1 {
		t.Fatalf("list = %+v", l)
	}

	owner := env.owner(t)
	up, err := migrationsFS.ReadFile("migrations/1040_agent_intake.sql")
	if err != nil {
		t.Fatal(err)
	}
	down, err := os.ReadFile("../../../migrations/down/1040_agent_intake_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	for _, sql := range []string{string(up), string(down)} {
		if _, err := owner.Exec(ctx, sql); err != nil {
			t.Fatal(err)
		}
	}
	var reg *string
	_ = owner.QueryRow(ctx, `SELECT to_regclass('agent_intake')::text`).Scan(&reg)
	if reg != nil {
		t.Fatal("down left the table")
	}
	if _, err := owner.Exec(ctx, string(up)); err != nil {
		t.Fatal(err)
	}
	var forced bool
	_ = owner.QueryRow(ctx, `SELECT relforcerowsecurity FROM pg_class WHERE relname='agent_intake'`).Scan(&forced)
	if !forced {
		t.Error("row level security is not forced")
	}
}
