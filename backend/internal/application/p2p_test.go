package application_test

import (
	"context"
	"errors"
	"strings"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/finrules"
	"aiworkforce/backend/internal/policy"
)

func p2pPO() finrules.MatchDoc {
	return finrules.MatchDoc{Ref: "PO-0042", Supplier: "Acme SA", Currency: "MXN", Lines: []finrules.MatchLine{{Key: "X", Qty: 100, UnitPrice: 100, TaxRate: 0.16}}}
}

func p2pReceipt(q float64) []finrules.MatchDoc {
	return []finrules.MatchDoc{{Ref: "R1", Lines: []finrules.MatchLine{{Key: "X", Qty: q}}}}
}

func p2pInvoice(ref string, qty, price float64) finrules.MatchDoc {
	return finrules.MatchDoc{Ref: ref, Supplier: "Acme SA", Currency: "MXN", Date: "2026-12-01", Lines: []finrules.MatchLine{{Key: "X", Qty: qty, UnitPrice: price, TaxRate: 0.16}}}
}

func newP2P(t *testing.T) (*application.SoD, context.Context) {
	t.Helper()
	h := newHarness(t, toolRuntime(), nil)
	h.setRules(gov(authorityRules()))
	return &application.SoD{Store: h.store, OrgID: domain.DemoOrgID}, context.Background()
}

func TestThreeWayLedgerAddsUpInvoicesAndCatchesRepeats(t *testing.T) {
	s, ctx := newP2P(t)
	req := func(ref string, q, price float64) application.MatchRequest {
		return application.MatchRequest{PO: p2pPO(), Receipts: p2pReceipt(100), Invoice: p2pInvoice(ref, q, price), Register: true, By: "marta"}
	}
	// 100 units in ten invoices of 10, each 40 over the order's price per invoice... the defaults allow 2 % and 50 in all
	for i := 0; i < 5; i++ {
		out, err := s.ThreeWay(ctx, req("F"+string(rune('A'+i)), 10, 100.4)) // +4 per invoice, cumulative 20 after five
		if err != nil || out.Result.Status == finrules.MatchBlocked || !out.Registered {
			t.Fatalf("invoice %d: %+v %v", i, out.Result, err)
		}
	}
	// the repeat of an invoice already registered
	out, err := s.ThreeWay(ctx, req("FA", 10, 100.4))
	if err != nil || out.Result.Status != finrules.MatchBlocked || out.Registered {
		t.Fatalf("the same invoice twice: %+v %v", out.Result, err)
	}
	// the rest of the order, slightly more expensive each time, hits the cumulative tolerance of 50
	var blocked bool
	for i := 5; i < 10; i++ {
		out, err = s.ThreeWay(ctx, req("F"+string(rune('A'+i)), 10, 101.2)) // +12 per invoice
		if err != nil {
			t.Fatal(err)
		}
		if out.Result.Status == finrules.MatchBlocked {
			blocked = true
			if out.Registered || out.Approver == nil || len(out.Approver.Steps) == 0 {
				t.Fatalf("a blocked invoice is not registered and names who decides: %+v", out)
			}
			break
		}
	}
	if !blocked {
		t.Fatal("ten invoices a little over must end up blocked on the cumulative variance")
	}
	// no order number, no match
	r := req("Z", 1, 100)
	r.PO.Ref = ""
	if _, err := s.ThreeWay(ctx, r); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("%v", err)
	}
}

// The approver of an exception cannot be anyone who held an incompatible duty on that order.
func TestExceptionApprovalRespectsTheSoDLedger(t *testing.T) {
	s, ctx := newP2P(t)
	// marta registered the goods receipt of the order
	s.Note(ctx, "marta", policy.Classification{Duty: policy.DutyGoodsReceipt, Subjects: []string{"po:" + policy.PurchaseKey("PO-0042")}}, "t1", "post_goods_receipt")
	req := application.MatchRequest{PO: p2pPO(), Receipts: p2pReceipt(100), Invoice: p2pInvoice("F1", 100, 120)} // 20 % over: blocked
	if _, err := s.ApproveException(ctx, req, "marta", "el proveedor subió el precio por flete"); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("who received the goods does not approve the exception: %v", err)
	}
	if _, err := s.ApproveException(ctx, req, "luis", "corto"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a written reason is needed: %v", err)
	}
	out, err := s.ApproveException(ctx, req, "luis", "el proveedor subió el precio por flete")
	if err != nil || !out.Registered {
		t.Fatalf("somebody who did nothing may: %+v %v", out, err)
	}
	// the invoice is now registered: the same one again is a repeat
	if again, err := s.ThreeWay(ctx, application.MatchRequest{PO: p2pPO(), Receipts: p2pReceipt(100), Invoice: p2pInvoice("F1", 100, 120)}); err != nil || !strings.Contains(again.Result.Summary, "ya se registró") {
		t.Fatalf("%+v %v", again.Result, err)
	}
	// an invoice that matches does not need an exception
	other := p2pPO()
	other.Ref = "PO-0099"
	if _, err := s.ApproveException(ctx, application.MatchRequest{PO: other, Receipts: p2pReceipt(100), Invoice: p2pInvoice("F2", 100, 100)}, "luis", "no hace falta nada de esto"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("%v", err)
	}
}

func TestTolerancesAreTheCompanysAndValidated(t *testing.T) {
	s, ctx := newP2P(t)
	if got := s.Tolerances(ctx); got.Default.Price.Percent != 2 {
		t.Fatalf("defaults: %+v", got)
	}
	if err := s.SetTolerances(ctx, "ana", finrules.Tolerances{Default: finrules.Rule{Price: finrules.Tolerance{Percent: 250}}}); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("%v", err)
	}
	if err := s.SetTolerances(ctx, "ana", finrules.Tolerances{Default: finrules.Rule{Price: finrules.Tolerance{Percent: 0.5}}, ByCategory: map[string]finrules.Rule{"fletes": {Price: finrules.Tolerance{Percent: 10}}}}); err != nil {
		t.Fatal(err)
	}
	out, err := s.ThreeWay(ctx, application.MatchRequest{PO: p2pPO(), Receipts: p2pReceipt(100), Invoice: p2pInvoice("F1", 100, 101)})
	if err != nil || out.Result.Status != finrules.MatchBlocked {
		t.Fatalf("the company's 0.5 %% rejects +1 %%: %+v", out.Result)
	}
}

func TestDepartmentTiersAreStoredAndALeaderOnlyTightens(t *testing.T) {
	s, ctx := newP2P(t)
	m, is := policy.ParseAuthorityTable([][]string{{"Tipo", "Desde", "Hasta", "Aprobador"}, {"Compra", "0", "1000", "Jefe"}, {"Compra", "1000.01", "", "Dirección"}}, "MXN", policy.AuthorityLookup{})
	if err := s.SaveAuthority(ctx, "ana", m, is); err != nil {
		t.Fatal(err)
	}
	extra := []policy.AuthorityRow{{Commitment: policy.AuthAny, Currency: "MXN", Min: 0, Unlimited: true, Level: 2, Approver: policy.Approver{Kind: policy.ApproverBudgetOwner}}}
	if _, err := s.SetDepartmentTiers(ctx, "lead", "compras", "Compras", []string{"compras"}, extra, true); err != nil {
		t.Fatalf("an extra level is stricter: %v", err)
	}
	if got := s.DepartmentTiers(ctx, "compras"); len(got) != 1 || got[0].Dept != "compras" {
		t.Fatalf("%+v", got)
	}
	// reimporting the company's sheet keeps the department's rows
	if err := s.SaveAuthority(ctx, "ana", m, is); err != nil {
		t.Fatal(err)
	}
	if got := s.DepartmentTiers(ctx, "compras"); len(got) != 1 {
		t.Fatalf("the import erased the department's rows: %+v", got)
	}
	lower := []policy.AuthorityRow{{Commitment: policy.AuthPurchase, Currency: "MXN", Min: 2000, Unlimited: true, Level: 1, Approver: policy.Approver{Kind: policy.ApproverDeptLead}}}
	if _, err := s.SetDepartmentTiers(ctx, "lead", "compras", "Compras", []string{"compras"}, lower, true); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a leader cannot hand the direction's level to the lead: %v", err)
	}
	if _, err := s.SetDepartmentTiers(ctx, "ana", "compras", "Compras", []string{"compras"}, nil, false); err != nil {
		t.Fatal(err)
	}
	if got := s.DepartmentTiers(ctx, "compras"); len(got) != 0 {
		t.Fatalf("removed: %+v", got)
	}
}

func TestSaveAuthorityRefusesASheetWithErrors(t *testing.T) {
	s, ctx := newP2P(t)
	m, is := policy.ParseAuthorityTable([][]string{{"Tipo", "Desde", "Hasta", "Aprobador"}, {"Compra", "0", "10", "Jefe"}, {"Compra", "5", "20", "Dirección"}}, "MXN", policy.AuthorityLookup{})
	if err := s.SaveAuthority(ctx, "ana", m, is); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("overlapping bands: %v", err)
	}
	m, is = policy.ParseAuthorityTable([][]string{{"Tipo", "Desde", "Hasta", "Aprobador"}, {"Compra", "0", "10", "Jefe"}, {"Compra", "10.01", "", "Dirección"}}, "MXN", policy.AuthorityLookup{})
	if err := s.SaveAuthority(ctx, "ana", m, is); err != nil {
		t.Fatal(err)
	}
	if got := s.Authority(ctx); got == nil || len(got.Rows) != 2 || got.ImportedBy != "ana" {
		t.Fatalf("%+v", got)
	}
	if err := s.SetAuthorityRates(ctx, "ana", map[string]float64{"usd": 18.5}, 45); err != nil {
		t.Fatal(err)
	}
	if got := s.Authority(ctx); got.Rates["USD"] != 18.5 || got.SplitWindowDays != 45 {
		t.Fatalf("%+v", got)
	}
	if err := s.SetAuthorityRates(ctx, "ana", map[string]float64{"USD": -1}, 0); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("%v", err)
	}
}
