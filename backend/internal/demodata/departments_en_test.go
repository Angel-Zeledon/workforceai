package demodata

import (
	"bytes"
	"strings"
	"testing"

	"github.com/xuri/excelize/v2"
)

func deptSetEN(t *testing.T, prof string) Set {
	t.Helper()
	s, err := GenerateDepartment(prof, Params{Locale: "en"})
	if err != nil {
		t.Fatalf("%s: %v", prof, err)
	}
	return s
}

func fileNamedEN(t *testing.T, s Set, name string) File {
	t.Helper()
	for _, f := range s.Files {
		if f.Name == practicePrefixEN+name {
			return f
		}
	}
	t.Fatalf("no file %s in %v", name, namesOf(s))
	return File{}
}

func TestEnglishPracticeSetsAreComplete(t *testing.T) {
	if PracticePrefixOf("en") != "example_" {
		t.Fatal("english prefix")
	}
	for _, prof := range DepartmentProfessions() {
		s := deptSetEN(t, prof)
		steps := map[string]bool{}
		readme := false
		for _, f := range s.Files {
			if len(f.Data) == 0 {
				t.Fatalf("%s/%s empty", prof, f.Name)
			}
			if !strings.HasPrefix(f.Name, "example_") {
				t.Fatalf("%s: %s lacks the prefix", prof, f.Name)
			}
			steps[f.Input] = true
			if f.Input == "" && f.Name == "example_README.md" {
				readme = true
				if !strings.Contains(string(f.Data), "example_") {
					t.Fatalf("%s: readme does not name the files", prof)
				}
			}
			if strings.HasSuffix(f.Name, ".md") && !strings.Contains(string(f.Data), practiceBannerEN) {
				t.Fatalf("%s/%s lacks the banner", prof, f.Name)
			}
			if strings.HasSuffix(f.Name, ".md") && strings.Contains(string(f.Data), PracticeBanner) {
				t.Fatalf("%s/%s carries the Spanish banner", prof, f.Name)
			}
			if strings.HasSuffix(f.Name, ".csv") && len(parseCSV(t, f.Data)) < 2 {
				t.Fatalf("%s/%s: no data rows", prof, f.Name)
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
		if len(s.Files) != len(deptSet(t, prof).Files) {
			t.Errorf("%s: english set has a different number of files than the Spanish one", prof)
		}
	}
}

func TestEnglishPracticeLeavesLawToTheAdvisor(t *testing.T) {
	for _, prof := range []string{"hr", "legal", "support", "operations", "marketing", "accounting"} {
		var all strings.Builder
		for _, f := range deptSetEN(t, prof).Files {
			all.Write(f.Data)
		}
		if !strings.Contains(all.String(), "confirm with your advisor") {
			t.Errorf("%s: a country-specific rule without 'confirm with your advisor'", prof)
		}
	}
	for _, prof := range DepartmentProfessions() {
		var all strings.Builder
		for _, f := range deptSetEN(t, prof).Files {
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
	if f := fileNamedEN(t, deptSetEN(t, "support"), "sample_deadlines.md"); !strings.Contains(string(f.Data), "confirm with your advisor") {
		t.Fatal("example deadlines must send the person to their advisor")
	}
}

func TestEnglishAccountingPlantsTheSameDifferences(t *testing.T) {
	s := deptSetEN(t, "accounting")
	inv := parseCSV(t, fileNamedEN(t, s, "invoices_received.csv").Data)
	oc := parseCSV(t, fileNamedEN(t, s, "purchase_orders.csv").Data)
	rec := parseCSV(t, fileNamedEN(t, s, "goods_receipts.csv").Data)
	ocAmt, ocUnits := map[string]int64{}, map[string]int64{}
	for _, r := range oc[1:] {
		ocAmt[r[0]] = hundredths(t, r[4])
		ocUnits[r[0]] = hundredths(t, r[2]) / 100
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
	bank := parseCSV(t, fileNamedEN(t, s, "bank_statement.csv").Data)
	ledger := parseCSV(t, fileNamedEN(t, s, "bank_ledger.csv").Data)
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
	x, err := excelize.OpenReader(bytes.NewReader(fileNamedEN(t, s, "budget_vs_actual.xlsx").Data))
	if err != nil {
		t.Fatal(err)
	}
	rows, err := x.GetRows("Budget vs actual")
	if err != nil || len(rows) != len(parseCSV(t, fileNamedEN(t, s, "budget_vs_actual.csv").Data)) {
		t.Fatalf("%v rows=%d", err, len(rows))
	}
}

func TestEnglishProcurementHasTwoPurchasesOutsideTheContract(t *testing.T) {
	s := deptSetEN(t, "procurement")
	price := map[string]int64{}
	for _, r := range parseCSV(t, fileNamedEN(t, s, "framework_contracts.csv").Data)[1:] {
		price[r[0]+"|"+r[1]] = hundredths(t, r[2])
	}
	out := 0
	for _, r := range parseCSV(t, fileNamedEN(t, s, "orders_of_the_month.csv").Data)[1:] {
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
