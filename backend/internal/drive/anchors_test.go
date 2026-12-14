package drive_test

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"strings"
	"testing"

	"github.com/go-pdf/fpdf"
	"github.com/xuri/excelize/v2"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/drive"
)

func pagedPDF(t *testing.T, pages ...string) []byte {
	t.Helper()
	p := fpdf.New("P", "mm", "A4", "")
	p.SetFont("Helvetica", "", 12)
	for _, txt := range pages {
		p.AddPage()
		p.SetXY(20, 30)
		p.MultiCell(170, 8, txt, "", "L", false)
	}
	var b bytes.Buffer
	if err := p.Output(&b); err != nil {
		t.Fatal(err)
	}
	return b.Bytes()
}

func workbook(t *testing.T) []byte {
	t.Helper()
	x := excelize.NewFile()
	_ = x.SetSheetName("Sheet1", "Ventas")
	_, _ = x.NewSheet("Otra")
	set := func(sh, cell string, v any) {
		if err := x.SetCellValue(sh, cell, v); err != nil {
			t.Fatal(err)
		}
	}
	set("Ventas", "A1", "Producto")
	set("Ventas", "B1", "Ingresos")
	set("Ventas", "A12", "Tornillos")
	set("Ventas", "B12", 48500)
	set("Ventas", "A13", "Tuercas")
	set("Ventas", "B13", 1200.5)
	set("Otra", "A1", "Producto")
	set("Otra", "B1", "Ingresos")
	set("Otra", "B12", 7)
	var b bytes.Buffer
	if err := x.Write(&b); err != nil {
		t.Fatal(err)
	}
	return b.Bytes()
}

func TestAnchorFragments(t *testing.T) {
	cases := map[string]drive.Anchor{
		"p=7":                    {Kind: drive.AnchorPage, Page: 7},
		"page=3":                 {Kind: drive.AnchorPage, Page: 3},
		"sheet=Ventas!B12":       {Kind: drive.AnchorSheet, Sheet: "Ventas", Range: "B12"},
		"sheet=Q3 2026!b2:d14":   {Kind: drive.AnchorSheet, Sheet: "Q3 2026", Range: "B2:D14"},
		"slide=4":                {Kind: drive.AnchorSlide, Slide: 4},
		"hoja='Mi hoja'!A1:B2":   {Kind: drive.AnchorSheet, Sheet: "Mi hoja", Range: "A1:B2"},
		"diapositiva=12":         {Kind: drive.AnchorSlide, Slide: 12},
	}
	for in, want := range cases {
		got, ok := drive.ParseFragment(in)
		if !ok || got != want {
			t.Errorf("%q -> %+v ok=%v, want %+v", in, got, ok, want)
		}
		if back, ok2 := drive.ParseFragment(got.Fragment()); !ok2 || back != got {
			t.Errorf("fragment %q does not round-trip: %+v", got.Fragment(), back)
		}
	}
	for _, bad := range []string{"", "p=0", "p=-2", "p=x", "sheet=Ventas", "sheet=!B2", "sheet=V!ZZZZ99", "slide=0", "foo=1", "p=1;drop"} {
		if a, ok := drive.ParseFragment(bad); ok {
			t.Errorf("%q must be refused, got %+v", bad, a)
		}
	}
	target, a, ok := drive.SplitRef("/Legal/contrato.pdf#p=7")
	if !ok || target != "/Legal/contrato.pdf" || a.Page != 7 {
		t.Fatalf("SplitRef: %q %+v %v", target, a, ok)
	}
	if target, _, ok := drive.SplitRef("/Legal/a#b.pdf"); ok || target != "/Legal/a#b.pdf" {
		t.Fatalf("a # that is not an anchor stays in the path: %q %v", target, ok)
	}
}

func TestLocatePDFPageHoldsThePassageOnlyOnItsPage(t *testing.T) {
	e := newAgentEnv(t)
	e.put(t, "/Shared/informe.pdf", pagedPDF(t,
		"Resumen ejecutivo del trimestre.",
		"Los ingresos fueron de 48.500 pesos en el trimestre.",
		"Anexos y notas finales."))
	f, _ := e.svc.FileByPath(e.ctx, "/Shared/informe.pdf")

	got, err := e.svc.Locate(e.ctx, f, 0, drive.Anchor{Kind: drive.AnchorPage, Page: 2}, "48.500")
	if err != nil || !got.Found || !got.Contains || len(got.Highlights) == 0 || got.Pages != 3 || got.Version != 1 {
		t.Fatalf("page 2 holds the figure: %+v %v", got, err)
	}
	// the same figure written the other way is the same figure
	if g, _ := e.svc.Locate(e.ctx, f, 0, drive.Anchor{Kind: drive.AnchorPage, Page: 2}, "$48,500"); !g.Contains {
		t.Fatalf("48,500 and 48.500 are the same figure: %+v", g)
	}
	// a citation to a page that does NOT hold the passage: found page, passage absent
	if g, _ := e.svc.Locate(e.ctx, f, 0, drive.Anchor{Kind: drive.AnchorPage, Page: 3}, "48.500"); !g.Found || g.Contains || len(g.Highlights) != 0 {
		t.Fatalf("page 3 must not hold the figure: %+v", g)
	}
	if g, _ := e.svc.Locate(e.ctx, f, 0, drive.Anchor{Kind: drive.AnchorPage, Page: 9}, "48.500"); g.Found || g.Reason != "no_such_page" || g.Pages != 3 {
		t.Fatalf("page 9 does not exist: %+v", g)
	}
	// a sheet anchor on a PDF is not a place
	if g, _ := e.svc.Locate(e.ctx, f, 0, drive.Anchor{Kind: drive.AnchorSheet, Sheet: "A", Range: "B2"}, ""); g.Found || g.Reason != "not_paged" {
		t.Fatalf("a PDF has no sheets: %+v", g)
	}
	// text quote with another case and spacing
	if g, _ := e.svc.Locate(e.ctx, f, 0, drive.Anchor{Kind: drive.AnchorPage, Page: 1}, "RESUMEN   ejecutivo"); !g.Contains {
		t.Fatalf("case and spacing do not matter: %+v", g)
	}
}

func TestLocateSheetCell(t *testing.T) {
	e := newAgentEnv(t)
	e.put(t, "/Shared/ventas.xlsx", workbook(t))
	f, _ := e.svc.FileByPath(e.ctx, "/Shared/ventas.xlsx")

	g, err := e.svc.Locate(e.ctx, f, 0, drive.Anchor{Kind: drive.AnchorSheet, Sheet: "Ventas", Range: "B12"}, "48500")
	if err != nil || !g.Found || !g.Contains || g.Sheet != "Ventas" || g.Range != "B12" {
		t.Fatalf("B12 of Ventas: %+v %v", g, err)
	}
	var hit, header bool
	for _, r := range g.Rows {
		header = header || r.Header
		for _, c := range r.Cells {
			hit = hit || c.Hit && c.Ref == "B12"
		}
	}
	if !hit || !header {
		t.Fatalf("the window must mark the hit cell and carry the header row: %+v", g.Rows)
	}
	// the same cell of ANOTHER sheet does not hold the figure
	if g, _ := e.svc.Locate(e.ctx, f, 0, drive.Anchor{Kind: drive.AnchorSheet, Sheet: "Otra", Range: "B12"}, "48500"); !g.Found || g.Contains {
		t.Fatalf("Otra!B12 holds 7, not 48500: %+v", g)
	}
	if g, _ := e.svc.Locate(e.ctx, f, 0, drive.Anchor{Kind: drive.AnchorSheet, Sheet: "Zeta", Range: "B12"}, ""); g.Found || g.Reason != "no_such_sheet" {
		t.Fatalf("no such sheet: %+v", g)
	}
	if g, _ := e.svc.Locate(e.ctx, f, 0, drive.Anchor{Kind: drive.AnchorSheet, Sheet: "Ventas", Range: "Z99"}, ""); g.Found || g.Reason != "no_such_cell" {
		t.Fatalf("no such cell: %+v", g)
	}
	if g, _ := e.svc.Locate(e.ctx, f, 0, drive.Anchor{Kind: drive.AnchorSheet, Sheet: "Ventas", Range: "A12:B13"}, "1200,5"); !g.Contains || !strings.Contains(g.Text, "Tuercas") {
		t.Fatalf("a range holds both rows: %+v", g)
	}
}

// ---- OCR ----

// fakeOCR answers every page with one line and one table, and records what it was asked.
type fakeOCR struct {
	calls  [][]int
	read   map[int]int
	err    error
	failAt int // the call number (1-based) from which it fails with err
}

func (f *fakeOCR) OCR(_ context.Context, in application.OCRRequest) (application.OCRResponse, error) {
	if f.read == nil {
		f.read = map[int]int{}
	}
	var pages []int
	for _, im := range in.Images {
		pages = append(pages, im.Page)
	}
	f.calls = append(f.calls, pages)
	if f.err != nil && len(f.calls) >= f.failAt {
		return application.OCRResponse{}, f.err
	}
	var out application.OCRResponse
	for _, p := range pages {
		f.read[p]++
		out.Pages = append(out.Pages, application.OCRPage{Page: p,
			Lines:  []application.OCRLine{{Text: fmt.Sprintf("Factura de la pagina %d por 1.250,00 pesos", p), Box: application.OCRBox{X: 0.1, Y: 0.2, W: 0.6, H: 0.03}}},
			Tables: []application.OCRTable{{Box: application.OCRBox{X: 0.1, Y: 0.5, W: 0.8, H: 0.2}, Rows: [][]string{{"Concepto", "Importe"}, {"Servicio", fmt.Sprint(p * 100)}}}}})
	}
	out.Usage = application.Usage{CostUSD: 0.01 * float64(len(pages))}
	return out, nil
}

func ocrEnv(t *testing.T, pages int, rd *fakeOCR, lim drive.OCRLimits) (*agentEnv, *drive.OCRService, drive.File) {
	t.Helper()
	e := newAgentEnv(t)
	e.svc.SetOCRStore(&drive.MemOCRStore{})
	e.put(t, "/Shared/escaneo.pdf", scannedPDF(t, pages))
	f, err := e.svc.FileByPath(e.ctx, "/Shared/escaneo.pdf")
	if err != nil {
		t.Fatal(err)
	}
	return e, &drive.OCRService{Svc: e.svc, Render: &fakeRender{}, Reader: rd, Limits: lim}, f
}

func TestOCRReadsAScanIntoPagesWithRegionsAndTables(t *testing.T) {
	rd := &fakeOCR{}
	e, o, f := ocrEnv(t, 5, rd, drive.OCRLimits{})
	prog, err := o.Run(e.ctx, f, 0, 0, 0)
	if err != nil || prog.Total != 5 || prog.Done != 5 || prog.Partial || prog.Read != 5 {
		t.Fatalf("progress: %+v %v", prog, err)
	}
	if len(rd.calls) != 2 || len(rd.calls[0]) != 4 { // 4 pages per model call
		t.Fatalf("calls: %v", rd.calls)
	}
	// the text of the scan is now ordinary page text, with the table as rows
	tx, err := e.svc.ReadText(e.ctx, f, 0, 0, 0)
	if err != nil || tx.Info.Scanned || !strings.Contains(tx.Text, "[page 3]\nFactura de la pagina 3") || !strings.Contains(tx.Text, "Servicio\t300") {
		t.Fatalf("read after ocr: scanned=%v err=%v\n%s", tx.Info.Scanned, err, tx.Text)
	}
	// a citation to page 3 finds the passage AND its region on the page
	g, err := e.svc.Locate(e.ctx, f, 0, drive.Anchor{Kind: drive.AnchorPage, Page: 3}, "1.250,00")
	if err != nil || !g.Found || !g.Contains || !g.FromOCR || len(g.Regions) != 1 || g.Regions[0].Y != 0.2 {
		t.Fatalf("locate on a scan: %+v %v", g, err)
	}
	// ...and the table region is the one that holds a table figure
	if g, _ := e.svc.Locate(e.ctx, f, 0, drive.Anchor{Kind: drive.AnchorPage, Page: 3}, "300"); len(g.Regions) != 1 || g.Regions[0].Y != 0.5 {
		t.Fatalf("the figure of a table points to the table: %+v", g.Regions)
	}
	// the figure of another page is not on page 4
	if g, _ := e.svc.Locate(e.ctx, f, 0, drive.Anchor{Kind: drive.AnchorPage, Page: 4}, "300"); g.Contains {
		t.Fatalf("page 4 does not hold 300: %+v", g)
	}
	// a second run reads nothing again
	rd.calls = nil
	if p, _ := o.Run(e.ctx, f, 0, 0, 0); p.Read != 0 || p.Done != 5 || len(rd.calls) != 0 {
		t.Fatalf("pages already read are never read twice: %+v calls=%v", p, rd.calls)
	}
}

func TestOCRThreeHundredPagesInBoundedResumableRuns(t *testing.T) {
	rd := &fakeOCR{}
	e, o, f := ocrEnv(t, 300, rd, drive.OCRLimits{PagesPerRun: 24})
	runs := 0
	var last drive.OCRProgress
	for {
		runs++
		p, err := o.Run(e.ctx, f, 0, 0, 0)
		if err != nil {
			t.Fatal(err)
		}
		if runs == 1 && (p.Read != 24 || !p.Partial || p.Reason != drive.OCRRunCap || p.Needed != 300) {
			t.Fatalf("first run must stop at its share: %+v", p)
		}
		last = p
		if !p.Partial || runs > 20 {
			break
		}
	}
	if last.Done != 300 || last.Partial || runs != 13 {
		t.Fatalf("300 pages in 13 runs of 24: runs=%d %+v", runs, last)
	}
	for p := 1; p <= 300; p++ {
		if rd.read[p] != 1 {
			t.Fatalf("page %d read %d times", p, rd.read[p])
		}
	}
}

func TestOCRRefusesHugeDocumentsAndStopsAtTheBudget(t *testing.T) {
	rd := &fakeOCR{}
	e, o, f := ocrEnv(t, 40, rd, drive.OCRLimits{MaxPages: 30})
	if p, _ := o.Run(e.ctx, f, 0, 0, 0); p.Reason != drive.OCRTooManyPages || p.Total != 40 || len(rd.calls) != 0 {
		t.Fatalf("beyond the cap nothing is read: %+v", p)
	}

	rd = &fakeOCR{err: &application.Exceeded{Scope: "org"}, failAt: 3}
	e, o, f = ocrEnv(t, 20, rd, drive.OCRLimits{PagesPerRun: 20})
	p, err := o.Run(e.ctx, f, 0, 0, 0)
	if err != nil || p.Reason != drive.OCRBudget || !p.Partial || p.Done != 8 {
		t.Fatalf("the budget stops the run with what was read kept: %+v %v", p, err)
	}
	// the pages read before the stop are searchable
	if tx, _ := e.svc.ReadText(e.ctx, f, 0, 0, 0); !strings.Contains(tx.Text, "Factura de la pagina 8") || !tx.Info.Scanned {
		t.Fatalf("partial text and still flagged as not fully read: scanned=%v", tx.Info.Scanned)
	}
	// no allowed provider that sees images
	rd = &fakeOCR{err: errors.New("runtime: no_allowed_provider for vision"), failAt: 1}
	e, o, f = ocrEnv(t, 3, rd, drive.OCRLimits{})
	if p, _ := o.Run(e.ctx, f, 0, 0, 0); p.Reason != drive.OCRUnavailable || p.Done != 0 {
		t.Fatalf("data policy without vision: %+v", p)
	}
	// without the plumbing: nothing happens, plainly
	e2 := newAgentEnv(t)
	e2.put(t, "/Shared/x.pdf", scannedPDF(t, 1))
	f2, _ := e2.svc.FileByPath(e2.ctx, "/Shared/x.pdf")
	if p, _ := (&drive.OCRService{Svc: e2.svc}).Run(e2.ctx, f2, 0, 0, 0); p.Reason != drive.OCRUnavailable {
		t.Fatalf("no store: %+v", p)
	}
}

func TestOCRSkipsPagesNobodyAskedFor(t *testing.T) {
	// a model that answers with a page that was not sent must not write it
	rd := &fakeOCR{}
	e, o, f := ocrEnv(t, 2, rd, drive.OCRLimits{})
	o.Reader = readerFunc(func(ctx context.Context, in application.OCRRequest) (application.OCRResponse, error) {
		return application.OCRResponse{Pages: []application.OCRPage{{Page: 99, Lines: []application.OCRLine{{Text: "intruso"}}}}}, nil
	})
	p, _ := o.Run(e.ctx, f, 0, 0, 0)
	if p.Done != 0 || p.Reason != drive.OCRFailed {
		t.Fatalf("%+v", p)
	}
	if tx, _ := e.svc.ReadText(e.ctx, f, 0, 0, 0); strings.Contains(tx.Text, "intruso") {
		t.Fatal("a page nobody asked for was stored")
	}
}

type readerFunc func(context.Context, application.OCRRequest) (application.OCRResponse, error)

func (f readerFunc) OCR(ctx context.Context, in application.OCRRequest) (application.OCRResponse, error) {
	return f(ctx, in)
}
