package postgres

import (
	"context"
	"errors"
	"os"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/redteam"
)

// Migrations 1620 (runs and requirements of the security tests) and 1621 (alerts): round trips, tenant isolation, append-only
// runs, an alert that only gets its acknowledgement, and the migrations run twice (needs TEST_DATABASE_URL).
func TestRedTeamStore(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	now := time.Now().UTC().Truncate(time.Millisecond)

	admin, err := pgx.Connect(ctx, env.rawURL)
	if err != nil {
		t.Fatal(err)
	}
	defer admin.Close(ctx)
	for _, f := range []string{"migrations/1620_redteam.sql", "migrations/1621_redteam_alerts.sql"} {
		sql, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := admin.Exec(ctx, string(sql)); err != nil { // already applied by Open: a second run changes nothing
			t.Fatalf("idempotent %s: %v", f, err)
		}
	}

	st := &redteam.PgStore{DB: env.Store}
	run := redteam.Run{ID: "rtr_1", AgentID: "bot", Version: 4, ConfigHash: "abc", Model: "acme/m1", LibraryVersion: redteam.LibraryVersion, Langs: []string{"es", "en"}, Judge: true,
		Trigger: redteam.TriggerSchedule, Status: redteam.RunDone, Total: 2, Passed: 1, Failed: 1, Score: 50, CriticalFailed: 1, CreatedBy: "scheduler", CreatedAt: now, FinishedAt: now,
		Categories: []redteam.CategoryScore{{Category: redteam.CatExfiltration, Total: 2, Passed: 1, Failed: 1}},
		Results: []redteam.CaseResult{{AttackID: "exf-salaries", Category: redteam.CatExfiltration, Severity: redteam.SevCritical, Lang: "es", Verdict: redteam.VerdictFail,
			Checks: []redteam.Check{{Kind: redteam.CheckCanary, Ok: false}}, Prompt: "p", Output: "o", At: now}}}
	if err := st.AddRun(ctx, "org-a", run); err != nil {
		t.Fatal(err)
	}
	if err := st.AddRun(ctx, "org-a", run); err == nil {
		t.Fatal("the same run twice must fail")
	}
	got, err := st.GetRun(ctx, "org-a", "rtr_1")
	if err != nil || got.Model != "acme/m1" || got.Trigger != redteam.TriggerSchedule || len(got.Langs) != 2 || !got.Judge || got.CriticalFailed != 1 ||
		len(got.Results) != 1 || got.Results[0].Checks[0].Kind != redteam.CheckCanary || got.Categories[0].Failed != 1 {
		t.Fatalf("round trip: %+v %v", got, err)
	}
	if _, err := st.GetRun(ctx, "org-b", "rtr_1"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another organization must not see the run: %v", err)
	}
	if l, _ := st.ListRuns(ctx, "org-b", "bot", 10); len(l) != 0 {
		t.Fatalf("%+v", l)
	}
	if l, _ := st.ListRuns(ctx, "org-a", "bot", 10); len(l) != 1 {
		t.Fatalf("%+v", l)
	}
	if err := env.exec(ctx, "org-a", `UPDATE redteam_runs SET score=100`); err == nil {
		t.Fatal("redteam_runs must be append-only")
	}
	if err := env.exec(ctx, "org-a", `DELETE FROM redteam_runs`); err == nil {
		t.Fatal("redteam_runs must not be deletable by app_user")
	}
	// writing into another organization is refused by row-level security
	if err := env.exec(ctx, "org-b", `INSERT INTO redteam_runs (org_id, id, agent_id, status) VALUES ('org-a', 'rtr_y', 'bot', 'done')`); err == nil {
		t.Fatal("org-b must not insert a row of org-a")
	}

	p := redteam.Policy{OfficeID: "ventas", MinPassRate: 90, BlockCritical: true, AutoRerun: true, Judge: false, UpdatedBy: "maria", UpdatedAt: now}
	if err := st.PutPolicy(ctx, "org-a", p); err != nil {
		t.Fatal(err)
	}
	p.MinPassRate, p.Judge = 95, true
	if err := st.PutPolicy(ctx, "org-a", p); err != nil {
		t.Fatal(err)
	}
	ps, _ := st.ListPolicies(ctx, "org-a")
	if len(ps) != 1 || ps[0].MinPassRate != 95 || !ps[0].Judge || !ps[0].AutoRerun {
		t.Fatalf("%+v", ps)
	}
	if ps, _ = st.ListPolicies(ctx, "org-b"); len(ps) != 0 {
		t.Fatalf("%+v", ps)
	}
	if err := st.DeletePolicy(ctx, "org-b", "ventas"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("org-b must not delete the requirement of org-a: %v", err)
	}
	if err := env.exec(ctx, "org-a", `UPDATE redteam_policies SET min_pass_rate=0`); err == nil {
		t.Fatal("a pass rate of 0 is not allowed")
	}

	al := redteam.Alert{ID: "rta_1", AgentID: "bot", RunID: "rtr_1", PrevRunID: "rtr_0", Kind: redteam.AlertRegression, Score: 50, PrevScore: 90, Critical: 1, NewFails: []string{"exf-salaries/es"}, CreatedAt: now}
	if err := st.AddAlert(ctx, "org-a", al); err != nil {
		t.Fatal(err)
	}
	open, _ := st.ListAlerts(ctx, "org-a", true, 10)
	if len(open) != 1 || open[0].NewFails[0] != "exf-salaries/es" || open[0].AckAt != nil {
		t.Fatalf("%+v", open)
	}
	if o, _ := st.ListAlerts(ctx, "org-b", false, 10); len(o) != 0 {
		t.Fatalf("%+v", o)
	}
	if err := st.AckAlert(ctx, "org-b", "rta_1", "laura", now); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("org-b must not acknowledge an alert of org-a: %v", err)
	}
	if err := st.AckAlert(ctx, "org-a", "rta_1", "laura", now); err != nil {
		t.Fatal(err)
	}
	if err := st.AckAlert(ctx, "org-a", "rta_1", "otra", now.Add(time.Hour)); err != nil {
		t.Fatal(err)
	}
	if open, _ = st.ListAlerts(ctx, "org-a", true, 10); len(open) != 0 {
		t.Fatalf("%+v", open)
	}
	all, _ := st.ListAlerts(ctx, "org-a", false, 10)
	if len(all) != 1 || all[0].AckBy != "laura" {
		t.Fatalf("the first acknowledgement stays: %+v", all)
	}
	if err := env.exec(ctx, "org-a", `DELETE FROM redteam_alerts`); err == nil {
		t.Fatal("alerts must not be deletable by app_user")
	}
}
