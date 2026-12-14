package postgres

import (
	"context"
	"os"
	"testing"
)

// The down files of 1420-1422 leave no trace, and the up files can be applied again afterwards (rollback, then roll
// forward). Needs TEST_DATABASE_URL, see store_rls_test.go.
func TestPersonalAutomationDownMigrations(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	owner := env.owner(t)
	downs := []string{"1422_extractions_down.sql", "1421_request_forms_down.sql", "1420_my_tasks_down.sql"}
	for _, f := range downs {
		b, err := os.ReadFile("../../../migrations/down/" + f)
		if err != nil {
			t.Fatal(err)
		}
		for i := 0; i < 2; i++ { // a rollback can be repeated
			if _, err := owner.Exec(ctx, string(b)); err != nil {
				t.Fatalf("%s (%d): %v", f, i, err)
			}
		}
	}
	for _, tbl := range []string{"my_tasks", "extractions", "extraction_runs", "extraction_rows", "request_library_versions"} {
		var reg *string
		_ = owner.QueryRow(ctx, `SELECT to_regclass($1)::text`, tbl).Scan(&reg)
		if reg != nil {
			t.Errorf("down left the table %s", tbl)
		}
	}
	var cols int
	_ = owner.QueryRow(ctx, `SELECT count(*) FROM information_schema.columns WHERE table_name='request_library' AND column_name IN ('schema','version')`).Scan(&cols)
	if cols != 0 {
		t.Errorf("down left %d form columns in request_library", cols)
	}
	for _, f := range []string{"1420_my_tasks.sql", "1421_request_forms.sql", "1422_extractions.sql"} {
		b, err := migrationsFS.ReadFile("migrations/" + f)
		if err != nil {
			t.Fatal(err)
		}
		for i := 0; i < 2; i++ { // idempotent
			if _, err := owner.Exec(ctx, string(b)); err != nil {
				t.Fatalf("up after down %s (%d): %v", f, i, err)
			}
		}
	}
	for _, tbl := range []string{"my_tasks", "extractions", "extraction_runs", "extraction_rows", "request_library_versions"} {
		var forced bool
		if err := owner.QueryRow(ctx, `SELECT relforcerowsecurity FROM pg_class WHERE relname=$1`, tbl).Scan(&forced); err != nil || !forced {
			t.Errorf("%s: row level security is not forced after the up migration (%v)", tbl, err)
		}
	}
}
