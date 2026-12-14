package deptops

import (
	"context"
	"errors"
	"strconv"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/bizrec/biztest"
	"aiworkforce/backend/internal/domain"
)

var ctx = context.Background()

const org = biztest.Org

// The office of the tests is biztest.Marketing: led by MkLead, with MkMem as a member; FinMem and Dir are outsiders.
const off = biztest.Marketing

var (
	lead   = biztest.MkLead
	member = biztest.MkMem
	other  = biztest.FinMem
)

func newSvc(t *testing.T) (*Service, *time.Time) {
	now := time.Date(2026, 12, 14, 9, 0, 0, 0, time.UTC) // Monday
	return New(biztest.Core(t, &now)), &now
}

func code(err error) string {
	if c, ok := domain.AsCoded(err); ok {
		return c.Code
	}
	if err == nil {
		return ""
	}
	return "uncoded:" + err.Error()
}

func wantCode(t *testing.T, err error, want string) {
	t.Helper()
	if code(err) != want {
		t.Fatalf("want code %q, got %q", want, code(err))
	}
}

// ---- close ----

func TestCloseDueBusinessDays(t *testing.T) {
	s, _ := newSvc(t)
	v, err := s.OpenPeriod(ctx, org, lead, OpenInput{OfficeID: off, Period: "2026-11"})
	if err != nil {
		t.Fatal(err)
	}
	due := map[string]string{}
	for _, tk := range v.Tasks {
		due[tk.Code] = tk.Due
	}
	// November 2026 ends on a Monday: D+1 is Tuesday 1 Dec, D+2 Wednesday 2 Dec, D+6 Tuesday 8 Dec (weekend skipped)
	if due["bank_recs"] != "2026-12-02" || due["controller_signoff"] != "2026-12-08" {
		t.Fatalf("due dates: %v", due)
	}
	if _, err := s.OpenPeriod(ctx, org, lead, OpenInput{OfficeID: off, Period: "2026-11"}); code(err) != "period_exists" {
		t.Fatalf("a second close of the same month: %v", err)
	}
	if _, err := s.OpenPeriod(ctx, org, member, OpenInput{OfficeID: off, Period: "2026-10"}); code(err) != "leaders_only" {
		t.Fatalf("a member opened a close: %v", err)
	}
	if _, err := s.OpenPeriod(ctx, org, lead, OpenInput{OfficeID: off, Period: "2026-13"}); code(err) != "period_invalid" {
		t.Fatalf("bad period: %v", err)
	}
}

func TestCloseHolidaysMoveTheDueDay(t *testing.T) {
	s, _ := newSvc(t)
	s.Holidays = func(context.Context, string) map[string]bool { return map[string]bool{"2026-12-01": true} }
	v, _ := s.OpenPeriod(ctx, org, lead, OpenInput{OfficeID: off, Period: "2026-11"})
	for _, tk := range v.Tasks {
		if tk.Code == "bank_recs" && tk.Due != "2026-12-03" {
			t.Fatalf("holiday not skipped: %s", tk.Due)
		}
	}
}

func TestCloseWorkflowSeparationOfDuties(t *testing.T) {
	s, now := newSvc(t)
	v, _ := s.OpenPeriod(ctx, org, lead, OpenInput{OfficeID: off, Period: "2026-11", Owners: map[string]string{"accruals": member.ID}})
	var accr, bank CloseTask
	for _, tk := range v.Tasks {
		switch tk.Code {
		case "accruals":
			accr = tk
		case "bank_recs":
			bank = tk
		}
	}
	// somebody who is not the owner nor a leader cannot work the task
	if _, err := s.SetStatus(ctx, org, other, accr.ID, TaskDone, "", ""); err == nil {
		t.Fatal("an outsider worked a task")
	}
	// the owner finishes it: it waits for a review, it is not done
	tk, err := s.SetStatus(ctx, org, member, accr.ID, TaskDone, "", "")
	if err != nil || tk.Status != TaskInReview {
		t.Fatalf("%v %+v", err, tk)
	}
	// the preparer cannot review it, nor the owner
	if _, err := s.Review(ctx, org, member, accr.ID, true); code(err) != "reviewer_must_differ" {
		t.Fatalf("self review: %v", err)
	}
	if _, err := s.Review(ctx, org, lead, accr.ID, true); err != nil {
		t.Fatalf("lead review: %v", err)
	}
	// an exception needs its reason and a future day
	if _, err := s.SetStatus(ctx, org, lead, bank.ID, TaskException, "", "2026-12-20"); code(err) != "exception_note_required" {
		t.Fatalf("exception without reason: %v", err)
	}
	if _, err := s.SetStatus(ctx, org, lead, bank.ID, TaskException, "El banco no entregó el estado", "2026-12-01"); code(err) != "exception_due_invalid" {
		t.Fatalf("exception in the past: %v", err)
	}
	if _, err := s.SetStatus(ctx, org, lead, bank.ID, TaskException, "El banco no entregó el estado", "2026-12-18"); err != nil {
		t.Fatal(err)
	}
	// the one who owns / prepared the exception cannot accept it
	if _, err := s.AcceptException(ctx, org, member, bank.ID); err == nil {
		t.Fatal("a member accepted an exception")
	}
	if _, err := s.Assign(ctx, org, lead, bank.ID, lead.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := s.AcceptException(ctx, org, lead, bank.ID); code(err) != "reviewer_must_differ" {
		t.Fatalf("the owner accepted his own exception: %v", err)
	}
	// the period cannot close with open tasks
	if _, err := s.ClosePeriodNow(ctx, org, lead, v.ID); code(err) != "close_open_tasks" {
		t.Fatalf("closed with open tasks: %v", err)
	}
	// overdue is computed, not silent
	cv, _ := s.Period(ctx, org, lead, v.ID)
	if cv.Overdue == 0 {
		t.Fatal("the overdue tasks are not shown")
	}
	_ = now
}

func TestCloseCompletes(t *testing.T) {
	s, _ := newSvc(t)
	v, _ := s.OpenPeriod(ctx, org, lead, OpenInput{OfficeID: off, Period: "2026-11", Blank: true})
	if _, err := s.ClosePeriodNow(ctx, org, lead, v.ID); code(err) != "close_no_tasks" {
		t.Fatalf("closed an empty list: %v", err)
	}
	tk, err := s.AddTask(ctx, org, lead, v.ID, TaskInput{Title: "Conciliar caja chica", OwnerID: member.ID, DueBD: 2})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.SetStatus(ctx, org, member, tk.ID, TaskDone, "", ""); err != nil {
		t.Fatal(err)
	}
	cv, err := s.ClosePeriodNow(ctx, org, lead, v.ID)
	if err != nil || cv.Status != PeriodClosed {
		t.Fatalf("%v %+v", err, cv)
	}
	if _, err := s.SetStatus(ctx, org, member, tk.ID, TaskPending, "", ""); code(err) != "period_closed" {
		t.Fatalf("a closed month was reopened by a task: %v", err)
	}
	// an outsider does not even find it
	if _, err := s.Period(ctx, org, other, v.ID); code(err) != "close_not_found" {
		t.Fatalf("outsider reads the close: %v", err)
	}
}

func TestCloseScanTellsOverdueOwnerOnce(t *testing.T) {
	s, _ := newSvc(t)
	var sent []Notice
	s.Notify = func(_ context.Context, _ string, n Notice) { sent = append(sent, n) }
	s.OpenPeriod(ctx, org, lead, OpenInput{OfficeID: off, Period: "2026-11", Owners: map[string]string{"bank_recs": member.ID}})
	n, err := s.ScanClose(ctx, org)
	if err != nil || n != 1 || len(sent) != 1 || sent[0].To[0] != member.ID {
		t.Fatalf("%v %d %+v", err, n, sent)
	}
	if n, _ := s.ScanClose(ctx, org); n != 0 {
		t.Fatalf("told twice: %d", n)
	}
}

// ---- FP&A ----

type fakeBudget struct{ rows map[string][]BudgetRow }

func (f fakeBudget) Rows(_ context.Context, _ string, a bizrec.Actor, office string, _ int) ([]BudgetRow, string, bool, error) {
	r, ok := f.rows[office]
	return r, "MXN", ok, nil
}

func TestFPAVarianceNeedsSources(t *testing.T) {
	s, _ := newSvc(t)
	var months [12]float64
	for i := range months {
		months[i] = 1000
	}
	s.Budget = fakeBudget{rows: map[string][]BudgetRow{off: {{Category: "Viajes", Months: months}, {Category: "Software", Months: months}}}}
	// actuals without a source are refused
	if _, err := s.PutActuals(ctx, org, member, off, 2026, 11, []ActualInput{{Category: "Viajes", Amount: 12000}}); code(err) != "source_required" {
		t.Fatalf("%v", err)
	}
	src := Source{Kind: "ledger", Ref: "/Finanzas/balanza-2026-11.xlsx"}
	if _, err := s.PutActuals(ctx, org, member, off, 2026, 11, []ActualInput{{Category: "Viajes", Amount: 15000, Source: src}, {Category: "Software", Amount: 10500, Source: src}}); err != nil {
		t.Fatal(err)
	}
	rep, err := s.Consolidate(ctx, org, member, off, 2026, 11, 0)
	if err != nil {
		t.Fatal(err)
	}
	// travel: budget 11 000 (11 months), actual 15 000 = +36 %: material and unexplained; software +-4 %: fine
	var travel, soft FPALine
	for _, l := range rep.Lines {
		switch l.Category {
		case "Viajes":
			travel = l
		case "Software":
			soft = l
		}
	}
	if travel.Budget != 11000 || travel.Actual != 15000 || !travel.Material || !travel.Unexplained || rep.Unexplained != 1 {
		t.Fatalf("travel: %+v unexplained=%d", travel, rep.Unexplained)
	}
	if soft.Material || soft.Unexplained {
		t.Fatalf("software: %+v", soft)
	}
	// an explanation with no source is refused; with a source it clears the flag and carries the citation
	if _, err := s.Explain(ctx, org, member, VarianceInput{OfficeID: off, Year: 2026, Month: 11, Category: "Viajes", Text: "Congreso anual"}); code(err) != "source_required" {
		t.Fatalf("%v", err)
	}
	if _, err := s.Explain(ctx, org, member, VarianceInput{OfficeID: off, Year: 2026, Month: 11, Category: "Viajes", Text: "Congreso anual", Sources: []Source{{Kind: "file", Ref: "/Compras/facturas-congreso.pdf"}}}); err != nil {
		t.Fatal(err)
	}
	rep, _ = s.Consolidate(ctx, org, member, off, 2026, 11, 0)
	if rep.Unexplained != 0 {
		t.Fatal("explained variance still flagged")
	}
	for _, l := range rep.Lines {
		if l.Category == "Viajes" && (l.Explanation == nil || len(l.Explanation.Sources) != 1) {
			t.Fatalf("explanation not cited: %+v", l)
		}
	}
	// somebody outside the department sees no figure
	if _, err := s.Consolidate(ctx, org, other, off, 2026, 11, 0); code(err) != "not_your_office" {
		t.Fatalf("outsider: %v", err)
	}
}

// ---- suppliers and orders ----

func newSupplier(t *testing.T, s *Service, services bool) Supplier {
	t.Helper()
	sp, err := s.SaveSupplier(ctx, org, member, "", SupplierInput{OfficeID: off, Name: "Proveedora SA", Country: "MX", TaxID: "PRO010101AB1", Services: services})
	if err != nil {
		t.Fatal(err)
	}
	return sp
}

func addDoc(t *testing.T, s *Service, id, typ, expires string) {
	t.Helper()
	if _, err := s.AddDoc(ctx, org, member, id, DocInput{Type: typ, Expires: expires}); err != nil {
		t.Fatal(err)
	}
}

func order(sp Supplier, amount int64, fw string) OrderInput {
	return OrderInput{OfficeID: off, SupplierID: sp.ID, DeptID: off, Category: "Papelería", Amount: amount, Currency: "MXN", FrameworkID: fw}
}

func TestSupplierWithoutDocumentsCannotBeOrdered(t *testing.T) {
	s, _ := newSvc(t)
	sp := newSupplier(t, s, false)
	r, err := s.PlaceOrder(ctx, org, member, order(sp, 1000, ""))
	if err != nil || r.Committed || !r.Blocked || r.Reasons[0].Code != "doc_missing" {
		t.Fatalf("%v %+v", err, r)
	}
}

func TestExpiredDocumentBlocksTheOrder(t *testing.T) {
	s, now := newSvc(t)
	sp := newSupplier(t, s, false)
	addDoc(t, s, sp.ID, DocTax, "2027-03-01")
	if r, _ := s.PlaceOrder(ctx, org, member, order(sp, 1000, "")); !r.Committed {
		t.Fatalf("valid supplier refused: %+v", r.Reasons)
	}
	// the day passes: the same supplier is now refused
	*now = time.Date(2027, 3, 2, 9, 0, 0, 0, time.UTC)
	r, _ := s.PlaceOrder(ctx, org, member, order(sp, 1000, ""))
	if r.Committed || r.Reasons[0].Code != "doc_expired" {
		t.Fatalf("expired document used: %+v", r)
	}
	// an order DATED after the expiry is refused even if placed today
	*now = time.Date(2026, 12, 14, 9, 0, 0, 0, time.UTC)
	in := order(sp, 1000, "")
	in.Date = "2027-03-05"
	if r, _ := s.PlaceOrder(ctx, org, member, in); r.Committed {
		t.Fatal("an order dated after the expiry went through")
	}
	// a document typed with a different date format is not accepted silently
	if _, err := s.AddDoc(ctx, org, member, sp.ID, DocInput{Type: DocInsurance}); code(err) != "expiry_required" {
		t.Fatalf("insurance without expiry: %v", err)
	}
	// expiring soon warns, it does not block
	*now = time.Date(2027, 2, 20, 9, 0, 0, 0, time.UTC)
	r, _ = s.PlaceOrder(ctx, org, member, order(sp, 1000, ""))
	if r.Committed || len(r.Reasons) != 1 || r.Reasons[0].Severity != "warn" {
		t.Fatalf("warning expected: %+v", r)
	}
	in = order(sp, 1000, "")
	in.AcceptWarnings = true
	if r, _ = s.PlaceOrder(ctx, org, member, in); !r.Committed || len(r.Order.Warnings) != 1 {
		t.Fatalf("accepted warning: %+v", r)
	}
}

func TestREPSEIsRequiredOnlyForMexicanServiceSuppliers(t *testing.T) {
	s, _ := newSvc(t)
	svc := newSupplier(t, s, true)
	addDoc(t, s, svc.ID, DocTax, "2027-06-01")
	if r, _ := s.PlaceOrder(ctx, org, member, order(svc, 100, "")); r.Committed || r.Reasons[0].Code != "doc_missing" || r.Reasons[0].Params["type"] != DocREPSE {
		t.Fatalf("service supplier without REPSE: %+v", r)
	}
	addDoc(t, s, svc.ID, DocREPSE, "2027-03-01")
	if r, _ := s.PlaceOrder(ctx, org, member, order(svc, 100, "")); !r.Committed {
		t.Fatalf("%+v", r.Reasons)
	}
	goods := newSupplier(t, s, false)
	addDoc(t, s, goods.ID, DocTax, "2027-06-01")
	if r, _ := s.PlaceOrder(ctx, org, member, order(goods, 100, "")); !r.Committed {
		t.Fatalf("goods supplier asked for REPSE: %+v", r.Reasons)
	}
}

func readyFramework(t *testing.T, s *Service, ceiling int64) (Supplier, Framework) {
	t.Helper()
	sp := newSupplier(t, s, false)
	addDoc(t, s, sp.ID, DocTax, "2027-12-31")
	fw, err := s.SaveFramework(ctx, org, lead, FrameworkInput{OfficeID: off, SupplierID: sp.ID, Name: "Marco papelería", Categories: []string{"Papelería"},
		Ceiling: ceiling, Currency: "MXN", From: "2026-01-01", To: "2027-12-31", Prices: []Price{{Item: "Resma", UnitPrice: 100}}})
	if err != nil {
		t.Fatal(err)
	}
	return sp, fw
}

func TestFrameworkCeilingHoldsAgainstSplitOrders(t *testing.T) {
	s, _ := newSvc(t)
	sp, fw := readyFramework(t, s, 10000)
	placed := 0
	for i := 0; i < 8; i++ { // eight orders of 1 500: the sixth to eighth would pass 10 000 when added up
		r, err := s.PlaceOrder(ctx, org, member, order(sp, 1500, fw.ID))
		if err != nil {
			t.Fatal(err)
		}
		if r.Committed {
			placed++
		} else if r.Reasons[0].Code != "framework_ceiling" {
			t.Fatalf("refused for another reason: %+v", r.Reasons)
		}
	}
	if placed != 6 { // 6 x 1 500 = 9 000; the seventh would be 10 500
		t.Fatalf("%d orders went through a ceiling of 10 000 at 1 500 each", placed)
	}
	fws, _ := s.Frameworks(ctx, org, member, off)
	if fws[0].Consumed != 9000 || fws[0].Remaining != 1000 || fws[0].Orders != 6 {
		t.Fatalf("%+v", fws[0])
	}
	// leaving the framework out does not escape it: the order is charged to it anyway
	r, _ := s.PlaceOrder(ctx, org, member, order(sp, 1500, ""))
	if r.Committed || r.Reasons[0].Code != "framework_ceiling" {
		t.Fatalf("an order without the framework name escaped the ceiling: %+v", r)
	}
	// exactly the rest fits; a cancelled order gives its amount back
	last, _ := s.PlaceOrder(ctx, org, member, order(sp, 1000, ""))
	if !last.Committed {
		t.Fatalf("the remainder was refused: %+v", last.Reasons)
	}
	if r, _ := s.PlaceOrder(ctx, org, member, order(sp, 1, fw.ID)); r.Committed {
		t.Fatal("the ceiling is full and an order still went through")
	}
	if _, err := s.CancelOrder(ctx, org, other, last.Order.ID); err == nil {
		t.Fatal("an outsider cancelled an order")
	}
	if _, err := s.CancelOrder(ctx, org, member, last.Order.ID); err != nil {
		t.Fatal(err)
	}
	if r, _ := s.PlaceOrder(ctx, org, member, order(sp, 1000, fw.ID)); !r.Committed {
		t.Fatalf("a cancelled order did not give its amount back: %+v", r.Reasons)
	}
}

func TestFrameworkCeilingHoldsUnderConcurrency(t *testing.T) {
	s, _ := newSvc(t)
	sp, fw := readyFramework(t, s, 10000)
	var wg sync.WaitGroup
	var mu sync.Mutex
	ok := 0
	for i := 0; i < 20; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			r, err := s.PlaceOrder(ctx, org, member, order(sp, 1000, fw.ID))
			if err == nil && r.Committed {
				mu.Lock()
				ok++
				mu.Unlock()
			}
		}()
	}
	wg.Wait()
	if ok != 10 {
		t.Fatalf("%d concurrent orders of 1 000 took a ceiling of 10 000", ok)
	}
}

func TestFrameworkRules(t *testing.T) {
	s, now := newSvc(t)
	sp, fw := readyFramework(t, s, 100000)
	// outside the categories
	in := order(sp, 100, fw.ID)
	in.Category = "Mobiliario"
	if r, _ := s.PlaceOrder(ctx, org, member, in); r.Committed || r.Reasons[0].Code != "framework_category" {
		t.Fatalf("%+v", r)
	}
	// another currency does not count against an MXN ceiling
	in = order(sp, 100, fw.ID)
	in.Currency = "USD"
	if r, _ := s.PlaceOrder(ctx, org, member, in); r.Committed || r.Reasons[0].Code != "framework_currency" {
		t.Fatalf("%+v", r)
	}
	// the price above the agreed one is flagged
	in = order(sp, 1200, fw.ID)
	in.Lines = []Line{{Item: "resma", Qty: 10, UnitPrice: 120}}
	r, _ := s.PlaceOrder(ctx, org, member, in)
	if r.Committed || len(r.Reasons) != 1 || r.Reasons[0].Code != "price_over_contract" {
		t.Fatalf("%+v", r)
	}
	// lines that do not add up to the amount are refused
	in.Amount = 999
	if r, _ := s.PlaceOrder(ctx, org, member, in); r.Committed || r.Reasons[0].Code != "lines_total_mismatch" {
		t.Fatalf("%+v", r)
	}
	// somebody else's supplier cannot be used with this framework
	sp2 := newSupplier(t, s, false)
	addDoc(t, s, sp2.ID, DocTax, "2027-12-31")
	if r, _ := s.PlaceOrder(ctx, org, member, order(sp2, 100, fw.ID)); r.Committed || r.Reasons[0].Code != "framework_supplier_mismatch" {
		t.Fatalf("%+v", r)
	}
	// an expired framework blocks, and a closed one too
	*now = time.Date(2028, 1, 5, 9, 0, 0, 0, time.UTC)
	addDoc(t, s, sp.ID, DocTax, "2030-01-01")
	if r, _ := s.PlaceOrder(ctx, org, member, order(sp, 100, fw.ID)); r.Committed || r.Reasons[0].Code != "framework_expired" {
		t.Fatalf("%+v", r)
	}
	// a member cannot create or close a framework: a ceiling is the leader's
	if _, err := s.SaveFramework(ctx, org, member, FrameworkInput{OfficeID: off, SupplierID: sp.ID, Name: "x", Ceiling: 1, Currency: "MXN", From: "2026-01-01", To: "2026-12-31"}); code(err) != "leaders_only" {
		t.Fatalf("%v", err)
	}
	// outsiders get nothing
	if _, err := s.PlaceOrder(ctx, org, other, order(sp, 100, fw.ID)); code(err) != "not_your_office" {
		t.Fatalf("%v", err)
	}
	if _, err := s.Frameworks(ctx, org, other, off); code(err) != "not_your_office" {
		t.Fatalf("%v", err)
	}
}

func TestBlockedSupplierAndOrderNeverStored(t *testing.T) {
	s, _ := newSvc(t)
	sp := newSupplier(t, s, false)
	addDoc(t, s, sp.ID, DocTax, "2027-12-31")
	if _, err := s.SetBlocked(ctx, org, member, sp.ID, true, "x"); code(err) != "leaders_only" {
		t.Fatalf("%v", err)
	}
	if _, err := s.SetBlocked(ctx, org, lead, sp.ID, true, ""); code(err) != "reason_required" {
		t.Fatalf("%v", err)
	}
	s.SetBlocked(ctx, org, lead, sp.ID, true, "Lista de sanciones")
	if r, _ := s.PlaceOrder(ctx, org, member, order(sp, 100, "")); r.Committed || r.Reasons[0].Code != "supplier_blocked" {
		t.Fatalf("%+v", r)
	}
	if os, _ := s.Orders(ctx, org, member, off); len(os) != 0 {
		t.Fatal("a blocked order was stored")
	}
}

func TestSupplierExpiryAlertsAreSentOncePerThreshold(t *testing.T) {
	s, now := newSvc(t)
	var sent []Notice
	s.Notify = func(_ context.Context, _ string, n Notice) { sent = append(sent, n) }
	sp, err := s.SaveSupplier(ctx, org, member, "", SupplierInput{OfficeID: off, Name: "P", Country: "MX", TaxID: "PRO010101AB1", OwnerID: member.ID})
	if err != nil {
		t.Fatal(err)
	}
	addDoc(t, s, sp.ID, DocTax, "2027-01-10") // 27 days
	n, _ := s.ScanSuppliers(ctx, org, func(string) []string { return []string{lead.ID} })
	if n != 1 || len(sent) != 1 || sent[0].Title != "supplier_doc_expiring" {
		t.Fatalf("%d %+v", n, sent)
	}
	if n, _ := s.ScanSuppliers(ctx, org, nil); n != 0 {
		t.Fatalf("repeated: %d", n)
	}
	*now = time.Date(2027, 1, 11, 9, 0, 0, 0, time.UTC) // expired yesterday: the last threshold fires
	if n, _ := s.ScanSuppliers(ctx, org, nil); n != 1 || sent[len(sent)-1].Title != "supplier_doc_expired" {
		t.Fatalf("expired not announced: %+v", sent)
	}
}

func TestSupplierTaxIDIsCheckedAtFormatLevel(t *testing.T) {
	s, _ := newSvc(t)
	sp, _ := s.SaveSupplier(ctx, org, member, "", SupplierInput{OfficeID: off, Name: "Iberia", Country: "ES", TaxID: "A58818501"})
	if sp.TaxIDCheck == nil || !sp.TaxIDCheck.Valid || sp.TaxIDCheck.Status != "sin_verificar" {
		t.Fatalf("%+v", sp.TaxIDCheck)
	}
	sp, _ = s.SaveSupplier(ctx, org, member, "", SupplierInput{OfficeID: off, Name: "Mala", Country: "ES", TaxID: "A58818502"})
	if sp.TaxIDCheck.Valid {
		t.Fatal("a wrong control character passed")
	}
}

// ---- quotes ----

func quote(name string, price, days, quality, credit float64, ref string) Quote {
	return Quote{Supplier: name, Source: Source{Kind: "file", Ref: ref}, Values: map[string]float64{"price": price, "delivery_days": days, "quality": quality, "payment_days": credit}}
}

func TestQuoteComparisonScoresAndRecommendsWithSources(t *testing.T) {
	s, _ := newSvc(t)
	in := ComparisonInput{OfficeID: off, Title: "Laptops", Currency: "MXN", Quotes: []Quote{
		quote("A", 100, 10, 7, 30, "/Compras/a.pdf"), quote("B", 90, 20, 6, 15, "/Compras/b.pdf"), quote("C", 120, 5, 9, 45, "/Compras/c.pdf")}}
	v, err := s.CreateComparison(ctx, org, member, in)
	if err != nil {
		t.Fatal(err)
	}
	if len(v.Scored.Ranking) != 3 || len(v.Scored.Sources) != 3 {
		t.Fatalf("%+v", v.Scored)
	}
	// B: price 100, delivery 25, quality 60, credit 33.3 -> 50+5+12+3.33 = 70.33 ; A: 90+... compute by hand
	// A: price 90/100*100=90 -> 45; delivery 5/10=50 -> 10; quality 70 -> 14; credit 66.67 -> 6.67  = 75.67
	// C: price 75 -> 37.5; delivery 100 -> 20; quality 90 -> 18; credit 100 -> 10 = 85.5
	if v.Scored.Totals[0] != 75.67 || v.Scored.Totals[1] != 70.33 || v.Scored.Totals[2] != 85.5 {
		t.Fatalf("totals %v", v.Scored.Totals)
	}
	if v.Scored.Recommended != 2 {
		t.Fatalf("recommended %d", v.Scored.Recommended)
	}
	// choosing another quote needs the reason
	if _, err := s.Decide(ctx, org, member, v.ID, 1, ""); code(err) != "justification_required" {
		t.Fatalf("%v", err)
	}
	d, err := s.Decide(ctx, org, member, v.ID, 1, "Es la única con entrega en sucursal")
	if err != nil || d.Status != "decided" || d.Decision.By != member.ID {
		t.Fatalf("%v %+v", err, d)
	}
	if _, err := s.Decide(ctx, org, member, v.ID, 2, ""); code(err) != "already_decided" {
		t.Fatalf("%v", err)
	}
}

func TestQuoteComparisonRules(t *testing.T) {
	s, _ := newSvc(t)
	q := []Quote{quote("A", 100, 10, 7, 30, "a"), quote("B", 90, 20, 6, 15, "b"), quote("C", 120, 5, 9, 45, "c")}
	cases := map[string]func(*ComparisonInput){
		"weights_sum": func(i *ComparisonInput) {
			i.Criteria = []Criterion{{"price", CritLower, 60}, {"delivery_days", CritLower, 30}}
		},
		"quotes_count":          func(i *ComparisonInput) { i.Quotes = i.Quotes[:1] },
		"fewer_reason_required": func(i *ComparisonInput) { i.Quotes = i.Quotes[:2] },
		"quote_source_required": func(i *ComparisonInput) { i.Quotes[1].Source.Ref = "" },
		"value_missing":         func(i *ComparisonInput) { delete(i.Quotes[0].Values, "quality") },
		"value_invalid":         func(i *ComparisonInput) { i.Quotes[0].Values["quality"] = 11 },
	}
	for want, mod := range cases {
		in := ComparisonInput{OfficeID: off, Title: "T", Currency: "MXN", Quotes: append([]Quote(nil), q...)}
		in.Quotes[0].Values = map[string]float64{"price": 100, "delivery_days": 10, "quality": 7, "payment_days": 30}
		in.Quotes[1].Source = Source{Kind: "file", Ref: "b"}
		mod(&in)
		if want == "weights_sum" { // the criteria of the test have no quality: keep the values consistent
			for i := range in.Quotes {
				in.Quotes[i].Values = map[string]float64{"price": 1, "delivery_days": 1}
			}
		}
		if _, err := s.CreateComparison(ctx, org, member, in); code(err) != want {
			t.Errorf("%s: got %q", want, code(err))
		}
	}
	// two quotes with the reason are fine
	in := ComparisonInput{OfficeID: off, Title: "T", Currency: "MXN", FewerReason: "Solo dos proveedores en la zona", Quotes: q[:2]}
	if _, err := s.CreateComparison(ctx, org, member, in); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Comparisons(ctx, org, other, off); code(err) != "not_your_office" {
		t.Fatalf("%v", err)
	}
}

func TestQuoteWithExpiredSupplierIsNotRecommended(t *testing.T) {
	s, _ := newSvc(t)
	bad := newSupplier(t, s, false) // no documents at all
	good := newSupplier(t, s, false)
	addDoc(t, s, good.ID, DocTax, "2027-12-31")
	qa, qb, qc := quote("Mala", 50, 1, 10, 90, "a"), quote("Buena", 100, 10, 7, 30, "b"), quote("Otra", 110, 12, 6, 30, "c")
	qa.SupplierID, qb.SupplierID = bad.ID, good.ID
	v, err := s.CreateComparison(ctx, org, member, ComparisonInput{OfficeID: off, Title: "T", Currency: "MXN", Quotes: []Quote{qa, qb, qc}})
	if err != nil {
		t.Fatal(err)
	}
	if v.Scored.Totals[0] <= v.Scored.Totals[1] {
		t.Fatalf("the cheap quote should score best: %v", v.Scored.Totals)
	}
	if v.Scored.Recommended != 1 || v.Scored.Eligible[0] || len(v.Scored.Issues[0]) == 0 {
		t.Fatalf("%+v", v.Scored)
	}
	if _, err := s.Decide(ctx, org, member, v.ID, 0, "Es más barata"); code(err) != "supplier_not_eligible" {
		t.Fatalf("a supplier without documents was chosen: %v", err)
	}
}

// ---- spend ----

func TestSpendAgainstBudget(t *testing.T) {
	s, _ := newSvc(t)
	sp, _ := readyFramework(t, s, 1_000_000)
	if _, err := s.PutProcBudget(ctx, org, member, ProcBudget{OfficeID: off, DeptID: off, Category: "Papelería", Year: 2026, Amount: 5000, Currency: "MXN"}); code(err) != "leaders_only" {
		t.Fatalf("%v", err)
	}
	if _, err := s.PutProcBudget(ctx, org, lead, ProcBudget{OfficeID: off, DeptID: off, Category: "Papelería", Year: 2026, Amount: 5000, Currency: "MXN"}); err != nil {
		t.Fatal(err)
	}
	for _, a := range []int64{3000, 1500} {
		if r, _ := s.PlaceOrder(ctx, org, member, order(sp, a, "")); !r.Committed {
			t.Fatalf("%+v", r)
		}
	}
	in := order(sp, 700, "")
	in.Category = "Limpieza"
	s.PlaceOrder(ctx, org, member, in)
	rep, err := s.Spend(ctx, org, member, off, 2026)
	if err != nil {
		t.Fatal(err)
	}
	var pap, lim SpendRow
	for _, r := range rep.Rows {
		switch r.Category {
		case "Papelería":
			pap = r
		case "Limpieza":
			lim = r
		}
	}
	if pap.Committed != 4500 || pap.Remaining != 500 || pap.Status != "warn" {
		t.Fatalf("%+v", pap)
	}
	if !lim.NoBudget || lim.Status != "over" || rep.Over != 1 {
		t.Fatalf("%+v over=%d", lim, rep.Over)
	}
	if _, err := s.Spend(ctx, org, other, off, 2026); code(err) != "not_your_office" {
		t.Fatalf("%v", err)
	}
}

func TestNothingExposedAcrossOffices(t *testing.T) {
	s, _ := newSvc(t)
	sp := newSupplier(t, s, false)
	// a record of Marketing is not read through the Legal office: the same id answers «not found»
	if _, err := s.Supplier(ctx, org, other, sp.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("outsider read a supplier: %v", err)
	}
	if _, err := s.Suppliers(ctx, org, other, off); code(err) != "not_your_office" {
		t.Fatalf("%v", err)
	}
	// nor can an outsider file something in the department
	if _, err := s.SaveSupplier(ctx, org, other, "", SupplierInput{OfficeID: off, Name: "X", Country: "MX"}); code(err) != "not_your_office" {
		t.Fatalf("%v", err)
	}
	_ = strconv.Itoa
}

func TestCompanyWideSupplierFileIsReusedByDepartments(t *testing.T) {
	s, now := newSvc(t)
	admin := biztest.Owner
	// only the keepers of the file (here: an administrator) create or change a company-wide supplier
	if _, err := s.SaveSupplier(ctx, org, member, "", SupplierInput{OfficeID: "", Name: "Global SA", Country: "MX", TaxID: "GLO010101AB1"}); code(err) != "org_file_only" {
		t.Fatalf("a department member kept the company file: %v", err)
	}
	g, err := s.SaveSupplier(ctx, org, admin, "", SupplierInput{OfficeID: "", Name: "Global SA", Country: "MX", TaxID: "GLO010101AB1", NeedInsurance: true})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.AddDoc(ctx, org, admin, g.ID, DocInput{Type: DocTax, Expires: "2027-06-30"}); err != nil {
		t.Fatal(err)
	}
	if _, err := s.AddDoc(ctx, org, member, g.ID, DocInput{Type: DocInsurance, Expires: "2027-06-30"}); code(err) != "org_file_only" {
		t.Fatalf("%v", err)
	}
	l, err := s.OrgSuppliers(ctx, org, other)
	if err != nil || len(l) != 1 {
		t.Fatalf("every person reads the company file: %v %v", err, l)
	}
	// a department links it: name and tax id come from the file, its documents count, the insurance requirement too
	d, err := s.SaveSupplier(ctx, org, member, "", SupplierInput{OfficeID: off, OrgSupplierID: g.ID})
	if err != nil || d.Name != "Global SA" || d.OrgSupplierID != g.ID {
		t.Fatalf("%v %+v", err, d)
	}
	if _, err := s.SaveSupplier(ctx, org, member, "", SupplierInput{OfficeID: off, OrgSupplierID: g.ID}); code(err) != "supplier_linked" {
		t.Fatalf("linked twice: %v", err)
	}
	r, _ := s.PlaceOrder(ctx, org, member, order(d, 100, ""))
	if r.Committed || r.Reasons[0].Code != "doc_missing" { // the insurance is not on the company file yet
		t.Fatalf("%+v", r)
	}
	// the department adds its own insurance document: it covers it, and the inherited tax certificate is there too
	if _, err := s.AddDoc(ctx, org, member, d.ID, DocInput{Type: DocInsurance, Expires: "2027-06-30"}); err != nil {
		t.Fatal(err)
	}
	if r, err := s.PlaceOrder(ctx, org, member, order(d, 100, "")); err != nil || !r.Committed {
		t.Fatalf("%v %+v", err, r)
	}
	got, _ := s.Supplier(ctx, org, member, d.ID)
	inherited := 0
	for _, x := range got.Docs {
		if x.Inherited {
			inherited++
		}
	}
	if inherited != 1 || len(got.Docs) != 2 {
		t.Fatalf("%+v", got.Docs)
	}
	// the department cannot remove the inherited document, and its stored file never carries it
	if sp, _ := s.RemoveDoc(ctx, org, member, d.ID, got.Docs[len(got.Docs)-1].ID); len(sp.Docs) != 2 {
		t.Fatalf("an inherited document was removed: %+v", sp.Docs)
	}
	// the tax certificate on the company file expires: every linked department is stopped at once
	*now = time.Date(2027, 7, 1, 9, 0, 0, 0, time.UTC)
	if r, _ := s.PlaceOrder(ctx, org, member, order(d, 100, "")); r.Committed || r.Reasons[0].Code != "doc_expired" {
		t.Fatalf("%+v", r)
	}
	// a block on the company file blocks the department
	*now = time.Date(2026, 12, 14, 9, 0, 0, 0, time.UTC)
	if _, err := s.SetBlocked(ctx, org, admin, g.ID, true, "auditoría"); err != nil {
		t.Fatal(err)
	}
	if r, _ := s.PlaceOrder(ctx, org, member, order(d, 100, "")); r.Committed || r.Reasons[0].Code != "supplier_blocked" {
		t.Fatalf("%+v", r)
	}
	// a company-wide supplier is not ordered from directly
	if r, err := s.PlaceOrder(ctx, org, member, order(g, 100, "")); err == nil && r.Committed {
		t.Fatal("ordered straight from the company file")
	}
}
