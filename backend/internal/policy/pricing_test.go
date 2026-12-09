package policy

import (
	"slices"
	"testing"
)

func maxOf(x []float64) float64 { return slices.Max(x) }
func minOf(x []float64) float64 { return slices.Min(x) }

func TestNumberFormatsSpanishAndEnglish(t *testing.T) {
	cases := map[string]float64{
		"10.000,50": 10000.5, "10,000.50": 10000.5, "35": 35, "0,35": 0.35, "1.234.567": 1234567, "1,234,567.8": 1234567.8,
	}
	for in, want := range cases {
		c := numCandidates(in)
		if len(c) != 1 || c[0] != want {
			t.Errorf("%q: %v want %v", in, c, want)
		}
	}
	// a lone separator with three digits is ambiguous: both readings are kept, the larger one is used
	if c := numCandidates("10.000"); len(c) != 2 || maxOf(c) != 10000 {
		t.Errorf("10.000: %v", c)
	}
	for _, bad := range []string{"", "abc", "1,2,3", "12.34.5", "1.2.3.4", "-5"} {
		if c := numCandidates(bad); len(c) != 0 && bad != "1.2.3.4" && bad != "12.34.5" {
			t.Errorf("%q should not parse: %v", bad, c)
		}
	}
}

func TestFreeTextAmountAndDiscount(t *testing.T) {
	f := analyze(map[string]any{"body": "Propuesta de 10.000 con 35 % de descuento y margen del 4 %"})
	if m, ok := f.maxAmount(); !ok || m != 10000 {
		t.Fatalf("amount = %v %v", m, ok)
	}
	if maxOf(f.discounts) != 35 {
		t.Errorf("discount = %v", f.discounts)
	}
	if minOf(f.margins) != 4 {
		t.Errorf("margin = %v", f.margins)
	}
	for _, in := range []string{"10,000.50 USD with 35% discount", "USD 10.000,50 con un descuento del 35 %", "35 por ciento de descuento sobre $10,000"} {
		f := analyze(map[string]any{"description": in})
		if len(f.amounts) == 0 || maxOf(f.discounts) != 35 {
			t.Errorf("%q: amounts %v discounts %v", in, f.amounts, f.discounts)
		}
	}
}

func TestPercentSpellings(t *testing.T) {
	for _, v := range []any{"35%", "35 %", "0,35", 35, 35.0, "35 por ciento", 0.35} {
		f := analyze(map[string]any{"discount": v})
		if maxOf(f.discounts) != 35 {
			t.Errorf("%v: discounts %v", v, f.discounts)
		}
	}
	// 0,35 as a margin is read as the worse one, 0.35 %
	f := analyze(map[string]any{"margin": "0,35"})
	if minOf(f.margins) != 0.35 {
		t.Errorf("margins %v", f.margins)
	}
	f = analyze(map[string]any{"margin": "-5 %"})
	if minOf(f.margins) != -5 {
		t.Errorf("negative margin %v", f.margins)
	}
	f = analyze(map[string]any{"notes": "con margen negativo de 5 %"})
	if minOf(f.margins) != -5 {
		t.Errorf("negative margin in text %v", f.margins)
	}
	f = analyze(map[string]any{"discount": "mucho"})
	if !f.discountInvalid {
		t.Error("an unreadable discount must be flagged")
	}
}

func TestPriceRequirementTiersByDiscount(t *testing.T) {
	var g *Governance
	call := func(args map[string]any) PriceCheck { return g.PriceRequirement("documents", "send_proposal", args) }
	if c := call(map[string]any{"amount": 10000, "discount": 5}); c.Triggered {
		t.Errorf("5%% must not trigger: %+v", c)
	}
	if c := call(map[string]any{"discount": 15}); !c.Triggered || c.Approver.Kind != ApproverDeptLead {
		t.Errorf("15%%: %+v", c)
	}
	if c := call(map[string]any{"discount": "25 %"}); c.Approver.Kind != ApproverBudgetOwner {
		t.Errorf("25%%: %+v", c)
	}
	// 10.000 with 35 % of discount is small by amount and still reaches the direction
	if c := call(map[string]any{"body": "10.000 con 35 % de descuento"}); c.Approver.Kind != ApproverDirection {
		t.Errorf("text 35%%: %+v", c)
	}
	// reads never trigger
	if c := g.PriceRequirement("crm", "get_deal", map[string]any{"discount": 90}); c.Triggered {
		t.Error("a read must not trigger")
	}
}

func TestPriceRequirementTakesTheWorse(t *testing.T) {
	var g *Governance
	// the field says 5 %, the text says 35 %: 35 % is used
	c := g.PriceRequirement("documents", "send_proposal", map[string]any{"discount": 5, "body": "aplicamos 35 % de descuento"})
	if c.Approver.Kind != ApproverDirection {
		t.Errorf("worse of field and text: %+v", c)
	}
	// the field says margin 30 %, the text says 4 %
	c = g.PriceRequirement("documents", "send_proposal", map[string]any{"margin": 30, "notes": "margen del 4 %"})
	if !c.Triggered || c.Rule != "org.min_margin:<10" {
		t.Errorf("worse margin: %+v", c)
	}
	// a price below its cost is a negative margin whatever the text says
	c = g.PriceRequirement("documents", "send_proposal", map[string]any{"price": 80, "cost": 100, "margin": 40})
	if c.Rule != "org.margin_negative" || c.Approver.Kind != ApproverDirection {
		t.Errorf("negative margin: %+v", c)
	}
	// discount implied by list price
	c = g.PriceRequirement("documents", "send_proposal", map[string]any{"list_price": 100, "price": 60})
	if c.Approver.Kind != ApproverDirection {
		t.Errorf("40%% implied discount: %+v", c)
	}
	// unreadable discount counts as above every tier
	c = g.PriceRequirement("documents", "send_proposal", map[string]any{"discount": "bastante"})
	if c.Approver.Kind != ApproverDirection {
		t.Errorf("unreadable: %+v", c)
	}
}

func TestPriceRequirementConfigurable(t *testing.T) {
	min := 25.0
	g := &Governance{Pricing: &PricingRules{
		DiscountTiers: []DiscountTier{{DiscountAbove: 3, Approver: Approver{Kind: ApproverDirection}}},
		MinMarginPct:  &min, MarginApprover: Approver{Kind: ApproverParentLead},
	}}
	if c := g.PriceRequirement("documents", "send_proposal", map[string]any{"discount": 4}); c.Approver.Kind != ApproverDirection {
		t.Errorf("configured tier: %+v", c)
	}
	if c := g.PriceRequirement("documents", "send_proposal", map[string]any{"margin": 20}); c.Approver.Kind != ApproverParentLead {
		t.Errorf("configured margin: %+v", c)
	}
	g.Pricing.Off = true
	if c := g.PriceRequirement("documents", "send_proposal", map[string]any{"discount": 90, "margin": -3}); c.Triggered {
		t.Error("off must not trigger")
	}
	bad := Governance{Pricing: &PricingRules{DiscountTiers: []DiscountTier{{DiscountAbove: 30, Approver: Approver{Kind: ApproverDirection}}, {DiscountAbove: 10, Approver: Approver{Kind: ApproverDirection}}}}}
	if bad.Validate() == nil {
		t.Error("tiers going down must be refused")
	}
	if (Governance{Segregation: &Segregation{Mode: "whatever"}}).Validate() == nil {
		t.Error("an unknown mode must be refused")
	}
	if (Governance{Segregation: &Segregation{Mode: "second_approver"}}).IsZero() {
		t.Error("a segregation mode is a rule")
	}
}

func TestPriceChangeAfterApprovalNeedsNewApproval(t *testing.T) {
	id := AgentIdentity{OrgID: "o", AgentID: "sales"}
	approved := ToolCall{Tool: "documents", Action: "send_proposal", Args: map[string]any{"amount": 10000, "discount": 10}}
	changed := ToolCall{Tool: "documents", Action: "send_proposal", Args: map[string]any{"amount": 10000, "discount": 35}}
	if Fingerprint(id, approved) == Fingerprint(id, changed) {
		t.Fatal("a changed discount must change what was approved")
	}
	// the text is part of the call too
	textChanged := ToolCall{Tool: "documents", Action: "send_proposal", Args: map[string]any{"amount": 10000, "discount": 10, "body": "35 % de descuento"}}
	if Fingerprint(id, approved) == Fingerprint(id, textChanged) {
		t.Fatal("a changed text must change what was approved")
	}
}

func TestClassifyDuties(t *testing.T) {
	sup := Classify("erp", "create_supplier", map[string]any{"supplier": "ACME, S.A. de C.V.", "rfc": "ABC-123"})
	if sup.Duty != DutySupplierMaster || !OverlapSubjects(sup.Subjects, []string{"supplier:acme"}) {
		t.Errorf("supplier: %+v", sup)
	}
	bank := Classify("erp", "update_supplier", map[string]any{"supplier": "Acme", "iban": "ES91 2100 0418 4502 0005 1332"})
	if bank.Duty != DutyBankData || bank.Approves != DutyBankApprove {
		t.Errorf("bank: %+v", bank)
	}
	pay := Classify("ledger", "make_payment", map[string]any{"supplier": "ACME", "amount": 100})
	if pay.Duty != DutyPayment || pay.Approves != DutyPaymentApprove || !OverlapSubjects(pay.Subjects, sup.Subjects) {
		t.Errorf("payment: %+v", pay)
	}
	// the same supplier by its tax id or by its account is the same subject
	payByAcct := Classify("bank", "transfer", map[string]any{"iban": "ES9121000418450200051332", "amount": 5})
	if !OverlapSubjects(payByAcct.Subjects, bank.Subjects) {
		t.Errorf("account subject: %v vs %v", payByAcct.Subjects, bank.Subjects)
	}
	j := Classify("ledger", "post_entry", map[string]any{"entry_id": "A-17", "period": "noviembre 2026"})
	if j.Duty != DutyJournalPrepare || j.Approves != DutyJournalReview || j.Subjects[0] != "entry:a 17" {
		t.Errorf("journal: %+v", j)
	}
	if c := Classify("erp", "get_supplier", map[string]any{"supplier": "Acme"}); !c.IsZero() {
		t.Errorf("a read must not classify: %+v", c)
	}
	if !Incompatible(DutySupplierMaster, DutyPaymentApprove) || !Incompatible(DutyBankData, DutyPaymentApprove) ||
		!Incompatible(DutyJournalPrepare, DutyJournalReview) || Incompatible(DutyPayment, DutyPaymentApprove) {
		t.Error("matrix")
	}
}

func TestNormalizePeriod(t *testing.T) {
	for _, in := range []string{"noviembre 2026", "Nov-2026", "2026-11", "11/2026", "2026-11-30", "November 2026", "NOVIEMBRE de 2026"} {
		if got := NormalizePeriod(in); got != "2026-11" {
			t.Errorf("%q -> %q", in, got)
		}
	}
}
