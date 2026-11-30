package postgres

import (
	"context"
	"os"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/absences"
)

// Integration test of migration 837 (TEST_DATABASE_URL, see store_rls_test.go): a delegation round trips, is replaced
// by the next one, stays inside its organization, and the service reads only the active window.
func TestApprovalAbsencesPostgres(t *testing.T) {
	env := testStore(t)
	st := env.Store
	ctx := context.Background()
	seedOrg(t, st, "org-a")
	seedOrg(t, st, "org-b")
	now := time.Now().UTC().Truncate(time.Microsecond)

	if _, found, err := st.GetAbsence(ctx, "org-a", "ana"); err != nil || found {
		t.Fatalf("no absence yet = %v %v", found, err)
	}
	a := absences.Absence{UserID: "ana", SubstituteID: "luis", From: now.Add(-time.Hour), Until: now.Add(24 * time.Hour), SetBy: "ana"}
	if err := st.PutAbsence(ctx, "org-a", a); err != nil {
		t.Fatal(err)
	}
	got, found, err := st.GetAbsence(ctx, "org-a", "ana")
	if err != nil || !found || got.SubstituteID != "luis" || !got.From.Equal(a.From) || !got.Until.Equal(a.Until) || got.SetBy != "ana" {
		t.Fatalf("round trip = %+v %v %v", got, found, err)
	}
	a.SubstituteID = "marta" // upsert replaces
	if err := st.PutAbsence(ctx, "org-a", a); err != nil {
		t.Fatal(err)
	}
	if got, _, _ := st.GetAbsence(ctx, "org-a", "ana"); got.SubstituteID != "marta" {
		t.Fatalf("upsert kept %q", got.SubstituteID)
	}
	// the database refuses what the service refuses: your own substitute, an empty window
	if err := st.PutAbsence(ctx, "org-a", absences.Absence{UserID: "x", SubstituteID: "x", From: now, Until: now.Add(time.Hour)}); err == nil {
		t.Error("a person substituting themselves was stored")
	}
	if err := st.PutAbsence(ctx, "org-a", absences.Absence{UserID: "x", SubstituteID: "y", From: now, Until: now}); err == nil {
		t.Error("an empty window was stored")
	}

	// the service only counts the window that is active now
	if err := st.PutAbsence(ctx, "org-a", absences.Absence{UserID: "old", SubstituteID: "luis", From: now.Add(-48 * time.Hour), Until: now.Add(-24 * time.Hour)}); err != nil {
		t.Fatal(err)
	}
	svc := &absences.Service{Store: st, Now: func() time.Time { return now }}
	subs, err := svc.Substitutes(ctx, "org-a")
	if err != nil || len(subs) != 1 || subs["ana"] != "marta" {
		t.Fatalf("substitutes = %v %v", subs, err)
	}

	// tenant isolation
	if _, found, _ := st.GetAbsence(ctx, "org-b", "ana"); found {
		t.Fatal("org-b reads the org-a absence")
	}
	if list, _ := st.ListAbsences(ctx, "org-b"); len(list) != 0 {
		t.Fatalf("org-b lists %d absences", len(list))
	}
	err = st.WithOrgTx(ctx, "org-b", func(tx pgx.Tx) error {
		var n int
		if err := tx.QueryRow(ctx, `SELECT count(*) FROM approval_absences WHERE org_id='org-a'`).Scan(&n); err != nil {
			return err
		}
		if n != 0 {
			t.Errorf("org-b sees %d org-a rows", n)
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}

	if err := st.DeleteAbsence(ctx, "org-a", "ana"); err != nil {
		t.Fatal(err)
	}
	if _, found, _ := st.GetAbsence(ctx, "org-a", "ana"); found {
		t.Fatal("delete kept the row")
	}
	if err := st.DeleteAbsence(ctx, "org-a", "ana"); err != nil {
		t.Fatalf("deleting a missing absence = %v", err)
	}
}

func TestMigration837DownThenUpAgain(t *testing.T) {
	env := testStore(t)
	st := env.Store
	ctx := context.Background()
	seedOrg(t, st, "org-a")
	now := time.Now().UTC()
	if err := st.PutAbsence(ctx, "org-a", absences.Absence{UserID: "ana", SubstituteID: "luis", From: now, Until: now.Add(time.Hour)}); err != nil {
		t.Fatal(err)
	}
	down, err := os.ReadFile("../../../migrations/down/837_approval_absences_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	owner := env.owner(t)
	if _, err := owner.Exec(ctx, string(down)); err != nil {
		t.Fatalf("down migration: %v", err)
	}
	var reg *string
	_ = owner.QueryRow(ctx, `SELECT to_regclass('approval_absences')::text`).Scan(&reg)
	if reg != nil {
		t.Fatalf("down left the table: %s", *reg)
	}
	up, err := migrationsFS.ReadFile("migrations/837_approval_absences.sql")
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ { // idempotent
		if _, err := owner.Exec(ctx, string(up)); err != nil {
			t.Fatalf("up after down (%d): %v", i, err)
		}
	}
	var forced bool
	_ = owner.QueryRow(ctx, `SELECT relforcerowsecurity FROM pg_class WHERE relname='approval_absences'`).Scan(&forced)
	if !forced {
		t.Error("row level security is not forced after the up migration")
	}
}
