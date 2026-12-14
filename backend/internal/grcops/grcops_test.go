package grcops

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/bizrec/biztest"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

var ctx = context.Background()

const (
	cum = "d-cum" // Cumplimiento, riesgos y auditoría interna
	fin = "d-fin"
	ope = "d-ope"
)

var (
	clead = bizrec.Actor{ID: "u-clead"}
	aud1  = bizrec.Actor{ID: "u-aud1"}
	aud2  = bizrec.Actor{ID: "u-aud2"}
	flead = bizrec.Actor{ID: "u-flead"}
	fin1  = bizrec.Actor{ID: "u-fin1"}
	ope1  = bizrec.Actor{ID: "u-ope1"}
)

func newSvc(t *testing.T) (*Service, *time.Time) {
	now := time.Date(2026, 12, 14, 10, 0, 0, 0, time.UTC)
	core := biztest.CoreFor(t, &now, biztest.Trade{
		Depts: []offices.Dept{{ID: cum, Name: "Cumplimiento y auditoría", HeadUser: "u-clead"}, {ID: fin, Name: "Finanzas", HeadUser: "u-flead"}, {ID: ope, Name: "Operaciones"}},
		Place: map[string]string{"u-clead": cum, "u-aud1": cum, "u-aud2": cum, "u-flead": fin, "u-fin1": fin, "u-ope1": ope},
		People: []offices.Person{{UserID: "u-owner", Name: "Dueña", Admin: true}, {UserID: "u-clead"}, {UserID: "u-aud1"}, {UserID: "u-aud2"},
			{UserID: "u-flead"}, {UserID: "u-fin1"}, {UserID: "u-ope1"}},
	})
	return New(core), &now
}

func is(err error, base error, code string) bool {
	c, ok := bizrec.CodeOf(err)
	return errors.Is(err, base) && ok && c == code
}

func control(t *testing.T, s *Service) Control {
	t.Helper()
	c, err := s.SaveControl(ctx, biztest.Org, aud1, "", ControlInput{OfficeID: cum, Code: "C-AP-01", Name: "Aprobación de pagos", OwnerID: "u-flead", AreaOfficeID: fin, Frequency: "quarterly", Type: "preventive", Key: true})
	if err != nil {
		t.Fatal(err)
	}
	return c
}

func TestAnAuditorNeverAuditsTheirOwnDepartment(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	base := AuditInput{OfficeID: cum, Title: "Cuentas por pagar", AreaOfficeID: fin, Year: 2027, Quarter: 1, LeadAuditorID: "u-aud2"}
	if _, err := s.PlanAudit(ctx, o, aud1, base); err != nil {
		t.Fatalf("a normal audit: %v", err)
	}
	own := base
	own.AreaOfficeID = cum // auditing the department that keeps the plan
	if _, err := s.PlanAudit(ctx, o, aud1, own); !is(err, domain.ErrForbidden, "grc_independence") {
		t.Fatalf("an auditor audited their own department: %v", err)
	}
	// the lead auditor belongs to the audited area
	inside := base
	inside.LeadAuditorID = "u-fin1"
	if _, err := s.PlanAudit(ctx, o, aud1, inside); !is(err, domain.ErrForbidden, "grc_independence") {
		t.Fatalf("a member of the area led its audit: %v", err)
	}
	// a control of the auditor's own department cannot be tested by them either
	oc, err := s.SaveControl(ctx, o, aud1, "", ControlInput{OfficeID: cum, Code: "C-INT-1", Name: "Revisión de políticas", OwnerID: "u-clead", AreaOfficeID: cum, Frequency: "annual", Type: "detective"})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.RecordTest(ctx, o, aud2, TestInput{ControlID: oc.ID, Period: "2026-Q4", Population: 10, SampleSize: 5, Evidence: []string{"/x"}, Result: ResultEffective}); !is(err, domain.ErrForbidden, "grc_independence") {
		t.Fatalf("an auditor tested a control of their own department: %v", err)
	}
	// nor can a person of another department write in the audit department
	if _, err := s.PlanAudit(ctx, o, fin1, base); !is(err, domain.ErrForbidden, "ofi_other_office") {
		t.Fatalf("finance planned an internal audit: %v", err)
	}
}

func TestControlTestsNeedASampleEvidenceAndAnIndependentTester(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	c := control(t, s)
	base := TestInput{ControlID: c.ID, Period: "2026-Q4", Population: 120, SampleSize: 25, Evidence: []string{"/Auditoría/muestra.xlsx"}, Result: ResultEffective}
	bad := base
	bad.Exceptions = 2
	if _, err := s.RecordTest(ctx, o, aud1, bad); !is(err, domain.ErrInvalid, "grc_result_vs_sample") {
		t.Fatalf("effective with exceptions: %v", err)
	}
	bad = base
	bad.Evidence = nil
	if _, err := s.RecordTest(ctx, o, aud1, bad); !is(err, domain.ErrInvalid, "grc_evidence_required") {
		t.Fatalf("effective without evidence: %v", err)
	}
	bad = base
	bad.SampleSize = 500
	if _, err := s.RecordTest(ctx, o, aud1, bad); !is(err, domain.ErrInvalid, "grc_bad_sample") {
		t.Fatalf("sample over the population: %v", err)
	}
	// the owner of the control does not test it (the control belongs to the leader of Finanzas, who cannot even read this)
	if _, err := s.RecordTest(ctx, o, flead, base); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("the owner tested their control: %v", err)
	}
	own, _ := s.SaveControl(ctx, o, aud2, "", ControlInput{OfficeID: cum, Code: "C-2", Name: "Conciliación", OwnerID: "u-aud1", AreaOfficeID: fin, Frequency: "monthly", Type: "detective"})
	if _, err := s.RecordTest(ctx, o, aud1, TestInput{ControlID: own.ID, Period: "2026-11", Population: 1, SampleSize: 1, Evidence: []string{"/x"}, Result: ResultEffective}); !is(err, domain.ErrForbidden, "grc_sod") {
		t.Fatalf("the control owner tested it: %v", err)
	}
	if _, err := s.RecordTest(ctx, o, aud1, base); err != nil {
		t.Fatal(err)
	}
	cs, _ := s.Controls(ctx, o, aud1, cum)
	var got Control
	for _, x := range cs {
		if x.ID == c.ID {
			got = x
		}
	}
	if got.LastTest == nil || got.LastTest.Result != ResultEffective || got.TestOverdue {
		t.Fatalf("control = %+v", got)
	}
}

func TestFindingsAreFollowedToTheEndAndNobodyClosesTheirOwn(t *testing.T) {
	s, now := newSvc(t)
	o := biztest.Org
	au, err := s.PlanAudit(ctx, o, aud1, AuditInput{OfficeID: cum, Title: "Cuentas por pagar", AreaOfficeID: fin, Year: 2026, Quarter: 4, LeadAuditorID: "u-aud1"})
	if err != nil {
		t.Fatal(err)
	}
	in := FindingInput{AuditID: au.ID, Title: "Pagos sin segundo aprobador", Severity: "high", OwnerID: "u-flead", Condition: "12 pagos"}
	if _, err := s.RaiseFinding(ctx, o, aud1, in); !is(err, domain.ErrConflict, "ofi_bad_state") {
		t.Fatalf("a finding before the fieldwork: %v", err)
	}
	s.AdvanceAudit(ctx, o, aud1, au.ID)
	if _, err := s.AddFieldwork(ctx, o, aud1, au.ID, "Se tomó una muestra de 25 pagos."); err != nil {
		t.Fatal(err)
	}
	f, err := s.RaiseFinding(ctx, o, aud1, in)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.AgreePlan(ctx, o, aud1, f.ID, []ActionInput{{Text: "Exigir segunda firma", OwnerID: "u-fin1", Due: "2026-12-01"}}); !is(err, domain.ErrInvalid, "grc_action_date") {
		t.Fatalf("an action in the past: %v", err)
	}
	if _, err := s.AgreePlan(ctx, o, aud1, f.ID, []ActionInput{{Text: "Exigir segunda firma", OwnerID: "", Due: "2027-01-31"}}); !is(err, domain.ErrInvalid, "grc_owner_required") {
		t.Fatalf("an action without an owner: %v", err)
	}
	if _, err := s.CloseFinding(ctx, o, aud1, f.ID, "ok"); !is(err, domain.ErrConflict, "grc_not_ready_to_close") {
		t.Fatalf("closed without a plan: %v", err)
	}
	if f, err = s.AgreePlan(ctx, o, aud1, f.ID, []ActionInput{{Text: "Exigir segunda firma", OwnerID: "u-fin1", Due: "2027-01-31"}, {Text: "Capacitar", OwnerID: "u-aud2", Due: "2027-01-15"}}); err != nil || f.Status != FindPlanAgreed {
		t.Fatalf("plan: %+v %v", f, err)
	}
	// the owner of an action sees only their action, and nobody else's
	mine, _ := s.MyActions(ctx, o, fin1)
	if len(mine) != 1 || mine[0].Text != "Exigir segunda firma" {
		t.Fatalf("my actions = %+v", mine)
	}
	if other, _ := s.MyActions(ctx, o, ope1); len(other) != 0 {
		t.Fatalf("somebody else sees actions: %+v", other)
	}
	if l, _ := s.Findings(ctx, o, fin1, ""); len(l) != 0 {
		t.Fatalf("the action owner reads the audit file: %+v", l)
	}
	if _, err := s.CompleteAction(ctx, o, ope1, f.ID, f.Actions[0].ID, ""); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("somebody completed an action that is not theirs: %v", err)
	}
	if f, err = s.CompleteAction(ctx, o, fin1, f.ID, f.Actions[0].ID, "Hecho en el sistema"); err != nil || f.Status != FindInProgress {
		t.Fatalf("complete: %+v %v", f, err)
	}
	*now = now.AddDate(0, 0, 40) // the second action is overdue now
	fl, _ := s.Findings(ctx, o, aud1, cum)
	if len(fl) != 1 || fl[0].Overdue != 1 {
		t.Fatalf("overdue = %+v", fl)
	}
	sum, _ := s.Summary(ctx, o, aud1, cum)
	if sum.ActionsOverdue != 1 || sum.FindingsOpen != 1 {
		t.Fatalf("summary = %+v", sum)
	}
	// the second action is done by an auditor of the department: that person cannot verify the closure
	if f, err = s.CompleteAction(ctx, o, aud2, f.ID, f.Actions[1].ID, ""); err != nil || f.Status != FindVerification {
		t.Fatalf("second: %+v %v", f, err)
	}
	if _, err := s.CloseFinding(ctx, o, aud2, f.ID, "verificado"); !is(err, domain.ErrForbidden, "grc_sod") {
		t.Fatalf("who owned an action closed the finding: %v", err)
	}
	if _, err := s.CloseFinding(ctx, o, fin1, f.ID, "verificado"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("the auditee closed it: %v", err)
	}
	if f, err = s.CloseFinding(ctx, o, aud1, f.ID, "Se revisó la evidencia."); err != nil || f.Status != FindClosed {
		t.Fatalf("close: %+v %v", f, err)
	}
}

func TestADeficientTestRaisesAFindingOnce(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	c := control(t, s)
	tt, err := s.RecordTest(ctx, o, aud1, TestInput{ControlID: c.ID, Period: "2026-Q4", Population: 100, SampleSize: 20, Exceptions: 3, Result: ResultDeficient, Deficiency: &Deficiency{Severity: "significant", Description: "3 pagos sin aprobación"}})
	if err != nil {
		t.Fatal(err)
	}
	f, err := s.RaiseFinding(ctx, o, aud1, FindingInput{TestID: tt.ID, Title: "Pagos sin aprobación", Severity: "medium", OwnerID: "u-flead"})
	if err != nil || f.AreaOfficeID != fin {
		t.Fatalf("finding = %+v %v", f, err)
	}
	if _, err := s.RaiseFinding(ctx, o, aud1, FindingInput{TestID: tt.ID, Title: "otra vez", Severity: "low", OwnerID: "u-flead"}); !is(err, domain.ErrConflict, "grc_test_no_finding") {
		t.Fatalf("a second finding from the same test: %v", err)
	}
}

func TestRiskRegisterRulesAndOtherOffices(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	in := RiskInput{OfficeID: cum, Title: "Fuga de datos de clientes", Category: "security", OwnerID: "u-clead", Inherent: Rating{4, 5}, Residual: Rating{2, 3}, Treatment: "mitigate", ReviewBy: "2027-03-31"}
	r, err := s.SaveRisk(ctx, o, aud1, "", in)
	if err != nil || r.InherentLevel != "critical" || r.ResidualScore != 6 || r.ResidualLevel != "medium" {
		t.Fatalf("risk = %+v %v", r, err)
	}
	worse := in
	worse.Residual = Rating{5, 5}
	if _, err := s.SaveRisk(ctx, o, aud1, "", worse); !is(err, domain.ErrInvalid, "grc_residual_above_inherent") {
		t.Fatalf("residual above inherent without a reason: %v", err)
	}
	noOwner := in
	noOwner.OwnerID = ""
	if _, err := s.SaveRisk(ctx, o, aud1, "", noOwner); !is(err, domain.ErrInvalid, "grc_owner_required") {
		t.Fatalf("risk without an owner: %v", err)
	}
	past := in
	past.ReviewBy = "2026-01-01"
	if _, err := s.SaveRisk(ctx, o, aud1, "", past); !is(err, domain.ErrInvalid, "grc_review_date") {
		t.Fatalf("review in the past: %v", err)
	}
	// the owner does not accept their own risk; the leader who did not create it, can, with a reason
	if _, err := s.AcceptRisk(ctx, o, clead, r.ID); !is(err, domain.ErrForbidden, "grc_sod") {
		t.Fatalf("owner accepted: %v", err)
	}
	// the register of another office is not theirs
	for _, who := range []bizrec.Actor{fin1, ope1, flead} {
		if l, _ := s.Risks(ctx, o, who, ""); len(l) != 0 {
			t.Fatalf("%s sees the risk register of another office: %+v", who.ID, l)
		}
		if _, err := s.SaveRisk(ctx, o, who, r.ID, in); !errors.Is(err, domain.ErrNotFound) {
			t.Fatalf("%s changed a risk of another office: %v", who.ID, err)
		}
		if _, err := s.SaveRisk(ctx, o, who, "", in); !is(err, domain.ErrForbidden, "ofi_other_office") {
			t.Fatalf("%s wrote a risk in another office: %v", who.ID, err)
		}
	}
	// an overdue review is marked
	s.Now = func() time.Time { return time.Date(2027, 6, 1, 0, 0, 0, 0, time.UTC) }
	l, _ := s.Risks(ctx, o, aud1, cum)
	if len(l) != 1 || !l[0].ReviewOverdue {
		t.Fatalf("risks = %+v", l)
	}
}

func TestPolicyAttestationIsPersonalAndSealedFromTheRest(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	c, err := s.OpenCampaign(ctx, o, aud1, CampaignInput{OfficeID: cum, Title: "Código de conducta", Version: "v3", Due: "2026-12-31", Audience: []string{"u-fin1", "u-ope1"}})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.OpenCampaign(ctx, o, aud1, CampaignInput{OfficeID: cum, Title: "x", Version: "v1", Due: "2026-12-31", Audience: []string{"u-nadie"}}); !is(err, domain.ErrInvalid, "grc_audience_required") {
		t.Fatalf("a person that does not exist: %v", err)
	}
	if _, err := s.Attest(ctx, o, flead, c.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("somebody outside the audience attested: %v", err)
	}
	if my, _ := s.MyAttestations(ctx, o, ope1); len(my) != 1 || my[0].Title != "Código de conducta" {
		t.Fatalf("my attestations = %+v", my)
	}
	if c, err = s.Attest(ctx, o, ope1, c.ID); err != nil || c.Done != 1 || len(c.Pending) != 1 || c.Pending[0] != "u-fin1" {
		t.Fatalf("attest: %+v %v", c, err)
	}
	if _, err := s.Attest(ctx, o, ope1, c.ID); !is(err, domain.ErrConflict, "grc_already_attested") {
		t.Fatalf("twice: %v", err)
	}
	if l, _ := s.Campaigns(ctx, o, ope1, ""); len(l) != 0 {
		t.Fatalf("an attesting person reads the department's campaigns: %+v", l)
	}
	if my, _ := s.MyAttestations(ctx, o, ope1); len(my) != 0 {
		t.Fatalf("still pending after attesting: %+v", my)
	}
	sum, _ := s.Summary(ctx, o, aud1, cum)
	if sum.CampaignsActive != 1 || sum.AttestationPct != 50 {
		t.Fatalf("summary = %+v", sum)
	}
}
