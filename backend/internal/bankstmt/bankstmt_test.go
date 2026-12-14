package bankstmt

import (
	"errors"
	"fmt"
	"strings"
	"testing"
)

const mt940 = `{1:F01BANKBEBBAXXX0000000000}{2:O9400000000000BANKBEBBAXXX00000000000000000000N}{4:
:20:STMT-001
:25:ES9121000418450200051332
:28C:00001/001
:60F:C261031EUR1000,00
:61:2611021102D250,50NTRFNONREF//BANKREF1
:86:Pago proveedor ACME SA factura A-17
:61:261103C1500,00NTRFCLI-9001
:86:Cobro cliente BETA
:61:2611041104RC100,00NCHGFEE-1
:86:Devolucion de comision
:62F:C261104EUR2149,50
-}`

func TestMT940(t *testing.T) {
	sts, err := ParseStructured([]byte(mt940))
	if err != nil || len(sts) != 1 {
		t.Fatalf("%v %d", err, len(sts))
	}
	s := sts[0]
	if s.Account != "ES9121000418450200051332" || s.Currency != "EUR" || *s.Opening != 100000 || *s.Closing != 214950 || len(s.Entries) != 3 {
		t.Fatalf("%+v", s)
	}
	e := s.Entries
	// D: out; C: in; RC (reversal of a credit): out of the balance
	if e[0].Amount != -25050 || e[1].Amount != 150000 || e[2].Amount != -10000 {
		t.Fatalf("amounts %d %d %d", e[0].Amount, e[1].Amount, e[2].Amount)
	}
	// 1000.00 - 250.50 + 1500.00 - 100.00 = 2149.50
	if !s.Checked || !s.Reconciles {
		t.Fatalf("must reconcile: %+v", s.Warnings)
	}
	if e[0].Date != "2026-11-02" || e[0].Reference != "BANKREF1" || !strings.Contains(e[0].Description, "ACME") || e[1].Reference != "CLI-9001" {
		t.Fatalf("%+v", e)
	}
}

func TestMT940DoesNotReconcileIsReported(t *testing.T) {
	bad := strings.Replace(mt940, "C261104EUR2149,50", "C261104EUR2000,00", 1)
	sts, err := ParseStructured([]byte(bad))
	if err != nil || sts[0].Reconciles || !sts[0].Checked || len(sts[0].Warnings) == 0 {
		t.Fatalf("%v %+v", err, sts[0])
	}
}

func TestMT940YearEnd(t *testing.T) {
	e, ok, why := mtEntry("2612300102D10,00NTRFX", nil) // valued 30 Dec, booked 02 Jan
	if !ok || e.Date != "2027-01-02" || e.ValueDate != "2026-12-30" {
		t.Fatalf("%v %s %+v", ok, why, e)
	}
}

const camt = `<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt><Id>S1</Id>
<Acct><Id><IBAN>ES9121000418450200051332</IBAN></Id><Ccy>EUR</Ccy></Acct>
<Bal><Tp><CdOrPrtry><Cd>OPBD</Cd></CdOrPrtry></Tp><Amt Ccy="EUR">1000.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><Dt><Dt>2026-10-31</Dt></Dt></Bal>
<Bal><Tp><CdOrPrtry><Cd>CLBD</Cd></CdOrPrtry></Tp><Amt Ccy="EUR">1149.50</Amt><CdtDbtInd>CRDT</CdtDbtInd><Dt><Dt>2026-11-04</Dt></Dt></Bal>
<Ntry><Amt Ccy="EUR">250.50</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts>BOOK</Sts><BookgDt><Dt>2026-11-02</Dt></BookgDt><ValDt><Dt>2026-11-02</Dt></ValDt>
<NtryDtls><TxDtls><Refs><EndToEndId>E2E-1</EndToEndId></Refs><RltdPties><Cdtr><Nm>ACME SA</Nm></Cdtr></RltdPties><RmtInf><Ustrd>Factura A-17</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>
<Ntry><Amt Ccy="EUR">500.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><Sts>BOOK</Sts><BookgDt><Dt>2026-11-03</Dt></BookgDt>
<NtryDtls><TxDtls><RltdPties><Dbtr><Nm>BETA SL</Nm></Dbtr></RltdPties><RmtInf><Ustrd>Pago pedido 5</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>
<Ntry><Amt Ccy="EUR">100.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><RvslInd>true</RvslInd><Sts>BOOK</Sts><BookgDt><Dt>2026-11-04</Dt></BookgDt><AddtlNtryInf>Anulacion de cobro</AddtlNtryInf></Ntry>
<Ntry><Amt Ccy="EUR">9999.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><Sts>PDNG</Sts><BookgDt><Dt>2026-11-04</Dt></BookgDt></Ntry>
</Stmt></BkToCstmrStmt></Document>`

func TestCAMT053(t *testing.T) {
	sts, err := ParseStructured([]byte(camt))
	if err != nil || len(sts) != 1 {
		t.Fatalf("%v", err)
	}
	s := sts[0]
	if len(s.Entries) != 3 || s.Account != "ES9121000418450200051332" || s.Currency != "EUR" {
		t.Fatalf("%+v", s)
	}
	if s.Entries[0].Amount != -25050 || s.Entries[1].Amount != 50000 || s.Entries[2].Amount != -10000 {
		t.Fatalf("%+v", s.Entries)
	}
	if s.Entries[0].Counterparty != "ACME SA" || s.Entries[0].Reference != "E2E-1" || s.Entries[1].Counterparty != "BETA SL" || s.Entries[0].Description != "Factura A-17" {
		t.Fatalf("%+v", s.Entries)
	}
	if !s.Reconciles { // 1000 - 250.50 + 500 - 100 = 1149.50 ; the pending entry is left out and reported
		t.Fatalf("%+v", s.Warnings)
	}
	found := false
	for _, w := range s.Warnings {
		if strings.Contains(w, "PDNG") {
			found = true
		}
	}
	if !found {
		t.Fatalf("pending not reported: %v", s.Warnings)
	}
}

func TestCAMTXXE(t *testing.T) {
	evil := `<?xml version="1.0"?><!DOCTYPE Document [<!ENTITY x SYSTEM "file:///etc/passwd">]><Document><BkToCstmrStmt><Stmt><Acct><Id><IBAN>&x;</IBAN></Id></Acct></Stmt></BkToCstmrStmt></Document>`
	if _, err := ParseCAMT053([]byte(evil)); err == nil || !strings.Contains(err.Error(), "DOCTYPE") {
		t.Fatalf("XXE accepted: %v", err)
	}
	if _, err := ParseStructured([]byte(evil)); err == nil {
		t.Fatal("accepted via ParseStructured")
	}
}

// ---- Norma 43 ----

func pad(s string, n int) string {
	if len(s) > n {
		panic("too long: " + s)
	}
	return s + strings.Repeat(" ", n-len(s))
}

func num(v int64, w int) string { return fmt.Sprintf("%0*d", w, v) }

func n43Lines(opening int64, key string, closing int64) []string {
	h := "11" + "2100" + "0418" + "4502000513" + "261101" + "261130" + "2" + num(opening, 14) + "978" + "3" + pad("EMPRESA DEMO", 26) + "   "
	m1 := "22" + "    " + "0418" + "261102" + "261102" + "02" + "001" + "1" + num(25050, 14) + "0000000042" + pad("FACT-A17", 12) + pad("", 16)
	c1 := "23" + "01" + pad("PAGO PROVEEDOR ACME", 38) + pad("FACTURA A-17", 38)
	m2 := "22" + "    " + "0418" + "261103" + "261103" + "01" + "002" + "2" + num(150000, 14) + "0000000043" + pad("COBRO-9001", 12) + pad("", 16)
	f := "33" + "2100" + "0418" + "4502000513" + num(1, 5) + num(25050, 14) + num(1, 5) + num(150000, 14) + key + num(closing, 14) + "978" + "    "
	return []string{h, m1, c1, m2, f, "88" + strings.Repeat("9", 18) + num(5, 6) + strings.Repeat(" ", 54)}
}

func TestNorma43(t *testing.T) {
	lines := n43Lines(100000, "2", 224950)
	for i, l := range lines {
		if len(l) != 80 {
			t.Fatalf("test line %d has %d columns", i, len(l))
		}
	}
	sts, err := ParseStructured([]byte(strings.Join(lines, "\r\n")))
	if err != nil || len(sts) != 1 {
		t.Fatalf("%v", err)
	}
	s := sts[0]
	if len(s.Entries) != 2 || s.Entries[0].Amount != -25050 || s.Entries[1].Amount != 150000 || *s.Opening != 100000 || *s.Closing != 224950 || s.Currency != "EUR" {
		t.Fatalf("%+v", s)
	}
	if !s.Reconciles || len(s.Warnings) != 0 {
		t.Fatalf("warnings %v", s.Warnings)
	}
	if s.Entries[0].Date != "2026-11-02" || s.Entries[0].Reference != "FACT-A17" || !strings.Contains(s.Entries[0].Description, "ACME") {
		t.Fatalf("%+v", s.Entries[0])
	}
}

func TestNorma43LatinAndShortRecords(t *testing.T) {
	lines := n43Lines(100000, "2", 224950)
	lines[2] = "23" + "01" + pad("PAGO CAF\xc9 NI\xd1O", 38) + pad("", 38) // ISO-8859-1 bytes
	sts, err := ParseStructured([]byte(strings.Join(lines, "\n")))
	if err != nil || !strings.Contains(sts[0].Entries[0].Description, "CAFÉ NIÑO") {
		t.Fatalf("%v %+v", err, sts)
	}
	// a record trimmed of its trailing spaces is padded, one with 60 columns is reported
	lines[1] = strings.TrimRight(lines[1], " ")
	lines[3] = lines[3][:60]
	sts, err = ParseStructured([]byte(strings.Join(lines, "\n")))
	if err != nil {
		t.Fatal(err)
	}
	if len(sts[0].Warnings) == 0 {
		t.Fatal("short record not reported")
	}
}

func TestNorma43ControlTotalsAndSigns(t *testing.T) {
	// reversed closing key (debit instead of credit) makes the statement not reconcile and says so
	sts, err := ParseStructured([]byte(strings.Join(n43Lines(100000, "1", 224950), "\n")))
	if err != nil || sts[0].Reconciles {
		t.Fatalf("%v reconciles=%v", err, sts[0].Reconciles)
	}
}

// ---- CSV ----

const csvBBVA = "Cuenta;0123456789\nFecha;Concepto;Cargo;Abono;Saldo\n03/11/2026;Cobro cliente BETA;;1.500,00;2.500,00\n02/11/2026;Pago ACME;250,50;;1.000,00\n01/11/2026;Saldo anterior;;;\n"

func TestCSVGuessAndParse(t *testing.T) {
	rows, _ := ReadDelimited([]byte(csvBBVA))
	g, err := GuessMapping(rows)
	if err != nil || !g.Confident || g.Mapping.HeaderRow != 1 {
		t.Fatalf("%v %+v", err, g)
	}
	if g.Profile == nil || g.Profile.Verified || g.Profile.ID != "bbva_mx" {
		t.Fatalf("profile %+v", g.Profile)
	}
	g.Mapping.Decimal = "" // detect from data: 1.500,00 -> comma
	st, err := Parse(rows, g.Mapping)
	if err != nil {
		t.Fatal(err)
	}
	// file is newest first; the saldo anterior row has no amount and is left out
	if len(st.Entries) != 2 || st.Entries[0].Date != "2026-11-02" || st.Entries[0].Amount != -25050 || st.Entries[1].Amount != 150000 {
		t.Fatalf("%+v", st.Entries)
	}
	if !st.Checked || !st.Reconciles || *st.Opening != 125050 || *st.Closing != 250000 {
		t.Fatalf("balances %+v", st)
	}
	if st.Verified {
		t.Fatal("CSV profile must not be verified")
	}
}

func TestCSVReversedSignsDetectedByBalance(t *testing.T) {
	// a bank that writes outgoing money as positive in one signed column; the balance column tells the truth
	csv := "Fecha,Descripcion,Importe,Saldo\n01/11/2026,Pago A,100.00,900.00\n02/11/2026,Pago B,200.00,700.00\n03/11/2026,Cobro C,-500.00,1200.00\n"
	rows, _ := ReadDelimited([]byte(csv))
	g, err := GuessMapping(rows)
	if err != nil {
		t.Fatal(err)
	}
	st, err := Parse(rows, g.Mapping)
	if err != nil {
		t.Fatal(err)
	}
	if st.Entries[0].Amount != -10000 || st.Entries[2].Amount != 50000 {
		t.Fatalf("signs not corrected: %+v", st.Entries)
	}
	if len(st.Warnings) == 0 || !strings.Contains(st.Warnings[0], "invertido") {
		t.Fatalf("no warning: %v", st.Warnings)
	}
	if !st.Reconciles {
		t.Fatalf("%v", st.Warnings)
	}
}

func TestCSVUnknownLayoutNeedsMapping(t *testing.T) {
	rows, _ := ReadDelimited([]byte("A,B,C\n1,2,3\n4,5,6\n"))
	g, err := GuessMapping(rows)
	if !errors.Is(err, ErrNeedsMapping) || len(g.Preview) == 0 {
		t.Fatalf("%v %+v", err, g)
	}
	// the person chooses the columns once; the mapping parses the same file
	m := Mapping{Version: 1, HeaderRow: 0, Cols: map[string]int{FDate: 0, FAmount: 1}, DateOrder: "dmy", Decimal: "."}
	rows2, _ := ReadDelimited([]byte("Dia,Valor\n01/11/2026,10.50\n02/11/2026,-3.25\n"))
	st, err := Parse(rows2, m)
	if err != nil || len(st.Entries) != 2 || st.Entries[1].Amount != -325 {
		t.Fatalf("%v %+v", err, st)
	}
}

func TestParseDate(t *testing.T) {
	for in, want := range map[string]string{"2026-11-03": "2026-11-03", "03/11/2026": "2026-11-03", "3-nov-2026": "2026-11-03", "03/11/26": "2026-11-03",
		"2026-11-03T10:30:00": "2026-11-03", "03/11/2026 10:30": "2026-11-03", "46329": "2026-11-03", "20261103": "2026-11-03", "03NOV2026": ""} {
		got, ok := ParseDate(in, "dmy")
		if want == "" && ok || want != "" && (!ok || got != want) {
			t.Errorf("ParseDate(%q) = %q,%v want %q", in, got, ok, want)
		}
	}
	if _, ok := ParseDate("31/02/2026", "dmy"); ok {
		t.Error("31 Feb accepted")
	}
	if got, _ := ParseDate("11/03/2026", "mdy"); got != "2026-11-03" {
		t.Errorf("mdy %q", got)
	}
}

func TestDetectAndGarbage(t *testing.T) {
	for in, want := range map[string]string{mt940: FormatMT940, camt: FormatCAMT053, strings.Join(n43Lines(1, "2", 1), "\n"): FormatN43, "a,b\n1,2\n": ""} {
		if got := Detect([]byte(in)); got != want {
			t.Errorf("Detect = %q want %q for %.30q", got, want, in)
		}
	}
	for _, in := range []string{"", ":20:\n:61:garbage\n", "11", strings.Repeat("\x00", 100)} {
		sts, err := ParseStructured([]byte(in))
		if err == nil && len(sts) > 0 && len(sts[0].Entries) > 0 {
			t.Errorf("accepted %q", in)
		}
	}
	// a movement before any account header
	if _, err := ParseN43([]byte(n43Lines(1, "2", 1)[1])); err == nil {
		t.Error("N43 movement without header accepted")
	}
}

func TestHugeMT940IsBounded(t *testing.T) {
	var sb strings.Builder
	sb.WriteString(":20:X\n:25:A\n:60F:C261031EUR0,00\n")
	for i := 0; i < 5000; i++ {
		sb.WriteString(":61:2611021102C1,00NTRFREF\n:86:x\n")
	}
	sb.WriteString(":62F:C261104EUR5000,00\n")
	sts, err := ParseStructured([]byte(sb.String()))
	if err != nil || len(sts[0].Entries) != 5000 || !sts[0].Reconciles {
		t.Fatalf("%v", err)
	}
}
