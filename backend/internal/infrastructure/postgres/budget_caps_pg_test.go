package postgres

import (
	"context"
	"os"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/budgetcaps"
	"aiworkforce/backend/internal/domain"
)

// Migrations 1060 and 1061 and the Postgres store of the modes, the period and the extra amounts: the caps that
// already exist are migrated to «pedir aprobación» (and the migration can run twice), a cap without a row is
// «approve», the period defaults to the month, an approved extra belongs to its period only, and an organization
// never sees another's rows (needs TEST_DATABASE_URL).
func TestBudgetCapsStore(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")

	admin, err := pgx.Connect(ctx, env.rawURL)
	if err != nil {
		t.Fatal(err)
	}
	defer admin.Close(ctx)
	// caps that existed before the migration (every one of them used to stop the work)
	if _, err := admin.Exec(ctx, `INSERT INTO department_limits (org_id, department, monthly_usd) VALUES ('org-a','ventas',100)`); err != nil {
		t.Fatal(err)
	}
	if _, err := admin.Exec(ctx, `INSERT INTO budget_caps (org_id, scope, scope_id, cap_usd) VALUES ('org-a','agent','ag1',5), ('org-a','request','rq1',1)`); err != nil {
		t.Fatal(err)
	}
	for _, f := range []string{"migrations/1060_budget_cap_modes.sql", "migrations/1061_budget_overage_requests.sql", "migrations/1060_budget_cap_modes.sql"} {
		sql, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := admin.Exec(ctx, string(sql)); err != nil { // already applied by Open: running again changes nothing
			t.Fatalf("%s: %v", f, err)
		}
	}

	svc := &budgetcaps.Service{Store: &budgetcaps.PgStore{DB: env.Store}}
	if m := svc.Mode(ctx, "org-a", domain.ScopeDepartment, "ventas"); m != domain.CapModeApprove {
		t.Fatalf("the migrated department cap asks for approval: %v", m)
	}
	sn, _ := svc.Store.Load(ctx, "org-a")
	if sn.Modes["department/ventas"] != domain.CapModeApprove || sn.Modes["agent/ag1"] != domain.CapModeApprove || len(sn.Modes) != 2 {
		t.Fatalf("existing caps migrated to approve, request caps left out: %v", sn.Modes)
	}
	if m := svc.Mode(ctx, "org-a", domain.ScopeAgent, "nuevo"); m != domain.CapModeApprove {
		t.Fatalf("no row = the default: %v", m)
	}
	if p := svc.Period(ctx, "org-a"); p.Kind != domain.PeriodMonthly {
		t.Fatalf("the period is monthly by default: %v", p)
	}

	if err := svc.SetMode(ctx, "org-a", domain.ScopeDepartment, "ventas", domain.CapModeStop, "owner"); err != nil {
		t.Fatal(err)
	}
	if err := svc.SetPeriod(ctx, "org-a", domain.BudgetPeriod{Kind: domain.PeriodFiscalYear, StartMonth: 7}, "owner"); err != nil {
		t.Fatal(err)
	}
	if svc.Mode(ctx, "org-a", domain.ScopeDepartment, "ventas") != domain.CapModeStop || svc.Period(ctx, "org-a").StartMonth != 7 {
		t.Fatal("mode and period round-trip")
	}

	since := time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC)
	svc.AskOverage(ctx, "org-a", application.OverageAsk{Scope: domain.ScopeDepartment, ScopeID: "ventas", PeriodStart: since, CapUSD: 100, SpentUSD: 100, NeededUSD: 101, SuggestedUSD: 10})
	svc.AskOverage(ctx, "org-a", application.OverageAsk{Scope: domain.ScopeDepartment, ScopeID: "ventas", PeriodStart: since, CapUSD: 100, SpentUSD: 100, NeededUSD: 101, SuggestedUSD: 10})
	pend, err := svc.Store.ListOverages(ctx, "org-a", budgetcaps.Pending)
	if err != nil || len(pend) != 1 || pend[0].OfficeID != "ventas" {
		t.Fatalf("one pending request: %v %v", pend, err)
	}
	if _, err := svc.Resolve(ctx, "org-a", pend[0].ID, true, 25, "lead"); err != nil {
		t.Fatal(err)
	}
	if x := svc.Extra(ctx, "org-a", domain.ScopeDepartment, "ventas", since); x != 25 {
		t.Fatalf("extra of the period: %v", x)
	}
	if x := svc.Extra(ctx, "org-a", domain.ScopeDepartment, "ventas", since.AddDate(0, 1, 0)); x != 0 {
		t.Fatalf("not for the next period: %v", x)
	}
	if other, _ := svc.Store.Load(ctx, "org-b"); len(other.Modes) != 0 || len(other.Extras) != 0 || other.Period.Kind == domain.PeriodFiscalYear {
		t.Fatalf("isolation: %+v", other)
	}
}
