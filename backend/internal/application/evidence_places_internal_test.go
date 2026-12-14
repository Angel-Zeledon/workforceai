package application

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/fileplace"
)

// fakeLocator holds the text of places of files; it records every probe (a probe at a file nobody read would be a leak).
type fakeLocator struct {
	places map[string]FileLocation // "<file>@<version>#<fragment>"
	probed []string
	err    error
}

func (f *fakeLocator) LocateInFile(_ context.Context, _, fileID string, version int, a fileplace.Anchor) (FileLocation, error) {
	key := fileID + "@" + string(rune('0'+version)) + "#" + a.Fragment()
	f.probed = append(f.probed, key)
	if f.err != nil {
		return FileLocation{}, f.err
	}
	if l, ok := f.places[key]; ok {
		return l, nil
	}
	return FileLocation{Reason: "no_such_page"}, nil
}

func checkFor(loc FileLocator, files ...ReadSource) citationCheck {
	rs := &run{}
	at := time.Date(2026, 12, 12, 9, 0, 0, 0, time.UTC)
	rs.recordSources("t1", files, at)
	o := &Orchestrator{}
	if loc != nil {
		o.citeLoc = loc
	}
	return citationCheck{o: o, ctx: context.Background(), t: domain.Task{ID: "t1"}, seen: rs.seenOf("t1")}
}

var contrato = ReadSource{Kind: SourceFile, FileID: "f-contrato", Path: "/Legal/contrato.pdf", Version: 2, Hash: "h"}

func TestFileCitationWithAPlaceMustHoldTheFigure(t *testing.T) {
	loc := &fakeLocator{places: map[string]FileLocation{
		"f-contrato@2#p=7":            {Found: true, Text: "La penalidad es de $48,500 por incumplimiento."},
		"f-contrato@2#p=8":            {Found: true, Text: "Firmas y anexos."},
		"f-contrato@2#p=12":           {Found: true, Text: "Escaneo: total 1.250,00", FromOCR: true},
		"f-ventas@1#sheet=Ventas!B12": {Found: true, Text: "48500"},
	}}
	v := checkFor(loc, contrato, ReadSource{Kind: SourceFile, FileID: "f-ventas", Path: "/Finanzas/ventas.xlsx", Version: 1})

	// the right page: verified, with the place, and the figure was found in it
	c, keep := v.check(domain.Citation{Value: "$48,500", Ref: "file:/Legal/contrato.pdf#p=7"})
	if !keep || c.Status != domain.CitationVerified || !c.ValueChecked || c.Source.Page != 7 || c.Source.Version != 2 || c.Source.FileID != "f-contrato" {
		t.Fatalf("right page: %+v %+v", c, c.Source)
	}
	// a page that does NOT hold the passage: not verified, and no source to click
	c, _ = v.check(domain.Citation{Value: "$48,500", Ref: "file:/Legal/contrato.pdf#p=8"})
	if c.Status != domain.CitationUnverified || c.Reason != ReasonLocationMismatch || c.Source != nil {
		t.Fatalf("wrong page: %+v", c)
	}
	// a page that does not exist
	c, _ = v.check(domain.Citation{Value: "$48,500", Ref: "file:/Legal/contrato.pdf#p=99"})
	if c.Status != domain.CitationUnverified || c.Reason != ReasonNoSuchPlace {
		t.Fatalf("missing page: %+v", c)
	}
	// a scan read by OCR says so
	c, _ = v.check(domain.Citation{Value: "1.250,00", Ref: "file:/Legal/contrato.pdf#p=12"})
	if c.Status != domain.CitationVerified || !c.Source.FromOCR {
		t.Fatalf("ocr page: %+v", c)
	}
	// a cell of a workbook
	c, _ = v.check(domain.Citation{Value: "48,500", Ref: "file:/Finanzas/ventas.xlsx#sheet=Ventas!B12"})
	if c.Status != domain.CitationVerified || c.Source.Sheet != "Ventas" || c.Source.Range != "B12" {
		t.Fatalf("cell: %+v %+v", c, c.Source)
	}
	// a malformed place is not a place: the whole string is looked up as a file and is not one the task read
	c, _ = v.check(domain.Citation{Value: "$1", Ref: "file:/Legal/contrato.pdf#p=0"})
	if c.Status != domain.CitationUnverified || c.Reason != ReasonNotSeen {
		t.Fatalf("bad place: %+v", c)
	}
}

func TestFileCitationNeverProbesAFileTheTaskDidNotRead(t *testing.T) {
	loc := &fakeLocator{places: map[string]FileLocation{
		"f-nomina@1#sheet=Sueldos!B2": {Found: true, Text: "92000"}, // another person's file: it exists, the task never read it
	}}
	v := checkFor(loc, contrato)
	for _, ref := range []string{
		"file:/RRHH/nomina.xlsx#sheet=Sueldos!B2",
		"file:f-nomina#sheet=Sueldos!B2",
		"file:/Legal/../RRHH/nomina.xlsx#sheet=Sueldos!B2",
	} {
		c, _ := v.check(domain.Citation{Value: "92,000", Ref: ref})
		if c.Status != domain.CitationUnverified || c.Reason != ReasonNotSeen || c.Source != nil {
			t.Fatalf("%s: %+v", ref, c)
		}
	}
	if len(loc.probed) != 0 {
		t.Fatalf("the check must not even look at a file the task did not read (that would tell whether it exists): %v", loc.probed)
	}
}

func TestFileCitationFallsBackToTheFileWhenThePlaceCannotBeRead(t *testing.T) {
	for name, loc := range map[string]FileLocator{
		"no locator": nil,
		"error":      &fakeLocator{err: errors.New("disk")},
		"unreadable": &fakeLocator{places: map[string]FileLocation{"f-contrato@2#p=7": {Reason: "unreadable"}}},
	} {
		v := checkFor(loc, contrato)
		c, _ := v.check(domain.Citation{Value: "$48,500", Ref: "file:/Legal/contrato.pdf#p=7"})
		// the file was read, so the citation stands at file level; the place is NOT claimed and the figure is not "checked"
		if c.Status != domain.CitationVerified || c.ValueChecked || c.Source.Page != 0 {
			t.Fatalf("%s: %+v %+v", name, c, c.Source)
		}
	}
}

func TestSignalsMarkEveryFigure(t *testing.T) {
	out := domain.StructuredOutput{
		Summary:         "Los ingresos de 2026 fueron $48,500 (24% de margen) en 3 sucursales con 120 clientes.",
		Findings:        []string{"El costo por cliente es 1.234,5 y vence el 15 de enero.", "Q3 cerró bien; ISO9001 vigente."},
		Recommendations: []string{"Aprobar un presupuesto de $7,000 pesos."},
		Metrics:         map[string]any{"total": 91000.0, "tickets": 4},
		Citations: []domain.Citation{
			{Value: "$48,500", Ref: "file:/Legal/contrato.pdf#p=7", Kind: "file", Status: domain.CitationVerified, Source: &domain.CitationSource{Path: "/Legal/contrato.pdf", Page: 7}},
			{Value: "24%", Ref: "calc:48500/200000", Kind: CiteCalc, Status: domain.CitationVerified, Source: &domain.CitationSource{Title: "Cálculo: 48500/200000"}},
			{Value: "$7,000", Ref: "file:/Legal/contrato.pdf#p=8", Kind: "file", Status: domain.CitationUnverified, Reason: ReasonLocationMismatch},
		},
	}
	sig := buildSignals(out)
	if sig == nil {
		t.Fatal("no signals")
	}
	byValue := map[string]domain.Signal{}
	for _, s := range sig.Items {
		byValue[strings.ReplaceAll(s.Value, " ", "")] = s
	}
	want := map[string]string{
		"$48,500": domain.SignalSourced,
		"24%":     domain.SignalCalculated,
		"120":     domain.SignalUnsupported,
		"1.234,5": domain.SignalUnsupported,
		"$7,000":  domain.SignalUnsupported,
		"91000":   domain.SignalUnsupported,
	}
	for v, st := range want {
		if byValue[v].Status != st {
			t.Errorf("%s: want %s, got %+v", v, st, byValue[v])
		}
	}
	for _, trivial := range []string{"2026", "3", "15", "4", "9001", "Q3"} {
		if _, ok := byValue[trivial]; ok {
			t.Errorf("%q is not a figure a person checks: %+v", trivial, byValue[trivial])
		}
	}
	if s := byValue["24%"]; s.Method != "48500/200000" {
		t.Errorf("a calculated figure carries its formula: %+v", s)
	}
	if s := byValue["$7,000"]; s.Reason != ReasonLocationMismatch {
		t.Errorf("a failed citation keeps its reason: %+v", s)
	}
	if !sig.Banner || sig.Sourced != 1 || sig.Calculated != 1 || sig.Unsupported != 4 {
		t.Errorf("counts: %+v", sig)
	}
	if byValue["$48,500"].Source == nil || byValue["$48,500"].Source.Page != 7 {
		t.Errorf("a sourced figure carries the place: %+v", byValue["$48,500"])
	}

	// everything backed: no banner
	ok := domain.StructuredOutput{Summary: "Margen de 24%.", Citations: []domain.Citation{{Value: "24%", Ref: "task:a", Kind: "task", Status: domain.CitationVerified}}}
	if s := buildSignals(ok); s == nil || s.Banner || s.Sourced != 1 {
		t.Errorf("fully sourced: %+v", s)
	}
	// nothing to check: nothing to say
	if s := buildSignals(domain.StructuredOutput{Summary: "Todo en orden, sin cifras relevantes (paso 2 de 3)."}); s != nil {
		t.Errorf("no figures: %+v", s)
	}
	// a figure the agent cited but never wrote, with a failed citation, is not hidden
	ghost := domain.StructuredOutput{Summary: "Sin cifras.", Citations: []domain.Citation{{Value: "$9,999", Ref: "task:x", Status: domain.CitationUnverified, Reason: ReasonNotSeen}}}
	if s := buildSignals(ghost); s == nil || !s.Banner || s.Items[0].Where != "citation" {
		t.Errorf("failed citation must stay visible: %+v", s)
	}
}

func TestCleanMethodBoundsWhatTheRuntimeDeclares(t *testing.T) {
	in := []string{"  Me quedé con las facturas\n de octubre ", "", "\x00\x01", strings.Repeat("x", 500)}
	for i := 0; i < 30; i++ {
		in = append(in, "paso")
	}
	got := cleanMethod(in)
	if len(got) != maxMethodSteps || got[0] != "Me quedé con las facturas de octubre" || len([]rune(got[2])) > maxMethodText {
		t.Fatalf("%q", got)
	}
}
