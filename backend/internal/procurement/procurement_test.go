package procurement

import (
	"context"
	"errors"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/contract"
	"aiworkforce/backend/internal/domain"
)

type tree map[string]string // dept -> parent

func (t tree) Parent(_ context.Context, _, d string) (string, bool) {
	p, ok := t[d]
	return p, ok
}

func fixture(t *testing.T) *Service {
	t.Helper()
	cs := contract.NewMem()
	if err := cs.PutContract(context.Background(), contract.Contract{OrgID: "o", Currency: "MXN", RatePerCostUSD: 20, OverageRule: contract.RuleBillExcess,
		PONumber: "PO-77", TaxID: "XAXX010101000", PaymentTermsDays: 60}); err != nil {
		t.Fatal(err)
	}
	now := time.Date(2027, 3, 10, 12, 0, 0, 0, time.UTC)
	return &Service{Store: NewMem(), Contracts: cs, Now: func() time.Time { return now },
		Tree: tree{"fin": "", "ap": "fin", "ap-nac": "ap", "ven": ""}}
}

func TestInvoiceTakesTheContractAndComputesDue(t *testing.T) {
	s := fixture(t)
	ctx := context.Background()
	inv, err := s.Issue(ctx, "o", IssueInput{Number: "F-001", IssueDate: "2027-01-01", AmountCents: 1000000, TaxCents: 160000, LegalName: "Acme SA de CV"}, "ctl")
	if err != nil {
		t.Fatal(err)
	}
	if inv.Currency != "MXN" || inv.PONumber != "PO-77" || inv.TaxID != "XAXX010101000" || inv.DueDate != "2027-03-02" || inv.TotalCents != 1160000 {
		t.Fatalf("%+v", inv)
	}
	if !inv.Overdue || inv.DaysOverdue != 8 {
		t.Fatalf("overdue on Mar 10: %+v", inv)
	}
	if _, err := s.Issue(ctx, "o", IssueInput{Number: "F-001", IssueDate: "2027-02-01", AmountCents: 1, LegalName: "x"}, "ctl"); !errors.Is(err, ErrDuplicate) {
		t.Fatalf("repeated number: %v", err)
	}
	for name, in := range map[string]IssueInput{
		"no number":  {IssueDate: "2027-01-01", AmountCents: 5, LegalName: "x"},
		"zero":       {Number: "A", IssueDate: "2027-01-01", AmountCents: 0, LegalName: "x"},
		"negative":   {Number: "B", IssueDate: "2027-01-01", AmountCents: 5, TaxCents: -1, LegalName: "x"},
		"huge":       {Number: "C", IssueDate: "2027-01-01", AmountCents: MaxCents + 1, LegalName: "x"},
		"bad date":   {Number: "D", IssueDate: "01/02/2027", AmountCents: 5, LegalName: "x"},
		"due before": {Number: "E", IssueDate: "2027-02-01", DueDate: "2027-01-01", AmountCents: 5, LegalName: "x"},
		"no name":    {Number: "F", IssueDate: "2027-02-01", AmountCents: 5},
		"period":     {Number: "G", IssueDate: "2027-02-01", AmountCents: 5, LegalName: "x", PeriodFrom: "2027-02-01", PeriodTo: "2027-01-01"},
	} {
		if _, err := s.Issue(ctx, "o", in, "ctl"); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("%s: %v", name, err)
		}
	}
	paid, err := s.MarkPaid(ctx, "o", inv.ID, "SPEI 123", "fin")
	if err != nil || paid.Status != InvoicePaid || paid.Overdue {
		t.Fatalf("%+v %v", paid, err)
	}
	if _, err := s.MarkPaid(ctx, "o", inv.ID, "", "fin"); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("pay twice: %v", err)
	}
	if _, err := s.Void(ctx, "o", inv.ID, "emitida por error aquí", "ctl"); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("void a paid invoice: %v", err)
	}
	if _, err := s.Issue(ctx, "other", IssueInput{Number: "Z", IssueDate: "2027-01-01", AmountCents: 5, LegalName: "x"}, "ctl"); !errors.Is(err, ErrNoContract) {
		t.Fatalf("no contract: %v", err)
	}
	if got, _ := s.Invoices(ctx, "other"); len(got) != 0 {
		t.Fatal("tenant leak")
	}
}

func TestConcurrentPaymentRecordsOnce(t *testing.T) {
	s := fixture(t)
	ctx := context.Background()
	inv, _ := s.Issue(ctx, "o", IssueInput{Number: "F-9", IssueDate: "2027-01-31", AmountCents: 10, LegalName: "x"}, "ctl")
	var wg sync.WaitGroup
	var mu sync.Mutex
	n := 0
	for i := 0; i < 8; i++ {
		wg.Add(2)
		go func() {
			defer wg.Done()
			if _, err := s.MarkPaid(ctx, "o", inv.ID, "x", "fin"); err == nil {
				mu.Lock()
				n++
				mu.Unlock()
			}
		}()
		go func() {
			defer wg.Done()
			if _, err := s.Void(ctx, "o", inv.ID, "cancelada por duplicada", "ctl"); err == nil {
				mu.Lock()
				n++
				mu.Unlock()
			}
		}()
	}
	wg.Wait()
	if n != 1 {
		t.Fatalf("an invoice ends in one state, %d transitions won", n)
	}
}

func months(v ...int64) [12]int64 {
	var m [12]int64
	copy(m[:], v)
	return m
}

func TestBudgetMonthsNeverExceedAnnual(t *testing.T) {
	s := fixture(t)
	ctx := context.Background()
	bad := map[string]Plan{
		"months over annual":       {FiscalYear: 2027, StartMonth: 1, TotalCents: 1000, Lines: []Line{{DeptID: "ven", AnnualCents: 100, MonthsCents: months(60, 60)}}},
		"negative month":           {FiscalYear: 2027, StartMonth: 1, TotalCents: 1000, Lines: []Line{{DeptID: "ven", AnnualCents: 100, MonthsCents: months(-50, 100, 50)}}},
		"overflow":                 {FiscalYear: 2027, StartMonth: 1, TotalCents: 1000, Lines: []Line{{DeptID: "ven", AnnualCents: 100, MonthsCents: months(1<<62, 1<<62, 1<<62)}}},
		"departments over total":   {FiscalYear: 2027, StartMonth: 1, TotalCents: 100, Lines: []Line{{DeptID: "ven", AnnualCents: 60}, {DeptID: "fin", AnnualCents: 60}}},
		"children over parent":     {FiscalYear: 2027, StartMonth: 1, TotalCents: 1000, Lines: []Line{{DeptID: "fin", AnnualCents: 100}, {DeptID: "ap", AnnualCents: 70}, {DeptID: "ap-nac", AnnualCents: 80}}},
		"grandchild skips a level": {FiscalYear: 2027, StartMonth: 1, TotalCents: 1000, Lines: []Line{{DeptID: "fin", AnnualCents: 100}, {DeptID: "ap-nac", AnnualCents: 120}}},
		"child month over parent month": {FiscalYear: 2027, StartMonth: 1, TotalCents: 1200, Lines: []Line{{DeptID: "fin", AnnualCents: 1200, MonthsCents: months(100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100)},
			{DeptID: "ap", AnnualCents: 1200, MonthsCents: months(500)}}},
		"duplicate dept":  {FiscalYear: 2027, StartMonth: 1, TotalCents: 1000, Lines: []Line{{DeptID: "ven", AnnualCents: 1}, {DeptID: "ven", AnnualCents: 1}}},
		"unknown dept":    {FiscalYear: 2027, StartMonth: 1, TotalCents: 1000, Lines: []Line{{DeptID: "zzz", AnnualCents: 1}}},
		"bad start month": {FiscalYear: 2027, StartMonth: 13, TotalCents: 1000},
		"negative annual": {FiscalYear: 2027, StartMonth: 1, TotalCents: 1000, Lines: []Line{{DeptID: "ven", AnnualCents: -1}}},
	}
	for name, p := range bad {
		if _, err := s.Save(ctx, "o", p, "ana"); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("%s: %v", name, err)
		}
	}
	good := Plan{FiscalYear: 2027, StartMonth: 1, TotalCents: 120000, Lines: []Line{
		{DeptID: "fin", AnnualCents: 60000}, // no months: split evenly
		{DeptID: "ap", AnnualCents: 30000},
		{DeptID: "ap-nac", AnnualCents: 12000},
		{DeptID: "ven", AnnualCents: 60000, MonthsCents: months(30000, 30000)}}}
	p, err := s.Save(ctx, "o", good, "ana")
	if err != nil {
		t.Fatal(err)
	}
	if p.Currency != "MXN" || p.Lines[2].MonthsCents[0] != 5000 {
		t.Fatalf("%+v", p)
	}
	var sum int64
	for _, m := range p.Lines[3].MonthsCents { // ven
		sum += m
	}
	if sum != 60000 {
		t.Fatalf("explicit months kept: %v", p.Lines[3].MonthsCents)
	}
}

func TestBudgetApprovalAndMonthLimits(t *testing.T) {
	s := fixture(t)
	ctx := context.Background()
	// fiscal year from July 2026 to June 2027
	p := Plan{FiscalYear: 2026, StartMonth: 7, TotalCents: 120000, Lines: []Line{{DeptID: "ven", AnnualCents: 120000, MonthsCents: months(1000, 2000, 3000, 4000, 5000, 6000, 7000, 8000, 9000, 10000, 11000, 12000)}}}
	if _, err := s.Save(ctx, "o", p, "ana"); err != nil {
		t.Fatal(err)
	}
	if lim, _, ok := s.MonthLimits(ctx, "o", time.Date(2026, 8, 1, 0, 0, 0, 0, time.UTC)); ok || lim != nil {
		t.Fatal("a draft limits nobody")
	}
	if _, err := s.Approve(ctx, "o", 2026, "ana"); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("the author approving: %v", err)
	}
	if _, err := s.Approve(ctx, "o", 2026, "bea"); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Approve(ctx, "o", 2026, "bea"); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("approve twice: %v", err)
	}
	if _, err := s.Save(ctx, "o", p, "ana"); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("editing an approved budget: %v", err)
	}
	for _, c := range []struct {
		at   time.Time
		want int64
	}{
		{time.Date(2026, 7, 15, 0, 0, 0, 0, time.UTC), 1000},
		{time.Date(2026, 12, 31, 23, 59, 0, 0, time.UTC), 6000},
		{time.Date(2027, 6, 30, 23, 59, 0, 0, time.UTC), 12000},
	} {
		lim, cur, ok := s.MonthLimits(ctx, "o", c.at)
		if !ok || cur != "MXN" || lim["ven"] != c.want {
			t.Errorf("%v: %v %v %v", c.at, lim, cur, ok)
		}
	}
	if _, _, ok := s.MonthLimits(ctx, "o", time.Date(2026, 6, 30, 0, 0, 0, 0, time.UTC)); ok {
		t.Fatal("before the fiscal year")
	}
	if _, _, ok := s.MonthLimits(ctx, "o", time.Date(2027, 7, 1, 0, 0, 0, 0, time.UTC)); ok {
		t.Fatal("after the fiscal year")
	}
	// overlapping fiscal years cannot both be in force
	q := Plan{FiscalYear: 2027, StartMonth: 1, TotalCents: 100, Lines: []Line{{DeptID: "ven", AnnualCents: 100}}}
	if _, err := s.Save(ctx, "o", q, "ana"); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Approve(ctx, "o", 2027, "bea"); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("overlapping approved plans: %v", err)
	}
	if _, err := s.Reopen(ctx, "o", 2026, "corto", "bea"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("reopen without a reason: %v", err)
	}
	if _, err := s.Reopen(ctx, "o", 2026, "cambio de prioridades de la dirección", "bea"); err != nil {
		t.Fatal(err)
	}
	if _, _, ok := s.MonthLimits(ctx, "o", time.Date(2026, 8, 1, 0, 0, 0, 0, time.UTC)); ok {
		t.Fatal("a re-opened plan limits nobody")
	}
}
