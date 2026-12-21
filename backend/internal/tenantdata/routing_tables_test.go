package tenantdata

import (
	"os"
	"regexp"
	"strings"
	"testing"
)

// The tables of model routing (1660) and of the confirmations on screen (1661) are tenant data: organization column,
// row-level security forced with the tenant policy, and a place in the guard (exported, or excluded on purpose and
// purged). TestMigrationsGuard and TestPGGuardEveryOrgTableIsCovered cover every table; this names these two so that
// taking the isolation out of either migration fails here with the table's name.
func TestRoutingAndPendingConfirmationTablesAreGuarded(t *testing.T) {
	for file, table := range map[string]string{
		"1660_dept_model_tier_caps.sql":      "dept_model_tier_caps",
		"1661_mcp_pending_confirmations.sql": "mcp_pending_confirmations",
		"1670_dept_model_access.sql":         "dept_model_access",
	} {
		b, err := os.ReadFile("../infrastructure/postgres/migrations/" + file)
		if err != nil {
			t.Fatal(err)
		}
		sql := string(b)
		create := regexp.MustCompile(`(?is)CREATE TABLE IF NOT EXISTS\s+` + table + `\s*\((.*?)\n\);`).FindStringSubmatch(sql)
		if create == nil {
			t.Fatalf("%s: table %s not created idempotently", file, table)
		}
		if !regexp.MustCompile(`(?im)^\s*org_id\s+TEXT NOT NULL REFERENCES organizations\(id\) ON DELETE CASCADE`).MatchString(create[1]) {
			t.Errorf("%s: %s must carry org_id referencing organizations (so it is exported and purged with the organization)", file, table)
		}
		for _, want := range []string{"FORCE  ROW LEVEL SECURITY", "tenant_isolation", "org_id = app_current_org()", "WITH CHECK"} {
			if !strings.Contains(sql, want) {
				t.Errorf("%s: row-level security of %s is missing %q", file, table, want)
			}
		}
		if _, err := os.Stat("../../migrations/down/" + strings.TrimSuffix(file, ".sql") + "_down.sql"); err != nil {
			t.Errorf("%s has no rollback", file)
		}
	}
	if _, ok := ExcludedFromExport["mcp_pending_confirmations"]; !ok {
		t.Error("mcp_pending_confirmations (one-time code hashes and the arguments of a call that has not run) must be declared in ExcludedFromExport")
	}
	for _, table := range []string{"dept_model_tier_caps", "dept_model_access"} {
		if _, ok := ExcludedFromExport[table]; ok {
			t.Errorf("%s is configuration the organization owns: it must be exported", table)
		}
	}
}
