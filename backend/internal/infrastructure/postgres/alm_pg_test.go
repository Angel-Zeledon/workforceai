package postgres

import (
	"context"
	"errors"
	"os"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/evalcenter"
	"aiworkforce/backend/internal/promotion"
)

// Migrations 1260 (evaluation center) and 1261 (environments and promotion): round trips, tenant isolation, append-only
// runs and records, one pending request per agent, an override always has its reason, and the migrations run twice and
// go down (needs TEST_DATABASE_URL).
func TestEvalCenterAndPromotionStores(t *testing.T) {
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
	for _, f := range []string{"migrations/1260_eval_center.sql", "migrations/1261_agent_environments.sql", "migrations/1262_environments_pin.sql"} {
		sql, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := admin.Exec(ctx, string(sql)); err != nil { // already applied by Open: a second run changes nothing
			t.Fatalf("idempotent %s: %v", f, err)
		}
	}

	// ---- evaluation sets and runs ----
	es := &evalcenter.PgStore{DB: env.Store}
	set := evalcenter.Set{ID: "evs_1", OfficeID: "ventas", Name: "Descuentos", Revision: 1, CreatedBy: "maria", UpdatedBy: "maria", CreatedAt: now, UpdatedAt: now,
		Cases: []evalcenter.Case{{ID: "c1", Title: "t", Prompt: "p", Facts: []string{"10%"}, Forbidden: []string{"30%"}, MustCite: true, Rubric: "amable"}}}
	if err := es.PutSet(ctx, "org-a", set, 0); err != nil {
		t.Fatal(err)
	}
	if err := es.PutSet(ctx, "org-a", set, 0); err == nil {
		t.Fatal("creating the same set twice must fail")
	}
	set.Revision, set.Name = 2, "Descuentos v2"
	if err := es.PutSet(ctx, "org-a", set, 1); err != nil {
		t.Fatal(err)
	}
	if err := es.PutSet(ctx, "org-a", set, 1); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("a write over a stale revision must conflict: %v", err)
	}
	got, err := es.GetSet(ctx, "org-a", "evs_1")
	if err != nil || got.Revision != 2 || got.Name != "Descuentos v2" || len(got.Cases) != 1 || got.Cases[0].Forbidden[0] != "30%" || !got.Cases[0].MustCite {
		t.Fatalf("get: %+v %v", got, err)
	}
	if _, err := es.GetSet(ctx, "org-b", "evs_1"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another organization must not see the set: %v", err)
	}
	if l, _ := es.ListSets(ctx, "org-b"); len(l) != 0 {
		t.Fatalf("%+v", l)
	}
	run := evalcenter.Run{ID: "evr_1", SetID: "evs_1", SetName: "Descuentos v2", SetRevision: 2, SetOffice: "ventas", AgentID: "bot", Version: 4, ConfigHash: "abc",
		Status: evalcenter.RunDone, Total: 1, Passed: 1, Score: 100, CreatedBy: "maria", CreatedAt: now, FinishedAt: now,
		Results: []evalcenter.CaseResult{{CaseID: "c1", Verdict: evalcenter.VerdictPass, Checks: []evalcenter.CheckResult{{Kind: evalcenter.CheckFact, Item: "10%", Ok: true}}}}}
	if err := es.AddRun(ctx, "org-a", run); err != nil {
		t.Fatal(err)
	}
	runs, err := es.ListRuns(ctx, "org-a", "bot", "evs_1", 10)
	if err != nil || len(runs) != 1 || runs[0].ConfigHash != "abc" || runs[0].Version != 4 || runs[0].Results[0].Checks[0].Item != "10%" {
		t.Fatalf("runs: %+v %v", runs, err)
	}
	if other, _ := es.ListRuns(ctx, "org-b", "bot", "", 10); len(other) != 0 {
		t.Fatalf("%+v", other)
	}
	if g, err := es.GetRun(ctx, "org-a", "evr_1"); err != nil || g.Score != 100 {
		t.Fatalf("%+v %v", g, err)
	}
	if err := env.exec(ctx, "org-a", `UPDATE eval_runs SET score=0`); err == nil {
		t.Fatal("eval_runs must be append-only")
	}
	if err := env.exec(ctx, "org-a", `DELETE FROM eval_runs`); err == nil {
		t.Fatal("eval_runs must not be deletable by app_user")
	}

	// ---- environments and promotion ----
	ps := &promotion.PgStore{DB: env.Store}
	if err := ps.PutPointer(ctx, "org-a", promotion.Pointer{AgentID: "bot", Env: promotion.EnvTest, Version: 4, ConfigHash: "abc", SetBy: "ana", SetAt: now}); err != nil {
		t.Fatal(err)
	}
	if err := ps.PutPointer(ctx, "org-a", promotion.Pointer{AgentID: "bot", Env: promotion.EnvTest, Version: 5, ConfigHash: "def", SetBy: "ana", SetAt: now}); err != nil {
		t.Fatal(err)
	}
	if p, _ := ps.Pointers(ctx, "org-a", "bot"); len(p) != 1 || p[0].Version != 5 {
		t.Fatalf("pointers: %+v", p)
	}
	if p, _ := ps.Pointers(ctx, "org-b", "bot"); len(p) != 0 {
		t.Fatalf("%+v", p)
	}
	gate := promotion.Gate{Passed: false, Items: []promotion.GateItem{{SetID: "evs_1", SetName: "Descuentos", MinScore: 80, Status: promotion.GateNotRun, RequiredBy: []string{"ventas"}}}, Explanation: "falta"}
	pr := promotion.Promotion{ID: "prm_1", AgentID: "bot", OfficeID: "ventas", Kind: promotion.KindPromote, FromEnv: promotion.EnvTest, ToEnv: promotion.EnvProduction,
		Version: 5, ConfigHash: "def", BaseVersion: 2, Author: "ana", Status: promotion.StatusPending, RequestedBy: "ana", RequestedAt: now, Gate: &gate,
		Diff:     []promotion.Change{{Field: "instructions", From: []byte(`"a"`), To: []byte(`"b"`)}},
		Bindings: []promotion.Binding{{AgentID: "bot", Env: promotion.EnvProduction, Connector: "erp", ConnectionID: "c1"}}}
	if err := ps.AddPromotion(ctx, "org-a", pr); err != nil {
		t.Fatal(err)
	}
	second := pr
	second.ID = "prm_2"
	if err := ps.AddPromotion(ctx, "org-a", second); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("a second pending request for the same agent must conflict: %v", err)
	}
	got2, err := ps.GetPromotion(ctx, "org-a", "prm_1")
	if err != nil || got2.Gate == nil || got2.Gate.Items[0].Status != promotion.GateNotRun || got2.Diff[0].Field != "instructions" || got2.BaseVersion != 2 || len(got2.Bindings) != 1 {
		t.Fatalf("get: %+v %v", got2, err)
	}
	if _, err := ps.GetPromotion(ctx, "org-b", "prm_1"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("%v", err)
	}
	// an override without its reason is refused by the database itself
	bad := got2
	bad.Status, bad.Override, bad.OverrideReason = promotion.StatusApplied, true, "corto"
	if err := ps.UpdatePromotion(ctx, "org-a", bad, promotion.StatusPending); err == nil {
		t.Fatal("an override needs its written reason")
	}
	done := got2
	d := now.Add(time.Minute)
	done.Status, done.DecidedBy, done.DecidedAt, done.Override, done.OverrideReason = promotion.StatusApplied, "lider", &d, true, "incidente en producción con un cliente"
	done.Sole = true
	if err := ps.UpdatePromotion(ctx, "org-a", done, promotion.StatusPending); err != nil {
		t.Fatal(err)
	}
	if err := ps.UpdatePromotion(ctx, "org-a", done, promotion.StatusPending); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("a request is decided once: %v", err)
	}
	if l, _ := ps.ListPromotions(ctx, "org-a", "bot", promotion.StatusApplied, 10); len(l) != 1 || !l[0].Override || !l[0].Sole {
		t.Fatalf("%+v", l)
	}
	if err := ps.AddPromotion(ctx, "org-a", second); err != nil { // nothing pending any more
		t.Fatalf("a new request after the decision: %v", err)
	}
	if err := env.exec(ctx, "org-a", `DELETE FROM agent_promotions`); err == nil {
		t.Fatal("the record of promotions must not be deletable")
	}

	// requirements: one per (department, set)
	rq := promotion.Requirement{ID: "req_1", OfficeID: "ventas", SetID: "evs_1", MinScore: 80, CreatedBy: "lider", CreatedAt: now}
	if err := ps.PutRequirement(ctx, "org-a", rq); err != nil {
		t.Fatal(err)
	}
	dup := rq
	dup.ID = "req_2"
	if err := ps.PutRequirement(ctx, "org-a", dup); err == nil {
		t.Fatal("the same department cannot require the same set twice")
	}
	rq.MinScore = 90
	if err := ps.PutRequirement(ctx, "org-a", rq); err != nil {
		t.Fatal(err)
	}
	if l, _ := ps.ListRequirements(ctx, "org-a"); len(l) != 1 || l[0].MinScore != 90 {
		t.Fatalf("%+v", l)
	}
	if l, _ := ps.ListRequirements(ctx, "org-b"); len(l) != 0 {
		t.Fatalf("%+v", l)
	}
	if err := env.exec(ctx, "org-a", `UPDATE promotion_requirements SET min_score=0`); err == nil {
		t.Fatal("a minimum score of 0 must be refused")
	}
	if r, err := ps.GetRequirement(ctx, "org-a", "req_1"); err != nil || r.OfficeID != "ventas" {
		t.Fatalf("%+v %v", r, err)
	}

	// bindings
	if err := ps.PutBinding(ctx, "org-a", promotion.Binding{AgentID: "bot", Env: promotion.EnvTest, Connector: "erp", ConnectionID: "sandbox", SetBy: "ana", SetAt: now}); err != nil {
		t.Fatal(err)
	}
	if err := ps.PutBinding(ctx, "org-a", promotion.Binding{AgentID: "bot", Env: promotion.EnvProduction, Connector: "erp", ConnectionID: "real", SetBy: "lider", SetAt: now}); err != nil {
		t.Fatal(err)
	}
	if b, _ := ps.Bindings(ctx, "org-a", "bot"); len(b) != 2 || b[0].ConnectionID != "real" {
		t.Fatalf("%+v", b)
	}
	if err := ps.DeleteBinding(ctx, "org-a", "bot", promotion.EnvTest, "erp"); err != nil {
		t.Fatal(err)
	}
	if err := ps.DeleteBinding(ctx, "org-a", "bot", promotion.EnvTest, "erp"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("%v", err)
	}
	if err := ps.DeleteRequirement(ctx, "org-a", "req_1"); err != nil {
		t.Fatal(err)
	}

	// the environment a request runs in survives a restart (migration 1262)
	if err := env.Store.PutRunMeta(ctx, "org-a", application.RunMeta{RequestID: "req-env", Env: "draft", RemovedTaskIDs: []string{}}); err != nil {
		t.Fatal(err)
	}
	if m, err := env.Store.GetRunMeta(ctx, "org-a", "req-env"); err != nil || m.Env != "draft" {
		t.Fatalf("run meta env: %+v %v", m, err)
	}
	if err := env.Store.PutRunMeta(ctx, "org-a", application.RunMeta{RequestID: "req-live", RemovedTaskIDs: []string{}}); err != nil {
		t.Fatal(err)
	}
	if m, _ := env.Store.GetRunMeta(ctx, "org-a", "req-live"); m.Env != "" {
		t.Fatalf("live traffic has no environment mark: %+v", m)
	}

	for _, f := range []string{"../../../migrations/down/1262_environments_pin_down.sql", "../../../migrations/down/1261_agent_environments_down.sql", "../../../migrations/down/1260_eval_center_down.sql"} {
		down, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := env.owner(t).Exec(ctx, string(down)); err != nil {
			t.Fatalf("down %s: %v", f, err)
		}
	}
}
