package postgres

import (
	"context"
	"errors"
	"os"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/tenure"
)

// Migrations 993 (agent_temporary) and 994 (agent_origin): the store round-trips, another organization sees nothing,
// the migrations run twice without harm and the down migrations drop the tables. Needs TEST_DATABASE_URL.
func TestPGTenureStoreRLSAndMigrations(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &TenureStore{S: env.Store}
	now := time.Now().UTC().Truncate(time.Millisecond)

	tmp := tenure.Temporary{AgentID: "helper", EndsOn: "2026-12-31", HiredBy: "ana", HiredAt: now, UpdatedAt: now, InProgress: []tenure.Work{}}
	if err := st.PutTemporary(ctx, "org-a", tmp); err != nil {
		t.Fatal(err)
	}
	tmp.Extensions, tmp.NoticeAt, tmp.EndedAt = 2, now, now
	tmp.InProgress = []tenure.Work{{ID: "t1", Title: "Cierre de mes"}}
	if err := st.PutTemporary(ctx, "org-a", tmp); err != nil {
		t.Fatalf("upsert: %v", err)
	}
	got, err := st.GetTemporary(ctx, "org-a", "helper")
	if err != nil || got.EndsOn != "2026-12-31" || got.Extensions != 2 || got.EndedAt.IsZero() || got.NoticeAt.IsZero() ||
		len(got.InProgress) != 1 || got.InProgress[0].Title != "Cierre de mes" || got.HiredBy != "ana" {
		t.Fatalf("get = %+v %v", got, err)
	}
	if _, err := st.GetTemporary(ctx, "org-b", "helper"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another organization must not see the stay: %v", err)
	}
	if l, _ := st.ListTemporary(ctx, "org-b"); len(l) != 0 {
		t.Fatalf("another organization lists stays: %+v", l)
	}
	if l, _ := st.ListTemporary(ctx, "org-a"); len(l) != 1 {
		t.Fatalf("list = %+v", l)
	}

	or := tenure.Origin{AgentID: "copy", CatalogID: "cat_1", SourceAgentID: "legal", SourceName: "Valeria", SourceOfficeID: "d1", SourceOfficeName: "Legal", CopiedBy: "beto", CopiedAt: now}
	if err := st.PutOrigin(ctx, "org-a", or); err != nil {
		t.Fatal(err)
	}
	if o, err := st.GetOrigin(ctx, "org-a", "copy"); err != nil || o.SourceName != "Valeria" || o.SourceOfficeName != "Legal" || o.CatalogID != "cat_1" {
		t.Fatalf("origin = %+v %v", o, err)
	}
	if _, err := st.GetOrigin(ctx, "org-b", "copy"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another organization must not see the origin: %v", err)
	}
	if l, _ := st.ListOrigins(ctx, "org-b"); len(l) != 0 {
		t.Fatalf("another organization lists origins: %+v", l)
	}
	if err := st.DeleteTemporary(ctx, "org-a", "helper"); err != nil {
		t.Fatal(err)
	}
	if _, err := st.GetTemporary(ctx, "org-a", "helper"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("after delete: %v", err)
	}

	owner := env.owner(t)
	exec := func(sql string) {
		t.Helper()
		if _, err := owner.Exec(ctx, sql); err != nil {
			t.Fatalf("%s: %v", sql, err)
		}
	}
	for _, m := range []struct{ up, down, table string }{
		{"migrations/993_agent_temporary.sql", "../../../migrations/down/993_agent_temporary_down.sql", "agent_temporary"},
		{"migrations/994_agent_origin.sql", "../../../migrations/down/994_agent_origin_down.sql", "agent_origin"},
	} {
		up, err := migrationsFS.ReadFile(m.up)
		if err != nil {
			t.Fatal(err)
		}
		down, err := os.ReadFile(m.down)
		if err != nil {
			t.Fatal(err)
		}
		exec(string(up)) // idempotent
		exec(string(down))
		var reg *string
		_ = owner.QueryRow(ctx, `SELECT to_regclass('`+m.table+`')::text`).Scan(&reg)
		if reg != nil {
			t.Fatalf("down left the table %s", m.table)
		}
		exec(string(up))
		var forced bool
		_ = owner.QueryRow(ctx, `SELECT relforcerowsecurity FROM pg_class WHERE relname=$1`, m.table).Scan(&forced)
		if !forced {
			t.Errorf("row level security is not forced on %s", m.table)
		}
	}
}
