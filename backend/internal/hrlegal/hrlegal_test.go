package hrlegal

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
)

const org = "o1"

var ctx = context.Background()

func newSvc() (*Service, *[]Notice) {
	var notes []Notice
	s := &Service{Store: NewMem(), Notify: func(_ context.Context, _ string, n Notice) { notes = append(notes, n) },
		Now: func() time.Time { return time.Date(2026, 12, 13, 10, 0, 0, 0, time.UTC) }}
	return s, &notes
}

var (
	compliance = Actor{ID: "comp", Compliance: true}
	business   = Actor{ID: "boss", Business: true}
	platform   = Actor{ID: "ti", Platform: true}
	leader     = Actor{ID: "lead", Led: map[string]bool{"hr": true}}
)

func setup(t *testing.T, s *Service) {
	t.Helper()
	_, err := s.PutSettings(ctx, org, business, Settings{LegalContacts: []string{"lawyer"}, PayrollOwners: []string{"pay1", "pay2"}, CaseOpeners: []string{"hrbp"},
		DPOs: []string{"dpo"}, Signatories: []string{"cfo"}, RequirePack: true,
		Channels: []Channel{{Country: "ES", Name: "Canal ético", URL: "https://etica.example.com", Reviewed: "2026-12-01"}, {Country: "*", Name: "Línea global", Contact: "etica@example.com"}},
		MinWages: []MinWage{{Amount: 8000, Period: "monthly", AsOf: "2026-01-01", Country: "MX", Source: "cliente"}}}, nil)
	if err != nil {
		t.Fatal(err)
	}
}

func is(err error, target error) bool { return errors.Is(err, target) }

// ---- contracts ----

const contractText = `CONTRATO DE PRESTACIÓN DE SERVICIOS celebrado entre Acme Servicios S.A. de C.V. (en adelante el Proveedor) y Globex Corp., con efectos a partir del 1 de enero de 2026.
La vigencia será de 12 meses. El contrato se renovará automáticamente por periodos iguales, salvo que alguna parte dé aviso por escrito con 60 días de anticipación.
La contraprestación será de USD 120,000.50 anuales.`

func TestExtractContractWithCitations(t *testing.T) {
	x := ExtractContract(contractText)
	if x.Start != "2026-01-01" || x.TermMonths != 12 || x.End != "2027-01-01" {
		t.Fatalf("dates: %+v", x)
	}
	if x.NoticeDays != 60 || !x.AutoRenew || x.Amount != 120000.50 || x.Currency != "USD" {
		t.Fatalf("terms: %+v", x)
	}
	if len(x.Parties) != 2 || !strings.Contains(x.Parties[0], "Acme") {
		t.Fatalf("parties: %v", x.Parties)
	}
	for _, f := range []string{"start", "term", "notice", "auto_renew", "amount", "parties"} {
		if x.Citations[f] == "" {
			t.Errorf("no citation for %s", f)
		}
	}
	if !strings.Contains(x.Citations["notice"], "60 días") {
		t.Errorf("notice citation = %q", x.Citations["notice"])
	}
	e := ExtractContract("Este documento no dice nada de fechas.")
	if e.End != "" || len(e.Missing) < 4 {
		t.Fatalf("it must not invent dates: %+v", e)
	}
	if n := ExtractContract("El contrato no se renovará automáticamente."); n.AutoRenew {
		t.Fatal("a negated auto-renewal must not be read as auto-renewal")
	}
}

func TestContractRemindersAndRenewalTask(t *testing.T) {
	s, notes := newSvc()
	setup(t, s)
	c, err := s.SaveContract(ctx, org, Actor{ID: "own", Led: map[string]bool{"legal": true}}, ContractInput{Dept: "legal", Title: "Acme", Owner: "own", End: "2027-02-10", NoticeDays: 60, AutoRenew: true, Confirm: true})
	if err != nil {
		t.Fatal(err)
	}
	if c.NoticeDeadline() != "2026-12-12" { // 2027-02-10 minus 60 days
		t.Fatalf("deadline = %s", c.NoticeDeadline())
	}
	n, err := s.Scan(ctx, org)
	if err != nil || n != 1 || len(*notes) != 1 {
		t.Fatalf("scan: %d %v %d", n, err, len(*notes))
	}
	got := (*notes)[0].To
	if len(got) != 2 || got[0] != "own" || got[1] != "lawyer" {
		t.Fatalf("owner and Legal must be told: %v", got)
	}
	if n, _ := s.Scan(ctx, org); n != 0 || len(*notes) != 1 {
		t.Fatal("the same threshold must not be sent twice")
	}
	tasks, _ := s.ListTasks(ctx, org, Actor{ID: "own"})
	if len(tasks) != 1 || tasks[0].Kind != "renewal" {
		t.Fatalf("renewal task: %+v", tasks)
	}
	// an unconfirmed contract is a guess and is not reminded
	s2, notes2 := newSvc()
	setup(t, s2)
	_, _ = s2.SaveContract(ctx, org, Actor{ID: "own", Led: map[string]bool{"legal": true}}, ContractInput{Dept: "legal", Title: "X", Owner: "own", End: "2027-01-01", NoticeDays: 30})
	if n, _ := s2.Scan(ctx, org); n != 0 || len(*notes2) != 0 {
		t.Fatal("an unconfirmed row must not trigger reminders")
	}
}

func TestContractVisibilityByDepartment(t *testing.T) {
	s, _ := newSvc()
	setup(t, s)
	_, err := s.SaveContract(ctx, org, Actor{ID: "own", Led: map[string]bool{"sales": true}}, ContractInput{Dept: "sales", Title: "Ventas", Owner: "own", End: "2027-01-01"})
	if err != nil {
		t.Fatal(err)
	}
	if l, _ := s.ListContracts(ctx, org, leader, false); len(l) != 0 {
		t.Fatal("the HR leader must not see a Sales contract")
	}
	if l, _ := s.ListContracts(ctx, org, Actor{ID: "lawyer"}, false); len(l) != 1 {
		t.Fatal("Legal sees the register")
	}
	if _, err := s.SaveContract(ctx, org, leader, ContractInput{Dept: "sales", Title: "x"}); !is(err, domain.ErrForbidden) {
		t.Fatalf("a leader of another branch cannot register in Sales: %v", err)
	}
}

// ---- payroll ----

const payCSV1 = "Empleado,Nombre,Salario bruto,Deducciones,Neto,CLABE\nE1,Ana,20000,3000,17000,002010077777777771\nE2,Beto,15000,2000,13000,002010077777777771\nE3,Cris,9000,1000,8000,012345678901234567\n"

func clabeWith(prefix17 string) string {
	w := []int{3, 7, 1}
	sum := 0
	for i := 0; i < 17; i++ {
		sum += (int(prefix17[i]-'0') * w[i%3]) % 10
	}
	return prefix17 + string(rune('0'+(10-sum%10)%10))
}

func TestPayrollPreReview(t *testing.T) {
	s, _ := newSvc()
	setup(t, s)
	good := clabeWith("00201007777777777")
	if !ValidCLABE(good) || ValidCLABE(good[:17]+"0") && good[17] != '0' {
		t.Fatal("clabe check digit")
	}
	if !ValidIBAN("ES9121000418450200051332") || ValidIBAN("ES9121000418450200051333") {
		t.Fatal("iban mod 97")
	}
	p1 := "Empleado,Nombre,Salario bruto,Deducciones,Neto,CLABE\nE1,Ana,20000,3000,17000," + good + "\nE2,Beto,15000,2000,13000," + good + "\nE3,Cris,7000,0,7000,1234\nE1,Ana,20000,3000,17000," + good + "\n"
	rev, err := s.RunPayroll(ctx, org, Actor{ID: "pay1"}, "2026-11", "MX", []PayFile{{Name: "n.csv", Data: []byte(p1)}})
	if err != nil {
		t.Fatal(err)
	}
	for _, f := range rev.Findings {
		if f.Key == "" {
			t.Errorf("finding %s has no key", f.Code)
		}
		if f.Code == "shared_account" && len(f.Args) != 2 {
			t.Errorf("shared account args %v", f.Args)
		}
	}
	if len(rev.NoteCodes) != len(rev.Notes) {
		t.Errorf("notes %v codes %v", rev.Notes, rev.NoteCodes)
	}
	codes := map[string]bool{}
	for _, f := range rev.Findings {
		codes[f.Code] = true
	}
	for _, want := range []string{"duplicate_employee", "shared_account", "no_deductions", "below_minimum", "bad_account"} {
		if !codes[want] {
			t.Errorf("missing finding %s: %+v", want, rev.Findings)
		}
	}
	// next period: E1 salary changed with no record, E2 changed bank account, E3 left
	other := clabeWith("00201007777777778")
	p2 := "Empleado,Nombre,Salario bruto,Deducciones,Neto,CLABE\nE1,Ana,26000,4000,22000," + good + "\nE2,Beto,15000,2000,13000," + other + "\n"
	rev2, err := s.RunPayroll(ctx, org, Actor{ID: "pay1"}, "2026-12", "MX", []PayFile{{Name: "n.csv", Data: []byte(p2)}})
	if err != nil {
		t.Fatal(err)
	}
	c2 := map[string]string{}
	for _, f := range rev2.Findings {
		c2[f.Code] = f.Employee
	}
	if c2["salary_change_no_record"] != "E1" || c2["bank_change"] != "E2" || c2["missing_employee"] != "E3" {
		t.Fatalf("period comparison: %v", c2)
	}
	// SoD: whoever ran the review cannot confirm a bank change; another payroll owner can
	idx := -1
	for i, f := range rev2.Findings {
		if f.Code == "bank_change" {
			idx = i
		}
	}
	if _, err := s.ResolveFinding(ctx, org, Actor{ID: "pay1"}, rev2.ID, idx, "llamé al empleado"); !is(err, domain.ErrForbidden) {
		t.Fatalf("the runner must not confirm a bank change: %v", err)
	}
	if _, err := s.ResolveFinding(ctx, org, Actor{ID: "pay2"}, rev2.ID, idx, "llamé al empleado"); err != nil {
		t.Fatalf("another payroll owner confirms: %v", err)
	}
	// a record of the salary change stops the flag
	_, _ = s.RecordSalaryChange(ctx, org, Actor{ID: "pay1"}, "e1", "2027-01", "promoción")
	rev3, _ := s.RunPayroll(ctx, org, Actor{ID: "pay1"}, "2027-01", "MX", []PayFile{{Name: "n.csv", Data: []byte(strings.Replace(p2, "26000", "28000", 1))}})
	for _, f := range rev3.Findings {
		if f.Code == "salary_change_no_record" {
			t.Fatalf("a recorded change must not be flagged: %+v", f)
		}
	}
}

func TestPayrollConfidentiality(t *testing.T) {
	s, _ := newSvc()
	setup(t, s)
	rev, err := s.RunPayroll(ctx, org, Actor{ID: "pay1"}, "2026-11", "ES", []PayFile{{Name: "n.csv", Data: []byte(payCSV1)}})
	if err != nil {
		t.Fatal(err)
	}
	for _, a := range []Actor{leader, business, compliance, platform, {ID: "lawyer"}, {ID: "dpo"}} {
		if _, err := s.RunPayroll(ctx, org, a, "2026-12", "ES", []PayFile{{Name: "n.csv", Data: []byte(payCSV1)}}); !is(err, domain.ErrNotFound) {
			t.Errorf("%s must not run payroll reviews: %v", a.ID, err)
		}
		if _, err := s.GetReview(ctx, org, a, rev.ID); !is(err, domain.ErrNotFound) {
			t.Errorf("%s must not read a payroll review: %v", a.ID, err)
		}
		if l, err := s.ListReviews(ctx, org, a); err == nil || len(l) != 0 {
			t.Errorf("%s must not list payroll reviews", a.ID)
		}
	}
	// no payroll data leaks through the generic reads of other kinds or the audit metadata
	for _, kind := range []string{KindContract, KindTask, KindEnvelope} {
		if ds, _ := s.Store.List(ctx, org, kind); len(ds) != 0 {
			t.Errorf("payroll leaked into %s", kind)
		}
	}
	var audited []map[string]any
	s.Audit = func(_ context.Context, _, _, _, _, _ string, d map[string]any) { audited = append(audited, d) }
	_, _ = s.RunPayroll(ctx, org, Actor{ID: "pay1"}, "2026-12", "ES", []PayFile{{Name: "n.csv", Data: []byte(payCSV1)}})
	b, _ := json.Marshal(audited)
	if strings.Contains(string(b), "Ana") || strings.Contains(string(b), "E1") || strings.Contains(string(b), "20000") {
		t.Fatalf("the audit entry must carry counts only: %s", b)
	}
	if !IsPrivate(KindPayrollRun) || !IsPrivate(KindPayrollSnap) || !IsPrivate(KindCase) {
		t.Fatal("payroll and cases live in the private table")
	}
}

func TestPayrollParsesCFDI(t *testing.T) {
	xml := `<?xml version="1.0"?><cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4" xmlns:nomina12="http://www.sat.gob.mx/nomina12"><cfdi:Receptor Rfc="XAXX010101000" Nombre="Ana"/><cfdi:Complemento><nomina12:Nomina TotalPercepciones="10000.00" TotalDeducciones="1500.00" TotalOtrosPagos="0"><nomina12:Receptor Curp="AAAA800101HDFXXX01" NumEmpleado="77" CuentaBancaria="002010077777777771"/></nomina12:Nomina></cfdi:Complemento></cfdi:Comprobante>`
	rows, err := ParsePayroll(PayFile{Name: "nomina.xml", Data: []byte(xml)})
	if err != nil || len(rows) != 1 || rows[0].ID != "77" || rows[0].Gross != 10000 || rows[0].Deduct != 1500 {
		t.Fatalf("%v %+v", err, rows)
	}
	if _, err := ParsePayroll(PayFile{Name: "x.xml", Data: []byte("<a/>")}); err == nil {
		t.Fatal("a non payroll XML must be refused")
	}
}

// ---- cases ----

func TestConfidentialCaseClosedCircle(t *testing.T) {
	s, _ := newSvc()
	setup(t, s)
	var held []string
	s.Hold = func(_ context.Context, _, _, person, _ string) error { held = append(held, person); return nil }
	c, err := s.OpenCase(ctx, org, Actor{ID: "hrbp"}, CaseInput{Type: CaseInvestigation, Title: "Investigación X", Reason: "Revisión interna de un incidente", Subject: "emp9", Members: []string{"lawyer"}})
	if err != nil {
		t.Fatal(err)
	}
	if !c.Hold || len(held) != 1 || held[0] != "emp9" {
		t.Fatalf("legal hold by default: %+v %v", c, held)
	}
	if _, err := s.AddNote(ctx, org, Actor{ID: "hrbp"}, c.ID, "Declaración secreta de la testigo Marta"); err != nil {
		t.Fatal(err)
	}
	outsiders := []Actor{leader, business, compliance, platform, {ID: "dpo"}, {ID: "boss2", Business: true}}
	for _, a := range outsiders {
		if _, err := s.GetCase(ctx, org, a, c.ID); !is(err, domain.ErrNotFound) {
			t.Errorf("%s reads the case: %v", a.ID, err)
		}
		if _, err := s.Notes(ctx, org, a, c.ID); !is(err, domain.ErrNotFound) {
			t.Errorf("%s reads the notes: %v", a.ID, err)
		}
		if _, err := s.ExportCase(ctx, org, a, c.ID); !is(err, domain.ErrNotFound) {
			t.Errorf("%s exports the case: %v", a.ID, err)
		}
		if _, err := s.AccessLog(ctx, org, a, c.ID); !is(err, domain.ErrNotFound) {
			t.Errorf("%s reads the log: %v", a.ID, err)
		}
		if _, err := s.AddNote(ctx, org, a, c.ID, "x"); !is(err, domain.ErrNotFound) {
			t.Errorf("%s writes in the case: %v", a.ID, err)
		}
		if l, _ := s.MyCases(ctx, org, a); len(l) != 0 {
			t.Errorf("%s sees a title in the list", a.ID)
		}
		if _, err := s.SetMember(ctx, org, a, c.ID, a.ID, true); !is(err, domain.ErrNotFound) {
			t.Errorf("%s adds itself: %v", a.ID, err)
		}
	}
	// the invited counsel reads it, but cannot read the log nor change the circle
	if _, err := s.Notes(ctx, org, Actor{ID: "lawyer"}, c.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := s.AccessLog(ctx, org, Actor{ID: "lawyer"}, c.ID); !is(err, domain.ErrForbidden) {
		t.Fatalf("only the owner reads the log: %v", err)
	}
	if _, err := s.SetMember(ctx, org, Actor{ID: "lawyer"}, c.ID, "x", true); !is(err, domain.ErrForbidden) {
		t.Fatalf("only the owner changes the circle: %v", err)
	}
	log, err := s.AccessLog(ctx, org, Actor{ID: "hrbp"}, c.ID)
	if err != nil {
		t.Fatal(err)
	}
	seen := map[string]bool{}
	for _, e := range log {
		seen[e.Who+":"+e.Action] = true
	}
	if !seen["lawyer:read_notes"] || !seen["hrbp:open"] || !seen["hrbp:add_note"] {
		t.Fatalf("every access must be logged: %v", seen)
	}
	// the export of a member carries the content and is logged; the audit trail never carries it
	var audited []string
	s.Audit = func(_ context.Context, _, _, a, _, _ string, d map[string]any) {
		b, _ := json.Marshal(d)
		audited = append(audited, a+string(b))
	}
	if _, err := s.ExportCase(ctx, org, Actor{ID: "hrbp"}, c.ID); err != nil {
		t.Fatal(err)
	}
	if strings.Contains(strings.Join(audited, "|"), "Marta") || strings.Contains(strings.Join(audited, "|"), "Investigación") {
		t.Fatalf("audit must be metadata only: %v", audited)
	}
	// only compliance releases the hold, and not before the case is closed
	if err := s.ReleaseHold(ctx, org, Actor{ID: "hrbp"}, c.ID, "ya no hace falta"); !is(err, domain.ErrForbidden) {
		t.Fatalf("owner cannot release the hold: %v", err)
	}
	if err := s.ReleaseHold(ctx, org, compliance, c.ID, "ya no hace falta"); !is(err, domain.ErrInvalid) {
		t.Fatalf("release before closing: %v", err)
	}
	_, _ = s.CloseCase(ctx, org, Actor{ID: "hrbp"}, c.ID)
	if err := s.ReleaseHold(ctx, org, compliance, c.ID, "ya no hace falta"); err != nil {
		t.Fatal(err)
	}
	// nobody outside opens one; a whistleblowing type does not exist
	if _, err := s.OpenCase(ctx, org, leader, CaseInput{Type: CaseInvestigation, Title: "t", Reason: "motivo suficiente"}); !is(err, domain.ErrForbidden) {
		t.Fatalf("a leader cannot open a case: %v", err)
	}
	if _, err := s.OpenCase(ctx, org, compliance, CaseInput{Type: "harassment", Title: "t", Reason: "motivo suficiente"}); !is(err, domain.ErrInvalid) {
		t.Fatalf("reports are the company's channel, not a case type: %v", err)
	}
}

// ---- sensitive narrative ----

func TestSensitiveNarrativeRoutesToCompanyChannel(t *testing.T) {
	s, _ := newSvc()
	setup(t, s)
	var audited []map[string]any
	s.Audit = func(_ context.Context, _, _, _, _, _ string, d map[string]any) { audited = append(audited, d) }
	for text, want := range map[string]string{
		"Mi jefe me acosa desde hace meses y no sé qué hacer":             SensHarassment,
		"Quiero denunciar un caso de soborno en compras":                  SensReport,
		"Me han diagnosticado una enfermedad y mi tratamiento dura meses": "",
		"Tengo depresión y necesito faltar":                               SensHealth,
		"Me discriminan por ser mujer":                                    SensDiscrimination,
	} {
		got := DetectSensitive(text)
		if want != "" && got != want {
			t.Errorf("%q = %q, want %q", text, got, want)
		}
	}
	for _, ok := range []string{"¿Cuántos días de vacaciones me quedan?", "Redacta la política contra el acoso para la empresa", "¿Dónde está el protocolo de acoso?", "Necesito el recibo de nómina", "Me tocó la presentación del lunes"} {
		if DetectSensitive(ok) != "" {
			t.Errorf("false positive: %q", ok)
		}
	}
	r, hit := s.RouteSensitive(ctx, org, "", "ES", "es", "Mi jefe me acosa")
	if !hit || !strings.Contains(r.Text, "https://etica.example.com") || !strings.Contains(r.Text, "no lo voy a registrar") {
		t.Fatalf("%v %+v", hit, r)
	}
	if r, _ := s.RouteSensitive(ctx, org, "", "MX", "es", "Mi jefe me acosa"); !strings.Contains(r.Text, "etica@example.com") {
		t.Fatalf("a country without its own channel uses the global one: %s", r.Text)
	}
	b, _ := json.Marshal(audited)
	if strings.Contains(string(b), "jefe") || strings.Contains(string(b), "acosa") {
		t.Fatalf("the narrative must not be audited: %s", b)
	}
	// without a configured channel the agent still does not record, and says who to ask
	s2, _ := newSvc()
	if r, hit := s2.RouteSensitive(ctx, org, "", "ES", "es", "me acosan en el trabajo"); !hit || !strings.Contains(r.Text, "no ha configurado") {
		t.Fatalf("no channel: %+v", r)
	}
	// an office that is not an HR office is left alone once the HR offices are named
	st, _ := s.Settings(ctx, org)
	st.HROffices = []string{"hr"}
	_, _ = s.PutSettings(ctx, org, business, st, nil)
	if _, hit := s.RouteSensitive(ctx, org, "sales", "ES", "es", "me acosan"); hit {
		t.Fatal("rule applies to the HR offices and the single entry")
	}
	if _, hit := s.RouteSensitive(ctx, org, "hr", "ES", "es", "me acosan"); !hit {
		t.Fatal("HR office must route")
	}
}

// ---- signing ----

type fakeSender struct {
	sent   int
	status string
}

func (f *fakeSender) Send(_ context.Context, _ Provider, _ string, _ Envelope, _ []byte, _ string) (string, error) {
	f.sent++
	return "prov-1", nil
}
func (f *fakeSender) Status(_ context.Context, _ Provider, _ string, _ Envelope) (string, []byte, []byte, error) {
	return f.status, []byte("%PDF signed"), []byte("%PDF cert"), nil
}

type fakeDocs struct{ saved map[string][]byte }

func (d *fakeDocs) Read(context.Context, string, string) ([]byte, string, error) {
	return []byte("%PDF"), "contrato.pdf", nil
}
func (d *fakeDocs) Text(context.Context, string, string) (string, error) { return contractText, nil }
func (d *fakeDocs) Save(_ context.Context, _, folder, name string, data []byte, _ string) (string, error) {
	if d.saved == nil {
		d.saved = map[string][]byte{}
	}
	p := folder + "/" + name
	d.saved[p] = data
	return p, nil
}

func TestSigningBeyondPowersIsRefused(t *testing.T) {
	s, _ := newSvc()
	setup(t, s)
	fs, docs := &fakeSender{status: EnvSigned}, &fakeDocs{}
	s.Send, s.Docs = fs, docs
	st, _ := s.Settings(ctx, org)
	st.Providers = map[string]Provider{"webhook": {BaseURL: "https://sign.example.com/hook"}}
	_, _ = s.PutSettings(ctx, org, business, st, nil)
	lawyer := Actor{ID: "lawyer"}
	if _, err := s.SavePower(ctx, org, lawyer, Power{Holder: "cfo", Name: "Dir. Finanzas", DocTypes: []string{"contract", "nda"}, MaxAmount: 50000, Currency: "usd", Deed: "Esc. 123"}); err != nil {
		t.Fatal(err)
	}
	if _, err := s.SavePower(ctx, org, leader, Power{Holder: "x", DocTypes: []string{"*"}, Unlimited: true}); !is(err, domain.ErrForbidden) {
		t.Fatalf("a leader cannot grant powers: %v", err)
	}
	in := EnvelopeInput{Dept: "legal", Title: "Contrato Acme", DocType: "contract", Amount: 120000, Currency: "USD", Provider: "webhook", File: "/Legal/acme.pdf", ArchiveTo: "/Legal/Firmados",
		Signers: []Signer{{Name: "Dir. Finanzas", Email: "cfo@example.com", Holder: "cfo", Company: true}, {Name: "Acme", Email: "a@acme.com"}}}
	if _, err := s.PrepareEnvelope(ctx, org, lawyer, in); !is(err, domain.ErrForbidden) || !strings.Contains(err.Error(), "límite") {
		t.Fatalf("amount above the power: %v", err)
	}
	in.Amount = 40000
	in.DocType = "payment"
	if _, err := s.PrepareEnvelope(ctx, org, lawyer, in); !is(err, domain.ErrForbidden) {
		t.Fatalf("document type outside the power: %v", err)
	}
	in.DocType = "contract"
	in.Signers[0].Holder, in.Signers[0].Name = "intruso", "Intruso"
	if _, err := s.PrepareEnvelope(ctx, org, lawyer, in); !is(err, domain.ErrForbidden) {
		t.Fatalf("signatory without power: %v", err)
	}
	in.Signers[0].Holder, in.Signers[0].Name = "cfo", "Dir. Finanzas"
	if _, err := s.PrepareEnvelope(ctx, org, Actor{ID: "random"}, in); !is(err, domain.ErrForbidden) {
		t.Fatalf("a random person cannot prepare: %v", err)
	}
	e, err := s.PrepareEnvelope(ctx, org, lawyer, in)
	if err != nil {
		t.Fatal(err)
	}
	if fs.sent != 0 {
		t.Fatal("preparing must send nothing")
	}
	if _, err := s.ApproveAndSend(ctx, org, lawyer, e.ID); !is(err, domain.ErrForbidden) {
		t.Fatalf("the preparer cannot approve: %v", err)
	}
	if _, err := s.ApproveAndSend(ctx, org, leader, e.ID); !is(err, domain.ErrNotFound) && !is(err, domain.ErrForbidden) {
		t.Fatalf("a leader of another department cannot approve: %v", err)
	}
	// the power expires between preparing and sending: it is checked again
	pw, _ := s.Powers(ctx, org, lawyer)
	pw[0].To = "2026-12-01"
	_, _ = s.SavePower(ctx, org, lawyer, pw[0])
	if _, err := s.ApproveAndSend(ctx, org, compliance, e.ID); !is(err, domain.ErrForbidden) || fs.sent != 0 {
		t.Fatalf("expired power at sending time: %v sent=%d", err, fs.sent)
	}
	pw[0].To = ""
	_, _ = s.SavePower(ctx, org, lawyer, pw[0])
	e, err = s.ApproveAndSend(ctx, org, compliance, e.ID)
	if err != nil || e.Status != EnvSent || fs.sent != 1 {
		t.Fatalf("send: %v %+v", err, e)
	}
	e, err = s.ApplyStatus(ctx, org, lawyer, e.ID, EnvSigned, []byte("%PDF signed"), []byte("%PDF cert"))
	if err != nil || e.Status != EnvSigned || e.SignedPath != "/Legal/Firmados/Contrato Acme (firmado).pdf" || e.CertPath == "" {
		t.Fatalf("archive: %v %+v", err, e)
	}
	if len(docs.saved) != 2 {
		t.Fatalf("signed copy and certificate both archived: %v", docs.saved)
	}
	if e.ContractID == "" {
		t.Fatal("a signed contract feeds the calendar")
	}
	cs, _ := s.ListContracts(ctx, org, lawyer, false)
	if len(cs) != 1 || cs[0].Confirmed || cs[0].NoticeDays != 60 {
		t.Fatalf("calendar row waits for confirmation: %+v", cs)
	}
}

func TestJointPowerNeedsAPair(t *testing.T) {
	s, _ := newSvc()
	setup(t, s)
	_, _ = s.SavePower(ctx, org, business, Power{Holder: "a1", Name: "A", DocTypes: []string{"*"}, Unlimited: true, Joint: true})
	_, _ = s.SavePower(ctx, org, business, Power{Holder: "a2", Name: "B", DocTypes: []string{"*"}, Unlimited: true, Joint: true})
	one := []Signer{{Name: "A", Holder: "a1", Company: true}}
	if err := s.CheckSigners(ctx, org, "contract", 10, "USD", one, s.now()); !is(err, domain.ErrForbidden) {
		t.Fatalf("joint power with one signer: %v", err)
	}
	two := append(one, Signer{Name: "B", Holder: "a2", Company: true})
	if err := s.CheckSigners(ctx, org, "contract", 10, "USD", two, s.now()); err != nil {
		t.Fatal(err)
	}
}

func TestHTTPSenderDocuSignAndWebhook(t *testing.T) {
	var gotAuth, gotSig string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		gotAuth, gotSig = r.Header.Get("Authorization"), r.Header.Get("X-Signature")
		if strings.Contains(r.URL.Path, "/envelopes") {
			_, _ = w.Write([]byte(`{"envelopeId":"ENV-9"}`))
			return
		}
		_, _ = w.Write([]byte(`{"id":"WH-1"}`))
	}))
	defer srv.Close()
	h := &HTTPSender{Client: srv.Client()}
	env := Envelope{ID: "e1", Title: "T", Signers: []Signer{{Name: "A", Email: "a@x.com", Order: 1}}}
	id, err := h.Send(ctx, Provider{Kind: "docusign", BaseURL: srv.URL, AccountID: "acc"}, "tok", env, []byte("pdf"), "t.pdf")
	if err != nil || id != "ENV-9" || gotAuth != "Bearer tok" {
		t.Fatalf("%v %q %q", err, id, gotAuth)
	}
	id, err = h.Send(ctx, Provider{Kind: "webhook", BaseURL: srv.URL + "/hook"}, "sec", env, []byte("pdf"), "t.pdf")
	if err != nil || id != "WH-1" || len(gotSig) != 64 {
		t.Fatalf("%v %q %q", err, id, gotSig)
	}
	// the real client refuses private destinations
	real := &HTTPSender{}
	if _, err := real.Send(ctx, Provider{Kind: "webhook", BaseURL: "https://127.0.0.1/hook"}, "s", env, nil, "x"); err == nil {
		t.Fatal("a private address must be refused")
	}
}

// ---- transparency pack, records, rights ----

type fakeFacts struct{ f AgentFacts }

func (ff *fakeFacts) Facts(_ context.Context, _, id string) (AgentFacts, bool, error) {
	return ff.f, id == ff.f.ID, nil
}
func (ff *fakeFacts) AllFacts(context.Context, string) ([]AgentFacts, error) {
	return []AgentFacts{ff.f}, nil
}

func TestTransparencyPackGateAndDelivery(t *testing.T) {
	s, _ := newSvc()
	setup(t, s)
	ff := &fakeFacts{f: AgentFacts{ID: "a1", Name: "Reclutadora", Role: "hr", Dept: "hr", DeptName: "RR. HH.", Purpose: "Preselecciona candidatos para vacantes.",
		Data: []string{"personal_employees", "people_decisions"}, DecidesAboutPeople: true, Autonomy: "approve_each", Providers: []string{"Proveedor del modelo configurado"}}}
	s.Facts = ff
	if !s.PackBlocks(ctx, org, "a1") {
		t.Fatal("an HR agent must wait for its pack")
	}
	p, err := s.GeneratePack(ctx, org, leader, "a1")
	if err != nil || p.Version != 1 || len(p.Sections) < 10 {
		t.Fatalf("%v %+v", err, p.Version)
	}
	txt := ""
	for _, sec := range p.Sections {
		txt += sec.Title + sec.Text + strings.Join(sec.Items, ";")
	}
	for _, want := range []string{"64.4.d", "26(7)", "firma", "Preselecciona", "revisa con tu asesor"} {
		if !strings.Contains(strings.ToLower(txt), strings.ToLower(want)) {
			t.Errorf("pack lacks %q", want)
		}
	}
	if again, _ := s.GeneratePack(ctx, org, leader, "a1"); again.ID != p.ID {
		t.Fatal("same facts, same version")
	}
	if _, err := s.GeneratePack(ctx, org, Actor{ID: "nobody"}, "a1"); !is(err, domain.ErrNotFound) {
		t.Fatalf("a stranger cannot generate: %v", err)
	}
	if !s.PackBlocks(ctx, org, "a1") {
		t.Fatal("generated is not delivered")
	}
	if _, err := s.Deliver(ctx, org, leader, "a1", "comité de empresa", "2026-12-10", "acta 14"); err != nil {
		t.Fatal(err)
	}
	if s.PackBlocks(ctx, org, "a1") {
		t.Fatal("delivered pack lifts the gate")
	}
	ff.f.Data = append(ff.f.Data, "financial") // a parameter changes
	st, _ := s.Settings(ctx, org)
	ps, _ := s.StatusOf(ctx, org, st, ff.f)
	if !ps.Delivered || !ps.Stale {
		t.Fatalf("a change after delivery is stale: %+v", ps)
	}
	if doc := PackDoc(p); len(doc.Blocks) < 10 {
		t.Fatal("document model")
	}
	// the gate is off unless the company asks for it
	st.RequirePack = false
	_, _ = s.PutSettings(ctx, org, business, st, nil)
	s2, _ := newSvc()
	s2.Facts = ff
	if s2.PackBlocks(ctx, org, "a1") {
		t.Fatal("no gate without the setting")
	}
}

func TestRecordsRightsTrainingLeaver(t *testing.T) {
	s, notes := newSvc()
	setup(t, s)
	s.Facts = &fakeFacts{f: AgentFacts{ID: "a1", Name: "Nómina", Dept: "hr", DeptName: "RR. HH.", Purpose: "Prepara la nómina.", Data: []string{"personal_employees", "financial"}, Providers: []string{"Proveedor del modelo"}}}
	if _, err := s.RefreshRecords(ctx, org, leader); !is(err, domain.ErrForbidden) {
		t.Fatal("a leader does not keep the register")
	}
	rs, err := s.RefreshRecords(ctx, org, Actor{ID: "dpo"})
	if err != nil || len(rs) != 1 || rs[0].Subjects[0] != "empleados y candidatos" {
		t.Fatalf("%v %+v", err, rs)
	}
	if _, err := s.SignRecord(ctx, org, Actor{ID: "dpo"}, "a1", ""); !is(err, domain.ErrInvalid) {
		t.Fatal("legal basis required")
	}
	if p, err := s.SignRecord(ctx, org, Actor{ID: "dpo"}, "a1", "Ejecución del contrato"); err != nil || p.SignedAt == nil {
		t.Fatal(err)
	}
	s.Facts.(*fakeFacts).f.Data = append(s.Facts.(*fakeFacts).f.Data, "confidential")
	rs, _ = s.RefreshRecords(ctx, org, Actor{ID: "dpo"})
	if rs[0].Version != 2 || rs[0].SignedAt != nil || rs[0].LegalBasis == "" {
		t.Fatalf("a changed agent needs a new signature: %+v", rs[0])
	}
	if d, err := s.DraftDPIA(ctx, org, Actor{ID: "dpo"}, "a1"); err != nil || !d.Required {
		t.Fatalf("%v %+v", err, d)
	}
	// rights
	req, err := s.FileRights(ctx, org, Actor{ID: "emp1"}, RightsRequest{Kind: "access", Subject: "someone-else", Country: "MX"})
	if err != nil || req.Subject != "emp1" || len(req.Links) != 1 || req.Links[0] != "/compliance/people/emp1/export" || req.Due != "2027-01-08" {
		t.Fatalf("a person files only for themselves: %v %+v", err, req)
	}
	if len(*notes) == 0 {
		t.Fatal("the DPO is told")
	}
	if l, _ := s.ListRights(ctx, org, Actor{ID: "emp2"}); len(l) != 0 {
		t.Fatal("others do not see it")
	}
	if _, err := s.UpdateRights(ctx, org, Actor{ID: "dpo"}, req.ID, "resolved", "Se entregó el paquete de datos.", false); !is(err, domain.ErrInvalid) {
		t.Fatal("verify identity before resolving")
	}
	if r, err := s.UpdateRights(ctx, org, Actor{ID: "dpo"}, req.ID, "resolved", "Se entregó el paquete de datos.", true); err != nil || r.Status != "resolved" {
		t.Fatal(err)
	}
	// training
	c, _ := s.SaveCourse(ctx, org, leader, Course{Name: "NOM-035", Depts: []string{"hr"}, EveryMonth: 12})
	_, _ = s.AddCert(ctx, org, Actor{ID: "emp1"}, c.ID, "", "2025-12-20", "")
	rows, _ := s.TrainingStatus(ctx, org, Actor{ID: "emp1"}, nil)
	if len(rows) != 1 || rows[0].State != "soon" {
		t.Fatalf("%+v", rows)
	}
	// leaver
	l, err := s.OpenLeaver(ctx, org, "system", "emp7", "hr", "mgr", true)
	if err != nil || !l.Items[0].Done || l.Items[3].TaskID == "" {
		t.Fatalf("%v %+v", err, l)
	}
	ts, _ := s.ListTasks(ctx, org, Actor{ID: "pay1"})
	found := false
	for _, tk := range ts {
		if strings.Contains(tk.Title, "Finiquito") {
			found = true
		}
	}
	if !found {
		t.Fatal("the settlement task goes to the payroll owner")
	}
}
