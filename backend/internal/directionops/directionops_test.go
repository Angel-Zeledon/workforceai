package directionops

import (
	"bytes"
	"context"
	"errors"
	"strings"
	"testing"
	"time"

	"github.com/xuri/excelize/v2"

	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/bizrec/biztest"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/meetings"
)

var ctx = context.Background()

const org = biztest.Org

// fakeSources: the files "/Finanzas/ventas.xlsx" can be read by u-fin and the administrator, nobody else.
type fakeSources struct{ val float64 }

func (f fakeSources) Can(_ context.Context, _ string, a bizrec.Actor, s Source) bool {
	person := a.ID
	if s.Kind == SrcDriveCell && strings.HasPrefix(s.Ref, "/Finanzas/") {
		return person == "u-fin" || person == "u-owner"
	}
	return true
}
func (f fakeSources) Read(c context.Context, o string, a bizrec.Actor, s Source) (float64, error) {
	if !f.Can(c, o, a, s) {
		return 0, ErrNoAccess
	}
	return f.val, nil
}

func newSvc(t *testing.T) (*Service, *time.Time) {
	now := time.Date(2026, 12, 14, 9, 0, 0, 0, time.UTC) // a Monday
	return New(biztest.Core(t, &now), fakeSources{val: 55}), &now
}

func TestRelativeDates(t *testing.T) {
	mon := time.Date(2026, 12, 14, 0, 0, 0, 0, time.UTC) // Monday
	cases := map[string]string{
		"Ana envía la cotización para el viernes": "2026-12-18",
		"mañana revisar el contrato":              "2026-12-15",
		"pasado mañana":                           "2026-12-16",
		"en 3 días entregar":                      "2026-12-17",
		"en dos semanas cerrar":                   "2026-12-28",
		"Luis sends it by next Friday":            "2026-12-18",
		"hoy mismo":                               "2026-12-14",
		"la próxima semana":                       "2026-12-25",
		"a fin de mes":                            "2026-12-31",
		"el lunes":                                "2026-12-21",
	}
	for in, want := range cases {
		if got, ok := meetings.ResolveRelativeDue(in, mon); !ok || got != want {
			t.Errorf("%q = %q %v, want %s", in, got, ok, want)
		}
	}
	if _, ok := meetings.ResolveRelativeDue("revisar la propuesta", mon); ok {
		t.Error("a date out of nothing")
	}
	ex := meetings.ExtractMinutesAt("Acciones:\n- @ana enviar la cotización para el viernes\n- @luis llamar al proveedor 2026-12-30", mon)
	if len(ex.Actions) != 2 || ex.Actions[0].Due != "2026-12-18" || ex.Actions[1].Due != "2026-12-30" {
		t.Fatalf("%+v", ex.Actions)
	}
}

func TestAgreementsFollowedAcrossMeetings(t *testing.T) {
	s, now := newSvc(t)
	first, err := s.Capture(ctx, org, biztest.FinMem, CaptureInput{OfficeID: biztest.Finance, MeetingID: "m1", MeetingTitle: "Comité semanal 07/12", MeetingDate: "2026-12-07",
		Items: []meetings.ActionItem{{Text: "Enviar la cotización para el viernes", Owner: "Ana"}, {Text: "Revisar el contrato"}, {Text: "Pagar a proveedores", Owner: "Luis", Due: "2026-12-10"}}})
	if err != nil || len(first.Created) != 3 || len(first.NoOwner) != 1 {
		t.Fatal(err, first)
	}
	if first.Created[0].Due != "2026-12-11" || first.Created[0].DueNote == "" {
		t.Fatalf("relative date not resolved against the meeting day: %+v", first.Created[0])
	}
	// the next meeting of the series shows what is pending, the repeated item is not duplicated
	second, err := s.Capture(ctx, org, biztest.FinMem, CaptureInput{OfficeID: biztest.Finance, MeetingID: "m2", MeetingTitle: "Comité semanal 14/12", MeetingDate: "2026-12-14",
		Items: []meetings.ActionItem{{Text: "Revisar el contrato", Owner: "Beto"}, {Text: "Publicar el informe", Owner: "Ana"}}})
	if err != nil || len(second.Created) != 1 || second.Repeated != 1 || len(second.Pending) != 3 {
		t.Fatalf("%+v %v", second, err)
	}
	if !second.Pending[0].Overdue {
		t.Fatalf("overdue first: %+v", second.Pending)
	}
	// capturing the same meeting again changes nothing
	again, _ := s.Capture(ctx, org, biztest.FinMem, CaptureInput{OfficeID: biztest.Finance, MeetingID: "m2", MeetingTitle: "Comité semanal 14/12", Items: []meetings.ActionItem{{Text: "Publicar el informe"}}})
	if len(again.Created) != 0 {
		t.Fatal("not idempotent")
	}
	rm, _ := s.Reminders(ctx, org, biztest.FinMem, 3)
	over := 0
	for _, r := range rm {
		over += len(r.Overdue)
	}
	if over != 2 {
		t.Fatalf("reminders %+v", rm)
	}
	done := AgDone
	if _, err := s.UpdateAgreement(ctx, org, biztest.FinMem, first.Created[2].ID, AgreementPatch{Status: &done}); err != nil {
		t.Fatal(err)
	}
	*now = now.AddDate(0, 0, 1)
	p, _ := s.Pending(ctx, org, biztest.FinMem, biztest.Finance, first.Created[0].SeriesKey)
	if len(p) != 3 {
		t.Fatalf("pending %d", len(p))
	}
	// another office's agreements are closed
	if p, _ := s.Pending(ctx, org, biztest.MkMem, "", ""); len(p) != 0 {
		t.Fatal("marketing sees finance's agreements")
	}
}

func f64(v float64) *float64 { return &v }

func TestOKRFromRealData(t *testing.T) {
	s, now := newSvc(t)
	if _, err := s.CreateObjective(ctx, org, biztest.FinMem, ObjectiveInput{OfficeID: biztest.Finance, Title: "x", Period: "T1"}); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a member set an objective: %v", err)
	}
	o, err := s.CreateObjective(ctx, org, biztest.Owner, ObjectiveInput{OfficeID: "", Title: "Crecer ventas", Period: "2027-T1"})
	if err != nil {
		t.Fatal(err)
	}
	// Marketing's objective hangs from the company's
	om, err := s.CreateObjective(ctx, org, biztest.MkLead, ObjectiveInput{OfficeID: biztest.Marketing, ParentID: "nope", Title: "Más leads", Period: "2027-T1"})
	if err == nil {
		t.Fatalf("a parent that does not exist: %+v", om)
	}
	manual, err := s.CreateKeyResult(ctx, org, biztest.Owner, KRInput{ObjectiveID: o.ID, Title: "Ventas", Metric: "MXN", Start: 100, Target: 200})
	if err != nil {
		t.Fatal(err)
	}
	fed, err := s.CreateKeyResult(ctx, org, biztest.Owner, KRInput{ObjectiveID: o.ID, Title: "Ventas del mes", Metric: "ventas", Start: 40, Target: 80,
		Source: Source{Kind: SrcDriveCell, Ref: "/Finanzas/ventas.xlsx", Sheet: "Hoja1", Cell: "B2"}})
	if err != nil {
		t.Fatal(err)
	}
	// a person who cannot read the file cannot attach it, read through it, nor see its value
	if _, err := s.CreateKeyResult(ctx, org, biztest.Dir, KRInput{ObjectiveID: o.ID, Title: "x", Metric: "m", Start: 0, Target: 1, Source: fed.Source}); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("attached an unreadable source: %v", err)
	}
	if _, _, err := s.Checkin(ctx, org, biztest.Dir, fed.ID, CheckinInput{Confidence: "green"}); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("read an unreadable source: %v", err)
	}
	if _, _, err := s.Checkin(ctx, org, biztest.Dir, fed.ID, CheckinInput{Confidence: "green", Value: f64(80)}); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("typed a value over a source they cannot read: %v", err)
	}
	c, k, err := s.Checkin(ctx, org, biztest.FinMem, fed.ID, CheckinInput{Confidence: "yellow", Comment: "cierre pendiente"})
	if err != nil || !c.Auto || k.Current != 55 || k.Progress != 0.375 {
		t.Fatal(err, c, k)
	}
	if _, _, err := s.Checkin(ctx, org, biztest.Owner, manual.ID, CheckinInput{Confidence: "green"}); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("manual key result without a value: %v", err)
	}
	if _, _, err := s.Checkin(ctx, org, biztest.Owner, manual.ID, CheckinInput{Confidence: "green", Value: f64(150)}); err != nil {
		t.Fatal(err)
	}
	ov, _ := s.Overview(ctx, org, biztest.Owner, "")
	if len(ov.Objectives) != 1 || ov.Objectives[0].Progress != 0.438 { // (0.5 + 0.375) / 2
		t.Fatalf("%+v", ov.Objectives)
	}
	// the director who cannot read the file does not see its value, and it does not count as 0 %
	dv, _ := s.Overview(ctx, org, biztest.Dir, "")
	for _, k := range dv.Objectives[0].KeyResults {
		if k.ID == fed.ID && (!k.Hidden || k.Current != 0 || k.Confidence != "") {
			t.Fatalf("leaked: %+v", k)
		}
	}
	if dv.Objectives[0].Progress != 0.5 {
		t.Fatalf("hidden KR counted: %v", dv.Objectives[0].Progress)
	}
	h, _ := s.History(ctx, org, biztest.Dir, fed.ID)
	if len(h) != 1 || h[0].Value != 0 || h[0].Comment != "" {
		t.Fatalf("history leaks: %+v", h)
	}
	if h, _ := s.History(ctx, org, biztest.FinMem, fed.ID); h[0].Value != 55 || h[0].Comment == "" {
		t.Fatalf("owner history: %+v", h)
	}
	// stale after 14 days
	*now = now.AddDate(0, 0, 15)
	ov, _ = s.Overview(ctx, org, biztest.Owner, "")
	if ov.Stale != 2 || ov.FreshPct != 0 {
		t.Fatalf("stale %+v", ov)
	}
	cl, err := s.CloseObjective(ctx, org, biztest.Owner, o.ID)
	if err != nil || cl.Score == nil || *cl.Score != 0.44 {
		t.Fatal(err, cl.Score)
	}
}

func TestProgressWorksForMetricsThatGoDown(t *testing.T) {
	if p := Progress(10, 5, 7.5); p != 0.5 {
		t.Fatal(p)
	}
	if p := Progress(10, 5, 12); p != 0 {
		t.Fatal(p)
	}
}

func TestWhyCodesAreTheSpanishReasons(t *testing.T) {
	now := time.Date(2026, 12, 14, 12, 0, 0, 0, time.UTC)
	late, soon := now.Add(-time.Hour), now.Add(3*24*time.Hour)
	for _, f := range []ProjectFacts{
		{Status: "running", DeadlineAt: &late, BudgetUSD: 10, SpentUSD: 12, Failed: 3, NeedsInput: 2, Awaiting: 1, TasksTotal: 10, TasksDone: 1},
		{Status: "paused", DeadlineAt: &soon, BudgetUSD: 10, SpentUSD: 9, Failed: 1, TasksTotal: 10, TasksDone: 2},
		{Status: "running", TasksTotal: 4, TasksDone: 4},
		{Status: "done"},
	} {
		light, es := ComputeRAG(f, now)
		ws := WhyOf(f, now)
		if len(ws) != len(es) {
			t.Fatalf("%s: %d codes for %d sentences", light, len(ws), len(es))
		}
		for i, w := range ws {
			if w.Spanish() != es[i] || w.Spanish() == w.Code {
				t.Errorf("code %q says %q, expected %q", w.Code, w.Spanish(), es[i])
			}
		}
	}
}

func TestRAGAndPortfolio(t *testing.T) {
	s, now := newSvc(t)
	late := now.Add(-24 * time.Hour)
	soon := now.Add(3 * 24 * time.Hour)
	facts := []ProjectFacts{
		{ID: "p1", Name: "Rebranding", OfficeID: biztest.Marketing, Status: "running", TasksDone: 2, TasksTotal: 10, DeadlineAt: &late},
		{ID: "p2", Name: "Evento", OfficeID: biztest.Marketing, Status: "running", TasksDone: 4, TasksTotal: 10, DeadlineAt: &soon, Awaiting: 1},
		{ID: "p3", Name: "Web", OfficeID: biztest.Marketing, Status: "running", TasksDone: 9, TasksTotal: 10},
		{ID: "p4", Name: "Cierre", Status: "done", FinishedAt: &late},
	}
	p, err := s.Portfolio(ctx, org, biztest.MkLead, facts)
	if err != nil {
		t.Fatal(err)
	}
	if p.Counts[Red] != 1 || p.Counts[Amber] != 1 || p.Counts[Green] != 1 || p.Counts[Done] != 1 || p.Lines[0].Name != "Rebranding" {
		t.Fatalf("%+v", p.Counts)
	}
	if len(p.Missing) != 3 || p.OnTimePct != 0 || len(p.Decisions) != 1 {
		t.Fatalf("missing %v %v %v", p.Missing, p.OnTimePct, p.Decisions)
	}
	if len(p.DecisionItems) != 1 || p.DecisionItems[0].Code != "approve_tasks" || p.DecisionItems[0].Project != "Evento" || p.Lines[1].WhyCodes[0].Code != "awaiting_approval" {
		t.Fatalf("decision items %+v / %+v", p.DecisionItems, p.Lines[1].WhyCodes)
	}
	if err := s.Declare(ctx, org, biztest.MkLead, DeclareInput{ProjectID: "p1", OfficeID: biztest.Marketing, Declared: Declared{Light: Green, Done: "avance", Decisions: []string{"Ampliar plazo"}}}, Red); err != nil {
		t.Fatal(err)
	}
	if err := s.Declare(ctx, org, biztest.FinMem, DeclareInput{ProjectID: "p1", OfficeID: biztest.Marketing, Declared: Declared{Light: Green}}, Red); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("another office declared: %v", err)
	}
	p, _ = s.Portfolio(ctx, org, biztest.MkLead, facts)
	if !p.Lines[0].Mismatch || p.MismatchPct <= 0 || len(p.Missing) != 2 || len(p.Decisions) != 2 {
		t.Fatalf("declared vs real: %+v", p)
	}
	// finance does not read marketing's declared updates
	pf, _ := s.Portfolio(ctx, org, biztest.FinMem, facts)
	if pf.Lines[0].Declared != nil {
		t.Fatal("declared update leaked to another office")
	}
	if md := p.Render(); !strings.Contains(md, "Rebranding") || !strings.Contains(md, "Decisión que se pide") {
		t.Fatal(md)
	}
}

func TestPlanImport(t *testing.T) {
	csv := "ID;Tarea;Inicio;Fin;Predecesoras;Responsable;% completado\n1;Diseño;14/12/2026;18/12/2026;;Ana;100\n2;Desarrollo;2026-12-21;2027-01-15;1;Luis;40%\n3;Lanzamiento;2027-01-18;2027-01-18;2FS;Ana;0\n"
	p, err := ParsePlanCSV([]byte(csv), "Web")
	if err != nil || len(p.Tasks) != 3 || p.Tasks[0].Start != "2026-12-14" || p.Tasks[1].Percent != 40 || p.Tasks[2].Predecessors[0] != "t2" || p.Tasks[1].Predecessors[0] != "t1" {
		t.Fatal(err, p)
	}
	f := excelize.NewFile()
	_ = f.SetSheetRow("Sheet1", "A1", &[]any{"Task Name", "Start", "Finish", "Resource Names"})
	_ = f.SetSheetRow("Sheet1", "A2", &[]any{"Kickoff", "2026-12-14", "2026-12-15", "Ana"})
	var buf bytes.Buffer
	_ = f.Write(&buf)
	px, err := ParsePlanXLSX(buf.Bytes(), "X")
	if err != nil || len(px.Tasks) != 1 || px.Tasks[0].Owner != "Ana" || px.Tasks[0].Finish != "2026-12-15" {
		t.Fatal(err, px)
	}
	xml := `<?xml version="1.0"?><Project xmlns="http://schemas.microsoft.com/project"><Title>Lanzamiento</Title><Tasks>
	<Task><UID>0</UID><Name>Lanzamiento</Name></Task>
	<Task><UID>1</UID><ID>1</ID><Name>Fase 1</Name><OutlineLevel>1</OutlineLevel><Start>2026-12-14T08:00:00</Start><Finish>2026-12-18T17:00:00</Finish><PercentComplete>50</PercentComplete></Task>
	<Task><UID>2</UID><ID>2</ID><Name>Hito</Name><OutlineLevel>2</OutlineLevel><Milestone>1</Milestone><PredecessorLink><PredecessorUID>1</PredecessorUID></PredecessorLink></Task>
	</Tasks><Resources><Resource><UID>7</UID><Name>Marta</Name></Resource></Resources><Assignments><Assignment><TaskUID>1</TaskUID><ResourceUID>7</ResourceUID></Assignment></Assignments></Project>`
	pm, err := ParsePlanMSProjectXML([]byte(xml))
	if err != nil || pm.Name != "Lanzamiento" || len(pm.Tasks) != 2 || pm.Tasks[0].Owner != "Marta" || pm.Tasks[1].Predecessors[0] != "t1" || !pm.Tasks[1].Milestone || pm.Tasks[0].Start != "2026-12-14" {
		t.Fatal(err, pm)
	}
	if _, err := ParsePlanCSV([]byte("a,b\n1,2\n"), "x"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a file without tasks: %v", err)
	}
	if _, err := ParsePlanMSProjectXML([]byte("<html>")); err == nil {
		t.Fatal("not a project")
	}
}

// Try to break it: a board pack visible to a director who is not named.
func TestBoardPackIsSealed(t *testing.T) {
	s, now := newSvc(t)
	p, err := s.CreatePack(ctx, org, biztest.Dir, PackInput{Title: "Consejo T4", Members: []string{"u-fin", "u-mklead", "u-dir"}, Sections: []Section{{Title: "Resultados", Body: "Ventas +12 %"}},
		OnePager: &OnePager{Facts: []Figure{{Text: "Ventas +12 %", Source: &FigureSource{File: "/Finanzas/t4.xlsx", Ref: "B4"}}, {Text: "Margen 31 %"}}}}, 0)
	if err != nil || p.Status != PackDraft || !p.NoTranscript || p.Unsourced != 1 || !p.OnePager.Facts[0].Traceable || p.OnePager.Facts[1].Traceable {
		t.Fatal(err, p)
	}
	strangers := []bizrec.Actor{biztest.Owner, biztest.LgLead, biztest.MkLead, biztest.FinMem, {ID: "u-other-director"}}
	check := func(stage string, named ...bizrec.Actor) {
		t.Helper()
		isNamed := map[string]bool{}
		for _, n := range named {
			isNamed[n.ID] = true
		}
		for _, who := range append(strangers, biztest.Dir, biztest.FinMem) {
			l, _ := s.ListPacks(ctx, org, who)
			_, err := s.GetPack(ctx, org, who, p.ID)
			if isNamed[who.ID] {
				if len(l) != 1 || err != nil {
					t.Fatalf("%s: %s should read it: %v %v", stage, who.ID, l, err)
				}
			} else if len(l) != 0 || !errors.Is(err, domain.ErrNotFound) {
				t.Fatalf("%s: %s reads a pack they are not named in: %v %v", stage, who.ID, l, err)
			}
			if !isNamed[who.ID] {
				if _, err := s.UpdatePack(ctx, org, who, p.ID, PackInput{Title: "x"}); err == nil {
					t.Fatalf("%s: %s edited it", stage, who.ID)
				}
				if _, err := s.ReleasePack(ctx, org, who, p.ID); err == nil {
					t.Fatalf("%s: %s released it", stage, who.ID)
				}
			}
		}
	}
	// the draft: only the secretary, not even the members named, not the administrator
	check("draft", biztest.Dir)
	// a member named cannot release it
	if _, err := s.ReleasePack(ctx, org, biztest.FinMem, p.ID); err == nil {
		t.Fatal("a member released the pack")
	}
	if _, err := s.ReleasePack(ctx, org, biztest.Dir, p.ID); err != nil {
		t.Fatal(err)
	}
	check("released", biztest.Dir, biztest.FinMem, biztest.MkLead)
	if _, err := s.UpdatePack(ctx, org, biztest.Dir, p.ID, PackInput{Title: "cambio"}); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a released pack is edited: %v", err)
	}
	// a revision is a new draft for the secretary only
	rev, err := s.RevisePack(ctx, org, biztest.Dir, p.ID)
	if err != nil || rev.Version != 2 || rev.PreviousID != p.ID {
		t.Fatal(err, rev)
	}
	if _, err := s.GetPack(ctx, org, biztest.FinMem, rev.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatal("the new draft is visible to a member")
	}
	// a draft that nobody released is erased after its retention
	*now = now.AddDate(0, 0, DraftRetentionDays+1)
	n, err := s.PurgeDrafts(ctx, org, func(BoardPack) bool { return false })
	if err != nil || n != 1 {
		t.Fatal(n, err)
	}
	if g, _ := s.GetPack(ctx, org, biztest.Dir, rev.ID); g.Status != PackExpired || len(g.Sections) != 0 || g.OnePager != nil {
		t.Fatalf("content survived: %+v", g)
	}
	// legal hold keeps it
	d2, _ := s.CreatePack(ctx, org, biztest.Dir, PackInput{Title: "B", Sections: []Section{{Title: "x", Body: "y"}}}, 1)
	*now = now.AddDate(0, 0, 2)
	if n, _ := s.PurgeDrafts(ctx, org, func(p BoardPack) bool { return p.ID == d2.ID }); n != 0 {
		t.Fatal("purged a pack under legal hold")
	}
}

func TestBudgetCaptureAndConsolidation(t *testing.T) {
	s, _ := newSvc(t)
	tpl, err := BudgetTemplateXLSX("Marketing", 2027, nil)
	if err != nil || len(tpl) == 0 {
		t.Fatal(err)
	}
	if _, err := ParseBudgetXLSX(tpl); err != nil {
		t.Fatal(err)
	}
	line := func(cat string, each float64) BudgetLine {
		var l BudgetLine
		l.Category, l.Concept = cat, cat+" anual"
		for i := range l.Months {
			l.Months[i] = f64(each)
		}
		return l
	}
	mk := BudgetSheet{Lines: []BudgetLine{line("Nómina", 100), line("Viajes", 10)}}
	_, issues, err := s.SaveSheet(ctx, org, biztest.MkMem, biztest.Marketing, 2027, mk)
	if err != nil || len(issues) != 0 {
		t.Fatal(err, issues)
	}
	if _, _, err := s.SaveSheet(ctx, org, biztest.FinMem, biztest.Marketing, 2027, mk); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("another department captured marketing's budget: %v", err)
	}
	bad := BudgetSheet{DeclaredTotal: f64(999), Lines: []BudgetLine{line("Servicios", 5)}}
	bad.Lines[0].Total = f64(61)
	bad.Lines[0].Months[3] = nil
	bad.Lines[0].Months[4] = f64(-1)
	_, issues, _ = s.SaveSheet(ctx, org, biztest.FinMem, biztest.Finance, 2027, bad)
	kinds := map[string]bool{}
	for _, i := range issues {
		kinds[i.Kind] = true
	}
	if !kinds["line_total"] || !kinds["sheet_total"] || !kinds["empty_month"] || !kinds["negative"] {
		t.Fatalf("issues %+v", issues)
	}
	if _, err := s.SubmitSheet(ctx, org, biztest.FinMem, biztest.Finance, 2027); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a member submitted: %v", err)
	}
	if _, err := s.SubmitSheet(ctx, org, biztest.MkLead, biztest.Marketing, 2027); err != nil {
		t.Fatal(err)
	}
	c, err := s.Consolidate(ctx, org, biztest.Owner, 2027, []string{biztest.Marketing, biztest.Finance, biztest.Legal})
	if err != nil {
		t.Fatal(err)
	}
	// the administrator belongs to no private department: only the open Finanzas' draft is visible
	if len(c.Missing) == 0 {
		t.Fatalf("missing %+v", c)
	}
	// finance + marketing leader see what they may read; the sum check holds
	cm, _ := s.Consolidate(ctx, org, biztest.MkLead, 2027, []string{biztest.Marketing})
	if cm.Total != 1320 || !cm.SumCheckOK || cm.ByCategory["Nómina"] != 1200 {
		t.Fatalf("%+v", cm)
	}
	if _, _, err := s.SaveSheet(ctx, org, biztest.MkMem, biztest.Marketing, 2027, mk); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a submitted sheet is changed: %v", err)
	}
}

// The scheduled sender reads every department's agreements but groups them by owner: each person is told about their
// own, nobody else's, and an agreement with no person behind it is not sent to anyone.
func TestDueForJobGroupsByOwner(t *testing.T) {
	s, now := newSvc(t)
	ctx := context.Background()
	mk := bizrec.Actor{ID: biztest.MkLead.ID}
	_, err := s.Capture(ctx, biztest.Org, mk, CaptureInput{OfficeID: "d-mk", MeetingTitle: "Comité", MeetingDate: "2026-12-07", Items: []meetings.ActionItem{
		{Text: "Enviar la cotización", Owner: "Ana", OwnerID: "u-ana", Due: "2026-12-10"},
		{Text: "Cerrar el contrato", Owner: "Ana", OwnerID: "u-ana", Due: "2026-12-16"},
		{Text: "Preparar la nota", Owner: "Luis", OwnerID: "u-luis", Due: "2027-03-01"},
		{Text: "Revisar el boletín", Due: "2026-12-15"}}})
	if err != nil {
		t.Fatal(err)
	}
	rs, err := s.DueForJob(ctx, biztest.Org, 3)
	if err != nil {
		t.Fatal(err)
	}
	byOwner := map[string]Reminder{}
	for _, r := range rs {
		byOwner[r.OwnerID] = r
	}
	ana := byOwner["u-ana"]
	if len(ana.Overdue) != 1 || len(ana.DueSoon) != 1 {
		t.Fatalf("ana = %+v", ana)
	}
	if _, ok := byOwner["u-luis"]; ok {
		t.Fatal("something due in March is a reminder today")
	}
	if r, ok := byOwner[""]; !ok || len(r.DueSoon) != 1 {
		t.Fatalf("the agreement with no owner is reported apart: %+v", byOwner)
	}
	_ = now
}
