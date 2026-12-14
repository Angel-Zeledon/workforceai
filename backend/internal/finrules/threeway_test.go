package finrules

import (
	"strings"
	"testing"
)

func poDoc() MatchDoc {
	return MatchDoc{Ref: "PO-5", Supplier: "Acme SA", TaxID: "ACM010101AB1", Currency: "MXN", Lines: []MatchLine{
		{Key: "A-1", Description: "Papel", Category: "papeleria", Qty: 100, UnitPrice: 10, TaxRate: 0.16},
		{Key: "B-2", Description: "Tinta", Category: "papeleria", Qty: 10, UnitPrice: 200, TaxRate: 0.16},
	}}
}

func recvDoc(a, b float64) MatchDoc {
	return MatchDoc{Ref: "R-1", Lines: []MatchLine{{Key: "A-1", Qty: a}, {Key: "B-2", Qty: b}}}
}

func invDoc(ref string, qa, qb, pa, pb float64) MatchDoc {
	return MatchDoc{Ref: ref, Supplier: "Acme SA", TaxID: "ACM010101AB1", Currency: "MXN", Lines: []MatchLine{
		{Key: "A-1", Qty: qa, UnitPrice: pa, TaxRate: 0.16}, {Key: "B-2", Qty: qb, UnitPrice: pb, TaxRate: 0.16},
	}}
}

func has(r MatchResult, code string) bool {
	for _, x := range r.Reasons {
		if x.Code == code {
			return true
		}
	}
	return false
}

func TestThreeWayMatchedExactly(t *testing.T) {
	r := Match(MatchInput{PO: poDoc(), Receipts: []MatchDoc{recvDoc(100, 10)}, Invoice: invDoc("F1", 100, 10, 10, 200)})
	if r.Status != MatchOK || r.NeedsApprover || len(r.Reasons) != 0 {
		t.Fatalf("%+v", r)
	}
	if r.Delta.Total != 3480 { // 3000 + 480
		t.Fatalf("delta total = %v", r.Delta.Total)
	}
}

func TestThreeWayWithinToleranceAndBlocked(t *testing.T) {
	// +1 % on the paper (10 -> 10.10): 10 pesos, inside 2 % and 50
	r := Match(MatchInput{PO: poDoc(), Receipts: []MatchDoc{recvDoc(100, 10)}, Invoice: invDoc("F1", 100, 10, 10.10, 200)})
	if r.Status != MatchTolerated || !has(r, "price_tolerated") {
		t.Fatalf("%+v", r)
	}
	// +10 % is not
	r = Match(MatchInput{PO: poDoc(), Receipts: []MatchDoc{recvDoc(100, 10)}, Invoice: invDoc("F1", 100, 10, 11, 200)})
	if r.Status != MatchBlocked || !r.NeedsApprover || !has(r, "price_over") {
		t.Fatalf("%+v", r)
	}
	// only a numeric variance blocks: the exception is the variance, not the whole invoice
	if r.ExceptionAmount >= r.InvoiceTotal || r.ExceptionAmount < 100 {
		t.Fatalf("exception amount %v", r.ExceptionAmount)
	}
}

// Try to break it: ten invoices of the same item. Billing past what was received is caught on the cumulative.
func TestThreeWayRepeatedInvoicesAreSummed(t *testing.T) {
	prior := PriorInvoicing{}
	for i := 0; i < 10; i++ {
		in := MatchInput{PO: poDoc(), Receipts: []MatchDoc{recvDoc(100, 10)}, Prior: prior, Invoice: MatchDoc{
			Ref: "F" + string(rune('A'+i)), Supplier: "Acme SA", Currency: "MXN",
			Lines: []MatchLine{{Key: "A-1", Qty: 10, UnitPrice: 10.15, TaxRate: 0.16}},
		}}
		r := Match(in)
		if r.Status == MatchBlocked {
			t.Fatalf("invoice %d: 1.5%% over is inside the tolerance of the whole order: %+v", i, r)
		}
		prior = prior.Add(r.Delta)
	}
	// 100 units already invoiced against 100 received: an eleventh invoice is billing what was not received
	last := Match(MatchInput{PO: poDoc(), Receipts: []MatchDoc{recvDoc(100, 10)}, Prior: prior, Invoice: MatchDoc{
		Ref: "F-extra", Lines: []MatchLine{{Key: "A-1", Qty: 1, UnitPrice: 10, TaxRate: 0.16}}}})
	if last.Status != MatchBlocked || !has(last, "qty_over_received") {
		t.Fatalf("billing past what was received: %+v", last)
	}
}

// The absolute tolerance accumulates: an invoice with +40 of variance passes alone against 50, the second does not.
func TestThreeWayAbsoluteToleranceAccumulates(t *testing.T) {
	po := MatchDoc{Ref: "PO-9", Currency: "MXN", Lines: []MatchLine{{Key: "X", Qty: 1000, UnitPrice: 100}}}
	rc := MatchDoc{Lines: []MatchLine{{Key: "X", Qty: 1000}}}
	tol := Tolerances{Default: Rule{Price: Tolerance{Percent: 5, Absolute: 50}}}
	mk := func(ref string) MatchInput {
		return MatchInput{PO: po, Receipts: []MatchDoc{rc}, Tol: tol, Invoice: MatchDoc{Ref: ref, Currency: "MXN", Lines: []MatchLine{{Key: "X", Qty: 100, UnitPrice: 100.40}}}}
	}
	in := mk("F1")
	r1 := Match(in)
	if r1.Status != MatchTolerated {
		t.Fatalf("first invoice: %+v", r1)
	}
	in2 := mk("F2")
	in2.Prior = in.Prior.Add(r1.Delta)
	if r2 := Match(in2); r2.Status != MatchBlocked || !has(r2, "price_over") {
		t.Fatalf("the second invoice carries 80 of variance and must block: %+v", r2)
	}
}

func TestThreeWayCurrencyEdges(t *testing.T) {
	inv := invDoc("F1", 100, 10, 0.5, 10)
	inv.Currency = "USD"
	base := MatchInput{PO: poDoc(), Receipts: []MatchDoc{recvDoc(100, 10)}, Invoice: inv}
	if r := Match(base); r.Status != MatchBlocked || !has(r, "currency_no_rate") {
		t.Fatalf("no rate must block: %+v", r)
	}
	// 20 pesos per dollar: 100 x 0.5 = 50 USD = 1000 MXN, 10 x 10 USD = 100 -> 2000 MXN: matches the order
	base.Rate = 20
	if r := Match(base); r.Status == MatchBlocked {
		t.Fatalf("with the company rate the invoice compares: %+v", r)
	}
	// the supplier writes a favourable rate in the invoice itself
	base.Invoice.Rate = 25
	if r := Match(base); r.Status != MatchBlocked || !has(r, "fx_drift") {
		t.Fatalf("a rate that drifts from the company's must block: %+v", r)
	}
}

func TestThreeWayDuplicatesNoReceiptAndStrangeLines(t *testing.T) {
	in := MatchInput{PO: poDoc(), Receipts: []MatchDoc{recvDoc(100, 10)}, Invoice: invDoc("F1", 100, 10, 10, 200),
		Seen: []SeenInvoice{{Ref: "f1", Supplier: "ACME, SA", Total: 1}}}
	if r := Match(in); !has(r, "duplicate_invoice") || r.Status != MatchBlocked {
		t.Fatalf("repeat: %+v", r)
	}
	if r := Match(in); r.ExceptionAmount != r.InvoiceTotal {
		t.Fatalf("a block without an amount is decided on the whole invoice: %+v", r)
	}
	dup := MatchInput{PO: poDoc(), Receipts: []MatchDoc{recvDoc(100, 10)}, Invoice: invDoc("F9", 100, 10, 10, 200),
		Seen: []SeenInvoice{{Ref: "OTHER", Supplier: "Acme SA", Total: 3480, Currency: "MXN", Date: "2026-12-01"}}}
	dup.Invoice.Total, dup.Invoice.Date = 3480, "2026-12-01"
	if r := Match(dup); !has(r, "possible_duplicate") {
		t.Fatalf("same supplier, total and date: %+v", r)
	}
	if r := Match(MatchInput{PO: poDoc(), Invoice: invDoc("F2", 1, 1, 10, 200)}); !has(r, "no_receipt") || r.Status != MatchBlocked {
		t.Fatalf("no receipt: %+v", r)
	}
	inv := invDoc("F3", 100, 10, 10, 200)
	inv.Lines = append(inv.Lines, MatchLine{Key: "Z-9", Description: "Servicio extra", Qty: 1, UnitPrice: 5})
	if r := Match(MatchInput{PO: poDoc(), Receipts: []MatchDoc{recvDoc(100, 10)}, Invoice: inv}); !has(r, "line_not_in_po") {
		t.Fatalf("an item outside the order: %+v", r)
	}
	inv = invDoc("F4", 100, 10, 10, 200)
	inv.TaxID = "OTRO010101AB1"
	if r := Match(MatchInput{PO: poDoc(), Receipts: []MatchDoc{recvDoc(100, 10)}, Invoice: inv}); !has(r, "supplier_mismatch") {
		t.Fatalf("another supplier: %+v", r)
	}
}

func TestThreeWayTaxAndTotals(t *testing.T) {
	inv := invDoc("F1", 100, 10, 10, 200)
	inv.Lines[0].TaxRate = 0.08
	if r := Match(MatchInput{PO: poDoc(), Receipts: []MatchDoc{recvDoc(100, 10)}, Invoice: inv}); !has(r, "tax_rate") || r.Status != MatchBlocked {
		t.Fatalf("another tax rate: %+v", r)
	}
	inv = invDoc("F1", 100, 10, 10, 200)
	inv.Total = 9999
	if r := Match(MatchInput{PO: poDoc(), Receipts: []MatchDoc{recvDoc(100, 10)}, Invoice: inv}); !has(r, "invoice_total_mismatch") {
		t.Fatalf("a total that is not the sum: %+v", r)
	}
	// a negative line (a credit note disguised as an invoice)
	inv = invDoc("F1", 100, 10, 10, 200)
	inv.Lines[0].Qty = -5
	if r := Match(MatchInput{PO: poDoc(), Receipts: []MatchDoc{recvDoc(100, 10)}, Invoice: inv}); !has(r, "negative") {
		t.Fatalf("negative: %+v", r)
	}
}

func TestToleranceByCategoryAndEither(t *testing.T) {
	tol := Tolerances{Default: Rule{Price: Tolerance{Percent: 1}}, ByCategory: map[string]Rule{"papeleria": {Price: Tolerance{Percent: 10, Absolute: 500, Either: true}}}}
	r := Match(MatchInput{PO: poDoc(), Receipts: []MatchDoc{recvDoc(100, 10)}, Invoice: invDoc("F1", 100, 10, 10.9, 200), Tol: tol})
	if r.Status != MatchTolerated {
		t.Fatalf("the company allows 10 %% on stationery: %+v", r)
	}
	if (Tolerances{Default: Rule{Price: Tolerance{Percent: -1}}}).Validate() == nil {
		t.Fatal("negative tolerance")
	}
}

const cfdiSample = `<?xml version="1.0"?><cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" Version="4.0" Serie="A" Folio="77" Fecha="2026-12-01T10:00:00" Moneda="MXN" SubTotal="3000" Total="3480">
<cfdi:Emisor Rfc="acm010101ab1" Nombre="Acme SA"/>
<cfdi:Conceptos>
<cfdi:Concepto ClaveProdServ="44121600" NoIdentificacion="A-1" Cantidad="100" Descripcion="Papel" ValorUnitario="10" Importe="1000"><cfdi:Impuestos><cfdi:Traslados><cfdi:Traslado Base="1000" Impuesto="002" TipoFactor="Tasa" TasaOCuota="0.160000" Importe="160.00"/></cfdi:Traslados></cfdi:Impuestos></cfdi:Concepto>
<cfdi:Concepto ClaveProdServ="44121700" NoIdentificacion="B-2" Cantidad="10" Descripcion="Tinta" ValorUnitario="200" Importe="2000"><cfdi:Impuestos><cfdi:Traslados><cfdi:Traslado Base="2000" Impuesto="002" TipoFactor="Tasa" TasaOCuota="0.160000" Importe="320.00"/></cfdi:Traslados></cfdi:Impuestos></cfdi:Concepto>
</cfdi:Conceptos>
<cfdi:Complemento><tfd:TimbreFiscalDigital UUID="aaaa-bbbb"/></cfdi:Complemento></cfdi:Comprobante>`

func TestParseCFDIAndTables(t *testing.T) {
	inv, err := ParseCFDI([]byte(cfdiSample))
	if err != nil || inv.Ref != "AAAA-BBBB" || inv.TaxID != "ACM010101AB1" || len(inv.Lines) != 2 || inv.Lines[1].TaxAmount != 320 || inv.Total != 3480 {
		t.Fatalf("%+v %v", inv, err)
	}
	if r := Match(MatchInput{PO: poDoc(), Receipts: []MatchDoc{recvDoc(100, 10)}, Invoice: inv}); r.Status != MatchOK {
		t.Fatalf("a CFDI that agrees with the order: %+v", r)
	}
	if _, err := ParseCFDI([]byte("<html/>")); err == nil {
		t.Fatal("not a CFDI")
	}
	// an external entity is never resolved
	if _, err := ParseCFDI([]byte(`<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><cfdi:Comprobante xmlns:cfdi="x">&e;</cfdi:Comprobante>`)); err == nil {
		t.Fatal("no concepts")
	}

	csv := "Pedido;Proveedor;Clave;Descripción;Cantidad;Precio unitario;Tasa IVA;Moneda\nPO-5;Acme SA;A-1;Papel;100;\"10,00\";16%;MXN\nPO-5;Acme SA;B-2;Tinta;10;200;0.16;MXN\n;;;Subtotal;;;;\n"
	po, err := LoadDoc("pedido.csv", []byte(csv))
	if err != nil || po.Ref != "PO-5" || len(po.Lines) != 2 || po.Lines[0].UnitPrice != 10 || po.Lines[0].TaxRate != 0.16 || po.Currency != "MXN" {
		t.Fatalf("%+v %v", po, err)
	}
	rcsv := "Clave,Cantidad recibida\nA-1,100\nB-2,10\n"
	rc, err := LoadDoc("recepcion.csv", []byte(rcsv))
	if err != nil || len(rc.Lines) != 2 || rc.Lines[1].Qty != 10 {
		t.Fatalf("receipt without prices: %+v %v", rc, err)
	}
	if r := Match(MatchInput{PO: po, Receipts: []MatchDoc{rc}, Invoice: inv}); r.Status != MatchOK {
		t.Fatalf("csv order and receipt with a CFDI: %+v", r)
	}
	if _, err := LoadDoc("x.csv", []byte("a,b\n1,2\n")); err == nil || strings.Contains(err.Error(), "panic") {
		t.Fatal("no columns")
	}
	for in, want := range map[string]float64{"1,234.56": 1234.56, "1.234,56": 1234.56, "$ 1 234,5": 1234.5, "16 %": 16, "1,234": 1234, "(50)": -50} {
		if got, _ := ParseNumber(in); got != want {
			t.Errorf("ParseNumber(%q) = %v, want %v", in, got, want)
		}
	}
}
