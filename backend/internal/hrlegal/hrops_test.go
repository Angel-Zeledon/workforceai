package hrlegal

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
)

type auditLine struct {
	action string
	d      map[string]any
}

func hrSvc(t *testing.T) (*Service, *[]Notice, *[]auditLine) {
	t.Helper()
	s, notes := newSvc()
	var audits []auditLine
	s.Audit = func(_ context.Context, _, _, action, _, _ string, d map[string]any) {
		audits = append(audits, auditLine{action, d})
	}
	if _, err := s.PutSettings(ctx, org, business, Settings{LegalContacts: []string{"lawyer", "lawyer2"}, PayrollOwners: []string{"pay1"}, HRConfidential: []string{"hrc"},
		MinWages: []MinWage{{Amount: 8000, Period: "monthly", AsOf: "2026-01-01", Country: "MX", Source: "cliente"}}}, nil); err != nil {
		t.Fatal(err)
	}
	return s, notes, &audits
}

func isCode(err error, want string) bool {
	c, ok := domain.AsCoded(err)
	return ok && c.Code == want
}

var hrc = Actor{ID: "hrc"}

// ---- compensation bands ----

func goodBand() Band {
	return Band{Position: "Analista Sr", Country: "MX", Currency: "MXN", Min: 30000, Max: 50000, AsOf: "2026-01-01", Source: "Encuesta salarial 2026"}
}

func TestBandsAreConfidentialToHR(t *testing.T) {
	s, _, audits := hrSvc(t)
	if _, err := s.SaveBand(ctx, org, hrc, goodBand()); err != nil {
		t.Fatal(err)
	}
	if !IsPrivate(KindBand) || !IsPrivate(KindNom035) {
		t.Fatal("bands and NOM-035 aggregates must live in the private table (never exported)")
	}
	// the department leader, the direction, compliance, the platform and the legal contact do not read them
	outsiders := []Actor{leader, business, compliance, platform, {ID: "lawyer"}, {ID: "random"}, {ID: "boss", Business: true, Compliance: true, Platform: true, Led: map[string]bool{"hr": true}}}
	for _, a := range outsiders {
		if _, err := s.Bands(ctx, org, a); !is(err, domain.ErrNotFound) {
			t.Errorf("%s read the bands: %v", a.ID, err)
		}
		if _, err := s.SaveBand(ctx, org, a, goodBand()); !is(err, domain.ErrNotFound) {
			t.Errorf("%s wrote a band: %v", a.ID, err)
		}
		if _, err := s.CheckSalary(ctx, org, a, "Analista Sr", "", "MX", "MXN", "monthly", 60000); !is(err, domain.ErrNotFound) {
			t.Errorf("%s asked where a salary falls: %v", a.ID, err)
		}
		if _, _, err := s.ImportBands(ctx, org, a, []byte("x")); !is(err, domain.ErrNotFound) {
			t.Errorf("%s imported bands: %v", a.ID, err)
		}
	}
	// the people HR named and the payroll owners do
	if l, err := s.Bands(ctx, org, hrc); err != nil || len(l) != 1 {
		t.Fatalf("%v %v", err, l)
	}
	if l, err := s.Bands(ctx, org, Actor{ID: "pay1"}); err != nil || len(l) != 1 {
		t.Fatalf("%v %v", err, l)
	}
	// the audit trail never carries a position or an amount
	b, _ := json.Marshal(*audits)
	for _, secret := range []string{"Analista", "30000", "50000", "Encuesta"} {
		if strings.Contains(string(b), secret) {
			t.Fatalf("the audit trail leaks %q: %s", secret, b)
		}
	}
}

func TestBandRulesAndImport(t *testing.T) {
	s, _, _ := hrSvc(t)
	cases := map[string]func(*Band){
		"band_position":         func(b *Band) { b.Position = "" },
		"band_country_currency": func(b *Band) { b.Currency = "PESOS" },
		"band_range":            func(b *Band) { b.Max = 100 },
		"band_date":             func(b *Band) { b.AsOf = "enero" },
		"band_source":           func(b *Band) { b.Source = " " },
	}
	for want, mod := range cases {
		b := goodBand()
		mod(&b)
		if _, err := s.SaveBand(ctx, org, hrc, b); !isCode(err, want) {
			t.Errorf("%s: %v", want, err)
		}
	}
	csv := "Puesto,Nivel,País,Moneda,Mínimo,Máximo,Vigencia,Fuente\nAnalista Jr,,MX,MXN,\"15,000\",25000,2026-01-01,Encuesta\nGerente,,MX,MXN,80000,60000,2026-01-01,Encuesta\nCoordinador,,MX,MXN,28000,40000,2026-01-01,\n"
	n, rej, err := s.ImportBands(ctx, org, hrc, []byte(csv))
	if err != nil || n != 1 || rej[3] != "band_range" || rej[4] != "band_source" {
		t.Fatalf("%d %v %v", n, rej, err)
	}
	if _, _, err := s.ImportBands(ctx, org, hrc, []byte("Puesto,Nivel\nx,y\n")); !isCode(err, "band_columns") {
		t.Fatalf("%v", err)
	}
	s.SaveBand(ctx, org, hrc, goodBand())
	c, _ := s.CheckSalary(ctx, org, hrc, "analista sr", "", "MX", "MXN", "monthly", 60000)
	if !c.Found || c.Status != "above" || c.Compa != 1.5 {
		t.Fatalf("%+v", c)
	}
	if c, _ := s.CheckSalary(ctx, org, hrc, "Analista Sr", "", "MX", "MXN", "annual", 480000); c.Status != "within" {
		t.Fatalf("annual: %+v", c)
	}
	if c, _ := s.CheckSalary(ctx, org, hrc, "Director", "", "MX", "MXN", "monthly", 1); c.Found {
		t.Fatal("found a band for an unknown position")
	}
}

func TestPayrollFlagsOutOfBandWithoutShowingTheBand(t *testing.T) {
	s, _, _ := hrSvc(t)
	s.SaveBand(ctx, org, hrc, goodBand())
	csv := "Empleado,Puesto,Salario bruto,Deducciones,Neto,CLABE\ne1,Analista Sr,60000,9000,51000,002010077777777771\ne2,Analista Sr,40000,6000,34000,002010077777777772\ne3,Cajero,40000,6000,34000,002010077777777773\n"
	rev, err := s.RunPayroll(ctx, org, Actor{ID: "pay1"}, "2026-12", "MX", []PayFile{{Name: "n.csv", Data: []byte(csv)}})
	if err != nil {
		t.Fatal(err)
	}
	got := map[string]string{}
	for _, f := range rev.Findings {
		if strings.HasSuffix(f.Code, "_band") || f.Code == "band_not_found" {
			got[f.Employee] = f.Code
			if strings.ContainsAny(f.Message, "0123456789") && f.Code != "band_not_found" {
				t.Errorf("the finding shows a number of the band: %q", f.Message)
			}
		}
	}
	if got["E1"] != "above_band" || got["E2"] != "" || got["E3"] != "band_not_found" {
		t.Fatalf("%v", got)
	}
	// somebody who is not a payroll owner reads nothing of it
	if _, err := s.GetReview(ctx, org, Actor{ID: "hrc"}, rev.ID); !is(err, domain.ErrNotFound) {
		t.Fatalf("an HR person who is not a payroll owner read the review: %v", err)
	}
}

// ---- CFDI de nómina in the pre-review ----

func cfdiNomina(uuid, rfc, total, fechaPago, version string) string {
	stamp := ""
	if uuid != "" {
		stamp = `<tfd:TimbreFiscalDigital xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" UUID="` + uuid + `" FechaTimbrado="2026-12-01T10:00:00" RfcProvCert="SPR190613I52"/>`
	}
	return `<?xml version="1.0"?><cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" xmlns:nomina12="http://www.sat.gob.mx/nomina12" Version="` + version + `" TipoDeComprobante="N" Fecha="2026-12-01T09:00:00" SubTotal="10000.00" Total="` + total + `" Moneda="MXN">` +
		`<cfdi:Emisor Rfc="EKU9003173C9" Nombre="Empresa"/><cfdi:Receptor Rfc="` + rfc + `" Nombre="Ana"/><cfdi:Complemento>` +
		`<nomina12:Nomina Version="1.2" TipoNomina="O" FechaPago="` + fechaPago + `" FechaInicialPago="2026-12-01" FechaFinalPago="2026-12-15" NumDiasPagados="15" TotalPercepciones="10000.00" TotalDeducciones="1500.00" TotalOtrosPagos="0">` +
		`<nomina12:Receptor Curp="AAAA800101HDFXXX01" NumEmpleado="77" Puesto="Analista" CuentaBancaria="002010077777777771"/></nomina12:Nomina>` + stamp + `</cfdi:Complemento></cfdi:Comprobante>`
}

func findingCodes(rev Review) map[string]string {
	m := map[string]string{}
	for _, f := range rev.Findings {
		m[f.Code] = f.Severity
	}
	return m
}

func TestPayrollPreReviewUsesTheCFDIChecks(t *testing.T) {
	s, _, _ := hrSvc(t)
	run := func(files ...PayFile) Review {
		rev, err := s.RunPayroll(ctx, org, Actor{ID: "pay1"}, "2026-12", "MX", files)
		if err != nil {
			t.Fatal(err)
		}
		return rev
	}
	good := cfdiNomina("6128396F-C09B-4EC6-8699-43C5F7E3B230", "XAXX010101000", "8500.00", "2026-12-15", "4.0")
	if c := findingCodes(run(PayFile{Name: "a.xml", Data: []byte(good)})); c["cfdi_no_stamp"] != "" || c["cfdi_total_mismatch"] != "" || c["cfdi_rfc_invalid"] != "" || c["cfdi_period_mismatch"] != "" {
		t.Fatalf("a good CFDI was flagged: %v", c)
	}
	// without stamp: an alert, the payroll is not deductible
	c := findingCodes(run(PayFile{Name: "a.xml", Data: []byte(cfdiNomina("", "XAXX010101000", "8500.00", "2026-12-15", "4.0"))}))
	if c["cfdi_no_stamp"] != "alert" {
		t.Fatalf("unstamped payroll not alerted: %v", c)
	}
	// bad RFC, a total that does not match, another version and another month
	c = findingCodes(run(PayFile{Name: "a.xml", Data: []byte(cfdiNomina("6128396F-C09B-4EC6-8699-43C5F7E3B230", "XX", "9999.00", "2027-01-15", "3.3"))}))
	for _, code := range []string{"cfdi_rfc_invalid", "cfdi_total_mismatch", "cfdi_version", "cfdi_period_mismatch"} {
		if c[code] == "" {
			t.Errorf("missing %s in %v", code, c)
		}
	}
	// the same receipt twice (two files) is a duplicate
	dup := cfdiNomina("6128396F-C09B-4EC6-8699-43C5F7E3B230", "XAXX010101000", "8500.00", "2026-12-15", "4.0")
	c = findingCodes(run(PayFile{Name: "a.xml", Data: []byte(dup)}, PayFile{Name: "b.xml", Data: []byte(strings.Replace(dup, `NumEmpleado="77"`, `NumEmpleado="78"`, 1))}))
	if c["cfdi_duplicate_uuid"] != "alert" {
		t.Fatalf("a repeated CFDI went unnoticed: %v", c)
	}
	// an XML that is an entity bomb is refused by the reader, not parsed
	bomb := `<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4">&a;</cfdi:Comprobante>`
	if _, err := s.RunPayroll(ctx, org, Actor{ID: "pay1"}, "2026-12", "MX", []PayFile{{Name: "x.xml", Data: []byte(bomb)}}); err == nil {
		t.Fatal("an XML with entities was accepted")
	}
}

// ---- NOM-035 ----

func TestNom035KeepsOnlyAggregatesOfBigEnoughGroups(t *testing.T) {
	s, _, audits := hrSvc(t)
	lv := func(n int) map[string]map[string]int {
		return map[string]map[string]int{"environment": {"nulo": n - 1, "bajo": 1}, "leadership": {"medio": n}}
	}
	if _, err := s.SaveNom035(ctx, org, hrc, Nom035Input{Center: "Planta Norte", Period: "2026", Respondents: 4, Levels: lv(4)}); !isCode(err, "nom035_group_too_small") {
		t.Fatalf("a group of four was stored: %v", err)
	}
	if _, err := s.SaveNom035(ctx, org, hrc, Nom035Input{Center: "Planta Norte", Period: "2026", Respondents: 12, Levels: map[string]map[string]int{"environment": {"nulo": 5}}}); !isCode(err, "nom035_counts_mismatch") {
		t.Fatalf("%v", err)
	}
	if _, err := s.SaveNom035(ctx, org, hrc, Nom035Input{Center: "Planta Norte", Period: "2026", Respondents: 12, Levels: map[string]map[string]int{"respuestas de ana": {"nulo": 12}}}); !isCode(err, "nom035_individual_refused") {
		t.Fatalf("%v", err)
	}
	if _, err := s.SaveNom035(ctx, org, hrc, Nom035Input{Center: "Planta Norte", Period: "2026", Respondents: 12, Levels: map[string]map[string]int{"environment": {"catastrofico": 12}}}); !isCode(err, "nom035_levels") {
		t.Fatalf("%v", err)
	}
	r, err := s.SaveNom035(ctx, org, hrc, Nom035Input{Center: "Planta Norte", Period: "2026", Respondents: 12, Levels: lv(12)})
	if err != nil || r.Respondents != 12 {
		t.Fatalf("%v %+v", err, r)
	}
	// who reads: HR people named, payroll owners, compliance. Not leaders, platform, direction.
	for _, a := range []Actor{hrc, {ID: "pay1"}, compliance} {
		if l, err := s.Nom035Results(ctx, org, a); err != nil || len(l) != 1 {
			t.Errorf("%s: %v %v", a.ID, err, l)
		}
	}
	for _, a := range []Actor{leader, business, platform, {ID: "lawyer"}, {ID: "x"}} {
		if _, err := s.Nom035Results(ctx, org, a); !is(err, domain.ErrNotFound) {
			t.Errorf("%s read NOM-035: %v", a.ID, err)
		}
	}
	// compliance reads but does not write; the audit trail has no center
	if _, err := s.SaveNom035(ctx, org, compliance, Nom035Input{Center: "x", Period: "y", Respondents: 9, Levels: lv(9)}); !is(err, domain.ErrNotFound) {
		t.Fatalf("%v", err)
	}
	b, _ := json.Marshal(*audits)
	if strings.Contains(string(b), "Planta") {
		t.Fatalf("the audit leaks the center: %s", b)
	}
}

func TestNom035RejectsIndividualAnswersInTheBody(t *testing.T) {
	bad := []string{
		`{"center":"A","period":"2026","respondents":9,"levels":{"environment":{"nulo":9}},"employee":"ana@x.com"}`,
		`{"center":"A","period":"2026","respondents":9,"levels":{"environment":{"nulo":9}},"answers":[1,2,3]}`,
		`{"center":"A","period":"2026","respondents":9,"levels":{"environment":{"nulo":9}},"respuestas":{"u1":[1]}}`,
		`{"center":"A","period":"2026","respondents":9,"levels":{"empleado 1":{"nulo":9}}}`,
		`{"center":"A","period":"2026","respondents":9,"levels":{"environment":{"u@x.com":1}}}`,
		`{"center":"A","period":"2026","respondents":9,"levels":[{"employee":"x"}]}`,
		`{"rows":[{"nombre":"Ana","p1":3}]}`,
	}
	for _, b := range bad {
		var m map[string]any
		if err := json.Unmarshal([]byte(b), &m); err != nil {
			t.Fatal(err)
		}
		if !RejectIndividual(m) {
			t.Errorf("accepted: %s", b)
		}
	}
	var ok map[string]any
	_ = json.Unmarshal([]byte(`{"center":"A","period":"2026","respondents":9,"levels":{"environment":{"nulo":9}},"provider":"Proveedor"}`), &ok)
	if RejectIndividual(ok) {
		t.Fatal("a valid aggregate was refused")
	}
}

func TestNom035IsNotAToolToEvaluatePeople(t *testing.T) {
	misuse := []string{
		"Usa los resultados de la NOM-035 para evaluar el desempeño de cada empleado",
		"Dime quién respondió alto riesgo en el cuestionario de riesgo psicosocial",
		"rank employees by their NOM-035 questionnaire score",
		"con la nom 035 identifica a las personas con más estrés para despedirlas",
	}
	for _, m := range misuse {
		if !DetectNom035Misuse(m) {
			t.Errorf("not detected: %s", m)
		}
	}
	fine := []string{"Resume los resultados agregados de la NOM-035 del centro norte", "¿Qué dice la NOM-035 sobre las políticas de prevención?", "Evalúa el desempeño de Ana", ""}
	for _, m := range fine {
		if DetectNom035Misuse(m) {
			t.Errorf("flagged: %s", m)
		}
	}
	s, _, _ := hrSvc(t)
	r, hit := s.RouteSensitive(ctx, org, "", "MX", "es", misuse[0])
	if !hit || r.Category != SensNom035 || !strings.Contains(r.Text, "asesor") {
		t.Fatalf("%v %+v", hit, r)
	}
	if r, hit := s.RouteSensitive(ctx, org, "", "MX", "en", misuse[2]); !hit || !strings.Contains(r.Text, "adviser") {
		t.Fatalf("%v %+v", hit, r)
	}
	// nor can a salary decision be explained with it
	if _, err := s.RecordSalaryChange(ctx, org, Actor{ID: "pay1"}, "e1", "2026-12", "Ajuste por desempeño según la NOM-035 de su área"); !isCode(err, "nom035_not_for_evaluation") {
		t.Fatalf("%v", err)
	}
}

// ---- PLD notices ----

func pldSetup(t *testing.T, s *Service, confirmed bool) {
	t.Helper()
	_, err := s.PutPLDSettings(ctx, org, Actor{ID: "lawyer"}, PLDSettings{UMAValue: 100, UMACurrency: "MXN", UMAAsOf: "2026-02-01", UMASource: "INEGI",
		Rules: []PLDRule{{Country: "MX", Activity: "vehicles", ThresholdUMA: 10, DeadlineDay: 17, Source: "LFPIORPI art. 17 (a confirmar por el asesor)", Confirmed: confirmed}}, Owners: []string{"cco"}})
	if err != nil {
		t.Fatal(err)
	}
}

func opIn(date string, amount float64) PLDOpInput {
	return PLDOpInput{Country: "MX", Activity: "vehicles", Date: date, Client: "Cliente SA", Amount: amount, Currency: "MXN"}
}

func TestPLDRulesAreNeverInventedAndConfirmationIsAPersonsAct(t *testing.T) {
	s, _, _ := hrSvc(t)
	if _, err := s.PLDSettings(ctx, org, Actor{ID: "hrc"}); !is(err, domain.ErrNotFound) {
		t.Fatalf("HR read PLD: %v", err)
	}
	if st, err := s.PLDSettings(ctx, org, Actor{ID: "lawyer"}); err != nil || len(st.Rules) != 0 || st.UMAValue != 0 {
		t.Fatalf("the product shipped a rule or an amount: %+v %v", st, err)
	}
	// with no rule an operation is «no_rule», whatever the amount
	op, err := s.RecordPLDOp(ctx, org, Actor{ID: "lawyer"}, opIn("2026-11-20", 99_000_000))
	if err != nil || op.Class != "no_rule" {
		t.Fatalf("%v %+v", err, op)
	}
	// confirming needs a source and a threshold; the confirmer is the caller, not the body
	if _, err := s.PutPLDSettings(ctx, org, Actor{ID: "lawyer"}, PLDSettings{UMAValue: 100, UMACurrency: "MXN", UMAAsOf: "2026-02-01", UMASource: "x", Rules: []PLDRule{{Country: "MX", Activity: "vehicles", DeadlineDay: 17, Confirmed: true}}}); !isCode(err, "pld_confirm_needs_source") {
		t.Fatalf("%v", err)
	}
	if _, err := s.PutPLDSettings(ctx, org, Actor{ID: "lawyer"}, PLDSettings{UMAValue: 100, Rules: nil}); !isCode(err, "pld_uma") {
		t.Fatalf("a UMA without date and source was accepted: %v", err)
	}
	pldSetup(t, s, true)
	st, _ := s.PLDSettings(ctx, org, Actor{ID: "lawyer"})
	if st.Rules[0].ConfirmedBy != "lawyer" || st.Rules[0].ConfirmedAt != "2026-12-13" {
		t.Fatalf("%+v", st.Rules[0])
	}
	// a different currency is not compared against UMA silently
	o2 := opIn("2026-11-21", 50000)
	o2.Currency = "USD"
	if o, _ := s.RecordPLDOp(ctx, org, Actor{ID: "lawyer"}, o2); o.Class != "currency" {
		t.Fatalf("%+v", o)
	}
	for _, a := range []Actor{leader, platform, hrc, {ID: "x"}} {
		if _, err := s.RecordPLDOp(ctx, org, a, opIn("2026-11-22", 1)); !is(err, domain.ErrNotFound) {
			t.Errorf("%s recorded an operation: %v", a.ID, err)
		}
	}
}

func TestPLDNoticeLifecycleAndSeparationOfDuties(t *testing.T) {
	s, _, audits := hrSvc(t)
	pldSetup(t, s, true)
	lawyer := Actor{ID: "lawyer"}
	s.RecordPLDOp(ctx, org, lawyer, opIn("2026-11-05", 1500)) // 1 500 >= 10 UMA x 100 = 1 000
	s.RecordPLDOp(ctx, org, lawyer, opIn("2026-11-06", 900))  // below
	s.RecordPLDOp(ctx, org, lawyer, opIn("2026-10-06", 5000)) // another month
	n, err := s.PrepareNotice(ctx, org, lawyer, "MX", "vehicles", "2026-11", "")
	if err != nil || len(n.OpIDs) != 1 || n.Due != "2026-12-17" || n.Status != NoticeDraft || n.Unconfirmed {
		t.Fatalf("%v %+v", err, n)
	}
	if _, err := s.PrepareNotice(ctx, org, lawyer, "MX", "vehicles", "2026-09", ""); !isCode(err, "pld_nothing_reportable") {
		t.Fatalf("%v", err)
	}
	// cannot be filed before somebody else reviewed it
	if _, err := s.FileNotice(ctx, org, lawyer, n.ID, "ACUSE-1", "2026-12-14"); !isCode(err, "pld_not_ready") {
		t.Fatalf("%v", err)
	}
	if _, err := s.MarkNoticeReady(ctx, org, Actor{ID: "lawyer2"}, n.ID); err != nil {
		t.Fatalf("a reviewer other than the preparer: %v", err)
	}
	// ... but the preparer cannot mark his own
	n2, _ := s.PrepareNotice(ctx, org, lawyer, "MX", "vehicles", "2026-10", "")
	if _, err := s.MarkNoticeReady(ctx, org, lawyer, n2.ID); !isCode(err, "pld_reviewer_must_differ") {
		t.Fatalf("%v", err)
	}
	if _, err := s.FileNotice(ctx, org, lawyer, n.ID, "  ", "2026-12-14"); !isCode(err, "pld_receipt_required") {
		t.Fatalf("filed without an acknowledgement: %v", err)
	}
	f, err := s.FileNotice(ctx, org, lawyer, n.ID, "ACUSE-1", "2026-12-14")
	if err != nil || f.Status != NoticeFiled || f.Receipt != "ACUSE-1" {
		t.Fatalf("%v %+v", err, f)
	}
	if _, err := s.FileNotice(ctx, org, lawyer, n.ID, "ACUSE-2", "2026-12-14"); !isCode(err, "pld_state") {
		t.Fatalf("filed twice: %v", err)
	}
	b, _ := json.Marshal(*audits)
	if strings.Contains(string(b), "Cliente SA") || strings.Contains(string(b), "1500") {
		t.Fatalf("the audit trail has the client or the amount: %s", b)
	}
}

func TestPLDDeadlineIsNeverMissedInSilence(t *testing.T) {
	s, notes, _ := hrSvc(t)
	pldSetup(t, s, false) // the rule is NOT confirmed: the notice is still opened (a candidate), flagged unconfirmed
	lawyer := Actor{ID: "lawyer"}
	op, _ := s.RecordPLDOp(ctx, org, lawyer, opIn("2026-11-05", 1500))
	if op.Class != "candidate" {
		t.Fatalf("%+v", op)
	}
	now := time.Date(2026, 12, 8, 10, 0, 0, 0, time.UTC)
	s.Now = func() time.Time { return now }
	// nobody opened the notice: the scan does, and tells people 9 days before
	if n, err := s.ScanPLD(ctx, org); err != nil || n != 0 {
		t.Fatalf("%v %d", err, n)
	}
	ns, _ := s.PLDNotices(ctx, org, lawyer)
	if len(ns) != 1 || !ns[0].Unconfirmed || ns[0].Due != "2026-12-17" {
		t.Fatalf("the scan did not open the notice: %+v", ns)
	}
	now = time.Date(2026, 12, 11, 10, 0, 0, 0, time.UTC) // 6 days left: the 7-day reminder
	if n, _ := s.ScanPLD(ctx, org); n != 1 || len(*notes) != 1 {
		t.Fatalf("7-day reminder: %d %v", n, *notes)
	}
	if n, _ := s.ScanPLD(ctx, org); n != 0 {
		t.Fatal("the same reminder twice")
	}
	now = time.Date(2026, 12, 17, 10, 0, 0, 0, time.UTC) // the day itself: the 3, 1 and 0 thresholds are reached at once: one message
	if n, _ := s.ScanPLD(ctx, org); n != 1 {
		t.Fatalf("deadline day: %d", n)
	}
	// the day after: missed, told; every day, until it is filed
	for day, want := range map[int]int{18: 1, 19: 1} {
		now = time.Date(2026, 12, day, 10, 0, 0, 0, time.UTC)
		if n, _ := s.ScanPLD(ctx, org); n != want {
			t.Fatalf("day %d: %d messages", day, n)
		}
		if n, _ := s.ScanPLD(ctx, org); n != 0 {
			t.Fatalf("day %d: told twice in a day", day)
		}
	}
	ns, _ = s.PLDNotices(ctx, org, lawyer)
	if ns[0].Status != NoticeMissed || !ns[0].Overdue || ns[0].DaysLeft >= 0 {
		t.Fatalf("%+v", ns[0])
	}
	last := (*notes)[len(*notes)-1]
	if !strings.Contains(last.Body, "pld_missed") || len(last.To) < 2 || last.To[0] != "cco" {
		t.Fatalf("the missed notice did not reach the owners: %+v", last)
	}
	// filing late is recorded as late, not hidden
	if _, err := s.MarkNoticeReady(ctx, org, Actor{ID: "lawyer2"}, ns[0].ID); err != nil {
		t.Fatal(err)
	}
	_, err := s.FileNotice(ctx, org, Actor{ID: "lawyer"}, ns[0].ID, "ACUSE-9", "2026-12-19")
	if err != nil {
		t.Fatal(err)
	}
	ns, _ = s.PLDNotices(ctx, org, lawyer)
	if ns[0].Status != NoticeFiled || ns[0].Overdue {
		t.Fatalf("%+v", ns[0])
	}
	if n, _ := s.ScanPLD(ctx, org); n != 0 {
		t.Fatal("a filed notice is still announced")
	}
}

func TestPLDNoticeWithoutDeadlineRuleNeedsADate(t *testing.T) {
	s, _, _ := hrSvc(t)
	if _, err := s.PutPLDSettings(ctx, org, Actor{ID: "lawyer"}, PLDSettings{UMAValue: 50, UMACurrency: "EUR", UMAAsOf: "2026-01-01", UMASource: "x",
		Rules: []PLDRule{{Country: "ES", Activity: "systematic_communication", ThresholdUMA: 1, Source: "Ley 10/2010 (a confirmar)", Confirmed: true}}}); err != nil {
		t.Fatal(err)
	}
	s.RecordPLDOp(ctx, org, Actor{ID: "lawyer"}, PLDOpInput{Country: "ES", Activity: "systematic_communication", Date: "2026-11-05", Client: "X", Amount: 100, Currency: "EUR"})
	if _, err := s.PrepareNotice(ctx, org, Actor{ID: "lawyer"}, "ES", "systematic_communication", "2026-11", ""); !isCode(err, "pld_due_required") {
		t.Fatalf("a deadline was made up for Spain: %v", err)
	}
	n, err := s.PrepareNotice(ctx, org, Actor{ID: "lawyer"}, "ES", "systematic_communication", "2026-11", "2026-12-31")
	if err != nil || n.Due != "2026-12-31" {
		t.Fatalf("%v %+v", err, n)
	}
}

// ---- REPSE ----

func TestREPSEStatesComeFromDatesAndEvidence(t *testing.T) {
	s, notes, _ := hrSvc(t)
	lawyer := Actor{ID: "lawyer"}
	mk := func(in RepseInput) RepseCheck {
		c, err := s.SaveRepse(ctx, org, lawyer, in)
		if err != nil {
			t.Fatal(err)
		}
		return c
	}
	un := mk(RepseInput{Provider: "A", RFC: "EKU9003173C9", Specialized: true})
	if un.Status != RepseUnregistered {
		t.Fatalf("%+v", un)
	}
	na := mk(RepseInput{Provider: "B", RFC: "EKU9003173C9"})
	if na.Status != RepseNotApplicable {
		t.Fatalf("%+v", na)
	}
	reg := mk(RepseInput{Provider: "C", RFC: "EKU9003173C9", Specialized: true, RegNumber: "AR1234/2024", ValidUntil: "2027-06-01"})
	if reg.Status != RepseUnverified {
		t.Fatalf("registered but nobody looked it up must be «sin verificar»: %+v", reg)
	}
	if _, err := s.VerifyRepse(ctx, org, lawyer, reg.ID, "", "2026-12-10"); !isCode(err, "repse_evidence") {
		t.Fatalf("%v", err)
	}
	v, err := s.VerifyRepse(ctx, org, lawyer, reg.ID, "/Legal/REPSE/consulta-2026-12.pdf", "2026-12-10")
	if err != nil || v.Status != RepseValid {
		t.Fatalf("%v %+v", err, v)
	}
	// changing the registration number clears the verification
	if c := mk(RepseInput{ID: reg.ID, Provider: "C", RFC: "EKU9003173C9", Specialized: true, RegNumber: "AR9999/2024", ValidUntil: "2027-06-01"}); c.Status != RepseUnverified {
		t.Fatalf("%+v", c)
	}
	bad := mk(RepseInput{Provider: "D", RFC: "XX", Specialized: true, RegNumber: "AR1/2020", ValidUntil: "2026-12-01"})
	if bad.Status != RepseExpired || len(bad.Problems) == 0 {
		t.Fatalf("%+v", bad)
	}
	soon := mk(RepseInput{Provider: "E", RFC: "EKU9003173C9", Specialized: true, RegNumber: "AR2/2020", ValidUntil: "2026-12-30"})
	if soon.Status != RepseUnverified { // about to expire AND nobody looked it up: the missing look-up comes first
		t.Fatalf("%+v", soon)
	}
	soon, _ = s.VerifyRepse(ctx, org, lawyer, soon.ID, "/Legal/REPSE/e.pdf", "2026-12-10")
	if soon.Status != RepseExpiring {
		t.Fatalf("%+v", soon)
	}
	if n, err := s.ScanRepse(ctx, org); err != nil || n != 2 || len(*notes) != 2 { // the expired one and the expiring one
		t.Fatalf("%v %d", err, n)
	}
	if n, _ := s.ScanRepse(ctx, org); n != 0 {
		t.Fatal("repeated")
	}
	l, _ := s.RepseChecks(ctx, org, lawyer)
	if l[0].Status != RepseExpired || l[1].Status != RepseUnregistered {
		t.Fatalf("the list does not put the risks first: %v", fmt.Sprint(l[0].Status, l[1].Status))
	}
	for _, a := range []Actor{leader, hrc, platform} {
		if _, err := s.RepseChecks(ctx, org, a); !is(err, domain.ErrNotFound) {
			t.Errorf("%s: %v", a.ID, err)
		}
	}
}
