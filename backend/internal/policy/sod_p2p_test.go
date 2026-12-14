package policy

import "testing"

func TestPurchaseKeyReadsEverySpellingOfOneOrder(t *testing.T) {
	for _, s := range []string{"PO-0005", "oc 5", "Orden de compra No. 5", "po#5", "5", "OC-005", "PO 5"} {
		if got := PurchaseKey(s); got != "5" {
			t.Errorf("PurchaseKey(%q) = %q", s, got)
		}
	}
	if PurchaseKey("PO-50") == PurchaseKey("PO-5") {
		t.Error("50 is not 5")
	}
	if PurchaseKey("PO-A5") == PurchaseKey("PO-B5") {
		t.Error("letters count")
	}
}

func TestClassifyPurchaseToPaySteps(t *testing.T) {
	cases := []struct {
		tool, action string
		duty         Duty
	}{
		{"erp", "create_purchase_order", DutyRequisition},
		{"erp", "crear_orden_compra", DutyRequisition},
		{"erp", "create_requisition", DutyRequisition},
		{"erp", "approve_purchase_order", DutyPOApprove},
		{"erp", "release_purchase_order", DutyPOApprove},
		{"erp", "approve_requisition", DutyPOApprove},
		{"erp", "post_goods_receipt", DutyGoodsReceipt},
		{"erp", "registrar_recepcion", DutyGoodsReceipt},
		{"erp", "create_goods_receipt_po", DutyGoodsReceipt},
		{"erp", "receive_purchase_order", DutyGoodsReceipt},
		{"erp", "create_supplier_invoice", DutyInvoiceRegister},
		{"erp", "registrar_factura_compra", DutyInvoiceRegister},
		{"erp", "create_vendor_bill", DutyInvoiceRegister},
		{"erp", "pay_vendor_bill", DutyPayment},
		{"erp", "make_payment", DutyPayment},
		{"erp", "create_supplier", DutySupplierMaster},
	}
	for _, c := range cases {
		args := map[string]any{"po_number": "PO-5", "supplier": "Acme"}
		got := Classify(c.tool, c.action, args)
		if got.Duty != c.duty {
			t.Errorf("%s: duty %q, want %q", c.action, got.Duty, c.duty)
		}
		if c.duty != DutySupplierMaster && !OverlapSubjects(got.Subjects, []string{"po:5"}) {
			t.Errorf("%s: subjects %v must carry the order", c.action, got.Subjects)
		}
	}
	// a read never matters
	if c := Classify("erp", "get_purchase_order", map[string]any{"po_number": "5"}); !c.IsZero() {
		t.Error("a read is not a duty")
	}
	// the same call through mcp.act reads the remote tool
	c := Classify("mcp", "act", map[string]any{"tool": "PostGoodsReceipt", "arguments": map[string]any{"purchase_order": "PO-7"}})
	if c.Duty != DutyGoodsReceipt || !OverlapSubjects(c.Subjects, []string{"po:7"}) {
		t.Errorf("mcp: %+v", c)
	}
	// a call with no order reference falls back to the supplier, so the control does not vanish
	c = Classify("erp", "create_supplier_invoice", map[string]any{"supplier": "Acme, S.A."})
	if !OverlapSubjects(c.Subjects, []string{"supplier:acme"}) {
		t.Errorf("fallback subject: %+v", c)
	}
}

func TestPurchaseToPayMatrix(t *testing.T) {
	type pair struct{ prior, now Duty }
	bad := []pair{
		{DutyRequisition, DutyPOApprove}, {DutyPOApprove, DutyGoodsReceipt}, {DutyGoodsReceipt, DutyInvoiceRegister},
		{DutyPOApprove, DutyInvoiceRegister}, {DutyInvoiceRegister, DutyPaymentApprove}, {DutyGoodsReceipt, DutyPaymentApprove},
		{DutyPOApprove, DutyPaymentApprove}, {DutyRequisition, DutyPaymentApprove}, {DutyInvoiceRegister, DutyMatchOverride},
		{DutyGoodsReceipt, DutyMatchOverride}, {DutyRequisition, DutyMatchOverride}, {DutyPOApprove, DutyMatchOverride},
	}
	for _, p := range bad {
		if !Incompatible(p.prior, p.now) {
			t.Errorf("%s then %s must be incompatible", p.prior, p.now)
		}
		if !IsPriorDuty(p.prior) || !ValidDuty(p.prior) || !ValidDuty(p.now) {
			t.Errorf("%s / %s not wired", p.prior, p.now)
		}
	}
	// the receiver may be the one who asked for the goods
	if Incompatible(DutyRequisition, DutyGoodsReceipt) {
		t.Error("whoever asked may receive")
	}
}

func TestCanonEmailJoinsTheAccountsOfOnePerson(t *testing.T) {
	a := CanonEmail("Ana.Lopez@acme.com")
	for _, e := range []string{"analopez@acme.com", "ana.lopez+compras@ACME.com", " ANA.LOPEZ@acme.com "} {
		if CanonEmail(e) != a {
			t.Errorf("%q should be the same person as Ana.Lopez", e)
		}
	}
	if CanonEmail("ana.lopez@other.com") == a {
		t.Error("another domain is another person")
	}
}
