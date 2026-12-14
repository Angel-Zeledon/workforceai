package drive_test

import (
	"strings"
	"testing"

	"aiworkforce/backend/internal/drive"
)

func finCFDI(uuid string) string {
	return `<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" Version="4.0" Serie="A" Folio="1" Fecha="2026-11-02T09:00:00" MetodoPago="PPD" Moneda="MXN" SubTotal="1000.00" Total="1160.00" TipoDeComprobante="I">
<cfdi:Emisor Rfc="AAA010101AAA" Nombre="PROVEEDOR" RegimenFiscal="601"/><cfdi:Receptor Rfc="XAXX010101000" Nombre="EMPRESA" DomicilioFiscalReceptor="06600" RegimenFiscalReceptor="601" UsoCFDI="G03"/>
<cfdi:Conceptos><cfdi:Concepto ClaveProdServ="1" Cantidad="1" ClaveUnidad="E48" Descripcion="x" ValorUnitario="1000.00" Importe="1000.00"/></cfdi:Conceptos>
<cfdi:Impuestos><cfdi:Traslados><cfdi:Traslado Base="1000.00" Impuesto="002" TipoFactor="Tasa" TasaOCuota="0.160000" Importe="160.00"/></cfdi:Traslados></cfdi:Impuestos>
<cfdi:Complemento><tfd:TimbreFiscalDigital xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" UUID="` + uuid + `"/></cfdi:Complemento></cfdi:Comprobante>`
}

func TestFinanceReportCFDIRegister(t *testing.T) {
	e := newAgentEnv(t)
	h := drive.Human("u")
	put := func(p string, d []byte) {
		if _, err := e.svc.Write(e.ctx, h, drive.WriteInput{Path: p, Data: d}); err != nil {
			t.Fatal(err)
		}
	}
	put("/Agents/sales/Facturas/a.xml", []byte(finCFDI("U1")))
	put("/Agents/sales/Facturas/b.xml", []byte(finCFDI("U1")))
	put("/Agents/sales/Facturas/c.xml", []byte(finCFDI("U2")))
	put("/Agents/legal/ajeno.xml", []byte(finCFDI("U9")))
	args := map[string]any{"kind": "cfdi_register", "path": "/Agents/sales/registro.xlsx", "company_rfc": "XAXX010101000",
		"sources": []any{"/Agents/sales/Facturas"}}
	if pl := e.plan("sales", drive.ActFinanceReport, args); pl.Deny != "" || pl.Approval {
		t.Fatalf("own desk is free: %+v", pl)
	}
	r := e.fs.Run(e.ctx, "sales", drive.ActFinanceReport, args, false)
	if !r.OK || r.Data["invoices"] != 3 || r.Data["duplicates"] != 1 {
		t.Fatalf("run: %+v", r)
	}
	if !strings.Contains(r.Summary, "never recompute") {
		t.Fatalf("summary: %s", r.Summary)
	}
	if _, err := e.svc.FileByPath(e.ctx, "/Agents/sales/registro.xlsx"); err != nil {
		t.Fatal(err)
	}
	// another agent's desk (another office's files) is not readable: refused, nothing written
	bad := map[string]any{"kind": "cfdi_register", "path": "/Agents/sales/registro2.xlsx", "sources": []any{"/Agents/legal/ajeno.xml"}}
	if pl := e.plan("sales", drive.ActFinanceReport, bad); pl.Deny != "not_granted" {
		t.Fatalf("foreign source: %+v", pl)
	}
	if r := e.fs.Run(e.ctx, "sales", drive.ActFinanceReport, bad, false); r.OK {
		t.Fatalf("ran with a foreign source: %+v", r)
	}
	if _, err := e.svc.FileByPath(e.ctx, "/Agents/sales/registro2.xlsx"); err == nil {
		t.Fatal("wrote a file for a refused request")
	}
	// writes outside the writable zones ask; wrong extension and unknown kind are refused
	args2 := map[string]any{"kind": "cfdi_register", "path": "/Shared/registro.xlsx", "sources": []any{"/Agents/sales/Facturas"}}
	if pl := e.plan("sales", drive.ActFinanceReport, args2); !pl.Approval {
		t.Fatalf("shared asks: %+v", pl)
	}
	args2["path"] = "/Agents/sales/registro.pdf"
	if pl := e.plan("sales", drive.ActFinanceReport, args2); pl.Deny != "unsupported_type" {
		t.Fatalf("%+v", pl)
	}
	args2["kind"] = "nope"
	if pl := e.plan("sales", drive.ActFinanceReport, args2); pl.Deny != "invalid_args" {
		t.Fatalf("%+v", pl)
	}
	if !drive.IsWriteAction(drive.ActFinanceReport) {
		t.Fatal("it writes")
	}
}

func TestFinanceReportReconcileNeedsMapping(t *testing.T) {
	e := newAgentEnv(t)
	h := drive.Human("u")
	mt := ":20:S1\n:25:0123\n:60F:C261031MXN1000,00\n:61:2611021102D250,50NTRFFACT-A17\n:86:Pago ACME\n:62F:C261102MXN749,50\n"
	for p, c := range map[string]string{"/Agents/sales/ext.txt": mt, "/Agents/sales/aux.csv": "Fecha;Concepto;Cargo;Abono\n02/11/2026;Pago ACME FACT-A17;;250,50\n", "/Agents/sales/raro.csv": "Dia,Valor,Nota\n02/11/2026,-250.50,x\n"} {
		if _, err := e.svc.Write(e.ctx, h, drive.WriteInput{Path: p, Data: []byte(c)}); err != nil {
			t.Fatal(err)
		}
	}
	ok := map[string]any{"kind": "reconcile", "path": "/Agents/sales/conciliacion.xlsx",
		"sources": []any{map[string]any{"path": "/Agents/sales/ext.txt", "role": "bank"}, map[string]any{"path": "/Agents/sales/aux.csv", "role": "ledger"}}}
	r := e.fs.Run(e.ctx, "sales", drive.ActFinanceReport, ok, false)
	if !r.OK || r.Data["matched"] != 1 || r.Data["parts_add_up"] != true {
		t.Fatalf("%+v", r)
	}
	// unknown columns: the agent is told to ask the person, then passes the mapping
	weird := map[string]any{"kind": "reconcile", "path": "/Agents/sales/c2.xlsx",
		"sources": []any{map[string]any{"path": "/Agents/sales/ext.txt", "role": "bank"}, map[string]any{"path": "/Agents/sales/raro.csv", "role": "ledger"}}}
	r = e.fs.Run(e.ctx, "sales", drive.ActFinanceReport, weird, false)
	if r.OK || r.Code != "needs_mapping" || !strings.Contains(r.Summary, "mappings.ledger") {
		t.Fatalf("%+v", r)
	}
	weird["mappings"] = map[string]any{"ledger": map[string]any{"header_row": 0.0, "cols": map[string]any{"date": 0.0, "amount": 1.0}, "decimal": "."}}
	r = e.fs.Run(e.ctx, "sales", drive.ActFinanceReport, weird, false)
	// same amount and date but no reference in the ledger file: a suggestion for a person, never an automatic match
	if !r.OK || r.Data["matched"] != 0 || r.Data["suggested"] != 1 || r.Data["pending_confirmations"] != 1 {
		t.Fatalf("%+v", r)
	}
}
