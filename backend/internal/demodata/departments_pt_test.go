package demodata

import (
	"bytes"
	"regexp"
	"strings"
	"testing"

	"github.com/xuri/excelize/v2"
)

func deptSetPT(t *testing.T, prof string) Set {
	t.Helper()
	s, err := GenerateDepartment(prof, Params{Locale: "pt"})
	if err != nil {
		t.Fatalf("pt %s: %v", prof, err)
	}
	return s
}

func fileNamedPT(t *testing.T, s Set, name string) File {
	t.Helper()
	for _, f := range s.Files {
		if f.Name == practicePrefixPT+name {
			return f
		}
	}
	t.Fatalf("no file %s in %v", name, namesOf(s))
	return File{}
}

func TestPortuguesePracticeSetsHaveAllStepsAndTheBanner(t *testing.T) {
	plain := regexp.MustCompile(`^[a-zA-Z0-9_.]+$`)
	for _, prof := range DepartmentProfessions() {
		s := deptSetPT(t, prof)
		steps, readme := map[string]bool{}, false
		for _, f := range s.Files {
			if !strings.HasPrefix(f.Name, practicePrefixPT) || !plain.MatchString(f.Name) {
				t.Errorf("%s: bad file name %q", prof, f.Name)
			}
			if len(f.Data) == 0 {
				t.Errorf("%s/%s is empty", prof, f.Name)
			}
			steps[f.Input] = true
			if f.Input == "" && f.Name == practicePrefixPT+"LEIAME.md" {
				readme = true
			}
			if strings.HasSuffix(f.Name, ".md") && !strings.Contains(string(f.Data), practiceBannerPT) {
				t.Errorf("%s/%s lacks the banner", prof, f.Name)
			}
			if strings.HasSuffix(f.Name, ".md") && strings.Contains(string(f.Data), PracticeBanner) {
				t.Errorf("%s/%s carries the Spanish banner", prof, f.Name)
			}
			if strings.HasSuffix(f.Name, ".pdf") && !bytes.HasPrefix(f.Data, []byte("%PDF")) {
				t.Errorf("%s/%s is not a PDF", prof, f.Name)
			}
			if strings.HasSuffix(f.Name, ".docx") && !bytes.HasPrefix(f.Data, []byte("PK")) {
				t.Errorf("%s/%s is not a docx", prof, f.Name)
			}
			if strings.HasSuffix(f.Name, ".csv") && len(parseCSV(t, f.Data)) < 2 {
				t.Errorf("%s/%s has no data rows", prof, f.Name)
			}
		}
		for _, k := range []string{"1", "2", "3", "4", "5"} {
			if !steps[k] {
				t.Errorf("%s: no file for step %s", prof, k)
			}
		}
		if !readme {
			t.Errorf("%s: no LEIAME.md", prof)
		}
		if es := deptSet(t, prof); len(es.Files) != len(s.Files) {
			t.Errorf("%s: pt has %d files, es has %d", prof, len(s.Files), len(es.Files))
		}
	}
}

func TestPortuguesePracticeSetsLeaveLawToTheAdvisor(t *testing.T) {
	for _, prof := range []string{"hr", "legal", "support", "operations", "marketing", "accounting"} {
		var all strings.Builder
		for _, f := range deptSetPT(t, prof).Files {
			all.Write(f.Data)
		}
		if !strings.Contains(all.String(), "confirme com seu assessor") {
			t.Errorf("%s: a country-specific rule without «confirme com seu assessor»", prof)
		}
	}
	for _, prof := range DepartmentProfessions() {
		var all strings.Builder
		for _, f := range deptSetPT(t, prof).Files {
			if strings.HasSuffix(f.Name, ".md") || strings.HasSuffix(f.Name, ".csv") {
				all.Write(f.Data)
			}
		}
		low := strings.ToLower(all.String())
		for _, v := range []string{"gmail.com", "hotmail", "outlook.com", "yahoo", "@gmail", "salesforce", "zendesk", "slack"} {
			if strings.Contains(low, v) {
				t.Errorf("pt %s mentions %q", prof, v)
			}
		}
	}
	if f := fileNamedPT(t, deptSetPT(t, "support"), "prazos_de_exemplo.md"); !strings.Contains(string(f.Data), "confirme com seu assessor") {
		t.Fatal("prazos de exemplo must send the person to their advisor")
	}
}

func TestPortugueseAccountingSetPlantsExactlyTheAnnouncedDifferences(t *testing.T) {
	s := deptSetPT(t, "accounting")
	inv := parseCSV(t, fileNamedPT(t, s, "notas_recebidas.csv").Data)
	oc := parseCSV(t, fileNamedPT(t, s, "ordens_de_compra.csv").Data)
	rec := parseCSV(t, fileNamedPT(t, s, "recebimentos.csv").Data)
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
		sub, tax, tot := hundredths(t, r[4]), hundredths(t, r[5]), hundredths(t, r[6])
		if sub+tax != tot {
			t.Fatalf("nota %s: %d + %d != %d", r[0], sub, tax, tot)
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
	bank := parseCSV(t, fileNamedPT(t, s, "extrato_bancario.csv").Data)
	ledger := parseCSV(t, fileNamedPT(t, s, "razao_bancos.csv").Data)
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
	x, err := excelize.OpenReader(bytes.NewReader(fileNamedPT(t, s, "orcamento_vs_realizado.xlsx").Data))
	if err != nil {
		t.Fatal(err)
	}
	rows, err := x.GetRows("Orçamento vs realizado")
	if err != nil || len(rows) != len(parseCSV(t, fileNamedPT(t, s, "orcamento_vs_realizado.csv").Data)) {
		t.Fatalf("%v rows=%d", err, len(rows))
	}
}

func TestPortugueseProcurementSetHasTwoPurchasesOutsideTheContract(t *testing.T) {
	s := deptSetPT(t, "procurement")
	price := map[string]int64{}
	for _, r := range parseCSV(t, fileNamedPT(t, s, "contratos_marco.csv").Data)[1:] {
		price[r[0]+"|"+r[1]] = hundredths(t, r[2])
	}
	out := 0
	for _, r := range parseCSV(t, fileNamedPT(t, s, "ordens_do_mes.csv").Data)[1:] {
		agreed, ok := price[r[1]+"|"+r[2]]
		if r[5] == "não" || !ok || hundredths(t, r[3]) > agreed {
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
