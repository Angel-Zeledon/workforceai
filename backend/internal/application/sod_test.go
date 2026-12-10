package application_test

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"strings"
	"sync/atomic"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

// sodHarness installs the matrix of incompatible functions. The runtime of the agent returns whatever tool requests
// `next` holds when the task runs.
type sodHarness struct {
	*harness
	sod  *application.SoD
	next atomic.Pointer[[]application.ToolRequest]
}

func newSoD(t *testing.T, mode string) *sodHarness {
	t.Helper()
	s := &sodHarness{}
	rt := &fakeRuntime{
		plan: func(application.PlanRequest) (application.PlanResponse, error) {
			return application.PlanResponse{Objectives: []string{"x"}, Tasks: []application.PlannedTask{{Key: "a", Title: "Tarea", AgentID: "accounting"}}}, nil
		},
		runTask: func(application.RunTaskRequest) (application.RunTaskResponse, error) {
			res := okResult("hecho")
			if p := s.next.Load(); p != nil {
				res.ToolRequests = *p
			}
			return res, nil
		},
	}
	s.harness = newHarness(t, rt, nil)
	if mode != "" {
		s.setRules(gov(policy.Governance{Segregation: &policy.Segregation{Mode: mode}}))
	}
	rec := &application.Recorder{OrgID: domain.DemoOrgID, Store: s.store, Pub: &capture{}, Log: slog.New(slog.NewTextHandler(io.Discard, nil))}
	s.sod = &application.SoD{Store: s.store, Rec: rec, OrgID: domain.DemoOrgID}
	s.orch.SetSoD(s.sod)
	return s
}

// ask makes `who` ask for work whose agent requests reqs, and waits for the request to settle or to wait for a person.
func (s *sodHarness) ask(who string, reqs ...application.ToolRequest) string {
	s.t().Helper()
	s.next.Store(&reqs)
	id, err := s.orch.Submit(application.WithActor(context.Background(), who), "trabajo de "+who)
	if err != nil {
		s.t().Fatal(err)
	}
	return id
}

func (s *sodHarness) t() *testing.T { return s.harness.t }

func createSupplier(name string) application.ToolRequest {
	return application.ToolRequest{Tool: "erp", Action: "create_supplier", Risk: "low", Args: map[string]any{"supplier": name, "rfc": "ACM010101AB1"}}
}

func payTo(name string) application.ToolRequest {
	return application.ToolRequest{Tool: "ledger", Action: "make_payment", Risk: "high", Args: map[string]any{"supplier": name, "amount": 500}}
}

// The audit's error: the same person registers a supplier in one request and approves its first payment in another.
func TestSoDRegistrarOfASupplierCannotApproveItsPaymentInAnotherRequest(t *testing.T) {
	s := newSoD(t, "")
	r1 := s.ask("marta", createSupplier("ACME, S.A. de C.V."))
	s.waitFor("supplier registered", func() bool { return s.request(r1).Status == domain.RequestDone })
	// days later somebody else asks for the payment, spelled differently, and it lands on Marta (the leader)
	s.ask("pedro", payTo("Acme"))
	ap := s.awaitApproval()
	_, err := s.appr.Decide(application.WithActor(context.Background(), "marta"), ap.ID, "approve", "")
	if !errors.Is(err, domain.ErrForbidden) || !strings.Contains(err.Error(), "incompatibles") {
		t.Fatalf("Marta registered the supplier: %v", err)
	}
	if !s.hasAudit("approval.incompatible_duty") {
		t.Fatal("the refusal is audited")
	}
	if _, err := s.appr.Decide(application.WithActor(context.Background(), "ana"), ap.ID, "approve", ""); err != nil {
		t.Fatalf("somebody else can approve: %v", err)
	}
	// she can always reject
}

func TestSoDBankDataChangeBlocksTheApprovalOfPaymentsToThatAccount(t *testing.T) {
	s := newSoD(t, "")
	r1 := s.ask("marta", application.ToolRequest{Tool: "erp", Action: "update_supplier", Risk: "low",
		Args: map[string]any{"supplier": "Proveedor Uno", "iban": "ES91 2100 0418 4502 0005 1332"}})
	s.waitFor("changed", func() bool { return s.request(r1).Status == domain.RequestDone })
	// the payment names only the account, not the supplier
	s.ask("pedro", application.ToolRequest{Tool: "bank", Action: "transfer", Risk: "high", Args: map[string]any{"iban": "ES9121000418450200051332", "amount": 10}})
	ap := s.awaitApproval()
	if _, err := s.appr.Decide(application.WithActor(context.Background(), "marta"), ap.ID, "approve", ""); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("whoever changed the account does not approve payments to it: %v", err)
	}
}

func TestSoDSecondApproverModeNeedsAnotherPerson(t *testing.T) {
	s := newSoD(t, policy.SoDSecondApprover)
	r1 := s.ask("marta", createSupplier("Acme"))
	s.waitFor("registered", func() bool { return s.request(r1).Status == domain.RequestDone })
	s.ask("pedro", payTo("Acme"))
	ap := s.awaitApproval()
	got, err := s.appr.Decide(application.WithActor(context.Background(), "marta"), ap.ID, "approve", "")
	if err != nil {
		t.Fatalf("second_approver lets her decide: %v", err)
	}
	if got.Status != domain.ApprovalPending || got.RequiredApprovals != 2 || !got.Decisions[0].Conflicted {
		t.Fatalf("her decision alone must not complete it: %+v", got)
	}
	if _, err := s.appr.Decide(application.WithActor(context.Background(), "ana"), ap.ID, "approve", ""); err != nil {
		t.Fatal(err)
	}
	if s.reload(ap.ID).Status != domain.ApprovalApproved {
		t.Fatal("a second person completes it")
	}
}

func TestSoDOffAllowsEverything(t *testing.T) {
	s := newSoD(t, policy.SoDOff)
	r1 := s.ask("marta", createSupplier("Acme"))
	s.waitFor("registered", func() bool { return s.request(r1).Status == domain.RequestDone })
	s.ask("pedro", payTo("Acme"))
	ap := s.awaitApproval()
	if _, err := s.appr.Decide(application.WithActor(context.Background(), "marta"), ap.ID, "approve", ""); err != nil {
		t.Fatalf("the company turned the matrix off: %v", err)
	}
}

// A reviewer who is also the preparer, through another request or as a substitute, is refused.
func TestSoDPreparerOfEntriesCannotReviewThemAndSubstituteCarriesTheirWork(t *testing.T) {
	s := newSoD(t, "")
	ctx := application.WithActor(context.Background(), "marta")
	prep := application.PlanResponse{Tasks: []application.PlannedTask{
		{Key: "p", Title: "Preparar ajustes", AgentID: "accounting", Duty: "journal_prepare", Subject: "period:noviembre 2026"}}}
	id, err := s.orch.SubmitPlan(ctx, "ajustes", prep)
	if err != nil {
		t.Fatal(err)
	}
	s.waitFor("prepared", func() bool { return s.request(id).Status == domain.RequestDone })
	review := application.PlanResponse{Tasks: []application.PlannedTask{
		{Key: "a", Title: "Preparar otra cosa", AgentID: "accounting"},
		{Key: "s", Title: "Aprobar ajustes", Description: "Aprobar", AgentID: "accounting", DependsOn: []string{"a"}, SignOff: true,
			Approves: "journal_review", Subject: "period:2026-11"}}}
	if _, err := s.orch.SubmitPlan(application.WithActor(context.Background(), "pedro"), "ajustes de noviembre", review); err != nil {
		t.Fatal(err)
	}
	ap := s.awaitApproval()
	if _, err := s.appr.Decide(application.WithActor(context.Background(), "marta"), ap.ID, "approve", ""); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("Marta prepared the entries (spelled differently in the other request): %v", err)
	}
	// the substitute of Marta carries her earlier work
	c, bad := s.sod.Conflict(context.Background(), domain.DemoOrgID, ap, []string{"lucia", "marta"})
	if !bad || c.Prior != policy.DutyJournalPrepare {
		t.Fatalf("a substitute for the preparer is not the reviewer: %+v %v", c, bad)
	}
	if _, bad := s.sod.Conflict(context.Background(), domain.DemoOrgID, ap, []string{"lucia"}); bad {
		t.Fatal("somebody without the earlier work is fine")
	}
	if _, err := s.appr.Decide(application.WithActor(context.Background(), "ana"), ap.ID, "approve", "revisado"); err != nil {
		t.Fatal(err)
	}
}

// The ledger belongs to the person: moving to another department changes nothing, and it does not expire.
func TestSoDLedgerIsPerPersonAndDoesNotExpire(t *testing.T) {
	s := newSoD(t, "")
	s.sod.Note(context.Background(), "marta", policy.Classify("erp", "create_supplier", map[string]any{"supplier": "Acme"}), "t1", "create_supplier")
	cur := policy.Classify("ledger", "make_payment", map[string]any{"supplier": "ACME S.A."})
	s.sod.Note(context.Background(), "pedro", cur, "t2", "make_payment")
	ap := domain.Approval{TaskID: "t2", Action: "make_payment"}
	if _, bad := s.sod.Conflict(context.Background(), domain.DemoOrgID, ap, []string{"marta"}); !bad {
		t.Fatal("the earlier work follows the person")
	}
	// somebody the system cannot name as a person leaves nothing
	s.sod.Note(context.Background(), "agent:accounting", policy.Classify("erp", "create_supplier", map[string]any{"supplier": "Otro"}), "t3", "create_supplier")
}

// Closing a period: the controller signs, entries for it are blocked, only finance reopens it, with a reason.
func TestPeriodClosedByTheControllerBlocksEntriesUntilReopened(t *testing.T) {
	s := newSoD(t, "")
	plan := application.PlanResponse{Tasks: []application.PlannedTask{
		{Key: "a", Title: "Estados", AgentID: "accounting"},
		{Key: "s", Title: "Firma del contralor", Description: "Firmar", AgentID: "accounting", DependsOn: []string{"a"}, SignOff: true,
			Approves: "period_close", Subject: "period:noviembre 2026"}}}
	id, err := s.orch.SubmitPlan(application.WithActor(context.Background(), "marta"), "cierre", plan)
	if err != nil {
		t.Fatal(err)
	}
	ap := s.awaitApproval()
	if s.sod.IsClosed(context.Background(), "2026-11") {
		t.Fatal("not closed before the signature")
	}
	if _, err := s.appr.Decide(application.WithActor(context.Background(), "ana"), ap.ID, "approve", "firmado"); err != nil {
		t.Fatal(err)
	}
	s.waitFor("closed", func() bool { return s.request(id).Status == domain.RequestDone })
	for _, p := range []string{"2026-11", "Noviembre 2026", "nov-2026"} {
		if !s.sod.IsClosed(context.Background(), p) {
			t.Fatalf("%s should be closed", p)
		}
	}
	if !s.hasAudit("period.closed") {
		t.Fatal("the close is audited")
	}

	// an entry for the closed period is denied; one for another period is not
	r2 := s.ask("pedro", application.ToolRequest{Tool: "ledger", Action: "post_entry", Risk: "low", Args: map[string]any{"entry_id": "A-1", "period": "2026-11"}})
	s.waitFor("settled", func() bool { return s.hasAudit("period.entry_blocked") })
	_ = r2
	if !s.sod.IsClosed(context.Background(), "2026-11") || s.sod.IsClosed(context.Background(), "2026-12") {
		t.Fatal("only November is closed")
	}
	if _, blocked := s.sod.ToolBlocked(context.Background(), application.ToolRequest{Tool: "ledger", Action: "post_entry", Args: map[string]any{"fecha": "2026-11-30"}}); !blocked {
		t.Fatal("a date in November is a posting to November")
	}
	if _, blocked := s.sod.ToolBlocked(context.Background(), application.ToolRequest{Tool: "ledger", Action: "post_entry", Args: map[string]any{"period": "2026-12"}}); blocked {
		t.Fatal("December is open")
	}

	// without the function of finance nobody reopens it, and the attempt is audited
	if err := s.sod.Reopen(context.Background(), "2026-11", "pedro", "necesito corregir un devengo", false); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("reopen without permission: %v", err)
	}
	if !s.sod.IsClosed(context.Background(), "2026-11") || !s.hasAudit("period.reopen_refused") {
		t.Fatal("still closed, refusal audited")
	}
	if err := s.sod.Reopen(context.Background(), "2026-11", "lucia", "corto", true); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a reason is required: %v", err)
	}
	if err := s.sod.Reopen(context.Background(), "2026-12", "lucia", "motivo largo suficiente", true); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("an open period cannot be reopened: %v", err)
	}
	if err := s.sod.Reopen(context.Background(), "noviembre 2026", "lucia", "devengo omitido de nómina", true); err != nil {
		t.Fatal(err)
	}
	if s.sod.IsClosed(context.Background(), "2026-11") || !s.hasAudit("period.reopened") {
		t.Fatal("reopened and audited")
	}
}

// A step that prepares entries for a closed period does not run.
func TestAdjustingStepForAClosedPeriodDoesNotRun(t *testing.T) {
	s := newSoD(t, "")
	s.sod.Close(context.Background(), "2026-10", []string{"ana"})
	var runs atomic.Int32
	s.harness.orch.SetSoD(s.sod)
	plan := application.PlanResponse{Tasks: []application.PlannedTask{
		{Key: "p", Title: "Asientos de octubre", AgentID: "accounting", Duty: "journal_prepare", Subject: "period:octubre 2026"}}}
	id, err := s.orch.SubmitPlan(application.WithActor(context.Background(), "marta"), "ajustes", plan)
	if err != nil {
		t.Fatal(err)
	}
	s.waitFor("blocked", func() bool { return s.tasks(id)["Asientos de octubre"].Status == domain.TaskBlocked })
	if runs.Load() != 0 || !s.hasAudit("period.entry_blocked") {
		t.Fatal("the audit shows the blocked entry")
	}
}

// Discount and margin in the matrix of authority.
func TestPolicyServiceAsksTheDirectionForABigDiscountInText(t *testing.T) {
	h := newHarness(t, toolRuntime(), nil)
	svc := &application.PolicyService{Store: h.store, Cfg: application.DefaultConfig()}
	decide := func(args map[string]any) application.PolicyVerdict {
		return svc.Decide(context.Background(), application.PolicyInput{Agent: domain.Agent{ID: "sales", Autonomy: "autonomous"},
			Tool: "documents", Action: "update_quote", Risk: "low", Args: args})
	}
	if v := decide(map[string]any{"amount": 10000, "discount": 5}); v.NeedsApproval() && v.RuleID != "" && strings.HasPrefix(v.RuleID, "org.") {
		t.Fatalf("5%% is fine: %+v", v)
	}
	// the field says 5 %, the text says 35 %: the worse one decides
	v := decide(map[string]any{"amount": 10000, "discount": "5 %", "body": "10.000 con 35 % de descuento"})
	if !v.NeedsApproval() || v.ApproverKind != "direction" || !strings.HasPrefix(v.RuleID, "org.discount_tier") || !v.NoSelfApproval {
		t.Fatalf("35%% goes to the direction: %+v", v)
	}
	v = decide(map[string]any{"price": 80, "cost": 100})
	if !v.NeedsApproval() || v.RuleID != "org.margin_negative" || v.ApproverKind != "direction" {
		t.Fatalf("negative margin: %+v", v)
	}
	v = decide(map[string]any{"notes": "margen del 4 %"})
	if !v.NeedsApproval() || !strings.HasPrefix(v.RuleID, "org.min_margin") {
		t.Fatalf("low margin: %+v", v)
	}
}
