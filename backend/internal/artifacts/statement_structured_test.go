package artifacts_test

import (
	"testing"

	"aiworkforce/backend/internal/artifacts"
)

func TestParseStatementStructuredFormats(t *testing.T) {
	mt := ":20:S1\n:25:ES9121000418450200051332\n:60F:C261031EUR1000,00\n:61:2611021102D250,50NTRFFACT-A17\n:86:Pago ACME\n:61:261103C1500,00NTRFCLI-9001\n:86:Cobro BETA\n:62F:C261103EUR2249,50\n"
	p, err := artifacts.ParseStatement([]byte(mt), "es")
	if err != nil {
		t.Fatal(err)
	}
	if p.Format != "mt940" || len(p.Rows) != 3 || p.Rows[0][0] != "Fecha" {
		t.Fatalf("%+v", p)
	}
	if p.Rows[1][6] != 250.5 || p.Rows[1][7] != "" || p.Rows[2][7] != 1500.0 || p.Rows[1][3] != "Pago ACME" {
		t.Fatalf("%+v", p.Rows)
	}
	// garbage that looks like MT940 is refused with a reason, not stored
	if _, err := artifacts.ParseStatement([]byte(":20:X\n:25:Y\n:61:basura\n"), "es"); err == nil {
		t.Fatal("accepted")
	}
	// the CSV path is untouched
	c, err := artifacts.ParseStatement([]byte("fecha,importe\n2026-11-02,10.5\n"), "es")
	if err != nil || c.Format != "csv" {
		t.Fatalf("%v %+v", err, c)
	}
}
