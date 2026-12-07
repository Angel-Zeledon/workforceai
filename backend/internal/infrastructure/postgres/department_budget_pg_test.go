package postgres

import (
	"context"
	"os"
	"testing"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/governance"
)

// Migration 846: department limits written against the old free-text tag are re-keyed to the office id, nothing is
// lost, and a second run changes nothing (needs TEST_DATABASE_URL).
func TestDepartmentLimitsMigrateToOfficeIds(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	gs := &governance.PgStore{DB: env.Store, Pool: env.Store.Pool()}

	if err := env.Store.WithOrgTx(ctx, "org-a", func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `INSERT INTO departments (org_id, id, name) VALUES ('org-a','dept_ventas','Ventas')`); err != nil {
			return err
		}
		_, err := tx.Exec(ctx, `INSERT INTO department_limits (org_id, department, monthly_usd) VALUES
			('org-a',' ventas',100), ('org-a','GENERAL',50), ('org-a','Inventado',7)`)
		return err
	}); err != nil {
		t.Fatal(err)
	}
	if err := env.Store.WithOrgTx(ctx, "org-b", func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO department_limits (org_id, department, monthly_usd) VALUES ('org-b','Ventas',9)`)
		return err
	}); err != nil {
		t.Fatal(err)
	}

	sql, err := os.ReadFile("migrations/846_department_budget_by_office.sql")
	if err != nil {
		t.Fatal(err)
	}
	admin, err := pgx.Connect(ctx, env.rawURL) // the migration runner is not an organization: it sees every row
	if err != nil {
		t.Fatal(err)
	}
	defer admin.Close(ctx)
	for i := 0; i < 2; i++ { // twice: idempotent
		if _, err := admin.Exec(ctx, string(sql)); err != nil {
			t.Fatal(err)
		}
	}
	got, err := gs.DepartmentLimits(ctx, "org-a")
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 3 || got["dept_ventas"] != 100 || got["general"] != 50 || got["Inventado"] != 7 {
		t.Fatalf("limits after the migration: %v", got)
	}
	if other, _ := gs.DepartmentLimits(ctx, "org-b"); other["Ventas"] != 9 {
		t.Fatalf("an organization without that department keeps its row: %v", other)
	}
	if err := gs.SetDepartmentLimit(ctx, "org-a", "dept_ventas", 120, "u"); err != nil {
		t.Fatal(err)
	}
	if got, _ := gs.DepartmentLimits(ctx, "org-a"); got["dept_ventas"] != 120 {
		t.Fatalf("limit by office id: %v", got)
	}
}
