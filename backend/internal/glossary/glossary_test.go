package glossary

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

func TestWhoWritesTheGlossary(t *testing.T) {
	s, fin, _, sales := newSvc(t)
	ctx := context.Background()
	in := Input{Term: "póliza", Definition: "Registro contable.", Forbidden: []string{"asiento contable"}}
	if _, err := s.Upsert(ctx, org, pedro, ScopeOffice, fin, in); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a member wrote: %v", err)
	}
	if _, err := s.Upsert(ctx, org, ana, ScopeOffice, sales, in); err == nil {
		t.Fatal("Finanzas' leader wrote Ventas' glossary")
	}
	if _, err := s.Upsert(ctx, org, ana, ScopeCompany, "", in); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a leader wrote the company's: %v", err)
	}
	tm, err := s.Upsert(ctx, org, ana, ScopeOffice, fin, in)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.Upsert(ctx, org, ana, ScopeOffice, fin, Input{Term: "Poliza", Definition: "x"}); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("same word without the accent should be the same term: %v", err)
	}
	if _, err := s.Upsert(ctx, org, ana, ScopeOffice, fin, Input{Term: "x", Definition: "y", Forbidden: []string{"X"}}); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a term that forbids itself: %v", err)
	}
	if _, err := s.Upsert(ctx, org, ana, ScopeOffice, fin, Input{Term: "x", Definition: ""}); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("no definition: %v", err)
	}
	if err := s.Delete(ctx, org, ana, ScopeOffice, sales, tm.ID); err == nil {
		t.Fatal("deleted a term through another department")
	}
	v, _ := s.Get(ctx, org, pedro, ScopeOffice, fin)
	if len(v.Terms) != 1 || v.CanWrite {
		t.Fatalf("a member reads and does not write: %+v", v)
	}
	if err := s.Delete(ctx, org, ana, ScopeOffice, fin, tm.ID); err != nil {
		t.Fatal(err)
	}
}

func TestEffectiveFlowsDownAndOnlyForTheCountry(t *testing.T) {
	s, fin, ap, sales := newSvc(t)
	ctx := context.Background()
	if _, err := s.Upsert(ctx, org, owner, ScopeCompany, "", Input{Term: "colaborador", Definition: "Persona que trabaja en la empresa.", Forbidden: []string{"empleado"}}); err != nil {
		t.Fatal(err)
	}
	if _, _, err := s.LoadStarter(ctx, org, ana, ScopeOffice, fin, "finanzas-mx"); err != nil {
		t.Fatal(err)
	}
	if _, _, err := s.LoadStarter(ctx, org, marta, ScopeOffice, sales, "ventas-es"); err != nil {
		t.Fatal(err)
	}
	// the sub-department inherits Finanzas' terms and the company's; Ventas does not see Finanzas'
	apTerms := s.Prompt(ctx, org, ap)
	if !strings.Contains(apTerms, "póliza") || !strings.Contains(apTerms, "colaborador") || strings.Contains(apTerms, "presupuesto") {
		t.Fatalf("sub-department prompt:\n%s", apTerms)
	}
	salesTerms := s.Prompt(ctx, org, sales)
	if strings.Contains(salesTerms, "póliza") || !strings.Contains(salesTerms, "albarán") || !strings.Contains(salesTerms, "colaborador") {
		t.Fatalf("Ventas prompt:\n%s", salesTerms)
	}
	// the country decides: with only ES chosen the MX terms stay out
	if _, err := s.SetCountries(ctx, org, ana, ScopeOffice, fin, []string{"ES"}); err != nil {
		t.Fatal(err)
	}
	if p := s.Prompt(ctx, org, fin); strings.Contains(p, "póliza") {
		t.Fatalf("an MX term applied to an ES department:\n%s", p)
	}
	// the closest definition wins
	if _, err := s.Upsert(ctx, org, ana, ScopeOffice, fin, Input{Term: "colaborador", Definition: "Persona de Finanzas."}); err != nil {
		t.Fatal(err)
	}
	if p := s.Prompt(ctx, org, ap); !strings.Contains(p, "Persona de Finanzas.") || strings.Contains(p, "Persona que trabaja en la empresa.") {
		t.Fatalf("closest wins:\n%s", p)
	}
}

func TestCheckFlagsForbiddenWordsOnly(t *testing.T) {
	s, fin, _, _ := newSvc(t)
	ctx := context.Background()
	if _, _, err := s.LoadStarter(ctx, org, ana, ScopeOffice, fin, "finanzas-mx"); err != nil {
		t.Fatal(err)
	}
	got := s.Check(ctx, org, fin, "Registra el Asiento Contable de ajuste, sin tocar la póliza 12.")
	if len(got) != 1 || !strings.Contains(got[0], "«póliza»") {
		t.Fatalf("findings: %v", got)
	}
	if got := s.Check(ctx, org, fin, "El asiento de apertura ya está."); len(got) != 0 {
		t.Fatalf("an alias is not a forbidden word: %v", got)
	}
	if got := s.Check(ctx, org, "d-unknown", "asiento contable"); len(got) != 0 {
		t.Fatalf("an unknown office: %v", got)
	}
	// starters are marked and editable; editing makes the term the leader's
	v, _ := s.Get(ctx, org, ana, ScopeOffice, fin)
	if v.Terms[0].Source != SourceStarter || !v.CanWrite {
		t.Fatalf("starter: %+v", v.Terms[0])
	}
	edited, err := s.Upsert(ctx, org, ana, ScopeOffice, fin, Input{ID: v.Terms[0].ID, Term: v.Terms[0].Term, Definition: "Nuestra definición.", Country: "MX"})
	if err != nil || edited.Source != SourceManual {
		t.Fatalf("edit: %+v %v", edited, err)
	}
	// loading again adds nothing new
	if a, sk, _ := s.LoadStarter(ctx, org, ana, ScopeOffice, fin, "finanzas-mx"); a != 0 || sk != 8 {
		t.Fatalf("second load added %d skipped %d", a, sk)
	}
}

func TestImportFromExcelAndCSV(t *testing.T) {
	s, fin, _, _ := newSvc(t)
	ctx := context.Background()
	f := excelize.NewFile()
	for i, row := range [][]string{
		{"Término", "Definición", "Sinónimos", "No usar", "País"},
		{"finiquito", "Pago al terminar la relación.", "liquidación parcial; saldo final", "despido", "mx"},
		{"=HYPERLINK(\"http://x\")", "Fórmula que no se evalúa.", "", "", ""},
		{"sin definición", "", "", "", ""},
		{"finiquito", "repetido", "", "", "MX"},
	} {
		for j, c := range row {
			cell, _ := excelize.CoordinatesToCellName(j+1, i+1)
			_ = f.SetCellStr("Sheet1", cell, c)
		}
	}
	var b bytes.Buffer
	_ = f.Write(&b)
	res, err := s.Import(ctx, org, ana, ScopeOffice, fin, "glosario.xlsx", b.Bytes())
	if err != nil || res.Added != 2 || res.Invalid != 1 || res.Skipped != 1 {
		t.Fatalf("xlsx import: %+v %v", res, err)
	}
	v, _ := s.Get(ctx, org, ana, ScopeOffice, fin)
	if len(v.Countries) != 1 || v.Countries[0] != "MX" {
		t.Fatalf("countries: %v", v.Countries)
	}
	csvData := "term;definition;aliases;forbidden\nremisión;Documento de entrega.;nota de remisión;albarán\n"
	res, err = s.Import(ctx, org, ana, ScopeOffice, fin, "g.csv", []byte(csvData))
	if err != nil || res.Added != 1 {
		t.Fatalf("csv import: %+v %v", res, err)
	}
	if _, err := s.Import(ctx, org, pedro, ScopeOffice, fin, "g.csv", []byte(csvData)); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a member imported: %v", err)
	}
	if _, err := s.Import(ctx, org, ana, ScopeOffice, fin, "g.xlsm", b.Bytes()); err == nil {
		t.Fatal("macros accepted")
	}
	if _, err := s.Import(ctx, org, ana, ScopeOffice, fin, "g.csv", []byte("a,b\n1,2\n")); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("no term column: %v", err)
	}
}
