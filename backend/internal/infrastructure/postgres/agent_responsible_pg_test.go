package postgres

import (
	"context"
	"os"
	"testing"
)

// Migration 920: the backfill gives every existing agent the leader of its office or, if there is none, the owner of
// the organization; running it again changes nothing; the down migration drops the table.
func TestPGAgentResponsibleMigration(t *testing.T) {
	env := testStore(t)
	st := env.Store
	ctx := context.Background()
	seedOrg(t, st, "org-a")
	owner := env.owner(t)
	exec := func(sql string, args ...any) {
		t.Helper()
		if _, err := owner.Exec(ctx, sql, args...); err != nil {
			t.Fatalf("%s: %v", sql, err)
		}
	}
	rows, err := owner.Query(ctx, `SELECT id FROM agents WHERE org_id='org-a' ORDER BY id`)
	if err != nil {
		t.Fatal(err)
	}
	var ids []string
	for rows.Next() {
		var id string
		_ = rows.Scan(&id)
		ids = append(ids, id)
	}
	rows.Close()
	if len(ids) < 3 {
		t.Fatalf("need three seed agents, have %v", ids)
	}
	exec(`INSERT INTO users (id, email, name, password_hash) VALUES ('u-owner','o@x.test','Owner','x'), ('u-lead','l@x.test','Lead','x')`)
	exec(`INSERT INTO memberships (org_id, user_id, role) VALUES ('org-a','u-owner','owner'), ('org-a','u-lead','member')`)
	exec(`INSERT INTO departments (org_id, id, name) VALUES ('org-a','d1','Legal'), ('org-a','d2','Sin lider')`)
	exec(`INSERT INTO offices (org_id, department_id) VALUES ('org-a','d1'), ('org-a','d2')`)
	exec(`INSERT INTO office_members (org_id, office_id, user_id, role) VALUES ('org-a','d1','u-lead','lead')`)
	exec(`INSERT INTO agent_jobs (org_id, agent_id, department_id) VALUES ('org-a',$1,'d1'), ('org-a',$2,'d2')`, ids[0], ids[1])
	exec(`DELETE FROM agent_responsible`)

	up, err := migrationsFS.ReadFile("migrations/920_agent_responsible.sql")
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ { // idempotent
		exec(string(up))
	}
	who := func(agent string) string {
		var u string
		if err := owner.QueryRow(ctx, `SELECT user_id FROM agent_responsible WHERE org_id='org-a' AND agent_id=$1`, agent).Scan(&u); err != nil {
			t.Fatalf("%s: %v", agent, err)
		}
		return u
	}
	if u := who(ids[0]); u != "u-lead" {
		t.Fatalf("agent of an office with a leader = %s", u)
	}
	if u := who(ids[1]); u != "u-owner" {
		t.Fatalf("agent of an office without a leader = %s", u)
	}
	if u := who(ids[2]); u != "u-owner" {
		t.Fatalf("agent of General = %s", u)
	}
	// the store reads them back (RLS: only its organization)
	got, err := (&OfficesStore{S: st}).ListResponsible(ctx, "org-a")
	if err != nil || len(got) != len(ids) || !got[0].Lead {
		t.Fatalf("list = %+v %v", got, err)
	}
	if got, _ := (&OfficesStore{S: st}).ListResponsible(ctx, "org-b"); len(got) != 0 {
		t.Fatalf("other organization = %+v", got)
	}

	down, err := os.ReadFile("../../../migrations/down/920_agent_responsible_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	exec(string(down))
	var reg *string
	_ = owner.QueryRow(ctx, `SELECT to_regclass('agent_responsible')::text`).Scan(&reg)
	if reg != nil {
		t.Fatalf("down left the table: %s", *reg)
	}
	exec(string(up))
	var forced bool
	_ = owner.QueryRow(ctx, `SELECT relforcerowsecurity FROM pg_class WHERE relname='agent_responsible'`).Scan(&forced)
	if !forced {
		t.Error("row level security is not forced after the up migration")
	}
}
