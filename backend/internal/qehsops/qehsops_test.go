package qehsops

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
	qua = "d-qua" // Calidad y EHS
	ope = "d-ope"
	fin = "d-fin"
)

var (
	qlead = bizrec.Actor{ID: "u-qlead"}
	q1    = bizrec.Actor{ID: "u-q1"}
	q2    = bizrec.Actor{ID: "u-q2"}
	olead = bizrec.Actor{ID: "u-olead"}
	o1    = bizrec.Actor{ID: "u-o1"}
	f1    = bizrec.Actor{ID: "u-f1"}
)

func newSvc(t *testing.T) (*Service, *time.Time) {
	now := time.Date(2026, 12, 14, 10, 0, 0, 0, time.UTC)
	core := biztest.CoreFor(t, &now, biztest.Trade{
		Depts: []offices.Dept{{ID: qua, Name: "Calidad y EHS", HeadUser: "u-qlead"}, {ID: ope, Name: "Operaciones", HeadUser: "u-olead"}, {ID: fin, Name: "Finanzas"}},
		Place: map[string]string{"u-qlead": qua, "u-q1": qua, "u-q2": qua, "u-olead": ope, "u-o1": ope, "u-f1": fin},
		People: []offices.Person{{UserID: "u-owner", Name: "Dueña", Admin: true}, {UserID: "u-qlead"}, {UserID: "u-q1"}, {UserID: "u-q2"},
			{UserID: "u-olead"}, {UserID: "u-o1"}, {UserID: "u-f1"}},
	})
	s := New(core)
	s.CanAttach = func(_ context.Context, _ string, a bizrec.Actor, path string) bool {
		return path == "/Operaciones/foto.jpg" && a.ID == "u-o1"
	}
	return s, &now
}

func is(err error, base error, code string) bool {
	c, ok := bizrec.CodeOf(err)
	return errors.Is(err, base) && ok && c == code
}

func TestIncidentsAreReportedFromTheOwnDepartmentToQualityOnly(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	ok := IncidentInput{OfficeID: qua, SiteOfficeID: ope, Type: "near_miss", OccurredOn: "2026-12-13", OccurredTime: "14:30", Location: "Almacén 2", Description: "Una caja cayó del anaquel sin tocar a nadie.", Photos: []string{"/Operaciones/foto.jpg"}}
	// somebody of Finanzas reports an incident of Operaciones: not theirs to report
	if _, err := s.ReportIncident(ctx, o, f1, ok); !is(err, domain.ErrForbidden, "ofi_other_office") {
		t.Fatalf("a report from another office: %v", err)
	}
	// the report goes to Quality/EHS, not to any department
	wrong := ok
	wrong.OfficeID = fin
	if _, err := s.ReportIncident(ctx, o, o1, wrong); !is(err, domain.ErrInvalid, "qe_not_ehs_office") {
		t.Fatalf("a report to a department that is not EHS: %v", err)
	}
	// a photo the person cannot read is refused
	bad := ok
	bad.Photos = []string{"/Finanzas/nomina.pdf"}
	if _, err := s.ReportIncident(ctx, o, o1, bad); !is(err, domain.ErrInvalid, "qe_attachment") {
		t.Fatalf("a photo of somebody else's files: %v", err)
	}
	future := ok
	future.OccurredOn = "2027-02-01"
	if _, err := s.ReportIncident(ctx, o, o1, future); !is(err, domain.ErrInvalid, "ofi_bad_date") {
		t.Fatalf("a future incident: %v", err)
	}
	inc, err := s.ReportIncident(ctx, o, o1, ok)
	if err != nil || inc.ReviewLegal {
		t.Fatalf("report = %+v %v", inc, err)
	}
	// who sees it: the reporter, the leader of the site and Quality; not Finanzas
	for who, want := range map[string]int{"u-o1": 1, "u-olead": 1, "u-q1": 1, "u-qlead": 1, "u-f1": 0} {
		l, _ := s.Incidents(ctx, o, bizrec.Actor{ID: who}, "")
		if len(l) != want {
			t.Errorf("%s sees %d incidents, want %d", who, len(l), want)
		}
	}
	if _, err := s.InvestigateIncident(ctx, o, o1, inc.ID, "x", "", 0); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("the reporter investigated their own report: %v", err)
	}
	// an accident with injuries goes to the advisor's review
	acc := ok
	acc.Type, acc.Injured, acc.Photos = "accident", 1, nil
	a2, _ := s.ReportIncident(ctx, o, o1, acc)
	if !a2.ReviewLegal {
		t.Fatal("an accident with an injured person must be flagged for the advisor")
	}
	if inc, err = s.InvestigateIncident(ctx, o, q1, inc.ID, "Anaquel sin tope", "Revisar topes", 0); err != nil || inc.Status != IncInvestigating {
		t.Fatalf("investigate: %+v %v", inc, err)
	}
	if _, err := s.CloseIncident(ctx, o, q1, inc.ID); !is(err, domain.ErrForbidden, "qe_sod") {
		t.Fatalf("the investigator closed it: %v", err)
	}
	if _, err := s.CloseIncident(ctx, o, q2, inc.ID); err != nil {
		t.Fatal(err)
	}
}

func TestCAPARequiresRootCauseThenPlanThenAnEffectivenessCheckByAnotherPerson(t *testing.T) {
	s, now := newSvc(t)
	o := biztest.Org
	n, err := s.RaiseNC(ctx, o, q1, NCInput{OfficeID: qua, Title: "Lote con rebabas", Source: "customer", Description: "El cliente devolvió 40 piezas.", Severity: "major", DetectedOn: "2026-12-10", OwnerID: "u-olead"})
	if err != nil {
		t.Fatal(err)
	}
	plan := []ActionInput{{Text: "Cambiar el molde", OwnerID: "u-o1", Due: "2027-01-10"}}
	if _, err := s.SetPlan(ctx, o, q1, n.ID, plan); !is(err, domain.ErrConflict, "qe_root_cause_first") {
		t.Fatalf("a plan without root cause: %v", err)
	}
	if _, err := s.SetRootCause(ctx, o, q1, n.ID, RootCause{Method: "5whys", Text: "El molde se desgastó: no había mantenimiento preventivo."}); err != nil {
		t.Fatal(err)
	}
	if _, err := s.SetPlan(ctx, o, q1, n.ID, []ActionInput{{Text: "x", OwnerID: "u-o1", Due: "2020-01-01"}}); !is(err, domain.ErrInvalid, "qe_action_date") {
		t.Fatalf("a date in the past: %v", err)
	}
	if n, err = s.SetPlan(ctx, o, q1, n.ID, plan); err != nil {
		t.Fatal(err)
	}
	// the action owner works from Operaciones: they reach their step, not the register
	if my, _ := s.MyActions(ctx, o, o1); len(my) != 1 {
		t.Fatalf("my actions = %+v", my)
	}
	if l, _ := s.NCs(ctx, o, o1, ""); len(l) != 0 {
		t.Fatalf("the action owner reads the register: %+v", l)
	}
	if _, err := s.CompleteAction(ctx, o, f1, n.ID, n.Actions[0].ID, ""); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("a stranger completed the step: %v", err)
	}
	if n, err = s.CompleteAction(ctx, o, o1, n.ID, n.Actions[0].ID, "Molde cambiado"); err != nil || n.Status != NCVerification || n.Effectiveness == nil {
		t.Fatalf("complete: %+v %v", n, err)
	}
	// too early, then by the wrong people, then not effective and back to the analysis
	if _, err := s.VerifyEffectiveness(ctx, o, q1, n.ID, true, "ok"); !is(err, domain.ErrConflict, "qe_too_early") {
		t.Fatalf("verified before the wait: %v", err)
	}
	*now = now.AddDate(0, 0, 31)
	if _, err := s.VerifyEffectiveness(ctx, o, o1, n.ID, true, "ok"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("the action owner verified: %v", err)
	}
	if n, err = s.VerifyEffectiveness(ctx, o, q1, n.ID, false, "Siguen saliendo piezas con rebaba."); err != nil || n.Status != NCAnalysis || n.Reopened != 1 || len(n.PastActions) != 1 {
		t.Fatalf("not effective: %+v %v", n, err)
	}
	if n, err = s.SetPlan(ctx, o, q1, n.ID, []ActionInput{{Text: "Mantenimiento preventivo mensual", OwnerID: "u-q2", Due: "2027-03-01"}}); err != nil {
		t.Fatal(err)
	}
	if n, err = s.CompleteAction(ctx, o, q2, n.ID, n.Actions[0].ID, ""); err != nil {
		t.Fatal(err)
	}
	*now = now.AddDate(0, 0, 35)
	if _, err := s.VerifyEffectiveness(ctx, o, q2, n.ID, true, "ok"); !is(err, domain.ErrForbidden, "qe_sod") {
		t.Fatalf("who did the action verified it: %v", err)
	}
	if n, err = s.VerifyEffectiveness(ctx, o, q1, n.ID, true, "Sin devoluciones en 35 días."); err != nil || n.Status != NCClosed {
		t.Fatalf("close: %+v %v", n, err)
	}
}

func TestAnExpiredProcedureIsNotCited(t *testing.T) {
	s, now := newSvc(t)
	o := biztest.Org
	in := DocInput{OfficeID: qua, Code: "SOP-014", Title: "Bloqueo y etiquetado", OwnerID: "u-q2", Version: "1", EffectiveFrom: "2026-01-01", ValidUntil: "2026-12-31", AppliesTo: []string{ope}}
	d, err := s.SaveDoc(ctx, o, q1, in)
	if err != nil || d.Validity != ValidDraft {
		t.Fatalf("draft = %+v %v", d, err)
	}
	if _, err := s.Cite(ctx, o, q1, d.ID); !is(err, domain.ErrConflict, "qe_doc_draft") {
		t.Fatalf("a draft was cited: %v", err)
	}
	if _, err := s.ApproveDoc(ctx, o, q1, d.ID); !is(err, domain.ErrForbidden, "qe_sod") {
		t.Fatalf("the author approved: %v", err)
	}
	if _, err := s.ApproveDoc(ctx, o, q2, d.ID); !is(err, domain.ErrForbidden, "qe_sod") {
		t.Fatalf("the owner approved: %v", err)
	}
	if d, err = s.ApproveDoc(ctx, o, qlead, d.ID); err != nil || d.Validity != ValidCurrent {
		t.Fatalf("approve: %+v %v", d, err)
	}
	if _, err := s.Cite(ctx, o, o1, d.ID); err != nil {
		t.Fatalf("a person of an applicable department could not cite the current one: %v", err)
	}
	if _, err := s.Cite(ctx, o, f1, d.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("Finanzas cited a procedure that does not apply to it: %v", err)
	}
	// new version replaces it; the old one is obsolete
	v2 := in
	v2.Version, v2.Supersedes, v2.ValidUntil = "2", d.ID, "2027-12-31"
	n2, err := s.SaveDoc(ctx, o, q1, v2)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.ApproveDoc(ctx, o, qlead, n2.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Cite(ctx, o, q1, d.ID); !is(err, domain.ErrConflict, "qe_doc_obsolete") {
		t.Fatalf("an obsolete version was cited: %v", err)
	}
	// time passes: the second version expires
	*now = time.Date(2028, 1, 2, 0, 0, 0, 0, time.UTC)
	if _, err := s.Cite(ctx, o, q1, n2.ID); !is(err, domain.ErrConflict, "qe_doc_expired") {
		t.Fatalf("an expired SOP was cited: %v", err)
	}
	// and an expired one no longer shows to the other departments
	if l, _ := s.Docs(ctx, o, o1, ""); len(l) != 0 {
		t.Fatalf("Operaciones still sees an expired procedure: %+v", l)
	}
	if l, _ := s.Docs(ctx, o, q1, qua); len(l) != 2 || l[0].Validity != ValidExpired {
		t.Fatalf("quality's list = %+v", l)
	}
}

func TestInspectionsNeedEveryAnswerAndFailuresRaiseNCs(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	cl, err := s.SaveChecklist(ctx, o, q1, ChecklistInput{OfficeID: qua, Name: "Extintores", Items: []ChecklistItem{{Text: "Sellos íntegros"}, {Text: "Presión en verde", Critical: true}}})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.RecordInspection(ctx, o, q1, InspectionInput{ChecklistID: cl.ID, Place: "Planta", Date: "2026-12-14", Answers: []Answer{{ItemID: cl.Items[0].ID, Result: "ok"}}}); !is(err, domain.ErrInvalid, "qe_inspection_incomplete") {
		t.Fatalf("an incomplete inspection: %v", err)
	}
	if _, err := s.RecordInspection(ctx, o, q1, InspectionInput{ChecklistID: cl.ID, Place: "Planta", Date: "2026-12-14", Answers: []Answer{{ItemID: cl.Items[0].ID, Result: "ok"}, {ItemID: cl.Items[1].ID, Result: "fail"}}}); !is(err, domain.ErrInvalid, "ofi_required") {
		t.Fatalf("a failure without a note: %v", err)
	}
	ins, err := s.RecordInspection(ctx, o, q1, InspectionInput{ChecklistID: cl.ID, SiteOfficeID: ope, Place: "Planta", Date: "2026-12-14", RaiseNC: true, OwnerID: "u-olead",
		Answers: []Answer{{ItemID: cl.Items[0].ID, Result: "ok"}, {ItemID: cl.Items[1].ID, Result: "fail", Note: "Aguja en rojo"}}})
	if err != nil || ins.Result != "fail" || ins.CriticalFail != 1 || len(ins.NCIDs) != 1 {
		t.Fatalf("inspection = %+v %v", ins, err)
	}
	if _, err := s.RecordInspection(ctx, o, f1, InspectionInput{ChecklistID: cl.ID}); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("Finanzas used the checklist of Quality: %v", err)
	}
	ncs, _ := s.NCs(ctx, o, q1, qua)
	if len(ncs) != 1 || ncs[0].Severity != "major" || ncs[0].Source != "inspection" {
		t.Fatalf("ncs = %+v", ncs)
	}
}

func TestCompetenceMatrixAndIndicators(t *testing.T) {
	s, now := newSvc(t)
	o := biztest.Org
	req, err := s.SaveRequirement(ctx, o, qlead, RequirementInput{OfficeID: qua, Position: "Operador de montacargas", Course: "Manejo de montacargas", ValidityMonths: 12, PersonIDs: []string{"u-o1", "u-q2"}})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.SaveRequirement(ctx, o, q1, RequirementInput{OfficeID: qua, Position: "x", Course: "y"}); !is(err, domain.ErrForbidden, "ofi_leader_only") {
		t.Fatalf("a member defined a requirement: %v", err)
	}
	if _, err := s.RecordCompetence(ctx, o, q2, req.ID, "u-q2", "2026-12-01", ""); !is(err, domain.ErrForbidden, "qe_sod") {
		t.Fatalf("a person registered their own competence: %v", err)
	}
	if _, err := s.RecordCompetence(ctx, o, q1, req.ID, "u-f1", "2026-12-01", ""); !is(err, domain.ErrInvalid, "qe_bad_requirement") {
		t.Fatalf("a person who does not hold the position: %v", err)
	}
	if _, err := s.RecordCompetence(ctx, o, q1, req.ID, "u-o1", "2025-12-01", "constancia"); err != nil { // valid until 2026-12-01: expired
		t.Fatal(err)
	}
	m, _ := s.Matrix(ctx, o, q1, qua)
	st := map[string]string{}
	for _, c := range m.Cells {
		st[c.PersonID] = c.State
	}
	if st["u-o1"] != CellExpired || st["u-q2"] != CellMissing || m.Gaps != 2 {
		t.Fatalf("matrix = %+v", m)
	}
	// indicators: a rate needs its denominator
	if _, err := s.ReportIncident(ctx, o, o1, IncidentInput{OfficeID: qua, SiteOfficeID: ope, Type: "accident", OccurredOn: "2026-11-20", Location: "Muelle", Description: "Caída", Injured: 1}); err != nil {
		t.Fatal(err)
	}
	incs, _ := s.Incidents(ctx, o, q1, qua)
	if _, err := s.InvestigateIncident(ctx, o, q1, incs[0].ID, "Piso mojado", "", 5); err != nil {
		t.Fatal(err)
	}
	ind, _ := s.Indicators(ctx, o, q1, qua)
	if ind.Frequency != nil || ind.LostTime != 1 || ind.LostDays != 5 {
		t.Fatalf("indicators without hours = %+v", ind)
	}
	if _, err := s.SaveHours(ctx, o, q1, HoursInput{OfficeID: qua, Period: "2026-11", HoursWorked: 100000, Units: 50000, Defective: 25}); err != nil {
		t.Fatal(err)
	}
	if _, err := s.SaveHours(ctx, o, q1, HoursInput{OfficeID: qua, Period: "2026-11", HoursWorked: 100000, Units: 50000, Defective: 25}); err != nil { // replaces, not duplicates
		t.Fatal(err)
	}
	ind, _ = s.Indicators(ctx, o, q1, qua)
	if ind.Frequency == nil || *ind.Frequency != 2 || *ind.Severity != 10 || ind.PPM == nil || *ind.PPM != 500 {
		t.Fatalf("indicators = %+v", ind)
	}
	_ = now
}

func TestAnIncidentFromTheTabFillsTheReportersOwnDepartment(t *testing.T) {
	s, _ := newSvc(t)
	o := biztest.Org
	in := IncidentInput{OfficeID: qua, Type: "near_miss", OccurredOn: "2026-12-13", Location: "Muelle 2", Description: "Casi se cae una tarima."}
	inc, err := s.ReportIncident(ctx, o, o1, in) // the site is empty: it is the department of the person
	if err != nil || inc.SiteOfficeID != ope {
		t.Fatalf("site = %q %v, want %q", inc.SiteOfficeID, err, ope)
	}
	// somebody of Quality reporting from the tab: their own department is Quality itself
	if inc, err = s.ReportIncident(ctx, o, q1, in); err != nil || inc.SiteOfficeID != qua {
		t.Fatalf("site of a quality person = %q %v", inc.SiteOfficeID, err)
	}
	// somebody who belongs to no department has no site to fill: refused, never guessed
	if _, err := s.ReportIncident(ctx, o, bizrec.Actor{ID: "u-nobody"}, in); err == nil {
		t.Fatal("a person of no department reported an incident")
	}
	// an explicit site still wins and is still checked
	in.SiteOfficeID = fin
	if _, err := s.ReportIncident(ctx, o, o1, in); !is(err, domain.ErrForbidden, "ofi_other_office") {
		t.Fatalf("explicit foreign site: %v", err)
	}
}
