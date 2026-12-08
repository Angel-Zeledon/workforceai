package postgres

import (
	"context"
	"os"
	"testing"
	"time"

	"aiworkforce/backend/internal/contract"
	"aiworkforce/backend/internal/policy"
)

// Migration 1030: the limits and the contract of an organization are stored per organization and isolated by
// Row-Level Security; the plan 'corporate' is accepted; the consumption sums the ledger of the period; the down
// migration removes the tables and leaves no 'corporate' plan behind.
func TestPGOrgContracts(t *testing.T) {
	env := testStore(t)
	st := env.Store
	ctx := context.Background()
	seedOrg(t, st, "org-a")
	seedOrg(t, st, "org-b")
	owner := env.owner(t)
	cs := &contract.PG{DB: st}

	if _, ok, err := cs.GetLimits(ctx, "org-a"); err != nil || ok {
		t.Fatalf("no limits yet: %v %v", ok, err)
	}
	if err := cs.PutLimits(ctx, "org-a", policy.OrgLimits{Seats: 900, Agents: 400, Departments: 50, Concurrency: 60, PoolAnnual: 120000}, "ctl"); err != nil {
		t.Fatal(err)
	}
	if err := cs.PutLimits(ctx, "org-a", policy.OrgLimits{Seats: 1000, Agents: 400, Departments: 50, Concurrency: 60, PoolAnnual: 120000}, "ctl"); err != nil { // upsert
		t.Fatal(err)
	}
	l, ok, err := cs.GetLimits(ctx, "org-a")
	if err != nil || !ok || l.Seats != 1000 || l.PoolAnnual != 120000 || l.Agents != 400 {
		t.Fatalf("limits %+v %v %v", l, ok, err)
	}
	if _, ok, _ := cs.GetLimits(ctx, "org-b"); ok {
		t.Fatal("another organization's limits must not exist")
	}

	start := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
	end := time.Date(2026, 12, 31, 0, 0, 0, 0, time.UTC)
	c := contract.Contract{OrgID: "org-a", TermStart: &start, TermEnd: &end, Currency: "MXN", RatePerCostUSD: 18.5, OverageRule: contract.RuleWarnAndApprove,
		BillingContact: "Ana", PONumber: "PO-1", InvoiceEmail: "f@x.test", TaxID: "TAX1", PaymentTermsDays: 60, UpdatedBy: "ctl"}
	if err := cs.PutContract(ctx, c); err != nil {
		t.Fatal(err)
	}
	got, ok, err := cs.GetContract(ctx, "org-a")
	if err != nil || !ok || got.Currency != "MXN" || got.RatePerCostUSD != 18.5 || got.PONumber != "PO-1" || got.PaymentTermsDays != 60 ||
		got.TermStart == nil || !got.TermStart.Equal(start) || got.OverageRule != contract.RuleWarnAndApprove {
		t.Fatalf("contract %+v %v %v", got, ok, err)
	}
	if err := cs.PutContract(ctx, contract.Contract{OrgID: "org-a", Currency: "USD", RatePerCostUSD: 1, OverageRule: "nope"}); err == nil {
		t.Fatal("an unknown overage rule must be refused")
	}

	// the plan accepts 'corporate'
	if _, err := owner.Exec(ctx, `INSERT INTO org_plans (org_id, plan, cap_usd) VALUES ('org-a','corporate',0)
		ON CONFLICT (org_id) DO UPDATE SET plan='corporate'`); err != nil {
		t.Fatalf("plan corporate: %v", err)
	}

	// the consumption sums the ledger of the period only
	for i, ts := range []time.Time{start.Add(48 * time.Hour), start.Add(72 * time.Hour), start.AddDate(-1, 0, 0)} {
		if _, err := owner.Exec(ctx, `INSERT INTO usage_entries (id, org_id, request_id, agent_id, kind, cost_usd, ts)
			VALUES ($1,'org-a','r','a','run',$2,$3)`, "u"+string(rune('a'+i)), 2.5, ts); err != nil {
			t.Fatal(err)
		}
	}
	v, err := contract.ViewOf(ctx, cs, "org-a", start.AddDate(0, 6, 0))
	if err != nil || !v.Active || v.Consumed != 92.5 || v.PoolPeriod != "annual" { // (2.5 + 2.5) x 18.5
		t.Fatalf("view %+v %v", v, err)
	}
	if other, _ := contract.ViewOf(ctx, cs, "org-b", time.Now()); other.Active {
		t.Fatal("org-b has no contract")
	}

	// the down migration
	down, err := os.ReadFile("../../../migrations/down/1030_org_contracts_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := owner.Exec(ctx, string(down)); err != nil {
		t.Fatalf("down: %v", err)
	}
	var n int
	if err := owner.QueryRow(ctx, `SELECT count(*) FROM information_schema.tables WHERE table_name IN ('org_limits','org_contracts')`).Scan(&n); err != nil || n != 0 {
		t.Fatalf("tables after down: %d %v", n, err)
	}
	if err := owner.QueryRow(ctx, `SELECT count(*) FROM org_plans WHERE plan='corporate'`).Scan(&n); err != nil || n != 0 {
		t.Fatalf("corporate plans after down: %d %v", n, err)
	}
	// and the up migration again restores them (idempotent)
	up, err := migrationsFS.ReadFile("migrations/1030_org_contracts.sql")
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ {
		if _, err := owner.Exec(ctx, string(up)); err != nil {
			t.Fatalf("up %d: %v", i, err)
		}
	}
}
