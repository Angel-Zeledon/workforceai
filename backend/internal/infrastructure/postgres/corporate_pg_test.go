package postgres

import (
	"context"
	"os"
	"sync"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/approvalsla"
	"aiworkforce/backend/internal/extapproval"
	"aiworkforce/backend/internal/procurement"
	"aiworkforce/backend/internal/rollout"
)

// Migration 1320: waves, departments, readiness and the go / no-go decisions, per organization (RLS); a transition
// happens once even when two people press at the same time; the decisions cannot be rewritten.
func TestRolloutStorePgRLSTransitionsAndAppendOnlyDecisions(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &rollout.PG{DB: env.Store}
	now := time.Now().UTC().Truncate(time.Second)

	w := rollout.Wave{ID: "w1", Seq: 1, Name: "Piloto", Status: rollout.WavePlanned, CreatedBy: "u", CreatedAt: now,
		Criteria: rollout.Criteria{ObserveDays: 7, MinAdoptionPct: 50}}
	if err := st.PutWave(ctx, "org-a", w); err != nil {
		t.Fatal(err)
	}
	if err := st.PutAssignment(ctx, "org-a", rollout.Assignment{DeptID: "ven", WaveID: "w1", By: "u", At: now}); err != nil {
		t.Fatal(err)
	}
	if err := st.PutReadiness(ctx, "org-a", rollout.Readiness{DeptID: "ven", Item: "rules_set", Done: true, By: "u", At: now}); err != nil {
		t.Fatal(err)
	}
	got, err := st.Load(ctx, "org-a")
	if err != nil || len(got.Waves) != 1 || len(got.Assignments) != 1 || len(got.Readiness) != 1 || got.Waves[0].Criteria.ObserveDays != 7 {
		t.Fatalf("%+v %v", got, err)
	}
	if other, _ := st.Load(ctx, "org-b"); len(other.Waves)+len(other.Assignments)+len(other.Readiness) != 0 {
		t.Fatalf("org-b sees the plan of org-a: %+v", other)
	}
	// a department is in one wave only: assigning it again moves it
	if err := st.PutAssignment(ctx, "org-a", rollout.Assignment{DeptID: "ven", WaveID: "w1", By: "v", At: now}); err != nil {
		t.Fatal(err)
	}
	if got, _ := st.Load(ctx, "org-a"); len(got.Assignments) != 1 {
		t.Fatalf("%+v", got.Assignments)
	}

	// the same transition from two connections: exactly one wins
	var wg sync.WaitGroup
	wins := make(chan bool, 8)
	for i := 0; i < 8; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			nw := w
			nw.Status = rollout.WaveActive
			nw.StartedAt = &now
			nw.StartedBy = "u"
			ok, err := st.Transition(ctx, "org-a", rollout.WavePlanned, nw)
			if err != nil {
				t.Error(err)
			}
			wins <- ok
		}()
	}
	wg.Wait()
	close(wins)
	n := 0
	for ok := range wins {
		if ok {
			n++
		}
	}
	if n != 1 {
		t.Fatalf("%d transitions won, want exactly 1", n)
	}

	d := rollout.Decision{ID: "d1", WaveID: "w1", Kind: "go", Reason: "todo bien", Actor: "boss", At: now}
	if err := st.AddDecision(ctx, "org-a", d); err != nil {
		t.Fatal(err)
	}
	if got, _ := st.Load(ctx, "org-a"); len(got.Decisions) != 1 || got.Decisions[0].Actor != "boss" {
		t.Fatalf("%+v", got.Decisions)
	}
	if other, _ := st.Load(ctx, "org-b"); len(other.Decisions) != 0 {
		t.Fatal("org-b sees the decisions of org-a")
	}
	// the application role cannot rewrite or erase a decision
	if err := env.Store.WithOrgTx(ctx, "org-a", func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `UPDATE rollout_decisions SET actor='evil'`)
		return err
	}); err == nil {
		t.Fatal("a decision was rewritten")
	}
	if err := env.Store.WithOrgTx(ctx, "org-a", func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM rollout_decisions`)
		return err
	}); err == nil {
		t.Fatal("a decision was erased")
	}
}

// Migration 1321: invoices (unique number per organization, status rules) and the annual budget whose months can
// never add up to more than the year, nor be negative, whatever the service does.
func TestProcurementStorePgInvoicesAndAnnualBudgetChecks(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &procurement.PG{DB: env.Store}
	now := time.Now().UTC().Truncate(time.Second)

	in := procurement.Invoice{ID: "i1", Number: "F-1", PONumber: "PO-1", Currency: "MXN", IssueDate: "2027-01-10", DueDate: "2027-02-09",
		PaymentTermsDays: 30, AmountCents: 100000, TaxCents: 16000, TotalCents: 116000, LegalName: "Acme SA", TaxID: "XAXX010101000",
		Status: "issued", CreatedBy: "ops", CreatedAt: now}
	if err := st.AddInvoice(ctx, "org-a", in); err != nil {
		t.Fatal(err)
	}
	dup := in
	dup.ID = "i2"
	if err := st.AddInvoice(ctx, "org-a", dup); err == nil {
		t.Fatal("two invoices with the same number in one organization")
	}
	if err := st.AddInvoice(ctx, "org-b", dup); err != nil { // the number is per organization
		t.Fatalf("another organization may reuse the number: %v", err)
	}
	if l, _ := st.Invoices(ctx, "org-a"); len(l) != 1 || l[0].TotalCents != 116000 {
		t.Fatalf("%+v", l)
	}
	if _, err := st.GetInvoice(ctx, "org-b", "i1"); err == nil {
		t.Fatal("org-b reads the invoice of org-a")
	}
	paid := in
	paid.Status, paid.PaidAt = "paid", &now
	if ok, err := st.SetInvoiceStatus(ctx, "org-a", "i1", "issued", paid); err != nil || !ok {
		t.Fatalf("%v %v", ok, err)
	}
	if ok, _ := st.SetInvoiceStatus(ctx, "org-a", "i1", "issued", paid); ok { // it is no longer issued
		t.Fatal("paid twice")
	}

	months := func(v ...int64) [12]int64 {
		var m [12]int64
		copy(m[:], v)
		return m
	}
	plan := procurement.Plan{FiscalYear: 2027, StartMonth: 1, Currency: "MXN", TotalCents: 1000, Status: "draft", UpdatedBy: "fin", UpdatedAt: now,
		Lines: []procurement.Line{{DeptID: "ven", AnnualCents: 100, MonthsCents: months(60, 40)}}}
	if ok, err := st.SavePlan(ctx, "org-a", plan, ""); err != nil || !ok {
		t.Fatalf("%v %v", ok, err)
	}
	if ok, _ := st.SavePlan(ctx, "org-a", plan, ""); ok {
		t.Fatal("a second plan for the same year was created")
	}
	got, ok, err := st.Plan(ctx, "org-a", 2027)
	if err != nil || !ok || len(got.Lines) != 1 || got.Lines[0].MonthsCents[0] != 60 {
		t.Fatalf("%+v %v %v", got, ok, err)
	}
	if _, ok, _ := st.Plan(ctx, "org-b", 2027); ok {
		t.Fatal("org-b reads the budget of org-a")
	}
	bad := plan
	bad.Lines = []procurement.Line{{DeptID: "ven", AnnualCents: 100, MonthsCents: months(70, 70)}} // 140 > 100
	if ok, err := st.SavePlan(ctx, "org-a", bad, "draft"); err == nil && ok {
		t.Fatal("months over the annual amount were stored")
	}
	neg := plan
	neg.Lines = []procurement.Line{{DeptID: "ven", AnnualCents: 100, MonthsCents: months(150, -50)}}
	if ok, err := st.SavePlan(ctx, "org-a", neg, "draft"); err == nil && ok {
		t.Fatal("a negative month was stored")
	}
	// a failed save leaves the previous lines in place (it is one transaction)
	if got, _, _ := st.Plan(ctx, "org-a", 2027); len(got.Lines) != 1 || got.Lines[0].MonthsCents[0] != 60 {
		t.Fatalf("the failed save damaged the plan: %+v", got)
	}
}

// Migration 1322: the plazos of the approvals, per organization and department.
func TestApprovalSLAStorePgRLS(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &approvalsla.PG{DB: env.Store}
	for _, c := range []approvalsla.Config{{LevelHours: 24, RemindHours: 12}, {DeptID: "ven", LevelHours: 8, RemindHours: 4}} {
		if err := st.Put(ctx, "org-a", c, "boss"); err != nil {
			t.Fatal(err)
		}
	}
	if err := st.Put(ctx, "org-a", approvalsla.Config{DeptID: "ven", LevelHours: 6}, "boss"); err != nil { // replaces
		t.Fatal(err)
	}
	l, err := st.List(ctx, "org-a")
	if err != nil || len(l) != 2 {
		t.Fatalf("%+v %v", l, err)
	}
	if other, _ := st.List(ctx, "org-b"); len(other) != 0 {
		t.Fatalf("org-b sees the plazos of org-a: %+v", other)
	}
	if err := st.Put(ctx, "org-a", approvalsla.Config{DeptID: "x", LevelHours: 0}, "boss"); err == nil {
		t.Fatal("a plazo of 0 hours was stored")
	}
	if err := st.Delete(ctx, "org-b", "ven"); err != nil {
		t.Fatal(err)
	}
	if l, _ := st.List(ctx, "org-a"); len(l) != 2 {
		t.Fatal("org-b erased a plazo of org-a")
	}
	if err := st.Delete(ctx, "org-a", "ven"); err != nil {
		t.Fatal(err)
	}
	if l, _ := st.List(ctx, "org-a"); len(l) != 1 {
		t.Fatalf("%+v", l)
	}
}

// Migration 1323: the signing secret (sealed, one per organization) and the ledger that makes a replayed external
// decision count once.
func TestExternalApprovalLedgerAndSigningPg(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	led := &extapproval.PG{DB: env.Store}

	prev, claimed, err := led.Claim(ctx, "org-a", "ap1", "PO-1", "approve", "u-boss")
	if err != nil || !claimed {
		t.Fatalf("%+v %v %v", prev, claimed, err)
	}
	var wg sync.WaitGroup
	won := make(chan bool, 8)
	for i := 0; i < 8; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			_, c, err := led.Claim(ctx, "org-a", "ap1", "PO-2", "approve", "u-boss")
			if err != nil {
				t.Error(err)
			}
			won <- c
		}()
	}
	wg.Wait()
	close(won)
	n := 0
	for c := range won {
		if c {
			n++
		}
	}
	if n != 1 {
		t.Fatalf("%d claims won the same reference, want 1", n)
	}
	prev, claimed, err = led.Claim(ctx, "org-a", "ap1", "PO-1", "reject", "u-other")
	if err != nil || claimed || prev.Decision != "approve" || prev.Person != "u-boss" {
		t.Fatalf("a replay returns the first decision: %+v %v %v", prev, claimed, err)
	}
	if _, claimed, _ := led.Claim(ctx, "org-b", "ap1", "PO-1", "approve", "u-boss"); !claimed {
		t.Fatal("the reference of org-a blocks org-b")
	}
	if err := led.Release(ctx, "org-a", "ap1", "PO-1"); err != nil {
		t.Fatal(err)
	}
	if _, claimed, _ := led.Claim(ctx, "org-a", "ap1", "PO-1", "approve", "u-boss"); !claimed {
		t.Fatal("a released reference is free again")
	}

	if err := led.Put(ctx, "org-a", []byte("sealed-secret"), "…abcd", "ti"); err != nil {
		t.Fatal(err)
	}
	if b, ok, err := led.Get(ctx, "org-a"); err != nil || !ok || string(b) != "sealed-secret" {
		t.Fatalf("%q %v %v", b, ok, err)
	}
	if _, ok, _ := led.Get(ctx, "org-b"); ok {
		t.Fatal("org-b reads the secret of org-a")
	}
	if err := led.Put(ctx, "org-a", []byte("rotated"), "…wxyz", "ti"); err != nil { // rotating replaces
		t.Fatal(err)
	}
	if b, _, _ := led.Get(ctx, "org-a"); string(b) != "rotated" {
		t.Fatalf("%q", b)
	}
	if err := led.Delete(ctx, "org-a"); err != nil {
		t.Fatal(err)
	}
	if _, ok, _ := led.Get(ctx, "org-a"); ok {
		t.Fatal("the secret survived Delete")
	}
}

// The down files drop what the up files made, and the up files can run again.
func TestCorporateMigrationsDownAndUp(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	owner := env.owner(t)
	for _, m := range []struct{ up, down, table string }{
		{"1320_rollout_waves", "1320_rollout_waves_down", "rollout_waves"},
		{"1321_procurement", "1321_procurement_down", "annual_budget_lines"},
		{"1322_approval_sla", "1322_approval_sla_down", "approval_sla"},
		{"1323_ext_approval_signed", "1323_ext_approval_signed_down", "ext_approval_decisions"},
	} {
		down, err := os.ReadFile("../../../migrations/down/" + m.down + ".sql")
		if err != nil {
			t.Fatal(err)
		}
		if _, err := owner.Exec(ctx, string(down)); err != nil {
			t.Fatalf("%s: %v", m.down, err)
		}
		var reg *string
		_ = owner.QueryRow(ctx, `SELECT to_regclass('`+m.table+`')::text`).Scan(&reg)
		if reg != nil {
			t.Fatalf("%s left the table %s", m.down, *reg)
		}
		up, err := migrationsFS.ReadFile("migrations/" + m.up + ".sql")
		if err != nil {
			t.Fatal(err)
		}
		for i := 0; i < 2; i++ { // idempotent
			if _, err := owner.Exec(ctx, string(up)); err != nil {
				t.Fatalf("%s up after down (%d): %v", m.up, i, err)
			}
		}
		var forced bool
		_ = owner.QueryRow(ctx, `SELECT relforcerowsecurity FROM pg_class WHERE relname=$1`, m.table).Scan(&forced)
		if !forced {
			t.Errorf("%s: row level security is not forced after the up", m.table)
		}
	}
}
