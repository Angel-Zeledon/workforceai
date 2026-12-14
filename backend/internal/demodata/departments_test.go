package demodata

import (
	"bytes"
	"math"
	"slices"
	"strconv"
	"strings"
	"testing"

	"github.com/xuri/excelize/v2"
)

func deptSet(t *testing.T, prof string) Set {
	t.Helper()
	s, err := GenerateDepartment(prof, Params{})
	if err != nil {
		t.Fatalf("%s: %v", prof, err)
	}
	return s
}

func fileNamed(t *testing.T, s Set, name string) File {
	t.Helper()
	for _, f := range s.Files {
		if f.Name == PracticePrefix+name {
			return f
		}
	}
	t.Fatalf("no file %s in %v", name, namesOf(s))
	return File{}
}

func namesOf(s Set) []string {
	var out []string
	for _, f := range s.Files {
		out = append(out, f.Name)
	}
	return out
}

// Every department with a pack has a practice set: a readme and at least one file for each of its five quick wins, all
// labeled as examples in their name and (text, documents, PDF) in their first lines.
func TestEveryDepartmentHasAPracticeSetForItsFiveSteps(t *testing.T) {
	want := []string{"accounting", "compliance_audit", "direction", "hr", "it_support", "legal", "marketing", "operations", "procurement", "quality_ehs", "sales", "support", "treasury"}
	if got := DepartmentProfessions(); !slices.Equal(got, want) {
		t.Fatalf("professions = %v", got)
	}
	for _, prof := range want {
		a, b := deptSet(t, prof), deptSet(t, prof)
		if len(a.Files) != len(b.Files) {
			t.Fatalf("%s: not deterministic", prof)
		}
		steps := map[string]bool{}
		readme := false
		for i, f := range a.Files {
			if f.Name != b.Files[i].Name || (!strings.HasSuffix(f.Name, ".pdf") && !bytes.Equal(f.Data, b.Files[i].Data)) { // a PDF carries its creation date
				t.Fatalf("%s/%s: not deterministic", prof, f.Name)
			}
			if !strings.HasPrefix(f.Name, PracticePrefix) {
				t.Fatalf("%s: %s is not marked as an example", prof, f.Name)
			}
			steps[f.Input] = true
			if f.Input == "" && strings.HasSuffix(f.Name, "LEEME.md") {
				readme = true
			}
			if strings.HasSuffix(f.Name, ".md") && !strings.Contains(string(f.Data), PracticeBanner) {
				t.Fatalf("%s/%s lacks the fictional banner", prof, f.Name)
			}
			if strings.HasSuffix(f.Name, ".csv") {
				rows := parseCSV(t, f.Data)
				if len(rows) < 2 {
					t.Fatalf("%s/%s: no data rows", prof, f.Name)
				}
			}
			if strings.HasSuffix(f.Name, ".pdf") && !bytes.HasPrefix(f.Data, []byte("%PDF")) {
				t.Fatalf("%s/%s is not a PDF", prof, f.Name)
			}
			if strings.HasSuffix(f.Name, ".docx") && !bytes.HasPrefix(f.Data, []byte("PK")) {
				t.Fatalf("%s/%s is not a docx", prof, f.Name)
			}
		}
		for _, k := range []string{"1", "2", "3", "4", "5"} {
			if !steps[k] {
				t.Errorf("%s: no file for step %s", prof, k)
			}
		}
		if !readme {
			t.Errorf("%s: no readme", prof)
		}
	}
	if _, err := GenerateDepartment("education", Params{}); err == nil {
		t.Fatal("a profession without a set must fail")
	}
}

// Nothing in a practice set looks like real data: no real domain, no vendor product, and the country-specific rules are
// always left to the advisor.
func TestPracticeSetsAreFictionalAndLeaveLawToTheAdvisor(t *testing.T) {
	for _, prof := range DepartmentProfessions() {
		var all strings.Builder
		for _, f := range deptSet(t, prof).Files {
			if strings.HasSuffix(f.Name, ".md") || strings.HasSuffix(f.Name, ".csv") {
				all.Write(f.Data)
			}
		}
		low := strings.ToLower(all.String())
		for _, v := range []string{"gmail.com", "hotmail", "outlook.com", "yahoo", "@gmail", "salesforce", "zendesk", "slack"} {
			if strings.Contains(low, v) {
				t.Errorf("%s mentions %q", prof, v)
			}
		}
	}
	for _, prof := range []string{"hr", "legal", "support", "operations", "marketing", "accounting"} {
		var all strings.Builder
		for _, f := range deptSet(t, prof).Files {
			all.Write(f.Data)
		}
		if !strings.Contains(all.String(), "confirma con tu asesor") {
			t.Errorf("%s: a country-specific rule without «confirma con tu asesor»", prof)
		}
	}
}

func hundredths(t *testing.T, s string) int64 {
	t.Helper()
	f, err := strconv.ParseFloat(strings.TrimSpace(s), 64)
	if err != nil {
		t.Fatalf("not a number %q", s)
	}
	return int64(math.Round(f * 100))
}

// The differences planted in the accounting set are exactly the announced ones, re-read from the files.
func TestAccountingSetPlantsExactlyTheAnnouncedDifferences(t *testing.T) {
	s := deptSet(t, "accounting")
	inv := parseCSV(t, fileNamed(t, s, "facturas_recibidas.csv").Data)
	oc := parseCSV(t, fileNamed(t, s, "ordenes_de_compra.csv").Data)
	rec := parseCSV(t, fileNamed(t, s, "recepciones.csv").Data)
	ocAmt, ocUnits, ocPrice := map[string]int64{}, map[string]int64{}, map[string]int64{}
	for _, r := range oc[1:] {
		ocAmt[r[0]] = hundredths(t, r[4])
		ocUnits[r[0]] = hundredths(t, r[2]) / 100
		ocPrice[r[0]] = hundredths(t, r[3])
	}
	recv := map[string]int64{}
	for _, r := range rec[1:] {
		recv[r[0]] = hundredths(t, r[1]) / 100
	}
	off, noPO, short := 0, 0, 0
	for _, r := range inv[1:] {
		sub, iva, tot := hundredths(t, r[4]), hundredths(t, r[5]), hundredths(t, r[6])
		if sub+iva != tot {
			t.Fatalf("invoice %s: %d + %d != %d", r[0], sub, iva, tot)
		}
		if r[2] == "" {
			noPO++
			continue
		}
		if sub != ocAmt[r[2]] {
			off++
		}
		if recv[r[2]] < ocUnits[r[2]] {
			short++
		}
	}
	if off != AccountingInvoicesOffPO || noPO != AccountingInvoiceWithoutPO || short != AccountingShortReceipts {
		t.Fatalf("off=%d noPO=%d short=%d", off, noPO, short)
	}
	// the bank statement runs from its opening balance, and the unmatched items are the announced ones
	bank := parseCSV(t, fileNamed(t, s, "estado_de_cuenta_banco.csv").Data)
	ledger := parseCSV(t, fileNamed(t, s, "auxiliar_bancos.csv").Data)
	bal := int64(18_500_000)
	inBank := map[string]bool{}
	for _, r := range bank[1:] {
		bal += hundredths(t, r[3])
		if hundredths(t, r[4]) != bal {
			t.Fatalf("bank balance breaks at %s", r[1])
		}
		inBank[r[1]] = true
	}
	inLedger := map[string]bool{}
	ledgerOnly := 0
	for _, r := range ledger[1:] {
		inLedger[r[1]] = true
		if !inBank[r[1]] {
			ledgerOnly++
		}
	}
	bankOnly := 0
	for ref := range inBank {
		if !inLedger[ref] {
			bankOnly++
		}
	}
	if bankOnly != AccountingBankOnly || ledgerOnly != AccountingLedgerOnly {
		t.Fatalf("bankOnly=%d ledgerOnly=%d", bankOnly, ledgerOnly)
	}
	// the budget workbook is a real xlsx and agrees with the csv
	x, err := excelize.OpenReader(bytes.NewReader(fileNamed(t, s, "presupuesto_vs_real.xlsx").Data))
	if err != nil {
		t.Fatal(err)
	}
	rows, err := x.GetRows("Presupuesto vs real")
	if err != nil || len(rows) != len(parseCSV(t, fileNamed(t, s, "presupuesto_vs_real.csv").Data)) {
		t.Fatalf("%v rows=%d", err, len(rows))
	}
}

// Two purchases of the procurement set are outside the framework contracts (another supplier, or above the agreed price).
func TestProcurementSetHasTwoPurchasesOutsideTheContract(t *testing.T) {
	s := deptSet(t, "procurement")
	contracts := parseCSV(t, fileNamed(t, s, "contratos_marco.csv").Data)
	price := map[string]int64{}
	for _, r := range contracts[1:] {
		price[r[0]+"|"+r[1]] = hundredths(t, r[2])
	}
	out := 0
	for _, r := range parseCSV(t, fileNamed(t, s, "ordenes_del_mes.csv").Data)[1:] {
		agreed, ok := price[r[1]+"|"+r[2]]
		if r[5] == "no" || !ok || hundredths(t, r[3]) > agreed {
			out++
		}
	}
	if out != ProcurementOffContract {
		t.Fatalf("out of contract = %d", out)
	}
	if n := len(filesOf(s, "1")); n != 3 {
		t.Fatalf("three quotes expected, got %d", n)
	}
}

// The sample payroll calendar and the plazos never present an invented legal deadline as a fact.
func TestSampleDeadlinesAreLabeledAsExamples(t *testing.T) {
	s := deptSet(t, "support")
	if f := fileNamed(t, s, "plazos_de_ejemplo.md"); !strings.Contains(string(f.Data), "confirma con tu asesor") {
		t.Fatal("plazos de ejemplo must send the person to their advisor")
	}
}
