package finreport

import (
	"archive/zip"
	"bytes"
	"errors"
	"strings"
	"testing"

	"github.com/xuri/excelize/v2"
)

func cfdiXML(uuid, metodo, total string) string {
	return `<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" Version="4.0" Serie="A" Folio="` + uuid + `" Fecha="2026-11-02T09:00:00" MetodoPago="` + metodo + `" Moneda="MXN" SubTotal="1000.00" Total="` + total + `" TipoDeComprobante="I">
<cfdi:Emisor Rfc="AAA010101AAA" Nombre="PROVEEDOR" RegimenFiscal="601"/><cfdi:Receptor Rfc="XAXX010101000" Nombre="EMPRESA" DomicilioFiscalReceptor="06600" RegimenFiscalReceptor="601" UsoCFDI="G03"/>
<cfdi:Conceptos><cfdi:Concepto ClaveProdServ="1" Cantidad="1" ClaveUnidad="E48" Descripcion="x" ValorUnitario="1000.00" Importe="1000.00"/></cfdi:Conceptos>
<cfdi:Impuestos><cfdi:Traslados><cfdi:Traslado Base="1000.00" Impuesto="002" TipoFactor="Tasa" TasaOCuota="0.160000" Importe="160.00"/></cfdi:Traslados></cfdi:Impuestos>
<cfdi:Complemento><tfd:TimbreFiscalDigital xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" UUID="` + uuid + `"/></cfdi:Complemento></cfdi:Comprobante>`
}

func zipOf(files map[string]string) []byte {
	var b bytes.Buffer
	w := zip.NewWriter(&b)
	for n, c := range files {
		f, _ := w.Create(n)
		f.Write([]byte(c))
	}
	w.Close()
	return b.Bytes()
}

func TestRegisterFromZip(t *testing.T) {
	z := zipOf(map[string]string{"a.xml": cfdiXML("U1", "PUE", "1160.00"), "b.xml": cfdiXML("U1", "PUE", "1160.00"), "c.xml": cfdiXML("U3", "PPD", "1160.00")})
	out, err := Build(Request{Kind: KindCFDIRegister, Sources: []Source{{Name: "nov.zip", Data: z}}, Args: map[string]any{"company_rfc": "XAXX010101000", "company_name": "Empresa SA de CV"}})
	if err != nil || len(out.Files) != 1 {
		t.Fatalf("%v", err)
	}
	if out.Data["invoices"] != 3 || out.Data["duplicates"] != 1 {
		t.Fatalf("%+v", out.Data)
	}
	f := out.Data["flags"].(map[string]any)
	if f["uuid_duplicado"] != 1 || f["ppd_sin_complemento"] != 1 {
		t.Fatalf("%+v", f)
	}
	x, err := excelize.OpenReader(bytes.NewReader(out.Files[0].Data))
	if err != nil {
		t.Fatal(err)
	}
	if got := strings.Join(x.GetSheetList(), ","); got != "Registro de facturas,Complementos de pago,Para revisar,Resumen" {
		t.Fatal(got)
	}
	// the summary total counts the duplicate once: 2 x 1160.00
	if !strings.Contains(out.Summary, "total 2320.00") {
		t.Fatalf("%s", out.Summary)
	}
	if _, err := Build(Request{Kind: KindCFDIRegister, Sources: []Source{{Name: "x.xml", Data: []byte("nada")}}}); !errors.Is(err, ErrInvalid) {
		t.Fatalf("garbage: %v", err)
	}
}

const mt940 = ":20:S1\n:25:0123\n:60F:C261031MXN1000,00\n:61:2611021102D250,50NTRFFACT-A17\n:86:Pago ACME\n:61:261103C1500,00NTRFCLI-9001\n:86:Cobro BETA\n:61:261105D99,99NCHGCOMISION\n:86:Comision\n:62F:C261105MXN2149,51\n"

const ledgerCSV = "Fecha;Concepto;Cargo;Abono;Saldo\n02/11/2026;Pago ACME FACT-A17;;250,50;\n04/11/2026;Cobro BETA CLI-9001;1.500,00;;\n10/11/2026;Cheque pendiente;;777,00;\n"

func TestReconcileBankAgainstLedger(t *testing.T) {
	out, err := Build(Request{Kind: KindReconcile, Sources: []Source{{Name: "extracto.mt940", Role: "bank", Data: []byte(mt940)}, {Name: "auxiliar.csv", Role: "ledger", Data: []byte(ledgerCSV)}},
		Args: map[string]any{"tolerance": 0.0}})
	if err != nil {
		t.Fatal(err)
	}
	// ledger "cargo" = money in, "abono" = money out: the two payments and the receipt match; the commission and the cheque do not
	if out.Data["matched"] != 2 || out.Data["parts_add_up"] != true {
		t.Fatalf("%+v %s", out.Data, out.Summary)
	}
	if out.MappingUsed["ledger"].Cols == nil || out.MappingUsed["bank"].Cols != nil {
		t.Fatalf("mapping to remember: %+v", out.MappingUsed)
	}
	if len(out.Files) != 1 || len(out.Files[0].Data) < 1000 {
		t.Fatal("no workbook")
	}
}

func TestReconcileNeedsMappingThenRemembers(t *testing.T) {
	weird := "Dia,Valor,Nota\n02/11/2026,-250.50,Pago\n"
	_, err := Build(Request{Kind: KindReconcile, Sources: []Source{{Name: "a.mt940", Role: "bank", Data: []byte(mt940)}, {Name: "raro.csv", Role: "ledger", Data: []byte(weird)}}})
	var nm *NeedsMappingError
	if !errors.As(err, &nm) || nm.Role != "ledger" || len(nm.Guess.Preview) == 0 {
		t.Fatalf("%v", err)
	}
}

func TestReconcileXLSXLedger(t *testing.T) {
	f := excelize.NewFile()
	rows := [][]any{{"Fecha", "Concepto", "Cargo", "Abono", "Saldo"}, {"02/11/2026", "Pago ACME FACT-A17", nil, 250.5, nil}, {"04/11/2026", "Cobro BETA CLI-9001", 1500.0, nil, nil}}
	for i, r := range rows {
		cell, _ := excelize.CoordinatesToCellName(1, i+1)
		f.SetSheetRow("Sheet1", cell, &r)
	}
	var buf bytes.Buffer
	f.Write(&buf)
	out, err := Build(Request{Kind: KindReconcile, Sources: []Source{{Name: "e.mt940", Role: "bank", Data: []byte(mt940)}, {Name: "aux.xlsx", Role: "ledger", Data: buf.Bytes()}}})
	if err != nil || out.Data["matched"] != 2 {
		t.Fatalf("%v %+v", err, out.Data)
	}
}

func TestPolizasFromRegister(t *testing.T) {
	args := map[string]any{"company_rfc": "XAXX010101000", "format": "contpaqi",
		"accounts": map[string]any{"expense": "5000", "vat_credit": "1180", "payable": "2010"}}
	out, err := Build(Request{Kind: KindPolizas, Sources: []Source{{Name: "a.xml", Data: []byte(cfdiXML("U1", "PUE", "1160.00"))}}, Args: args})
	if err != nil || len(out.Files) != 1 || !strings.HasSuffix(out.Files[0].Name, ".xlsx") {
		t.Fatalf("%v", err)
	}
	if out.Data["verified"] != false || out.Data["debits"] != out.Data["credits"] {
		t.Fatalf("%+v", out.Data)
	}
	// no accounts: refused with the missing names, nothing written
	delete(args, "accounts")
	if _, err := Build(Request{Kind: KindPolizas, Sources: []Source{{Name: "a.xml", Data: []byte(cfdiXML("U1", "PUE", "1160.00"))}}, Args: args}); err == nil || !strings.Contains(err.Error(), "Proveedores") {
		t.Fatalf("%v", err)
	}
	args["accounts"] = map[string]any{"expense": "5000", "vat_credit": "1180", "payable": "2010"}
	args["format"] = "nope"
	if _, err := Build(Request{Kind: KindPolizas, Sources: []Source{{Name: "a.xml", Data: []byte(cfdiXML("U1", "PUE", "1160.00"))}}, Args: args}); err == nil {
		t.Fatal("bad format accepted")
	}
}

func TestContabilidadElectronica(t *testing.T) {
	cat := `<Catalogo Version="1.3" RFC="AAA010101AAA" Mes="11" Anio="2026"><Ctas CodAgrup="100" NumCta="1" Desc="Activo" Nivel="1" Natur="D"/><Ctas CodAgrup="200" NumCta="2" Desc="Pasivo" Nivel="1" Natur="A"/></Catalogo>`
	bal := `<Balanza Version="1.3" RFC="AAA010101AAA" Mes="11" Anio="2026" TipoEnvio="N"><Ctas NumCta="1" SaldoIni="0" Debe="100.00" Haber="0" SaldoFin="100.00"/><Ctas NumCta="2" SaldoIni="0" Debe="0" Haber="90.00" SaldoFin="90.00"/></Balanza>`
	out, err := Build(Request{Kind: KindContElec, Sources: []Source{{Name: "c.xml", Role: "catalogo", Data: []byte(cat)}, {Name: "b.xml", Role: "balanza", Data: []byte(bal)}}})
	if err != nil || out.Data["ok"] != false || out.Data["verified"] != false {
		t.Fatalf("%v %+v", err, out.Data)
	}
	if out.Data["sum_debe"] != 100.0 || out.Data["sum_haber"] != 90.0 {
		t.Fatalf("%+v", out.Data)
	}
}

func TestBadRequests(t *testing.T) {
	for _, r := range []Request{{Kind: "x", Sources: []Source{{Name: "a", Data: []byte("x")}}}, {Kind: KindReconcile}, {Kind: KindReconcile, Sources: []Source{{Name: "a", Role: "bank", Data: []byte("x")}}}, {Kind: KindContElec, Sources: []Source{{Name: "a", Data: []byte("x")}}}} {
		if _, err := Build(r); !errors.Is(err, ErrInvalid) {
			t.Errorf("%+v: %v", r.Kind, err)
		}
	}
}
