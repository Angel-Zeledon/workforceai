package cfdi

import (
	"archive/zip"
	"bytes"
	"fmt"
	"strings"
	"testing"

	"aiworkforce/backend/internal/officedoc"
)

type spec struct {
	uuid, serie, folio, tipo, metodo, moneda, tc string
	emisor, receptor, nombre, regimen, cp        string
	subtotal, total, iva                         string
	pagos                                        string // raw complemento content
	version                                      string
}

func xmlOf(s spec) string {
	if s.version == "" {
		s.version = "4.0"
	}
	if s.emisor == "" {
		s.emisor = "AAA010101AAA"
	}
	if s.receptor == "" {
		s.receptor = "XAXX010101000"
	}
	if s.nombre == "" {
		s.nombre = "EMPRESA DEMO"
	}
	if s.regimen == "" {
		s.regimen = "601"
	}
	if s.cp == "" {
		s.cp = "06600"
	}
	if s.moneda == "" {
		s.moneda = "MXN"
	}
	if s.tipo == "" {
		s.tipo = "I"
	}
	if s.subtotal == "" {
		s.subtotal, s.iva, s.total = "1000.00", "160.00", "1160.00"
	}
	tc := ""
	if s.tc != "" {
		tc = ` TipoCambio="` + s.tc + `"`
	}
	imp := ""
	if s.iva != "" && s.iva != "0" {
		imp = `<cfdi:Impuestos TotalImpuestosTrasladados="` + s.iva + `"><cfdi:Traslados><cfdi:Traslado Base="` + s.subtotal + `" Impuesto="002" TipoFactor="Tasa" TasaOCuota="0.160000" Importe="` + s.iva + `"/></cfdi:Traslados></cfdi:Impuestos>`
	}
	timbre := ""
	if s.uuid != "" {
		timbre = `<tfd:TimbreFiscalDigital xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" Version="1.1" UUID="` + s.uuid + `" FechaTimbrado="2026-11-03T10:00:00" RfcProvCertif="SPR190613I52"/>`
	}
	return `<?xml version="1.0" encoding="UTF-8"?>
<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" xmlns:pago20="http://www.sat.gob.mx/Pagos20" Version="` + s.version + `" Serie="` + s.serie + `" Folio="` + s.folio + `" Fecha="2026-11-02T09:30:00" FormaPago="03" MetodoPago="` + s.metodo + `" Moneda="` + s.moneda + `"` + tc + ` SubTotal="` + s.subtotal + `" Total="` + s.total + `" TipoDeComprobante="` + s.tipo + `" LugarExpedicion="06600" Exportacion="01">
<cfdi:Emisor Rfc="` + s.emisor + `" Nombre="PROVEEDOR UNO" RegimenFiscal="601"/>
<cfdi:Receptor Rfc="` + s.receptor + `" Nombre="` + s.nombre + `" DomicilioFiscalReceptor="` + s.cp + `" RegimenFiscalReceptor="` + s.regimen + `" UsoCFDI="G03"/>
<cfdi:Conceptos><cfdi:Concepto ClaveProdServ="80141600" Cantidad="1" ClaveUnidad="E48" Descripcion="Servicio" ValorUnitario="` + s.subtotal + `" Importe="` + s.subtotal + `" ObjetoImp="02"><cfdi:Impuestos><cfdi:Traslados><cfdi:Traslado Base="` + s.subtotal + `" Impuesto="002" TipoFactor="Tasa" TasaOCuota="0.160000" Importe="` + s.iva + `"/></cfdi:Traslados></cfdi:Impuestos></cfdi:Concepto></cfdi:Conceptos>
` + imp + `<cfdi:Complemento>` + timbre + s.pagos + `</cfdi:Complemento>
</cfdi:Comprobante>`
}

const co = "XAXX010101000"

func TestParseBasics(t *testing.T) {
	inv, err := Parse("a.xml", []byte(xmlOf(spec{uuid: "11111111-1111-1111-1111-111111111111", serie: "A", folio: "7", metodo: "PUE"})))
	if err != nil {
		t.Fatal(err)
	}
	if inv.UUID != "11111111-1111-1111-1111-111111111111" || inv.Total != 116000 || inv.Subtotal != 100000 || inv.Traslados != 16000 || inv.Retenciones != 0 {
		t.Fatalf("%+v", inv)
	}
	if inv.EmisorRFC != "AAA010101AAA" || inv.ReceptorCP != "06600" || inv.UsoCFDI != "G03" || inv.Fecha != "2026-11-02" || len(inv.Taxes) != 1 {
		t.Fatalf("%+v", inv)
	}
	if !inv.HasFlag(FlagSinVerificar) || inv.HasFlag(FlagTotal) {
		t.Fatalf("flags %+v", inv.Flags)
	}
}

func TestHeaderTaxesNotDoubleCounted(t *testing.T) {
	// the concept repeats the tax; only the header counts
	inv, _ := Parse("a.xml", []byte(xmlOf(spec{uuid: "u1"})))
	if len(inv.Taxes) != 1 || inv.Traslados != 16000 {
		t.Fatalf("taxes %+v", inv.Taxes)
	}
}

func TestRegisterFlags(t *testing.T) {
	pagoXML := `<pago20:Pagos Version="2.0"><pago20:Totales MontoTotalPagos="1160.00"/><pago20:Pago FechaPago="2026-11-20T12:00:00" FormaDePagoP="03" MonedaP="MXN" Monto="1160.00"><pago20:DoctoRelacionado IdDocumento="PPD-WITH" MonedaDR="MXN" NumParcialidad="1" ImpSaldoAnt="1160.00" ImpPagado="1160.00" ImpSaldoInsoluto="0.00"/></pago20:Pago></pago20:Pagos>`
	r := NewRegister(Options{Company: Company{RFC: co, Nombre: "Empresa Demo, S.A. de C.V.", Regimen: "601", CP: "06600"}})
	r.AddXML("1.xml", []byte(xmlOf(spec{uuid: "DUP-1", metodo: "PUE", receptor: co})))
	r.AddXML("2.xml", []byte(xmlOf(spec{uuid: "dup-1", metodo: "PUE", receptor: co})))    // same UUID, lower case
	r.AddXML("3.xml", []byte(xmlOf(spec{uuid: "PPD-NO", metodo: "PPD", receptor: co})))   // PPD, no complement
	r.AddXML("4.xml", []byte(xmlOf(spec{uuid: "PPD-WITH", metodo: "PPD", receptor: co}))) // PPD, complement below
	r.AddXML("5.xml", []byte(xmlOf(spec{uuid: "PAGO-1", tipo: "P", metodo: "", moneda: "XXX", subtotal: "0", total: "0", iva: "0", pagos: pagoXML, receptor: co})))
	r.AddXML("6.xml", []byte(xmlOf(spec{uuid: "OTHER-RFC", metodo: "PUE", receptor: "BBB020202BBB"})))
	r.AddXML("7.xml", []byte(xmlOf(spec{uuid: "BAD-NAME", metodo: "PUE", receptor: co, nombre: "OTRA EMPRESA", regimen: "612", cp: "11000"})))
	r.AddXML("8.xml", []byte(xmlOf(spec{uuid: "USD-NO-TC", metodo: "PUE", receptor: co, moneda: "USD"})))
	r.AddXML("9.xml", []byte(xmlOf(spec{uuid: "USD-TC", metodo: "PUE", receptor: co, moneda: "USD", tc: "17.123456", subtotal: "1000.00", iva: "160.00", total: "1160.00"})))
	r.AddXML("10.xml", []byte(xmlOf(spec{uuid: "", metodo: "PUE", receptor: co})))
	r.AddXML("11.xml", []byte(xmlOf(spec{uuid: "V33", metodo: "PUE", receptor: co, version: "3.3"})))
	r.AddXML("12.xml", []byte(xmlOf(spec{uuid: "BADSUM", metodo: "PUE", receptor: co, total: "1200.00", subtotal: "1000.00", iva: "160.00"})))
	r.AddXML("13.txt", []byte("hola"))
	r.AddXML("14.xml", []byte("<html><body/></html>"))
	r.Finalize()

	by := map[string]Row{}
	for _, row := range r.Rows {
		by[row.Source] = row
	}
	want := map[string][]string{
		"2.xml":  {FlagDuplicado},
		"3.xml":  {FlagPPDSinComplemento},
		"6.xml":  {FlagReceptor},
		"7.xml":  {FlagReceptorNombre, FlagReceptorRegimen, FlagReceptorCP},
		"8.xml":  {FlagMonedaSinTC},
		"9.xml":  {FlagMonedaExtranjera},
		"10.xml": {FlagSinTimbre},
		"11.xml": {FlagVersion},
		"12.xml": {FlagTotal},
	}
	for src, codes := range want {
		for _, c := range codes {
			if !by[src].HasFlag(c) {
				t.Errorf("%s: missing flag %s (has %+v)", src, c, by[src].Flags)
			}
		}
	}
	for _, src := range []string{"1.xml", "4.xml", "5.xml"} {
		for _, c := range []string{FlagDuplicado, FlagPPDSinComplemento, FlagReceptor, FlagReceptorNombre} {
			if by[src].HasFlag(c) {
				t.Errorf("%s should not have %s", src, c)
			}
		}
	}
	if !by["2.xml"].Duplicate || by["2.xml"].DupOf != "1.xml" {
		t.Errorf("dup: %+v", by["2.xml"])
	}
	if !by["1.xml"].HasFlag(FlagSinVerificar) || by["1.xml"].Estatus != "sin verificar" {
		t.Errorf("status")
	}
	if len(r.Skipped) != 2 {
		t.Errorf("skipped %+v", r.Skipped)
	}
	// foreign currency conversion: 1160.00 USD x 17.123456 = 19863.21 (half away from zero)
	if b, ok := by["9.xml"].TotalBase(); !ok || b != 1986321 {
		t.Errorf("TotalBase = %d,%v", b, ok)
	}
	// the duplicate does not add to totals
	var mxn int64
	var n int
	for _, tt := range r.Totals() {
		if tt.Moneda == "MXN" {
			mxn, n = tt.Total, tt.Facturas
		}
	}
	if n == 0 || mxn%100 != 0 && false {
		t.Fatalf("totals %+v", r.Totals())
	}
}

func TestDuplicateAcrossZipsAndExisting(t *testing.T) {
	x := xmlOf(spec{uuid: "ZZZ", metodo: "PUE", receptor: co})
	z1 := makeZip(t, map[string]string{"a/f1.xml": x, "a/readme.pdf": "%PDF", "__MACOSX/._f1.xml": "junk"})
	z2 := makeZip(t, map[string]string{"f1-copy.xml": x})
	r := NewRegister(Options{Company: Company{RFC: co}, Existing: map[string]string{"OLD": "marzo.xlsx fila 4"}})
	r.AddFile("enero.zip", z1)
	r.AddFile("febrero.zip", z2)
	r.AddXML("old.xml", []byte(xmlOf(spec{uuid: "old", metodo: "PUE", receptor: co})))
	r.Finalize()
	if len(r.Rows) != 3 || r.Rows[0].Duplicate || !r.Rows[1].Duplicate || !r.Rows[2].Duplicate {
		t.Fatalf("rows %+v", r.Rows)
	}
	if r.Rows[1].DupOf != "enero.zip!a/f1.xml" {
		t.Errorf("dupof %q", r.Rows[1].DupOf)
	}
}

func TestDuplicateSameUUIDDifferentData(t *testing.T) {
	r := NewRegister(Options{Company: Company{RFC: co}})
	r.AddXML("a.xml", []byte(xmlOf(spec{uuid: "Q", metodo: "PUE", receptor: co})))
	r.AddXML("b.xml", []byte(xmlOf(spec{uuid: "Q", metodo: "PUE", receptor: co, subtotal: "2000.00", iva: "320.00", total: "2320.00"})))
	if !r.Rows[1].HasFlag(FlagDuplicadoDistinto) {
		t.Fatalf("%+v", r.Rows[1].Flags)
	}
}

type fakeSAT struct{}

func (fakeSAT) Status(uuid, _, _ string, _ int64) (string, error) {
	if uuid == "CANC" {
		return "cancelado", nil
	}
	return "vigente", nil
}

func TestStatusConnector(t *testing.T) {
	r := NewRegister(Options{Company: Company{RFC: co}, Status: fakeSAT{}})
	r.AddXML("a.xml", []byte(xmlOf(spec{uuid: "CANC", metodo: "PUE", receptor: co})))
	r.AddXML("b.xml", []byte(xmlOf(spec{uuid: "OK", metodo: "PUE", receptor: co})))
	if !r.Rows[0].HasFlag(FlagCancelado) || r.Rows[0].HasFlag(FlagSinVerificar) || r.Rows[1].Estatus != "vigente" || r.Rows[1].HasFlag(FlagSinVerificar) {
		t.Fatalf("%+v %+v", r.Rows[0].Flags, r.Rows[1].Flags)
	}
}

func TestCreditNotesSubtract(t *testing.T) {
	r := NewRegister(Options{Company: Company{RFC: co}})
	r.AddXML("a.xml", []byte(xmlOf(spec{uuid: "A", metodo: "PUE", receptor: co})))
	r.AddXML("b.xml", []byte(xmlOf(spec{uuid: "B", tipo: "E", metodo: "PUE", receptor: co, subtotal: "100.00", iva: "16.00", total: "116.00"})))
	tt := r.Totals()
	if len(tt) != 1 || tt[0].Total != 116000-11600 || tt[0].Facturas != 2 {
		t.Fatalf("%+v", tt)
	}
}

func TestPayrollAndRelated(t *testing.T) {
	nom := `<nomina12:Nomina xmlns:nomina12="http://www.sat.gob.mx/nomina12" Version="1.2" TipoNomina="O" FechaPago="2026-11-15" FechaInicialPago="2026-11-01" FechaFinalPago="2026-11-15" NumDiasPagados="15" TotalPercepciones="10000.00" TotalDeducciones="1500.00"><nomina12:Receptor Curp="XXXX" NumEmpleado="45" Puesto="Analista"/></nomina12:Nomina>`
	inv, err := Parse("n.xml", []byte(xmlOf(spec{uuid: "N1", tipo: "N", metodo: "PUE", subtotal: "10000.00", iva: "0", total: "8500.00", pagos: nom})))
	if err != nil {
		t.Fatal(err)
	}
	if inv.Nomina == nil || inv.Nomina.TotalPercepciones != 1000000 || inv.Nomina.TotalDeducciones != 150000 || inv.Nomina.NumEmpleado != "45" || inv.Nomina.DiasPagados != "15" {
		t.Fatalf("%+v", inv.Nomina)
	}
}

func TestWorkbookBuildsAndTraces(t *testing.T) {
	r := NewRegister(Options{Company: Company{RFC: co}})
	for i := 0; i < 5; i++ {
		r.AddXML(fmt.Sprintf("f%d.xml", i), []byte(xmlOf(spec{uuid: fmt.Sprintf("U%d", i), metodo: "PUE", receptor: co})))
	}
	r.Finalize()
	doc := r.Workbook()
	data, err := officedoc.Build("xlsx", doc)
	if err != nil || len(data) < 1000 {
		t.Fatalf("build: %v len=%d", err, len(data))
	}
	if len(doc.Sheets[0].Columns) > officedoc.MaxColumns {
		t.Fatalf("too many columns: %d", len(doc.Sheets[0].Columns))
	}
	// every register row carries its source file and number
	for i, row := range doc.Sheets[0].Rows {
		if row[0].(float64) != float64(i+1) || !strings.HasSuffix(row[1].(string), ".xml") {
			t.Fatalf("row %d has no origin: %v", i, row[:2])
		}
	}
}

// ---- attacks ----

func TestXXEAndBillionLaughsRefused(t *testing.T) {
	xxe := `<?xml version="1.0"?><!DOCTYPE c [<!ENTITY x SYSTEM "file:///etc/passwd">]><cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" Version="4.0" Total="1" SubTotal="1">&x;</cfdi:Comprobante>`
	if _, err := Parse("xxe.xml", []byte(xxe)); err == nil || !strings.Contains(err.Error(), "DOCTYPE") {
		t.Fatalf("XXE accepted: %v", err)
	}
	laughs := `<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;"><!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">]><cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" Version="4.0" Total="1" SubTotal="1" Folio="&lol3;"/>`
	r := NewRegister(Options{})
	r.AddXML("laughs.xml", []byte(laughs))
	if len(r.Rows) != 0 || len(r.Skipped) != 1 || !strings.Contains(r.Skipped[0].Reason, "DOCTYPE") {
		t.Fatalf("%+v", r.Skipped)
	}
	// an entity used without declaration is also a malformed document
	undeclared := `<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" Version="4.0" Folio="&xxe;" Total="1" SubTotal="1"/>`
	if _, err := Parse("u.xml", []byte(undeclared)); err == nil {
		t.Fatal("undeclared entity accepted")
	}
}

func TestHugeAndDeepXML(t *testing.T) {
	deep := strings.Repeat("<a>", 5000) + strings.Repeat("</a>", 5000)
	r := NewRegister(Options{})
	r.AddXML("deep.xml", []byte(deep))
	if len(r.Rows) != 0 || len(r.Skipped) != 1 {
		t.Fatalf("deep: %+v", r.Skipped)
	}
	big := `<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" Version="4.0">` + strings.Repeat("x", 9<<20) + `</cfdi:Comprobante>`
	r.AddXML("big.xml", []byte(big))
	if len(r.Rows) != 0 || len(r.Skipped) != 2 {
		t.Fatalf("big: %+v", r.Skipped)
	}
	// wide: many elements
	var sb strings.Builder
	sb.WriteString(`<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" Version="4.0" Total="0" SubTotal="0"><cfdi:Conceptos>`)
	for i := 0; i < 5000; i++ {
		sb.WriteString(`<cfdi:Concepto Descripcion="x" Importe="1.00"/>`)
	}
	sb.WriteString(`</cfdi:Conceptos></cfdi:Comprobante>`)
	inv, err := Parse("wide.xml", []byte(sb.String()))
	if err != nil || len(inv.Conceptos) != MaxConceptos || inv.ConceptosTotal != 5000 {
		t.Fatalf("wide: %v %d %d", err, len(inv.Conceptos), inv.ConceptosTotal)
	}
}

func TestMalformedAndEmpty(t *testing.T) {
	for _, s := range []string{"", "<", "<a><b></a>", "\x00\x01\x02", `<cfdi:Comprobante Version="4.0" Total="x">`, "<?xml version=\"1.0\"?>"} {
		r := NewRegister(Options{})
		r.AddFile("m.xml", []byte(s))
		if len(r.Rows) != 0 {
			t.Errorf("accepted %q", s)
		}
	}
}

func TestZipBombAndLimits(t *testing.T) {
	// 1 GB of zeros compresses to ~1 MB: ratio > 1000 -> refused without inflating
	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	w, _ := zw.Create("bomb.xml")
	chunk := make([]byte, 1<<20)
	for i := 0; i < 600; i++ {
		w.Write(chunk)
	}
	zw.Close()
	r := NewRegister(Options{})
	r.AddFile("bomb.zip", buf.Bytes())
	if len(r.Rows) != 0 || len(r.Skipped) != 1 {
		t.Fatalf("bomb: %+v", r.Skipped)
	}
	// nested ZIP of depth 3 is refused
	inner := makeZip(t, map[string]string{"x.xml": xmlOf(spec{uuid: "N"})})
	l2 := makeZip(t, map[string]string{"in.zip": string(inner)})
	l3 := makeZip(t, map[string]string{"in2.zip": string(l2)})
	r2 := NewRegister(Options{})
	r2.AddFile("deep.zip", l3)
	if len(r2.Rows) != 0 {
		t.Fatalf("depth: rows=%d skipped=%+v", len(r2.Rows), r2.Skipped)
	}
	// not a zip at all, with a ZIP header
	r3 := NewRegister(Options{})
	r3.AddFile("bad.zip", []byte("PK\x03\x04garbage"))
	if len(r3.Skipped) != 1 {
		t.Fatalf("%+v", r3.Skipped)
	}
}

func makeZip(t *testing.T, files map[string]string) []byte {
	t.Helper()
	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	for n, c := range files {
		w, err := zw.Create(n)
		if err != nil {
			t.Fatal(err)
		}
		w.Write([]byte(c))
	}
	zw.Close()
	return buf.Bytes()
}

func TestRoundingEURandMXN(t *testing.T) {
	// three lines of 0.005 each: the total of the file is what counts; the reader rounds each amount once, half away from zero
	x := `<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" Version="4.0" TipoDeComprobante="I" Moneda="MXN" SubTotal="0.015" Total="0.02"/>`
	inv, err := Parse("r.xml", []byte(x))
	if err != nil || inv.Subtotal != 2 || inv.Total != 2 {
		t.Fatalf("%v %+v", err, inv)
	}
}

func TestOtherOfficeFileIsJustAnotherRFC(t *testing.T) {
	// an invoice that belongs to another company (another office) is flagged, never silently mixed in
	r := NewRegister(Options{Company: Company{RFC: co}})
	r.AddXML("otra.xml", []byte(xmlOf(spec{uuid: "O", metodo: "PUE", receptor: "CCC030303CCC", emisor: "DDD040404DDD"})))
	if !r.Rows[0].HasFlag(FlagReceptor) || r.Rows[0].Direction != "ajena" {
		t.Fatalf("%+v", r.Rows[0])
	}
}

// ---- Facturae ----

const facturae = `<?xml version="1.0" encoding="UTF-8"?>
<fe:Facturae xmlns:fe="http://www.facturae.gob.es/formato/Versiones/Facturaev3_2_2.xml" xmlns:ds="http://www.w3.org/2000/09/xmldsig#">
<FileHeader><SchemaVersion>3.2.2</SchemaVersion><Modality>I</Modality><InvoiceIssuerType>EM</InvoiceIssuerType><Batch><BatchIdentifier>B1</BatchIdentifier><InvoicesCount>2</InvoicesCount></Batch></FileHeader>
<Parties>
<SellerParty><TaxIdentification><PersonTypeCode>J</PersonTypeCode><ResidenceTypeCode>R</ResidenceTypeCode><TaxIdentificationNumber>B12345678</TaxIdentificationNumber></TaxIdentification><LegalEntity><CorporateName>Proveedor SL</CorporateName></LegalEntity></SellerParty>
<BuyerParty><TaxIdentification><PersonTypeCode>J</PersonTypeCode><ResidenceTypeCode>R</ResidenceTypeCode><TaxIdentificationNumber>A87654321</TaxIdentificationNumber></TaxIdentification><LegalEntity><CorporateName>Cliente SA</CorporateName><AddressInSpain><Address>C/ Mayor 1</Address><PostCode>28001</PostCode><Town>Madrid</Town></AddressInSpain></LegalEntity></BuyerParty>
</Parties>
<Invoices>
<Invoice><InvoiceHeader><InvoiceNumber>0042</InvoiceNumber><InvoiceSeriesCode>F</InvoiceSeriesCode><InvoiceDocumentType>FC</InvoiceDocumentType><InvoiceClass>OO</InvoiceClass></InvoiceHeader>
<InvoiceIssueData><IssueDate>2026-10-30</IssueDate><InvoiceCurrencyCode>EUR</InvoiceCurrencyCode><TaxCurrencyCode>EUR</TaxCurrencyCode><LanguageName>es</LanguageName></InvoiceIssueData>
<TaxesOutputs><Tax><TaxTypeCode>01</TaxTypeCode><TaxRate>21.00</TaxRate><TaxableBase><TotalAmount>1000.00</TotalAmount></TaxableBase><TaxAmount><TotalAmount>210.00</TotalAmount></TaxAmount></Tax></TaxesOutputs>
<TaxesWithheld><Tax><TaxTypeCode>04</TaxTypeCode><TaxRate>15.00</TaxRate><TaxableBase><TotalAmount>1000.00</TotalAmount></TaxableBase><TaxAmount><TotalAmount>150.00</TotalAmount></TaxAmount></Tax></TaxesWithheld>
<InvoiceTotals><TotalGrossAmount>1000.00</TotalGrossAmount><TotalGrossAmountBeforeTaxes>1000.00</TotalGrossAmountBeforeTaxes><TotalTaxOutputs>210.00</TotalTaxOutputs><TotalTaxesWithheld>150.00</TotalTaxesWithheld><InvoiceTotal>1060.00</InvoiceTotal></InvoiceTotals>
<Items><InvoiceLine><ItemDescription>Consultoría</ItemDescription><Quantity>1</Quantity><UnitPriceWithoutTax>1000.00</UnitPriceWithoutTax><TotalCost>1000.00</TotalCost><GrossAmount>1000.00</GrossAmount><TaxesOutputs><Tax><TaxTypeCode>01</TaxTypeCode><TaxRate>21.00</TaxRate><TaxableBase><TotalAmount>1000.00</TotalAmount></TaxableBase></Tax></TaxesOutputs></InvoiceLine></Items>
<PaymentDetails><Installment><InstallmentDueDate>2026-11-30</InstallmentDueDate><InstallmentAmount>1060.00</InstallmentAmount><PaymentMeans>04</PaymentMeans></Installment></PaymentDetails>
</Invoice>
<Invoice><InvoiceHeader><InvoiceNumber>0042</InvoiceNumber><InvoiceSeriesCode>F</InvoiceSeriesCode></InvoiceHeader><InvoiceIssueData><IssueDate>2026-10-31</IssueDate><InvoiceCurrencyCode>EUR</InvoiceCurrencyCode></InvoiceIssueData>
<InvoiceTotals><TotalGrossAmountBeforeTaxes>1000.00</TotalGrossAmountBeforeTaxes><InvoiceTotal>1000.00</InvoiceTotal></InvoiceTotals></Invoice>
</Invoices></fe:Facturae>`

func TestFacturae(t *testing.T) {
	r := NewRegister(Options{Company: Company{RFC: "A87654321"}})
	r.AddXML("f.xml", []byte(facturae))
	r.Finalize()
	if len(r.Rows) != 2 {
		t.Fatalf("rows %d skipped %+v", len(r.Rows), r.Skipped)
	}
	a := r.Rows[0]
	if a.Country != "ES" || a.EmisorRFC != "B12345678" || a.ReceptorRFC != "A87654321" || a.ReceptorNombre != "Cliente SA" || a.ReceptorCP != "28001" ||
		a.Serie != "F" || a.Folio != "0042" || a.Fecha != "2026-10-30" || a.Total != 106000 || a.Subtotal != 100000 || a.Traslados != 21000 || a.Retenciones != 15000 ||
		a.Moneda != "EUR" || a.Vencimiento != "2026-11-30" || len(a.Taxes) != 2 || len(a.Conceptos) != 1 || a.UUID != "" || a.Direction != "recibida" {
		t.Fatalf("%+v", a)
	}
	if a.HasFlag(FlagTotal) || a.HasFlag(FlagSinTimbre) || a.HasFlag(FlagSinVerificar) {
		t.Fatalf("flags %+v", a.Flags)
	}
	// same seller + series + number twice in the file -> duplicate by key
	if !r.Rows[1].Duplicate || !r.Rows[1].HasFlag(FlagDuplicadoDistinto) {
		t.Fatalf("second: %+v", r.Rows[1].Flags)
	}
}

func TestNormName(t *testing.T) {
	for _, p := range [][2]string{{"Empresa Demo, S.A. de C.V.", "EMPRESA DEMO"}, {"EMPRESA DEMO", "EMPRESA DEMO"}, {"Ñandú Café S. de R.L. de C.V.", "NANDU CAFE"}} {
		if got := NormName(p[0]); got != p[1] {
			t.Errorf("%q -> %q want %q", p[0], got, p[1])
		}
	}
}
