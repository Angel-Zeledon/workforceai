package doctemplate

import (
	"bytes"
	"context"
	"errors"
	"strings"
	"testing"
	"time"

	"github.com/xuri/excelize/v2"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

const org = "org-1"

var (
	owner = offices.Viewer{UserID: "u-owner", Admin: true}
	ana   = offices.Viewer{UserID: "u-ana"}   // responsible of Finanzas
	pedro = offices.Viewer{UserID: "u-pedro"} // member of Finanzas
	marta = offices.Viewer{UserID: "u-marta"} // responsible of Ventas
)

// the tree: Finanzas > Cuentas por pagar; Ventas (a sister of Finanzas)
func newSvc(t *testing.T) (s *Service, fin, ap, sales string) {
	t.Helper()
	ctx := context.Background()
	depts := []offices.Dept{{ID: "d-fin", Name: "Finanzas", HeadUser: "u-ana"}, {ID: "d-ap", Name: "Cuentas por pagar", ParentID: "d-fin"}, {ID: "d-sales", Name: "Ventas", HeadUser: "u-marta"}}
	place := map[string]string{"u-ana": "d-fin", "u-pedro": "d-fin", "u-marta": "d-sales"}
	people := []offices.Person{{UserID: "u-owner", Name: "Dueña", Admin: true}, {UserID: "u-ana", Name: "Ana"}, {UserID: "u-pedro", Name: "Pedro"}, {UserID: "u-marta", Name: "Marta"}}
	of := offices.New(offices.Config{Store: offices.NewMemStore(), TTL: 1,
		Departments: func(context.Context, string) ([]offices.Dept, error) { return depts, nil },
		Placements:  func(context.Context, string) (map[string]string, error) { return place, nil },
		AgentDepts:  func(context.Context, string) (map[string]string, error) { return map[string]string{}, nil },
		People:      func(context.Context, string) ([]offices.Person, error) { return people, nil },
		Agents:      func(context.Context, string) ([]offices.AgentRef, error) { return nil, nil },
	})
	ids := map[string]string{}
	for _, d := range []string{"d-fin", "d-ap", "d-sales"} {
		o, err := of.Enable(ctx, org, owner, d, offices.Open)
		if err != nil {
			t.Fatal(err)
		}
		ids[d] = o.ID
	}
	now := time.Date(2026, 12, 13, 9, 0, 0, 0, time.UTC)
	return &Service{Store: NewMemStore(), Offices: of, Now: func() time.Time { now = now.Add(time.Minute); return now }}, ids["d-fin"], ids["d-ap"], ids["d-sales"]
}

func upload(t *testing.T, s *Service, v offices.Viewer, scope, ref, name string, uses ...string) Template {
	t.Helper()
	tp, err := s.Upload(context.Background(), org, v, v.UserID, scope, ref, name, "", "conciliacion.xlsx", uses, reconciliation(t, nil))
	if err != nil {
		t.Fatal(err)
	}
	return tp
}

func activate(t *testing.T, s *Service, v offices.Viewer, tp Template) Template {
	t.Helper()
	tp, err := s.ConfirmMapping(context.Background(), org, v, v.UserID, tp.ID, tp.Mapping)
	if err != nil {
		t.Fatal(err)
	}
	return tp
}

func TestWhoUploadsAndConfirms(t *testing.T) {
	s, fin, _, sales := newSvc(t)
	ctx := context.Background()
	if _, err := s.Upload(ctx, org, pedro, "u-pedro", ScopeOffice, fin, "x", "", "a.xlsx", nil, reconciliation(t, nil)); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a member uploaded a department template: %v", err)
	}
	if _, err := s.Upload(ctx, org, ana, "u-ana", ScopeOffice, sales, "x", "", "a.xlsx", nil, reconciliation(t, nil)); err == nil {
		t.Fatal("the leader of Finanzas wrote into Ventas")
	}
	tp := upload(t, s, ana, ScopeOffice, fin, "Conciliación bancaria", "conciliación", "Estado de cuenta")
	if tp.Status != StatusDraft || tp.Confirmed || len(tp.Mapping.Sheets) != 1 || tp.Uses[1] != "estado de cuenta" {
		t.Fatalf("uploaded: %+v", tp)
	}
	if list, _ := s.Usable(ctx, org, fin, ""); len(list) != 0 {
		t.Fatal("a draft is used by the agents")
	}
	if _, err := s.Upload(ctx, org, ana, "u-ana", ScopeOffice, fin, "conciliación bancaria", "", "a.xlsx", nil, reconciliation(t, nil)); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("duplicate name: %v", err)
	}
	// a bad mapping is refused
	bad := tp.Mapping
	bad.Sheets = append([]SheetMap{}, bad.Sheets...)
	bad.Sheets[0].Columns = append([]ColMap{}, bad.Sheets[0].Columns...)
	bad.Sheets[0].Columns[1].Field = "Con Espacios"
	if _, err := s.ConfirmMapping(ctx, org, ana, "u-ana", tp.ID, bad); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("bad mapping: %v", err)
	}
	tp = activate(t, s, ana, tp)
	if tp.Status != StatusActive || !tp.Confirmed || tp.Version != 2 {
		t.Fatalf("confirmed: %+v", tp)
	}
	vs, _ := s.Versions(ctx, org, ana, tp.ID)
	if len(vs) != 2 || vs[0].Version != 2 || !vs[0].Confirmed || vs[1].Confirmed {
		t.Fatalf("versions: %+v", vs)
	}
	if _, b, err := s.Download(ctx, org, pedro, tp.ID, 0); err != nil || len(b) == 0 {
		t.Fatalf("a mapping-only version must still give the file: %v", err)
	}
}

func TestAnAgentUsesOnlyItsBranchAndItsPerson(t *testing.T) {
	s, fin, ap, sales := newSvc(t)
	ctx := context.Background()
	finT := activate(t, s, ana, upload(t, s, ana, ScopeOffice, fin, "Conciliación", "conciliación"))
	salesT := activate(t, s, marta, upload(t, s, marta, ScopeOffice, sales, "Cotización", "cotización"))
	mine := activate(t, s, pedro, upload(t, s, pedro, ScopePerson, "u-pedro", "Mi cuadre", "conciliación"))

	// the sub-department inherits Finanzas' template
	u, err := s.Resolve(ctx, org, ap, "", "conciliación")
	if err != nil || u.Template.ID != finT.ID {
		t.Fatalf("subdepartment: %v %v", u.Template.ID, err)
	}
	// Finanzas cannot reach Ventas' template, by id, by name or by kind
	for _, sel := range []string{salesT.ID, "Cotización", "cotización"} {
		if _, err := s.Resolve(ctx, org, fin, "", sel); !errors.Is(err, domain.ErrNotFound) {
			t.Errorf("Finanzas resolved Ventas' template %q: %v", sel, err)
		}
	}
	// Ventas cannot reach the one of Finanzas, and a sub-department's agents do not reach a parent's sister
	if _, err := s.Resolve(ctx, org, sales, "", finT.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Errorf("Ventas resolved Finanzas' template: %v", err)
	}
	// the personal template wins for that person and does not exist for another
	if u, _ := s.Resolve(ctx, org, fin, "u-pedro", "conciliación"); u.Template.ID != mine.ID {
		t.Errorf("the person's own template should win: %s", u.Template.ID)
	}
	if u, _ := s.Resolve(ctx, org, fin, "u-ana", "conciliación"); u.Template.ID != finT.ID {
		t.Errorf("another person got the personal template: %s", u.Template.ID)
	}
	if _, err := s.Resolve(ctx, org, fin, "u-ana", mine.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Errorf("another person resolved a personal template by id: %v", err)
	}
	// nobody sees a template of another office through the API either
	if _, err := s.Get(ctx, org, marta, finT.ID); err != nil {
		t.Errorf("an open office is readable by everybody who enters it: %v", err)
	}
	if _, err := s.Get(ctx, org, ana, mine.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Errorf("Ana read Pedro's personal template: %v", err)
	}
	desc := s.Describe(ctx, org, ap, "")
	if !strings.Contains(desc, "Conciliación") || strings.Contains(desc, "Cotización") || !strings.Contains(desc, "tabla conciliacion[") {
		t.Errorf("describe:\n%s", desc)
	}
}

func TestFillThroughTheServiceAndNewVersion(t *testing.T) {
	s, fin, _, _ := newSvc(t)
	ctx := context.Background()
	s.Terms = termsFake{}
	tp := activate(t, s, ana, upload(t, s, ana, ScopeOffice, fin, "Conciliación", "conciliación"))
	res, err := s.Fill(ctx, org, fin, "", "conciliación", FillInput{Values: map[string]any{"cliente": "Acme"},
		Tables: map[string][]map[string]any{"conciliacion": {{"fecha": "2026-05-01", "concepto": "finiquito parcial", "importe": 5}}}})
	if err != nil || res.Data == nil {
		t.Fatalf("%v %s", err, res.Report.Summary())
	}
	if !strings.Contains(res.Report.Summary(), "liquidación") {
		t.Fatalf("the forbidden term was not flagged: %s", res.Report.Summary())
	}
	// a new file with another header row: the mapping no longer fits, the template goes back to draft
	changed := reconciliation(t, func(f *excelize.File) { _ = f.SetCellStr("Conciliación", "C3", "Monto neto") })
	nt, err := s.NewVersion(ctx, org, ana, "u-ana", tp.ID, "conciliacion.xlsx", "otro encabezado", changed)
	if err != nil || nt.Confirmed || nt.Status != StatusDraft || nt.Version != 3 {
		t.Fatalf("new version: %+v %v", nt, err)
	}
	if _, err := s.Resolve(ctx, org, fin, "", "conciliación"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("a template waiting for confirmation is still used: %v", err)
	}
	// the same structure keeps the confirmation
	tp = activate(t, s, ana, nt)
	same, err := s.NewVersion(ctx, org, ana, "u-ana", tp.ID, "conciliacion.xlsx", "", changed)
	if err != nil || !same.Confirmed || same.Status != StatusActive {
		t.Fatalf("same structure: %+v %v", same, err)
	}
	// macros in the new version are refused
	if _, err := s.NewVersion(ctx, org, ana, "u-ana", tp.ID, "conciliacion.xlsm", "", changed); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("xlsm: %v", err)
	}
	if _, err := excelize.OpenReader(bytes.NewReader(res.Data)); err != nil {
		t.Fatal(err)
	}
}

type termsFake struct{}

func (termsFake) Check(_ context.Context, _, _ string, text string) []string {
	if strings.Contains(text, "finiquito") {
		return []string{"Usa «liquidación» en lugar de «finiquito»."}
	}
	return nil
}
