package tenantdata_test

import (
	"context"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/tenantdata"
)

// TestPGRLSEveryOrgTableIsForced: every table with org_id has row-level security enabled AND forced with a policy on
// the organization of the transaction, unless it is in tenantdata.NoRLSTables (each with its written reason). The
// list cannot go stale either: a table in it must exist, carry org_id and really be without RLS.
func TestPGRLSEveryOrgTableIsForced(t *testing.T) {
	e := setup(t)
	ctx := context.Background()
	rows, err := e.owner.Query(ctx, `
		SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity,
		       -- a tenant policy on app_current_org(), and every other policy only a SELECT lookup (a token hash, a public certificate)
		       COALESCE((SELECT bool_or(pg_get_expr(p.polqual, p.polrelid) LIKE '%app_current_org%' AND p.polcmd IN ('*', 'r'))
		                        AND bool_and(pg_get_expr(p.polqual, p.polrelid) LIKE '%app_current_org%' OR p.polcmd = 'r'
				                              -- consuming a single-use secret by its hash (an OAuth code): only the row whose hash the caller announced
				                              OR (p.polcmd = 'd' AND pg_get_expr(p.polqual, p.polrelid) LIKE '%app.lookup_hash%'))
		                 FROM pg_policy p WHERE p.polrelid = c.oid), false)
		FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'org_id' AND NOT a.attisdropped
		WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema()) AND c.relkind IN ('r','p') AND NOT c.relispartition
		ORDER BY 1`)
	must(t, err)
	defer rows.Close()
	seen := map[string]bool{}
	for rows.Next() {
		var name string
		var on, forced, policy bool
		must(t, rows.Scan(&name, &on, &forced, &policy))
		seen[name] = true
		if why, ok := tenantdata.NoRLSTables[name]; ok {
			if strings.TrimSpace(why) == "" {
				t.Errorf("%s is in NoRLSTables without a reason", name)
			}
			if on || forced {
				t.Errorf("%s has row-level security now: remove it from tenantdata.NoRLSTables", name)
			}
			continue
		}
		switch {
		case !on:
			t.Errorf("table %s has org_id but row-level security is not enabled (add a migration, or justify it in tenantdata.NoRLSTables)", name)
		case !forced:
			t.Errorf("table %s has row-level security but it is not FORCED: the table owner would bypass it", name)
		case !policy:
			t.Errorf("table %s has row-level security without a policy on app_current_org(): nobody (or everybody) would see its rows", name)
		}
	}
	must(t, rows.Err())
	for name := range tenantdata.NoRLSTables {
		if !seen[name] {
			t.Errorf("NoRLSTables lists %s, which has no org_id column (or does not exist): remove it", name)
		}
	}
	if len(seen) < 100 {
		t.Fatalf("only %d tables with org_id found: migrations not applied?", len(seen))
	}
}

// TestPGRLSBlocksOtherOrganizations: with the profile tables under RLS (1331), a transaction bound to organization A
// neither reads nor writes organization B's rows, and one bound to nothing sees none.
func TestPGRLSBlocksOtherOrganizations(t *testing.T) {
	e := setup(t)
	ctx := context.Background()
	a := e.register(t, "rls-a@x.test", "RLS Uno")
	b := e.register(t, "rls-b@x.test", "RLS Dos")
	for _, tbl := range []string{"org_setup", "member_profiles"} {
		var onA, onB int
		must(t, e.st.WithOrgTx(ctx, a.org, func(tx pgx.Tx) error {
			if err := tx.QueryRow(ctx, `SELECT count(*) FROM `+tbl+` WHERE org_id = $1`, a.org).Scan(&onA); err != nil {
				return err
			}
			return tx.QueryRow(ctx, `SELECT count(*) FROM `+tbl+` WHERE org_id = $1`, b.org).Scan(&onB)
		}))
		if onB != 0 {
			t.Errorf("%s: a transaction bound to A reads %d rows of B", tbl, onB)
		}
		_ = onA
	}
	// a write for another organization is refused by the policy
	err := e.st.WithOrgTx(ctx, a.org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO org_setup (org_id, audience, locale, created_at) VALUES ($1, 'team', 'es', now()) ON CONFLICT (org_id) DO UPDATE SET locale = 'xx'`, b.org)
		return err
	})
	if err == nil {
		t.Error("a transaction bound to A could write org_setup of B")
	}
	var unbound int
	must(t, e.st.WithOrgTx(ctx, a.org, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `SELECT set_config('app.org_id', '', true)`); err != nil {
			return err
		}
		return tx.QueryRow(ctx, `SELECT count(*) FROM org_setup`).Scan(&unbound)
	}))
	if unbound != 0 {
		t.Errorf("org_setup is readable with no organization bound: %d rows", unbound)
	}
	// the auth store still works through its organization-bound transactions
	store := auth.NewPGStore(e.st.Pool())
	must(t, store.PutMemberProfile(ctx, auth.MemberProfile{OrgID: a.org, UserID: a.user, Profession: "ti"}))
	if p, err := store.GetMemberProfile(ctx, a.org, a.user); err != nil || p.Profession != "ti" {
		t.Errorf("member profile round trip: %+v %v", p, err)
	}
	if ps, err := store.ListMemberProfiles(ctx, a.org); err != nil || len(ps) != 1 {
		t.Errorf("list member profiles: %v %v", ps, err)
	}
	if _, err := store.GetMemberProfile(ctx, b.org, a.user); err == nil {
		t.Error("a profile of A was read through B")
	}
}

// versionTables are the append-only records of change (1332 and the older ones).
func TestPGImmutableVersions(t *testing.T) {
	e := setup(t)
	ctx := context.Background()
	a := e.register(t, "imm@x.test", "Inmutable")
	org := a.org
	seed := map[string][]string{
		"agent_profile_versions":     {`INSERT INTO agent_profile_versions (org_id, agent_id, version, author, diff, snapshot) VALUES ($1,'ag1',1,'u1','[]','{}')`, `UPDATE agent_profile_versions SET author = 'zz' WHERE org_id = $1`, `DELETE FROM agent_profile_versions WHERE org_id = $1`},
		"house_rules_versions":       {`INSERT INTO house_rules_versions (org_id, scope, ref, version, id, body, author_id, author_name) VALUES ($1,'company','',1,'hr1','b','u1','Una Persona')`, `UPDATE house_rules_versions SET body = 'changed' WHERE org_id = $1`, `DELETE FROM house_rules_versions WHERE org_id = $1`},
		"project_template_versions":  {`INSERT INTO project_template_versions (org_id, template_id, version, saved_by, note, data) VALUES ($1,'tp1',1,'u1','n','{}')`, `UPDATE project_template_versions SET note = 'changed' WHERE org_id = $1`, `DELETE FROM project_template_versions WHERE org_id = $1`},
		"doc_template_versions":      {`INSERT INTO doc_template_versions (org_id, template_id, version, file_name, created_by) VALUES ($1,'dt1',1,'a.xlsx','u1')`, `UPDATE doc_template_versions SET note = 'changed' WHERE org_id = $1`, `DELETE FROM doc_template_versions WHERE org_id = $1`},
		"chargeback_log":             {`INSERT INTO chargeback_log (id, org_id, period, action, actor, reason, total, currency, ts) VALUES ('cl1',$1,'2026-01','close','u1','r',1,'USD',now())`, `UPDATE chargeback_log SET reason = 'changed' WHERE org_id = $1`, `DELETE FROM chargeback_log WHERE org_id = $1`},
		"agent_promotions (decided)": {`INSERT INTO agent_promotions (org_id, id, agent_id, kind, from_env, to_env, version, config_hash, status, requested_by, decided_by, note) VALUES ($1,'pr0','ag1','promote','test','production',1,'h','applied','u1','u2','n')`, `UPDATE agent_promotions SET status = 'rejected' WHERE org_id = $1`, `DELETE FROM agent_promotions WHERE org_id = $1`},
	}
	must(t, e.ownerExec(t, org, `INSERT INTO project_templates (id, org_id, key, data) VALUES ('tp1', $1, 'k', '{}')`))
	must(t, e.ownerExec(t, org, `INSERT INTO doc_templates (org_id, id, scope, owner_ref, name, format) VALUES ($1, 'dt1', 'office', 'o1', 'n', 'xlsx')`))
	for name, q := range seed {
		tbl := strings.Fields(name)[0]
		// the application role inserts and reads, never updates or deletes
		must(t, e.st.WithOrgTx(ctx, org, func(tx pgx.Tx) error { _, err := tx.Exec(ctx, q[0], org); return err }))
		for _, stmt := range q[1:] {
			err := e.st.WithOrgTx(ctx, org, func(tx pgx.Tx) error { _, err := tx.Exec(ctx, stmt, org); return err })
			if err == nil {
				t.Errorf("%s: the application role ran %q", tbl, stmt)
			} else if !strings.Contains(err.Error(), "permission denied") && !strings.Contains(err.Error(), "append-only") {
				t.Errorf("%s: %q failed for another reason than the revoked privilege or the trigger: %v", tbl, stmt, err)
			}
		}
		// the trigger stops everybody else, the database owner included (superuser in this test)
		for _, stmt := range q[1:] {
			err := e.ownerTx(t, org, stmt)
			if err == nil || !strings.Contains(err.Error(), "append-only") {
				t.Errorf("%s: the owner ran %q or it failed for another reason: %v", tbl, stmt, err)
			}
		}
		if n := e.count(t, `SELECT count(*) FROM `+tbl+` WHERE org_id = $1`, org); n != 1 {
			t.Errorf("%s: %d rows after the refused changes, want 1", tbl, n)
		}
	}

	// agent_promotions: a pending request is decided once (decision columns only), then it is frozen.
	must(t, e.st.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO agent_promotions (org_id, id, agent_id, kind, from_env, to_env, version, config_hash, status, requested_by)
			VALUES ($1,'pr1','ag2','promote','test','production',2,'h2','pending','u1')`, org)
		return err
	}))
	for _, stmt := range []string{
		`UPDATE agent_promotions SET note = 'edited' WHERE org_id = $1 AND id = 'pr1'`,       // not a decision column: privilege
		`UPDATE agent_promotions SET requested_by = 'u9' WHERE org_id = $1 AND id = 'pr1'`,   // the request never changes
		`UPDATE agent_promotions SET config_hash = 'other' WHERE org_id = $1 AND id = 'pr1'`, // neither its content
	} {
		if err := e.st.WithOrgTx(ctx, org, func(tx pgx.Tx) error { _, err := tx.Exec(ctx, stmt, org); return err }); err == nil {
			t.Errorf("a pending promotion's request columns were changed by the application: %q", stmt)
		}
	}
	must(t, e.st.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `UPDATE agent_promotions SET status = 'applied', decided_by = 'u2', decision_note = 'ok' WHERE org_id = $1 AND id = 'pr1' AND status = 'pending'`, org)
		return err
	}))
	if err := e.st.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `UPDATE agent_promotions SET status = 'rejected' WHERE org_id = $1 AND id = 'pr1'`, org)
		return err
	}); err == nil {
		t.Error("a decided promotion was changed again")
	}
	if err := e.ownerTx(t, org, `UPDATE agent_promotions SET decision_note = 'rewritten' WHERE org_id = $1 AND id = 'pr1'`); err == nil || !strings.Contains(err.Error(), "append-only") {
		t.Errorf("the owner rewrote a decided promotion: %v", err)
	}

	// The purge of the whole organization still removes them (the owner door of the purge stays open).
	if _, err := e.purger.PurgeOrg(ctx, org, tenantdata.PurgeOptions{}); err != nil {
		t.Fatalf("purge of an organization with immutable records: %v", err)
	}
	for tbl := range seed {
		tbl = strings.Fields(tbl)[0]
		if n := e.count(t, `SELECT count(*) FROM `+tbl+` WHERE org_id = $1`, org); n != 0 {
			t.Errorf("%s: %d rows left after the purge", tbl, n)
		}
	}
}

// ownerExec is ownerTx that commits (for the rows a test needs to exist).
func (e *env) ownerExec(t *testing.T, org, stmt string, args ...any) error {
	t.Helper()
	ctx := context.Background()
	tx, err := e.owner.Begin(ctx)
	must(t, err)
	defer func() { _ = tx.Rollback(ctx) }()
	if _, err := tx.Exec(ctx, `SELECT set_config('app.org_id', $1, true)`, org); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, stmt, append([]any{org}, args...)...); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

// ownerTx runs one statement as the database owner inside a transaction bound to org and returns its error.
func (e *env) ownerTx(t *testing.T, org, stmt string, args ...any) error {
	t.Helper()
	ctx := context.Background()
	tx, err := e.owner.Begin(ctx)
	must(t, err)
	defer func() { _ = tx.Rollback(ctx) }()
	if _, err := tx.Exec(ctx, `SELECT set_config('app.org_id', $1, true)`, org); err != nil {
		t.Fatal(err)
	}
	_, err = tx.Exec(ctx, stmt, append([]any{org}, args...)...)
	return err
}
