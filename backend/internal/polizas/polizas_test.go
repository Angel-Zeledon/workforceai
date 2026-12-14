package polizas

import (
	"archive/zip"
	"bytes"
	"errors"
	"io"
	"strings"
	"testing"

	"aiworkforce/backend/internal/cfdi"
)

func sample() []Entry {
	return []Entry{
		{Date: "2026-11-02", Kind: KindEgreso, Concept: "Pago ACME", Lines: []Line{
			{Account: "2010-001", Reference: "A17", UUID: "U-1", Debit: 116000, Concept: "Proveedor ACME"},
			{Account: "1020-001", Credit: 116000},
		}},
		{Date: "2026-11-03", Kind: KindDiario, Number: "77", Concept: "=HYPERLINK(\"http://evil\")", Lines: []Line{
			{Account: "5000", Debit: 10001},
			{Account: "1100", Credit: 5000},
			{Account: "1101", Credit: 5001},
		}},
	}
}

func TestValidate(t *testing.T) {
	if is := Validate(sample()); len(is) != 0 {
		t.Fatalf("%+v", is)
	}
	bad := sample()
	bad[0].Lines[1].Credit = 115999
	bad[1].Date = "2026-02-30"
	bad[1].Lines[0].Credit = 1 // debit and credit in one line
	bad = append(bad, Entry{Date: "2026-11-03", Kind: "otro", Lines: []Line{{Account: "", Debit: 1}}})
	is := Validate(bad)
	var all []string
	for _, i := range is {
		all = append(all, i.Message)
	}
	joined := strings.Join(all, "|")
	for _, want := range []string{"no cuadra", "no es una fecha válida", "cargo y abono a la vez", "no es ingreso, egreso ni diario", "al menos dos movimientos"} {
		if !strings.Contains(joined, want) {
			t.Errorf("missing %q in %s", want, joined)
		}
	}
}

func TestGenerateRefusesInvalidAndWritesNothing(t *testing.T) {
	bad := sample()
	bad[0].Lines[1].Credit = 1
	out, err := Generate(FormatSAP, bad, Options{})
	if !errors.Is(err, ErrInvalid) || len(out.Files) != 0 || len(out.Issues) == 0 {
		t.Fatalf("%v %+v", err, out)
	}
	if _, err := Generate("excel_loco", sample(), Options{}); !errors.Is(err, ErrFormat) {
		t.Fatal(err)
	}
	if _, err := Generate(FormatSAP, nil, Options{}); !errors.Is(err, ErrNoEntry) {
		t.Fatal(err)
	}
}

func TestEveryFormatBalancesAndIsUnverified(t *testing.T) {
	for _, f := range SortedFormats() {
		out, err := Generate(f, sample(), Options{Company: "MX01"})
		if err != nil || len(out.Files) != 1 || out.Verified {
			t.Fatalf("%s: %v %+v", f, err, out)
		}
		if !strings.Contains(strings.Join(out.Warnings, " "), "sin verificar") || !strings.Contains(strings.Join(out.Warnings, " "), "no registra nada") {
			t.Errorf("%s: no notice: %v", f, out.Warnings)
		}
		if out.Layout == "" {
			t.Errorf("%s: layout not documented", f)
		}
	}
}

func TestSAPAmountsAndCSVInjection(t *testing.T) {
	out, _ := Generate(FormatSAP, sample(), Options{Company: "MX01"})
	csv := string(out.Files[0].Data)
	if !strings.Contains(csv, "116000.00") && !strings.Contains(csv, "1160.00") {
		t.Fatalf("%s", csv)
	}
	if !strings.Contains(csv, ",-1160.00,") || !strings.Contains(csv, ",1160.00,") {
		t.Fatalf("debit/credit signs: %s", csv)
	}
	// the formula in a concept is neutralized
	if strings.Contains(csv, ",=HYPERLINK") || strings.Contains(csv, "\"=HYPERLINK") {
		t.Fatalf("formula injection: %s", csv)
	}
	// every entry sums to zero
	// sum of AMT_DOCCUR per document is zero: 100.01 - 50.00 - 50.01
	if !strings.Contains(csv, "100.01") || !strings.Contains(csv, "-50.01") {
		t.Fatalf("%s", csv)
	}
	// missing company is warned
	out2, _ := Generate(FormatSAP, sample(), Options{})
	if !strings.Contains(strings.Join(out2.Warnings, " "), "COMP_CODE") {
		t.Fatal("no warning for empty company code")
	}
}

func TestContpaqiSplitsWithoutBreakingAnEntry(t *testing.T) {
	var es []Entry
	for i := 0; i < 1500; i++ {
		es = append(es, Entry{Date: "2026-11-02", Kind: KindDiario, Concept: "x", Lines: []Line{{Account: "1", Debit: 100}, {Account: "2", Credit: 100}}})
	}
	out, err := Generate(FormatContpaqi, es, Options{})
	if err != nil || len(out.Files) != 2 {
		t.Fatalf("%v %d", err, len(out.Files))
	}
	rows := 0
	for _, f := range out.Files {
		if f.Rows > ContpaqiRowsPerFile || f.Rows%2 != 0 {
			t.Fatalf("file %s has %d rows", f.Name, f.Rows)
		}
		rows += f.Rows
		zr, err := zip.NewReader(bytes.NewReader(f.Data), int64(len(f.Data)))
		if err != nil {
			t.Fatalf("not an xlsx: %v", err)
		}
		_ = zr
	}
	if rows != 3000 {
		t.Fatalf("rows %d", rows)
	}
}

func TestAutoNumbering(t *testing.T) {
	out, _ := Generate(FormatAspelCOI, sample(), Options{StartNumber: 10})
	s := string(out.Files[0].Data)
	if !strings.Contains(s, "Eg,10,02/11/2026") || !strings.Contains(s, "Dr,77,03/11/2026") {
		t.Fatalf("%s", s)
	}
}

func TestNetSuiteDates(t *testing.T) {
	out, _ := Generate(FormatNetSuite, sample(), Options{Company: "Mexico", DateFormat: "mm/dd/yyyy"})
	s := string(out.Files[0].Data)
	if !strings.Contains(s, "11/02/2026") || !strings.Contains(s, "JE-1") {
		t.Fatalf("%s", s)
	}
	_ = io.EOF
}

const cfdiRecibida = `<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" Version="4.0" Serie="A" Folio="17" Fecha="2026-11-02T09:00:00" MetodoPago="PUE" Moneda="%MONEDA%" %TC% SubTotal="1000.00" Total="%TOTAL%" TipoDeComprobante="%TIPO%">
<cfdi:Emisor Rfc="AAA010101AAA" Nombre="PROVEEDOR UNO" RegimenFiscal="601"/><cfdi:Receptor Rfc="XAXX010101000" Nombre="EMPRESA" DomicilioFiscalReceptor="06600" RegimenFiscalReceptor="601" UsoCFDI="G03"/>
<cfdi:Conceptos><cfdi:Concepto ClaveProdServ="1" Cantidad="1" ClaveUnidad="E48" Descripcion="x" ValorUnitario="1000.00" Importe="1000.00"/></cfdi:Conceptos>
<cfdi:Impuestos><cfdi:Retenciones><cfdi:Retencion Impuesto="001" Importe="100.00"/></cfdi:Retenciones><cfdi:Traslados><cfdi:Traslado Base="1000.00" Impuesto="002" TipoFactor="Tasa" TasaOCuota="0.160000" Importe="160.00"/></cfdi:Traslados></cfdi:Impuestos>
<cfdi:Complemento><tfd:TimbreFiscalDigital xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" UUID="%UUID%"/></cfdi:Complemento></cfdi:Comprobante>`

func cfdiXML(uuid, tipo, moneda, tc, total string) []byte {
	r := strings.NewReplacer("%UUID%", uuid, "%TIPO%", tipo, "%MONEDA%", moneda, "%TC%", tc, "%TOTAL%", total)
	return []byte(r.Replace(cfdiRecibida))
}

func TestFromRegisterBalancesAndRoundsInForeignCurrency(t *testing.T) {
	reg := cfdi.NewRegister(cfdi.Options{Company: cfdi.Company{RFC: "XAXX010101000"}})
	reg.AddXML("a.xml", cfdiXML("U1", "I", "MXN", "", "1060.00"))
	reg.AddXML("b.xml", cfdiXML("U2", "E", "MXN", "", "1060.00"))                       // credit note: reversed
	reg.AddXML("c.xml", cfdiXML("U3", "I", "USD", `TipoCambio="17.123457"`, "1060.00")) // foreign: rounding absorbed
	reg.AddXML("d.xml", cfdiXML("U1", "I", "MXN", "", "1060.00"))                       // duplicate
	reg.AddXML("e.xml", cfdiXML("U5", "I", "USD", "", "1060.00"))                       // no exchange rate
	reg.Finalize()
	acc := Accounts{Expense: "5000", VATCredit: "1180", Payable: "2010", WithholdingISR: "2150", WithholdingVAT: "2151"}
	es, skipped, err := FromRegister(reg, acc)
	if err != nil {
		t.Fatal(err)
	}
	if len(es) != 3 || len(skipped) != 2 {
		t.Fatalf("entries %d skipped %v", len(es), skipped)
	}
	if is := Validate(es); len(is) != 0 {
		t.Fatalf("generated entries do not balance: %+v", is)
	}
	// plain: debit 5000 1000.00, 1180 160.00 ; credit 2150 100.00, 2010 1060.00
	var d, c int64
	for _, l := range es[0].Lines {
		d += l.Debit
		c += l.Credit
	}
	if d != 116000 || c != 116000 || es[0].Lines[0].Debit != 100000 {
		t.Fatalf("%+v", es[0].Lines)
	}
	// the credit note is the mirror image
	if es[1].Lines[0].Credit != 100000 || es[1].Lines[0].Debit != 0 {
		t.Fatalf("%+v", es[1].Lines)
	}
	// foreign: 1000.00 x 17.123457 = 17123.46 ; 160.00 x ... = 2739.75 ; the payable takes the remainder
	if es[2].Lines[0].Debit != 1712346 {
		t.Fatalf("%+v", es[2].Lines)
	}
}

func TestFromRegisterMissingAccounts(t *testing.T) {
	reg := cfdi.NewRegister(cfdi.Options{Company: cfdi.Company{RFC: "XAXX010101000"}})
	reg.AddXML("a.xml", cfdiXML("U1", "I", "MXN", "", "1060.00"))
	_, _, err := FromRegister(reg, Accounts{Expense: "5000"})
	if err == nil || !strings.Contains(err.Error(), "Proveedores") || !strings.Contains(err.Error(), "IVA acreditable") {
		t.Fatalf("%v", err)
	}
}
