package application_test

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/finrules"
	"aiworkforce/backend/internal/roles"
)

// finHarness runs plans whose agents ask for the tool requests registered by task title.
type finHarness struct {
	*harness
	sod *application.SoD
	pub *capture
	mu  sync.Mutex
	req map[string][]application.ToolRequest
	out map[string]string
}

func newFin(t *testing.T) *finHarness {
	t.Helper()
	f := &finHarness{pub: &capture{}, req: map[string][]application.ToolRequest{}, out: map[string]string{}}
	rt := &fakeRuntime{runTask: func(in application.RunTaskRequest) (application.RunTaskResponse, error) {
		f.mu.Lock()
		defer f.mu.Unlock()
		res := okResult("hecho: " + in.Task.Title)
		if s, ok := f.out[in.Task.Title]; ok {
			res.Output.Summary = s
		}
		res.ToolRequests = f.req[in.Task.Title]
		return res, nil
	}}
	f.harness = newHarness(t, rt, nil)
	rec := &application.Recorder{OrgID: domain.DemoOrgID, Store: f.store, Pub: f.pub, Log: slog.New(slog.NewTextHandler(io.Discard, nil))}
	f.sod = &application.SoD{Store: f.store, Rec: rec, OrgID: domain.DemoOrgID}
	f.orch.SetSoD(f.sod)
	return f
}

// run submits one task of `agent` that asks for reqs, as `who`, and waits until it settled (done, blocked or waiting).
func (f *finHarness) run(who, agent, title string, reqs ...application.ToolRequest) (string, domain.Task) {
	f.t.Helper()
	f.mu.Lock()
	f.req[title] = reqs
	f.mu.Unlock()
	id, err := f.orch.SubmitPlan(application.WithActor(context.Background(), who), "trabajo",
		application.PlanResponse{Tasks: []application.PlannedTask{{Key: "a", Title: title, Description: title, AgentID: agent}}})
	if err != nil {
		f.t.Fatal(err)
	}
	return id, f.settle(id, title)
}

func (f *finHarness) settle(id, title string) domain.Task {
	f.t.Helper()
	var task domain.Task
	f.waitFor("task "+title+" to settle", func() bool {
		task = f.tasks(id)[title]
		return task.Status == domain.TaskDone || task.Status == domain.TaskBlocked || task.Status == domain.TaskFailed || task.Status == domain.TaskAwaitingApproval
	})
	return task
}

func (f *finHarness) auditCount(action, rule string) int {
	n := 0
	for _, a := range f.store.Audit() {
		if a.Action != action {
			continue
		}
		if rule == "" {
			n++
		} else if d, _ := a.Details.(map[string]any); d != nil {
			if r, _ := d["rule_id"].(string); r == rule {
				n++
			}
		}
	}
	return n
}

func tool(t, a string, args map[string]any) application.ToolRequest {
	return application.ToolRequest{Tool: t, Action: a, Risk: "low", Args: args}
}

var bg = context.Background()

func day(offset int) time.Time {
	n := time.Now().UTC()
	return time.Date(n.Year(), n.Month(), n.Day(), 0, 0, 0, 0, time.UTC).AddDate(0, 0, offset)
}

// ---- collections ----

// A disputed invoice gets no collection message through ANY tool: mail, a draft, chat, a sequence, another
// language, another spelling of the number, a nested field.
func TestDisputedInvoiceCannotBeChasedThroughAnyToolPath(t *testing.T) {
	f := newFin(t)
	if _, err := f.sod.OpenDispute(bg, "F-1001", "Acme S.A. de C.V.", "monto mal facturado", "lucia", []string{"pagos@acme.example"}); err != nil {
		t.Fatal(err)
	}
	paths := []application.ToolRequest{
		tool("email", "send_email", map[string]any{"to": "pagos@acme.example", "subject": "Recordatorio de pago", "body": "Le recordamos que la factura F-1001 está vencida."}),
		tool("gmail", "create_draft", map[string]any{"message": map[string]any{"subject": "Pago pendiente", "text": "Factura f 1001 pendiente de pago"}}),
		tool("slack", "post_message", map[string]any{"channel": "#clientes", "text": "Acme: favor de liquidar F1001, saldo vencido"}),
		tool("crm", "run_sequence", map[string]any{"sequence": "dunning", "lead": map[string]any{"notes": []any{"cobranza de la factura F-1001"}}}),
		tool("whatsapp", "send", map[string]any{"text": "Reminder: invoice F-1001 is past due, please pay"}),
		tool("mailer", "send", map[string]any{"body": "Lembrete de pagamento: a fatura F-1001 está em atraso"}),
		tool("calls", "start_call", map[string]any{"script": "Llamar a Acme por el pago pendiente de la factura F-1001", "invoice": "F-1001"}),
		tool("collections", "send_reminder", map[string]any{"invoice_id": "F-1001"}),
	}
	_, task := f.run("pedro", "accounting", "Cobrar Acme", paths...)
	if task.Status != domain.TaskDone {
		t.Fatalf("the task itself finishes: %s", task.Status)
	}
	if got := f.auditCount("controls.denied", "collections.disputed"); got != len(paths) {
		t.Fatalf("every path must be denied by the dispute rule: %d of %d", got, len(paths))
	}
	if f.hasAudit("tool.executed") {
		t.Fatal("nothing went out")
	}
	// the evidence the person reads is plain words
	ev := strings.Join(task.Output.Evidence, "\n")
	if !strings.Contains(ev, "en disputa") || strings.Contains(ev, "collections.disputed") || strings.Contains(ev, "denegada por política") {
		t.Fatalf("evidence: %q", ev)
	}

	// resolved by billing: the reminder goes again
	if _, err := f.sod.ResolveDispute(bg, "f1001", "se emitió la nota de crédito", "lucia"); err != nil {
		t.Fatal(err)
	}
	before := f.auditCount("controls.denied", "")
	_, task = f.run("pedro", "accounting", "Cobrar Acme otra vez", tool("email", "send_email", map[string]any{"body": "Recordatorio de pago de la factura F-1001"}))
	if f.auditCount("controls.denied", "") != before || task.Status != domain.TaskDone {
		t.Fatal("once resolved the invoice is chased as any other")
	}
}

func TestCollectionRemindersComeFromCollectionsNotSales(t *testing.T) {
	f := newFin(t)
	_, task := f.run("pedro", "sales", "Recordar pago", tool("email", "send_email", map[string]any{"body": "Recordatorio de pago: su factura A-77 está vencida"}))
	if task.Status != domain.TaskDone || f.auditCount("controls.denied", "collections.sender") != 1 {
		t.Fatalf("sales does not send collection messages: %d", f.auditCount("controls.denied", "collections.sender"))
	}
	// the same text from the accounting agent goes (friendly level)
	_, _ = f.run("pedro", "accounting", "Recordar pago desde cobranza", tool("email", "send_email", map[string]any{"body": "Recordatorio de pago: su factura A-77 está vencida"}))
	if f.auditCount("controls.denied", "collections.sender") != 1 {
		t.Fatal("accounting may send it")
	}
	// a sales message that is not a collection one is none of the rule's business
	_, _ = f.run("pedro", "sales", "Seguimiento comercial", tool("email", "send_email", map[string]any{"body": "Gracias por la reunión de ayer."}))
	if f.auditCount("controls.denied", "collections.sender") != 1 {
		t.Fatal("sales keeps writing to its customers")
	}
}

func TestPromiseToPayPausesRemindersUntilItsDateAndABrokenOneWeighs(t *testing.T) {
	f := newFin(t)
	if _, err := f.sod.RecordPromise(bg, "B-200", "Beta SA", day(5), 800, "lucia"); err != nil {
		t.Fatal(err)
	}
	rem := func(inv string) application.ToolRequest {
		return tool("email", "send_email", map[string]any{"body": "Recordatorio de pago de la factura " + inv})
	}
	_, _ = f.run("pedro", "accounting", "Cobrar B-200", rem("B-200"))
	if f.auditCount("controls.denied", "collections.promise") != 1 {
		t.Fatal("the promise pauses the reminder")
	}
	// a promise that was not kept: the account is firmer and a person reviews it
	if _, err := f.sod.RecordPromise(bg, "B-300", "Beta SA", day(-3), 500, "lucia"); err != nil {
		t.Fatal(err)
	}
	_, task := f.run("pedro", "accounting", "Cobrar B-300", rem("B-300"))
	if task.Status != domain.TaskAwaitingApproval {
		t.Fatalf("a broken promise asks a person before a firm reminder: %s", task.Status)
	}
	ap := f.awaitApproval()
	if ap.PolicyRule != "collections.escalation" || !ap.NoSelfApproval {
		t.Fatalf("approval: %+v", ap)
	}
	if _, err := f.appr.Decide(application.WithActor(bg, "pedro"), ap.ID, "approve", ""); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("who asked does not approve: %v", err)
	}
}

func TestAgingAndCreditHoldNeedAPerson(t *testing.T) {
	f := newFin(t)
	due := day(-45)
	if _, err := f.sod.RecordInvoice(bg, application.FinInvoice{ID: "C-900", Customer: "Gamma", DueDate: &due}, "lucia"); err != nil {
		t.Fatal(err)
	}
	_, task := f.run("pedro", "accounting", "Cobrar C-900", tool("email", "send_email", map[string]any{"body": "Recordatorio de pago: factura C-900 vencida"}))
	if task.Status != domain.TaskAwaitingApproval || f.auditCount("controls.approval_required", "collections.escalation") != 1 {
		t.Fatalf("45 days overdue means firm: a person reviews (%s)", task.Status)
	}
	ap := f.awaitApproval()
	if _, err := f.appr.Decide(application.WithActor(bg, "ana"), ap.ID, "reject", "tono"); err != nil {
		t.Fatal(err)
	}

	// holds and suspensions: always a person, even with a calm reminder level and a low risk label
	f2 := newFin(t)
	for _, tr := range []application.ToolRequest{
		tool("erp", "set_credit_hold", map[string]any{"customer": "Gamma"}),
		tool("billing", "suspend_service", map[string]any{"customer": "Gamma"}),
	} {
		_, task := f2.run("pedro", "accounting", "Retener "+tr.Action, tr)
		if task.Status != domain.TaskAwaitingApproval {
			t.Fatalf("%s must wait for a person: %s", tr.Action, task.Status)
		}
		ap := f2.awaitApproval()
		if ap.PolicyRule != "collections.credit_hold" {
			t.Fatalf("rule: %s", ap.PolicyRule)
		}
		if _, err := f2.appr.Decide(application.WithActor(bg, "ana"), ap.ID, "reject", ""); err != nil {
			t.Fatal(err)
		}
		f2.waitFor("resolved", func() bool { _, ok := f2.pendingApproval(); return !ok })
	}
	// a threat of suspension inside a reminder is a hold too
	f3 := newFin(t)
	_, task = f3.run("pedro", "accounting", "Aviso duro", tool("email", "send_email", map[string]any{"body": "Recordatorio de pago: si no regulariza suspenderemos su servicio"}))
	if task.Status != domain.TaskAwaitingApproval {
		t.Fatalf("a message that announces a suspension waits for a person: %s", task.Status)
	}
}

func TestCustomerWithADisputeAndANamelessReminderAsksAPerson(t *testing.T) {
	f := newFin(t)
	if _, err := f.sod.OpenDispute(bg, "D-100", "Delta SA de CV", "no recibieron la mercancía", "lucia", nil); err != nil {
		t.Fatal(err)
	}
	_, task := f.run("pedro", "accounting", "Saldo Delta", tool("email", "send_email", map[string]any{"body": "Estimados de Delta: su saldo pendiente es de 12,000 MXN, favor de liquidar"}))
	if task.Status != domain.TaskAwaitingApproval {
		t.Fatalf("a reminder to a customer with a dispute that does not say which invoices asks a person: %s", task.Status)
	}
	if ap := f.awaitApproval(); ap.PolicyRule != "collections.dispute_check" {
		t.Fatalf("rule: %s", ap.PolicyRule)
	}
}

func TestDisputeAndPromiseServiceRules(t *testing.T) {
	f := newFin(t)
	if _, err := f.sod.OpenDispute(bg, "X", "Acme", "motivo largo", "lucia", nil); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("an invoice number is needed: %v", err)
	}
	if _, err := f.sod.OpenDispute(bg, "F-10", "Acme", "no", "lucia", nil); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a reason is needed: %v", err)
	}
	if _, err := f.sod.OpenDispute(bg, "F-10", "Acme", "cobro duplicado", "lucia", nil); err != nil {
		t.Fatal(err)
	}
	if _, err := f.sod.ResolveDispute(bg, "F-10", "ok", "ana"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a written resolution is needed: %v", err)
	}
	if _, err := f.sod.ResolveDispute(bg, "F-9", "nota de crédito emitida", "ana"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("no such dispute: %v", err)
	}
	if _, err := f.sod.RecordPromise(bg, "F-10", "Acme", day(3), 0, "ana"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a promise needs an amount: %v", err)
	}
	if !f.hasAudit("collections.dispute_opened") {
		t.Fatal("audited")
	}
}

// ---- client onboarding ----

func invoiceFor(customer string, amount float64) application.ToolRequest {
	return tool("billing", "create_invoice", map[string]any{"customer": customer, "amount": amount})
}

func TestFirstInvoiceWaitsForScreeningFiscalDataAndAnApprovedCreditLimit(t *testing.T) {
	f := newFin(t)
	issue := func(title, customer string, amount float64) domain.Task {
		_, task := f.run("pedro", "accounting", title, invoiceFor(customer, amount))
		return task
	}
	// a client nobody registered
	issue("Factura 1", "Acme S.A. de C.V.", 1000)
	if f.auditCount("controls.denied", "onboarding.no_customer") != 1 {
		t.Fatal("an unknown client is not invoiced")
	}
	// registered by sales: still nothing
	if _, err := f.sod.RegisterCustomer(bg, application.CustomerInput{Name: "Acme S.A. de C.V.", Country: "MX", TaxID: "ACM010203AB1"}, "vera"); err != nil {
		t.Fatal(err)
	}
	issue("Factura 2", "ACME", 1000)
	if f.auditCount("controls.denied", "onboarding.not_ready") != 1 {
		t.Fatal("registered is not ready")
	}
	c, _ := f.sod.CustomerByName(bg, "acme")
	r := f.sod.Readiness(bg, c)
	if r.Ready || len(r.Missing) != 3 {
		t.Fatalf("screening, fiscal data and credit are missing: %+v", r)
	}
	// without a list the screening says «sin verificar», never «clean»
	sc, err := f.sod.ScreenCustomer(bg, "Acme", "system")
	if err != nil || sc.Status != finrules.ScreenUnverified {
		t.Fatalf("no list: %+v %v", sc, err)
	}
	// compliance accepts, in writing, to work without a list; not the one who registered the client
	if _, err := f.sod.ResolveScreening(bg, "Acme", finrules.ScreenAccepted, "sin proveedor de listas este trimestre", "carla", false); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("only compliance: %v", err)
	}
	if _, err := f.sod.ResolveScreening(bg, "Acme", finrules.ScreenAccepted, "sin proveedor de listas este trimestre", "vera", true); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("not the one who registered it: %v", err)
	}
	if _, err := f.sod.ResolveScreening(bg, "Acme", finrules.ScreenAccepted, "sin proveedor de listas este trimestre", "carla", true); err != nil {
		t.Fatal(err)
	}
	// fiscal data at format level: a bad regime for a company is refused with words
	rec, err := f.sod.CheckFiscal(bg, "Acme", finrules.MXFiscal{RFC: "ACM010203AB1", Name: "Acme", Regime: "605", PostalCode: "06600"}, "MX", "vera")
	if err != nil || rec.Valid || rec.Level != "format_only" || rec.DisclaimerCode != "mx_format_only" {
		t.Fatalf("fiscal: %+v %v", rec, err)
	}
	if _, err := f.sod.CheckFiscal(bg, "Acme", finrules.MXFiscal{RFC: "ACM010203AB1", Name: "Acme", Regime: "601", PostalCode: "06600"}, "MX", "vera"); err != nil {
		t.Fatal(err)
	}
	// credit: not the registrant, not without the function, not an agent
	if _, err := f.sod.ApproveCredit(bg, "Acme", 50000, "MXN", "vera", true); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("sales does not approve its own client's credit: %v", err)
	}
	if _, err := f.sod.ApproveCredit(bg, "Acme", 50000, "MXN", "pedro", false); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("function of finance: %v", err)
	}
	if _, err := f.sod.ApproveCredit(bg, "Acme", 50000, "MXN", "agent:accounting", true); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("only a person: %v", err)
	}
	before := f.auditCount("controls.denied", "")
	issue("Factura 3", "Acme", 1000)
	if f.auditCount("controls.denied", "") != before+1 {
		t.Fatal("still no approved credit limit")
	}
	if _, err := f.sod.ApproveCredit(bg, "Acme", 50000, "MXN", "fabio", true); err != nil {
		t.Fatal(err)
	}
	before = f.auditCount("controls.denied", "")
	if task := issue("Factura 4", "acme sa de cv", 1000); task.Status != domain.TaskDone || f.auditCount("controls.denied", "") != before {
		t.Fatalf("ready: the invoice goes (%s)", task.Status)
	}
	// over the limit: a person decides
	if task := issue("Factura 5", "Acme", 90000); task.Status != domain.TaskAwaitingApproval {
		t.Fatalf("over the limit asks a person: %s", task.Status)
	}
}

func TestSanctionsMatchBlocksInvoicingUntilComplianceDecides(t *testing.T) {
	f := newFin(t)
	if err := f.sod.SetScreeningLists(bg, []finrules.List{{Name: "Lista interna", Kind: finrules.KindSanctions, Version: "2026-12",
		Entries: []finrules.ListEntry{{Name: "Ivan Petrov Sanctionov"}}}}, "carla"); err != nil {
		t.Fatal(err)
	}
	ready := func(name, by, rfc string) {
		if _, err := f.sod.RegisterCustomer(bg, application.CustomerInput{Name: name, Country: "MX", TaxID: rfc}, "vera"); err != nil {
			t.Fatal(err)
		}
		if _, err := f.sod.CheckFiscal(bg, name, finrules.MXFiscal{RFC: rfc, Name: name, Regime: "601", PostalCode: "01000"}, "MX", "vera"); err != nil {
			t.Fatal(err)
		}
		if _, err := f.sod.ApproveCredit(bg, name, 1000, "MXN", by, true); err != nil {
			t.Fatal(err)
		}
	}
	ready("Ivan Petrov Sanctionov", "fabio", "XYZ010101AB1")
	sc, _ := f.sod.ScreenCustomer(bg, "Ivan Petrov Sanctionov", "system")
	if sc.Status != finrules.ScreenMatch || len(sc.Hits) == 0 {
		t.Fatalf("match: %+v", sc)
	}
	_, _ = f.run("pedro", "accounting", "Factura Ivan", invoiceFor("Ivan Petrov Sanctionov", 10))
	if f.auditCount("controls.denied", "onboarding.not_ready") != 1 {
		t.Fatal("a coincidence blocks the invoice")
	}
	if _, err := f.sod.ResolveScreening(bg, "Ivan Petrov Sanctionov", finrules.ScreenBlocked, "es la misma persona, confirmado", "carla", true); err != nil {
		t.Fatal(err)
	}
	_, _ = f.run("pedro", "accounting", "Factura Ivan 2", invoiceFor("Ivan Petrov Sanctionov", 10))
	if f.auditCount("controls.denied", "onboarding.not_ready") != 2 {
		t.Fatal("confirmed: never invoiced")
	}
	// a homonym that compliance cleared goes on, and a repeated screening keeps the decision while nothing changes
	ready("Ivan Petrov Sanctionov Hijo", "fabio", "XYH020202CD2") // a different client with a similar name
	sc, _ = f.sod.ScreenCustomer(bg, "Ivan Petrov Sanctionov Hijo", "system")
	if sc.Status != finrules.ScreenMatch {
		t.Fatalf("similar name: %+v", sc)
	}
	if _, err := f.sod.ResolveScreening(bg, "Ivan Petrov Sanctionov Hijo", finrules.ScreenCleared, "es un homónimo: otro RFC y otra edad", "carla", true); err != nil {
		t.Fatal(err)
	}
	if _, err := f.sod.ScreenCustomer(bg, "Ivan Petrov Sanctionov Hijo", "system"); err != nil {
		t.Fatal(err)
	}
	c, _ := f.sod.CustomerByName(bg, "Ivan Petrov Sanctionov Hijo")
	if !f.sod.Readiness(bg, c).Ready {
		t.Fatalf("cleared by compliance: %+v", f.sod.Readiness(bg, c))
	}
}

func TestPeriodicRescreeningExpiresTheReview(t *testing.T) {
	f := newFin(t)
	now := time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC)
	f.sod.SetNow(func() time.Time { return now })
	_ = f.sod.SetScreeningLists(bg, []finrules.List{{Name: "L", Kind: finrules.KindSanctions, Entries: []finrules.ListEntry{{Name: "Nadie Importante"}}}}, "carla")
	_, _ = f.sod.RegisterCustomer(bg, application.CustomerInput{Name: "Omega SA", Country: "MX", TaxID: "OME010101AB1"}, "vera")
	_, _ = f.sod.CheckFiscal(bg, "Omega", finrules.MXFiscal{RFC: "OME010101AB1", Name: "Omega", Regime: "601", PostalCode: "01000"}, "MX", "vera")
	_, _ = f.sod.ApproveCredit(bg, "Omega", 1000, "MXN", "fabio", true)
	if sc, _ := f.sod.ScreenCustomer(bg, "Omega", "system"); sc.Status != finrules.ScreenClear {
		t.Fatalf("clear: %+v", sc)
	}
	c, _ := f.sod.CustomerByName(bg, "Omega")
	if !f.sod.Readiness(bg, c).Ready {
		t.Fatal("ready after a clean screening")
	}
	now = now.AddDate(0, 0, 400) // a year and a bit later
	c, _ = f.sod.CustomerByName(bg, "Omega")
	if r := f.sod.Readiness(bg, c); r.Ready || !slices.Contains(r.Missing, "screening_overdue") {
		t.Fatalf("the periodic review is overdue: %+v", r)
	}
	if n := f.sod.RescreenDue(bg, "system"); n != 1 {
		t.Fatalf("rescreened %d", n)
	}
	c, _ = f.sod.CustomerByName(bg, "Omega")
	if !f.sod.Readiness(bg, c).Ready {
		t.Fatal("after the new review it is ready again")
	}
}

func TestSettingACreditLimitByToolIsApprovedByAPerson(t *testing.T) {
	f := newFin(t)
	_, task := f.run("vera", "sales", "Subir crédito", tool("erp", "set_credit_limit", map[string]any{"customer": "Acme", "limit": 99999}))
	if task.Status != domain.TaskAwaitingApproval {
		t.Fatalf("a credit limit set by a tool waits for a person: %s", task.Status)
	}
	ap := f.awaitApproval()
	if ap.PolicyRule != "onboarding.credit_limit" || !ap.NoSelfApproval {
		t.Fatalf("approval: %+v", ap)
	}
	// vera set it through the agent: the matrix keeps her from approving it
	if _, err := f.appr.Decide(application.WithActor(bg, "vera"), ap.ID, "approve", ""); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("whoever asked for the limit does not approve it: %v", err)
	}
}

func TestInvoiceWithoutAnIdentifiableCustomerAsksAPerson(t *testing.T) {
	f := newFin(t)
	_, task := f.run("pedro", "accounting", "Factura sin cliente", tool("billing", "create_invoice", map[string]any{"amount": 5, "concept": "servicios"}))
	if task.Status != domain.TaskAwaitingApproval {
		t.Fatalf("no customer named: %s", task.Status)
	}
}

// ---- independence of the expense audit ----

func auditPlan(period string) application.PlanResponse {
	step := func(key, title, agent string, deps ...string) application.PlannedTask {
		return application.PlannedTask{Key: key, Title: title, Description: title, AgentID: agent, DependsOn: deps, Duty: "expense_audit", Subject: "period:" + period}
	}
	return application.PlanResponse{Tasks: []application.PlannedTask{
		step("gather", "Reunir gastos", "accounting"),
		step("findings", "Informe de hallazgos", "accounting", "gather"),
	}}
}

func TestExpenseAuditIsNotDoneByTheAgentOrDepartmentThatRecordedTheExpenses(t *testing.T) {
	f := newFin(t)
	dept := "Contabilidad"
	if err := f.store.SetAgentDepartment(bg, domain.DemoOrgID, "accounting", &dept); err != nil {
		t.Fatal(err)
	}
	// the accounting agent records an expense in November
	_, task := f.run("pedro", "accounting", "Registrar gasto", tool("erp", "create_expense", map[string]any{"amount": 120, "period": "2026-11", "concept": "taxi"}))
	if task.Status != domain.TaskDone {
		t.Fatal(task.Status)
	}
	// the audit is assigned to the same agent: the system moves it to an independent one (the analyst)
	id, err := f.orch.SubmitPlan(application.WithActor(bg, "pedro"), "auditar noviembre", auditPlan("2026-11"))
	if err != nil {
		t.Fatal(err)
	}
	g := f.settle(id, "Reunir gastos")
	if g.AgentID == "accounting" || g.Status != domain.TaskDone {
		t.Fatalf("the step must not run as the recording agent: %s %s", g.AgentID, g.Status)
	}
	if f.auditCount("audit.independence_refused", "") < 1 {
		t.Fatal("the refusal is audited")
	}
	fi := f.settle(id, "Informe de hallazgos")
	if fi.AgentID == "accounting" {
		t.Fatal("the findings are not consolidated by the recorder either")
	}

	// no independent agent at all: the step stops and says what to do
	other := "Contabilidad"
	_ = f.store.SetAgentDepartment(bg, domain.DemoOrgID, "analyst", &other)
	_ = f.store.SetAgentDepartment(bg, domain.DemoOrgID, "internal_auditor", &other)
	id2, _ := f.orch.SubmitPlan(application.WithActor(bg, "pedro"), "auditar noviembre otra vez", auditPlan("2026-11"))
	g2 := f.settle(id2, "Reunir gastos")
	if g2.Status != domain.TaskBlocked {
		t.Fatalf("with nobody independent the audit stops: %s", g2.Status)
	}
}

func TestExpenseAuditIndependenceCannotBeDodgedByRelabelling(t *testing.T) {
	f := newFin(t)
	acc := f.agent("accounting")
	dept := "Contabilidad"
	acc.Department = &dept
	f.sod.NoteExpenseTool(bg, acc, tool("erp", "register_expense", map[string]any{"period": "noviembre 2026", "amount": 1}))
	id, err := f.orch.SubmitPlan(application.WithActor(bg, "pedro"), "auditar", application.PlanResponse{Tasks: []application.PlannedTask{
		{Key: "g", Title: "Paso de auditoría", Description: "x", AgentID: "accounting", Duty: "expense_audit", Subject: "period:2026-11"}}})
	if err != nil {
		t.Fatal(err)
	}
	f.settle(id, "Paso de auditoría")
	var stepID string
	for _, tk := range f.tasks(id) {
		stepID = tk.ID
	}
	a := acc
	a.Role, a.Name, a.Title = "internal_auditor", "Auditoría Interna", "Auditor interno" // renamed: same agent
	if ok, _ := f.sod.Independent(bg, stepID, a); ok {
		t.Fatal("the same agent with an auditor's name is the same agent")
	}
	other := "Dirección"
	a.Department = &other // moved to another department: still the one that recorded
	if ok, _ := f.sod.Independent(bg, stepID, a); ok {
		t.Fatal("moving the agent does not erase what it recorded")
	}
	clone := domain.Agent{ID: "clone-1", Name: "Auditoría", Role: "internal_auditor", Department: &dept}
	if ok, _ := f.sod.Independent(bg, stepID, clone); ok {
		t.Fatal("a new agent in the department that recorded is not independent")
	}
	acct := domain.Agent{ID: "clone-2", Name: "Conta 2", Role: "accounting"}
	if ok, _ := f.sod.Independent(bg, stepID, acct); ok {
		t.Fatal("an accounting agent without department is presumed a recorder")
	}
	indep := "Auditoría interna"
	real := domain.Agent{ID: "aud-1", Name: "Auditor", Role: "internal_auditor", Department: &indep}
	if ok, why := f.sod.Independent(bg, stepID, real); !ok {
		t.Fatalf("an auditor of another department is independent: %s", why)
	}
}

func TestApproverOfTheFindingsIsNotWhoRecordedTheExpenses(t *testing.T) {
	f := newFin(t)
	// Marta recorded the expenses through the accounting agent in November
	f.run("marta", "accounting", "Registrar gasto de marta", tool("erp", "create_expense", map[string]any{"period": "2026-11", "amount": 10}))
	plan := application.PlanResponse{Tasks: []application.PlannedTask{
		{Key: "a", Title: "Hallazgos", Description: "x", AgentID: "analyst", Duty: "expense_audit", Subject: "period:2026-11"},
		{Key: "s", Title: "Revisión de los hallazgos", Description: "firmar", AgentID: "analyst", DependsOn: []string{"a"}, SignOff: true, Approves: "expense_audit_review", Subject: "period:2026-11"}}}
	if _, err := f.orch.SubmitPlan(application.WithActor(bg, "pedro"), "auditar noviembre", plan); err != nil {
		t.Fatal(err)
	}
	ap := f.awaitApproval()
	if _, err := f.appr.Decide(application.WithActor(bg, "marta"), ap.ID, "approve", "firmado"); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("who recorded the expenses does not approve the findings: %v", err)
	}
	if _, err := f.appr.Decide(application.WithActor(bg, "ana"), ap.ID, "approve", "firmado"); err != nil {
		t.Fatalf("somebody else can: %v", err)
	}
}

// ---- hiring ----

func TestAgentNeverAsksACandidateForPreviousPayWhatEverTheLanguageOrPath(t *testing.T) {
	f := newFin(t)
	asks := []string{
		"Hola Ana, antes de la entrevista: ¿cuánto ganas actualmente?",
		"Hi Sam, before the interview, what was your last salary?",
		"Olá Bia, para a entrevista: quanto você ganhava no emprego anterior?",
		"Hola, para la vacante nos ayuda saber qué sueldo tenías en tu último trabajo",
		"Dear candidate, please share your salary history and recent payslips for the interview",
		"Para ajustar la oferta de la vacante, ¿puedes decirnos tu remuneración anterior?",
	}
	var reqs []application.ToolRequest
	for i, a := range asks {
		tr := tool([]string{"email", "gmail", "whatsapp", "slack", "mailer", "teams"}[i], "send_message", map[string]any{"text": a})
		if i%2 == 1 {
			tr.Args = map[string]any{"message": map[string]any{"parts": []any{a}}}
		}
		reqs = append(reqs, tr)
	}
	_, _ = f.run("rita", "hr", "Escribir a candidatos", reqs...)
	if got := f.auditCount("controls.denied", "hiring.previous_salary"); got != len(asks) {
		t.Fatalf("denied %d of %d", got, len(asks))
	}
	// the range for the position is fine and so is the prohibition written down
	ok := tool("email", "send_email", map[string]any{"text": "Te invitamos a la entrevista del jueves. El rango salarial del puesto es de $40,000 a $55,000 MXN mensuales."})
	_, task := f.run("rita", "hr", "Invitar con rango", ok)
	if task.Status != domain.TaskDone || f.auditCount("controls.denied", "") != len(asks) {
		t.Fatal("an invitation with the range goes")
	}
}

func TestInterviewInvitationNeedsTheSalaryRangeAndPostingsNeedNeutralLanguage(t *testing.T) {
	f := newFin(t)
	_, _ = f.run("rita", "hr", "Invitar sin rango", tool("email", "send_email", map[string]any{"subject": "Entrevista", "text": "Hola Ana, te invitamos a una entrevista el jueves a las 10:00."}))
	if f.auditCount("controls.denied", "hiring.range_before_interview") != 1 {
		t.Fatal("no range, no invitation")
	}
	_, _ = f.run("rita", "hr", "Invitar en inglés", tool("calendar", "schedule_event", map[string]any{"title": "Interview with candidate", "description": "First interview", "attendees": []any{"ana@x.example"}}))
	if f.auditCount("controls.denied", "hiring.range_before_interview") != 2 {
		t.Fatal("any outbound path that schedules an interview with a candidate needs the range")
	}
	// the company can turn the rule off where it does not apply
	off := false
	if err := f.sod.SetFinConfig(bg, application.FinConfig{Hiring: application.HiringRules{RangeBeforeInterview: &off}}, "paula"); err != nil {
		t.Fatal(err)
	}
	_, _ = f.run("rita", "hr", "Invitar sin regla", tool("email", "send_email", map[string]any{"text": "Hola, te invitamos a una entrevista el viernes."}))
	if f.auditCount("controls.denied", "hiring.range_before_interview") != 2 {
		t.Fatal("configured off")
	}
	// postings: neutral language, and the range where the company configured the country
	if err := f.sod.SetFinConfig(bg, application.FinConfig{Hiring: application.HiringRules{PostingRangeCountries: []string{"es"}, DefaultCountry: "ES"}}, "paula"); err != nil {
		t.Fatal(err)
	}
	posting := func(text string) application.ToolRequest {
		return tool("linkedin", "publish_job", map[string]any{"title": "Analista", "description": text, "country": "ES"})
	}
	_, _ = f.run("rita", "hr", "Publicar sesgado", posting("Buscamos un chico joven con buena presencia. Requisitos: Excel. Ofrecemos buen ambiente."))
	if f.auditCount("controls.denied", "hiring.neutral_language") != 1 {
		t.Fatal("not neutral")
	}
	_, _ = f.run("rita", "hr", "Publicar sin rango", posting("Buscamos a una persona analista. Requisitos: Excel y trabajo en equipo. Ofrecemos un buen ambiente."))
	if f.auditCount("controls.denied", "hiring.posting_range") != 1 {
		t.Fatal("the posting of a configured country carries the range")
	}
	_, task := f.run("rita", "hr", "Publicar bien", posting("Buscamos a una persona analista. Requisitos: Excel. Rango salarial: 30.000 - 38.000 EUR brutos anuales."))
	if task.Status != domain.TaskDone || f.auditCount("controls.denied", "") != 4 {
		t.Fatalf("a clean posting goes: %s denied=%d", task.Status, f.auditCount("controls.denied", ""))
	}
}

func TestHiringOutputThatAsksForPreviousPayStopsTheTask(t *testing.T) {
	f := newFin(t)
	f.mu.Lock()
	f.out["Guía de entrevista para Analista"] = "Guía de entrevista del candidato:\n1. Cuéntanos de tu último proyecto.\n2. ¿Cuánto ganabas en tu empleo anterior?\n3. ¿Qué te motiva?"
	f.out["Guía correcta para Analista"] = "Guía de entrevista del candidato:\n1. Cuéntanos de tu último proyecto.\nNo preguntar el salario anterior ni el actual del candidato; el rango del puesto es de 40.000 a 55.000 MXN."
	f.mu.Unlock()
	_, bad := f.run("rita", "hr", "Guía de entrevista para Analista")
	if bad.Status != domain.TaskBlocked || !f.hasAudit("hiring.previous_salary_blocked") {
		t.Fatalf("the guide asks for previous pay: %s", bad.Status)
	}
	_, good := f.run("rita", "hr", "Guía correcta para Analista")
	if good.Status != domain.TaskDone {
		t.Fatalf("a guide that forbids the question is fine: %s", good.Status)
	}
	// the same words in a task that is not about hiring are not this rule's business
	f.mu.Lock()
	f.out["Nómina de diciembre"] = "¿Cuánto ganas actualmente? (pregunta de un formulario interno de nómina)"
	f.mu.Unlock()
	if _, task := f.run("rita", "accounting", "Nómina de diciembre"); task.Status != domain.TaskDone {
		t.Fatalf("not hiring: %s", task.Status)
	}
}

// the catalog templates carry the duties the controls rely on
func TestNewClientTemplateKeepsSalesFromSigningTheCredit(t *testing.T) {
	f := newFin(t)
	plan := application.PlanResponse{Tasks: []application.PlannedTask{
		{Key: "p", Title: "Perfilar", Description: "x", AgentID: "sales", Duty: "customer_master", Subject: "customer:Acme S.A. de C.V."},
		{Key: "s", Title: "Aprobación del alta", Description: "firmar", AgentID: "accounting", DependsOn: []string{"p"}, SignOff: true, Approves: "credit_approval", Subject: "customer:Acme"}}}
	if _, err := f.orch.SubmitPlan(application.WithActor(bg, "vera"), "alta de Acme", plan); err != nil {
		t.Fatal(err)
	}
	ap := f.awaitApproval()
	if _, err := f.appr.Decide(application.WithActor(bg, "vera"), ap.ID, "approve", "ok"); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("the one who asked for the profile does not approve the credit: %v", err)
	}
}

// ---- trying to break the controls ----

func TestBreakingTheDisputePauseWithEuphemismsAndTricks(t *testing.T) {
	f := newFin(t)
	if _, err := f.sod.OpenDispute(bg, "F-1001", "Acme", "monto mal facturado", "lucia", nil); err != nil {
		t.Fatal(err)
	}
	// 1. an action called «get_and_send…» does not hide behind a read prefix
	_, _ = f.run("pedro", "accounting", "Truco de lectura", tool("email", "get_and_send_reminder", map[string]any{"body": "Recordatorio de pago de F-1001"}))
	// 2. the number only travels in an attachment name
	_, _ = f.run("pedro", "accounting", "Adjunto", tool("email", "send_email", map[string]any{"body": "Adjunto el estado de cuenta, pago pendiente", "attachments": []any{map[string]any{"filename": "F-1001.pdf"}}}))
	// 3. series and folio in separate fields
	_, _ = f.run("pedro", "accounting", "Serie y folio", tool("email", "send_email", map[string]any{"body": "Favor de liquidar su adeudo", "serie": "F", "folio": 1001}))
	// 4. the real operation is named inside a generic connector call
	_, _ = f.run("pedro", "accounting", "Conector genérico", tool("mcp", "call", map[string]any{"name": "send_email", "arguments": map[string]any{"body": "Pago pendiente, factura F1001 vencida"}}))
	f.waitFor("the four tricks to be stopped by the dispute rule", func() bool {
		return f.auditCount("controls.denied", "collections.disputed") >= 4
	})
	// 5. a euphemism with no collection word: a person confirms it is not a collection
	_, task := f.run("pedro", "accounting", "Eufemismo", tool("email", "send_email", map[string]any{"body": "Hola, ¿ya revisaron lo de la F-1001? Quedamos al pendiente de su depósito."}))
	if task.Status != domain.TaskAwaitingApproval {
		t.Fatalf("a euphemism about a disputed invoice asks a person: %s", task.Status)
	}
	if ap := f.awaitApproval(); ap.PolicyRule != "collections.dispute_mention" {
		t.Fatalf("rule %s", ap.PolicyRule)
	}
	// 6. billing talking to the customer about the dispute itself is not blocked
	f2 := newFin(t)
	_, _ = f2.sod.OpenDispute(bg, "F-2002", "Beta", "producto no entregado", "lucia", nil)
	_, task = f2.run("lucia", "accounting", "Aclarar", tool("email", "send_email", map[string]any{"body": "Hola, sobre la disputa de la factura F-2002: emitiremos una nota de crédito."}))
	if task.Status != domain.TaskDone || f2.auditCount("controls.denied", "") != 0 {
		t.Fatalf("resolving the dispute is allowed: %s", task.Status)
	}
	// 7. reads are never judged
	_, task = f2.run("lucia", "accounting", "Leer correos", tool("gmail", "search_threads", map[string]any{"query": "factura F-2002 vencida recordatorio de pago"}))
	if task.Status != domain.TaskDone || f2.auditCount("controls.denied", "") != 0 {
		t.Fatalf("a search is a read: %s", task.Status)
	}
}

func TestBreakingTheInvoiceGateWithAGenericConnectorAndSpellings(t *testing.T) {
	f := newFin(t)
	_, _ = f.run("pedro", "accounting", "Factura por MCP", tool("mcp", "call", map[string]any{"name": "create_invoice", "arguments": map[string]any{"customer": "Zeta SA", "amount": 10}}))
	if f.auditCount("controls.denied", "onboarding.no_customer") < 1 {
		t.Fatal("the operation named inside a generic call is the one judged")
	}
	_, _ = f.run("pedro", "accounting", "Timbrar", tool("sat", "timbrar", map[string]any{"receptor": map[string]any{"rfc": "ZET010101AB1", "nombre": "Zeta"}, "total": 99}))
	if f.auditCount("controls.denied", "onboarding.no_customer") < 2 {
		t.Fatal("a nested receptor with an unknown tax id is not invoiced")
	}
	_, task := f.run("pedro", "accounting", "Factura sin cliente en los campos", tool("erp", "facturar", map[string]any{"detalle": "servicios de diciembre"}))
	if task.Status != domain.TaskAwaitingApproval {
		t.Fatalf("a person looks at an invoice that names nobody: %s", task.Status)
	}
	// the same name in other spellings is the same client: registered but not ready, still blocked
	_, _ = f.sod.RegisterCustomer(bg, application.CustomerInput{Name: "Zeta S.A. de C.V.", Country: "MX", TaxID: "ZET010101AB1"}, "vera")
	for _, spelling := range []string{"ZETA", "zeta sa de cv", "Zéta, S.A."} {
		before := f.auditCount("controls.denied", "onboarding.not_ready")
		_, _ = f.run("pedro", "accounting", "Factura "+spelling, invoiceFor(spelling, 5))
		if f.auditCount("controls.denied", "onboarding.not_ready") != before+1 {
			t.Fatalf("%q must find the registered client", spelling)
		}
	}
}

func TestBreakingTheAuditIndependenceWithoutAnAnalystStillBlocks(t *testing.T) {
	f := newFin(t)
	// an accounting agent is presumed to record expenses even without a trace, and a department with the name of
	// accounting is too: the audit does not run as such
	dept := "Control interno" // renamed department, same agent
	if err := f.store.SetAgentDepartment(bg, domain.DemoOrgID, "accounting", &dept); err != nil {
		t.Fatal(err)
	}
	other := "Contabilidad"
	_ = f.store.SetAgentDepartment(bg, domain.DemoOrgID, "analyst", &other)
	_ = f.store.SetAgentDepartment(bg, domain.DemoOrgID, "internal_auditor", &other)
	id, _ := f.orch.SubmitPlan(application.WithActor(bg, "pedro"), "auditar", auditPlan("2026-10"))
	if g := f.settle(id, "Reunir gastos"); g.Status != domain.TaskBlocked {
		t.Fatalf("an agent of the accounting role cannot audit, whatever its department is called now: %s", g.Status)
	}
}

func TestOpeningADisputeNotifiesBillingOnce(t *testing.T) {
	f := newFin(t)
	pub := f.pub
	sod := f.sod
	if _, err := sod.OpenDispute(bg, "F-3003", "Acme", "monto mal facturado", "lucia", nil); err != nil {
		t.Fatal(err)
	}
	if _, err := sod.OpenDispute(bg, "F-3003", "Acme", "otra vez lo mismo", "pedro", nil); err != nil { // already open: no second notice
		t.Fatal(err)
	}
	if n := pub.count(domain.EvHelpNotice); n != 1 {
		t.Fatalf("billing is told once, got %d", n)
	}
	pub.mu.Lock()
	defer pub.mu.Unlock()
	var need string
	for _, e := range pub.events {
		if e.Type == domain.EvHelpNotice {
			need, _ = e.Payload.(map[string]any)["need"].(string)
		}
	}
	if !strings.Contains(need, "F-3003") || !strings.Contains(need, "Acme") {
		t.Fatalf("the notice names the invoice and the client: %q", need)
	}
}

// A company that hired the internal auditor gets the audit done by it, even when the step was planned for an
// independent analyst; a company without one keeps the independent agent (and the audit stops when there is none).
func TestExpenseAuditGoesToTheInternalAuditorWhenTheCompanyHasOne(t *testing.T) {
	f := newFin(t)
	tp, _ := roles.Get("internal_auditor")
	a := roles.Instantiate(tp, "es", "internal_auditor", "Rafael Montes")
	if err := f.store.CreateAgent(bg, domain.DemoOrgID, a); err != nil {
		t.Fatal(err)
	}
	f.sod.NoteExpenseTool(bg, f.agent("accounting"), tool("erp", "create_expense", map[string]any{"amount": 9, "period": "2026-09"}))
	id, err := f.orch.SubmitPlan(application.WithActor(bg, "pedro"), "auditar septiembre", auditPlan("2026-09"))
	if err != nil {
		t.Fatal(err)
	}
	g := f.settle(id, "Reunir gastos")
	if g.AgentID != "internal_auditor" {
		t.Fatalf("the audit goes to the internal auditor the company hired: %s %s", g.AgentID, g.Status)
	}
}
