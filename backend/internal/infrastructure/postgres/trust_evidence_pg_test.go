package postgres

import (
	"context"
	"errors"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/employeetest"
	"aiworkforce/backend/internal/trust"
)

// Migrations 1010 (evidence rules, origin of the cases) and 1011 (shadow mode) against a real Postgres.
func TestTrustEvidenceAndShadowPostgres(t *testing.T) {
	env := testStore(t)
	st := &TrustStore{S: env.Store}
	ctx := context.Background()
	seedOrg(t, env.Store, "org-e1")
	seedOrg(t, env.Store, "org-e2")
	now := time.Now().UTC().Truncate(time.Microsecond)
	must := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
	}

	// settings: defaults until the organization chooses, isolated per organization, floors enforced by the table too
	s, err := st.GetSettings(ctx, "org-e1")
	if err != nil || s != trust.DefaultSettings() {
		t.Fatalf("defaults: %+v %v", s, err)
	}
	must(st.PutSettings(ctx, "org-e1", trust.Settings{MinCases: 30, ShadowTasks: 25, HastySeconds: 8}))
	if s, _ = st.GetSettings(ctx, "org-e1"); s.MinCases != 30 || s.ShadowTasks != 25 || s.HastySeconds != 8 {
		t.Fatalf("saved: %+v", s)
	}
	if s, _ = st.GetSettings(ctx, "org-e2"); s != trust.DefaultSettings() {
		t.Fatalf("another organization keeps the defaults: %+v", s)
	}
	if err := st.PutSettings(ctx, "org-e1", trust.Settings{MinCases: 5, ShadowTasks: 25, HastySeconds: 8}); err == nil {
		t.Fatal("the table accepted fewer than 20 cases")
	}

	// shadow mode and cases
	must(st.PutShadowMode(ctx, "org-e1", trust.ShadowMode{AgentID: "sales", Enabled: true, Target: 20, StartedBy: "ana", StartedAt: now}))
	m, ok, err := st.GetShadowMode(ctx, "org-e1", "sales")
	if err != nil || !ok || m.Target != 20 || !m.Enabled {
		t.Fatalf("mode: %+v %v %v", m, ok, err)
	}
	if _, ok, _ := st.GetShadowMode(ctx, "org-e2", "sales"); ok {
		t.Fatal("the switch leaked to another organization")
	}
	c := trust.ShadowCase{ID: "tsc_1", AgentID: "sales", SourceKey: "task-1", TaskID: "task-1", Prompt: "what was asked", Status: trust.ShadowOpen, CreatedAt: now,
		Proposal: []trust.ShadowAction{{Tool: "email", Action: "send", Recipients: []string{"a@b.co"}}}}
	if added, err := st.AddShadowCase(ctx, "org-e1", c); err != nil || !added {
		t.Fatalf("add: %v %v", added, err)
	}
	dup := c
	dup.ID = "tsc_dup"
	if added, err := st.AddShadowCase(ctx, "org-e1", dup); err != nil || added {
		t.Fatalf("a task enters once: %v %v", added, err)
	}
	got, err := st.GetShadowCase(ctx, "org-e1", "tsc_1")
	if err != nil || len(got.Proposal) != 1 || got.Proposal[0].Tool != "email" {
		t.Fatalf("round trip: %+v %v", got, err)
	}
	if _, err := st.GetShadowCase(ctx, "org-e2", "tsc_1"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("RLS: %v", err)
	}
	opened := now.Add(time.Second)
	got.OpenedAt = &opened
	must(st.UpdateShadowCase(ctx, "org-e1", got, trust.ShadowOpen))
	got.Status, got.Answer, got.AnsweredBy, got.AnsweredAt = trust.ShadowAnswered, "my own answer", "ana", &opened
	must(st.UpdateShadowCase(ctx, "org-e1", got, trust.ShadowOpen))
	if err := st.UpdateShadowCase(ctx, "org-e1", got, trust.ShadowOpen); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("a case answered twice: %v", err)
	}
	yes := true
	got.Status, got.Agreed, got.ComparedAt = trust.ShadowCompared, &yes, &opened
	must(st.UpdateShadowCase(ctx, "org-e1", got, trust.ShadowAnswered))
	cs, err := st.ListShadowCases(ctx, "org-e1", "sales", 10)
	if err != nil || len(cs) != 1 || cs[0].Agreed == nil || !*cs[0].Agreed || cs[0].Answer != "my own answer" {
		t.Fatalf("list: %+v %v", cs, err)
	}

	// rubber stamps: approvals decided in seconds are counted apart
	for i, secs := range []int{2, 2, 40, 90} {
		id := "hp-" + string(rune('a'+i))
		asked := now.Add(-time.Hour)
		decided := asked.Add(time.Duration(secs) * time.Second)
		must(env.Store.CreateApproval(ctx, "org-e1", domain.Approval{ID: id, TaskID: "t", AgentID: "sales", Action: "send", Title: "t", Risk: "low",
			Status: domain.ApprovalPending, CreatedAt: asked}))
		must(env.Store.UpdateApproval(ctx, "org-e1", domain.Approval{ID: id, Status: domain.ApprovalApproved, ResolvedAt: &decided}))
	}
	counts, err := st.Collect(ctx, "org-e1", "sales", now.Add(-2*time.Hour), now.Add(-2*time.Hour), 5*time.Second)
	if err != nil || counts.Approved != 2 || counts.Hasty != 2 {
		t.Fatalf("hasty: %+v %v", counts, err)
	}
	if counts, _ = st.Collect(ctx, "org-e1", "sales", now.Add(-2*time.Hour), now.Add(-2*time.Hour), 0); counts.Approved != 4 || counts.Hasty != 0 {
		t.Fatalf("no threshold flags nothing: %+v", counts)
	}

	// the origin of an employee-test case
	et := &EmployeeTestStore{S: env.Store}
	must(et.PutCase(ctx, "org-e1", employeetest.Case{ID: "c1", AgentID: "sales", Prompt: "p", Must: "m", Source: employeetest.SourceApproved, OriginRef: "ap-1", CreatedBy: "ana", CreatedAt: now, UpdatedAt: now}))
	must(et.PutCase(ctx, "org-e1", employeetest.Case{ID: "c2", AgentID: "sales", Prompt: "p", Must: "m", CreatedBy: "ana", CreatedAt: now, UpdatedAt: now}))
	if err := et.PutCase(ctx, "org-e1", employeetest.Case{ID: "c3", AgentID: "sales", Prompt: "p", Must: "m", Source: employeetest.SourceApproved, OriginRef: "ap-1", CreatedBy: "ana", CreatedAt: now, UpdatedAt: now}); err == nil {
		t.Fatal("the same outcome became a case twice")
	}
	cases, _ := et.ListCases(ctx, "org-e1", "sales")
	if len(cases) != 2 || cases[0].Source != employeetest.SourceApproved || cases[0].OriginRef != "ap-1" || cases[1].Source != employeetest.SourceWritten {
		t.Fatalf("cases: %+v", cases)
	}
}

// Migration 1012: the exceptions that exist today end 90 days from the migration; "always ask" ones never do; running it
// twice changes nothing.
func TestExceptionExpiryMigrationPostgres(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-x1")
	raw, err := os.ReadFile("migrations/1012_exception_expiry.sql")
	if err != nil {
		t.Fatal(err)
	}
	conn, err := pgx.Connect(ctx, env.rawURL)
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close(ctx)
	rules := `{"permissions":{"default_level":"important","agents":{"sales":{"since":"2026-01-01T00:00:00Z","exceptions":[
		{"category":"messages","mode":"never","created_at":"2026-01-01T00:00:00Z"},
		{"category":"publish","mode":"ask","created_at":"2026-01-01T00:00:00Z"},
		{"category":"spend","mode":"never","created_at":"2026-01-01T00:00:00Z","expires_at":"2027-01-01T00:00:00Z"}]},
		"legal":{"since":"2026-01-01T00:00:00Z"}}}}`
	if _, err := conn.Exec(ctx, `INSERT INTO org_settings (org_id, rules) VALUES ('org-x1', $1::jsonb)
		ON CONFLICT (org_id) DO UPDATE SET rules = EXCLUDED.rules`, rules); err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ { // idempotent
		if _, err := conn.Exec(ctx, string(raw)); err != nil {
			t.Fatalf("run %d: %v", i, err)
		}
	}
	var msgs, msgStatus, pubExp, spendExp string
	var legal int
	if err := conn.QueryRow(ctx, `SELECT
			rules #>> '{permissions,agents,sales,exceptions,0,expires_at}', COALESCE(rules #>> '{permissions,agents,sales,exceptions,0,status}', ''),
			COALESCE(rules #>> '{permissions,agents,sales,exceptions,1,expires_at}', ''), rules #>> '{permissions,agents,sales,exceptions,2,expires_at}',
			jsonb_array_length(COALESCE(rules #> '{permissions,agents,legal,exceptions}', '[]'::jsonb))
		FROM org_settings WHERE org_id='org-x1'`).Scan(&msgs, &msgStatus, &pubExp, &spendExp, &legal); err != nil {
		t.Fatal(err)
	}
	end, err := time.Parse(time.RFC3339, msgs)
	if err != nil {
		t.Fatalf("expires_at %q: %v", msgs, err)
	}
	if d := time.Until(end).Hours() / 24; d < 89 || d > 91 || msgStatus != "active" {
		t.Fatalf("90 days from now, in force: %v %s", d, msgStatus)
	}
	if pubExp != "" || !strings.HasPrefix(spendExp, "2027-01-01") || legal != 0 {
		t.Fatalf("ask never expires, an existing end is kept, agents without exceptions are untouched: %q %q %d", pubExp, spendExp, legal)
	}
}
