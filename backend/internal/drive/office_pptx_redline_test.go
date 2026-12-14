package drive_test

import (
	"context"
	"bytes"
	"io"
	"strings"
	"testing"

	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/officedoc"
)

func deckArgs(path string) map[string]any {
	return map[string]any{"path": path, "document": map[string]any{"title": "Plan", "slides": []any{
		map[string]any{"title": "Portada", "subtitle": "Finanzas"},
		map[string]any{"title": "Metas", "bullets": []any{"Uno", "Dos"}, "notes": "hablar despacio"},
	}}}
}

func (e *agentEnv) bytesOf(t *testing.T, path string) ([]byte, drive.File) {
	t.Helper()
	f, err := e.svc.FileByPath(e.ctx, path)
	if err != nil {
		t.Fatal(err)
	}
	rc, _, err := e.svc.Open(e.ctx, f, 0)
	if err != nil {
		t.Fatal(err)
	}
	defer rc.Close()
	b, _ := io.ReadAll(rc)
	return b, f
}

func TestWriteAndEditPPTXWithDepartmentTemplate(t *testing.T) {
	e := newAgentEnv(t)
	// the department's template: the default master, recoloured so we can tell it was used
	tpl, err := officedoc.BuildPPTX(officedoc.Deck{Slides: []officedoc.Slide{{Title: "x"}}}, nil)
	if err != nil {
		t.Fatal(err)
	}
	used := 0
	e.fs.DeckTemplate = func(_ context.Context, org, agent string) []byte { used++; return tpl }
	args := deckArgs("/Agents/sales/plan.pptx")
	if pl := e.plan("sales", "write_document", args); pl.Deny != "" || pl.Approval {
		t.Fatalf("plan: %+v", pl)
	}
	if rr := e.fs.Run(e.ctx, "sales", "write_document", args, false); !rr.OK {
		t.Fatalf("run: %+v", rr)
	}
	if used == 0 {
		t.Fatal("the department template was not asked for")
	}
	b, f := e.bytesOf(t, "/Agents/sales/plan.pptx")
	if sl, err := officedoc.ExtractPPTX(b); err != nil || len(sl) != 2 || sl[1].Notes != "hablar despacio" {
		t.Fatalf("deck: %v %+v", err, sl)
	}
	// the agent reads it (text with slide markers) and the viewer gets slides
	rr := e.fs.Run(e.ctx, "sales", "read", map[string]any{"path": "/Agents/sales/plan.pptx"}, false)
	if !rr.OK || !strings.Contains(rr.Text, "[slide 2] Metas") {
		t.Fatalf("read: %+v", rr)
	}
	if p := drive.BuildPreview("plan.pptx", b); p.Kind != "slides" || len(p.Slides) != 2 {
		t.Fatalf("preview: %+v", p)
	}
	// edit in place: a new version, the first one is kept
	ea := editArgs("/Agents/sales/plan.pptx", f.CurrentVersion,
		map[string]any{"op": "replace", "old": "Uno", "new": "Primero"},
		map[string]any{"op": "add_slide", "slide": map[string]any{"title": "Cierre", "bullets": []any{"Gracias"}}})
	if rr := e.fs.Run(e.ctx, "sales", "edit", ea, false); !rr.OK {
		t.Fatalf("edit: %+v", rr)
	}
	nb, nf := e.bytesOf(t, "/Agents/sales/plan.pptx")
	sl, _ := officedoc.ExtractPPTX(nb)
	if nf.CurrentVersion != f.CurrentVersion+1 || len(sl) != 3 || sl[1].Lines[0] != "Primero" {
		t.Fatalf("edited: v%d %+v", nf.CurrentVersion, sl)
	}
	rc, _, err := e.svc.Open(e.ctx, nf, f.CurrentVersion)
	var old []byte
	if err == nil {
		old, _ = io.ReadAll(rc)
		rc.Close()
	}
	if err != nil || !bytes.Equal(old, b) {
		t.Fatalf("the original version must stay intact: %v", err)
	}
	// a macro presentation is not a type of the drive
	if pl := e.plan("sales", "write_document", map[string]any{"path": "/Agents/sales/x.pptm", "document": args["document"]}); pl.Deny == "" {
		t.Fatal(".pptm accepted")
	}
	// a broken deck is reported, nothing is written
	bad := map[string]any{"path": "/Agents/sales/mal.pptx", "document": map[string]any{"slides": []any{}}}
	if rr := e.fs.Run(e.ctx, "sales", "write_document", bad, false); rr.OK || rr.Code != "invalid_args" {
		t.Fatalf("bad deck: %+v", rr)
	}
}

func TestEditOfDocumentWrittenByAPersonIsTracked(t *testing.T) {
	e := newAgentEnv(t)
	d, _ := officedoc.Parse(map[string]any{"blocks": []any{map[string]any{"type": "paragraph", "text": "La penalidad sera del 10% mensual."}}})
	docx, _ := officedoc.Build(officedoc.FormatDOCX, d)
	if _, err := e.svc.Write(e.ctx, drive.Human("u"), drive.WriteInput{Path: "/Agents/sales/contrato.docx", Data: docx}); err != nil {
		t.Fatal(err)
	}
	e.fs.AgentName = func(_ context.Context, org, agent string) string { return "Agente de Ventas" }
	rr := e.fs.Run(e.ctx, "sales", "edit", editArgs("/Agents/sales/contrato.docx", 1, map[string]any{"op": "replace", "old": "10%", "new": "2%"}), false)
	if !rr.OK || rr.Data["tracked_changes"] != true {
		t.Fatalf("edit: %+v", rr)
	}
	b, _ := e.bytesOf(t, "/Agents/sales/contrato.docx")
	ch, _ := officedoc.ListChanges(b)
	if len(ch) != 2 || ch[0].Author != "Agente de Ventas" {
		t.Fatalf("changes: %+v", ch)
	}
	// the agent's own document is edited directly
	if rr := e.fs.Run(e.ctx, "sales", "write_document", map[string]any{"path": "/Agents/sales/mio.docx", "document": map[string]any{"blocks": []any{map[string]any{"type": "paragraph", "text": "hola mundo"}}}}, false); !rr.OK {
		t.Fatal(rr)
	}
	rr = e.fs.Run(e.ctx, "sales", "edit", editArgs("/Agents/sales/mio.docx", 1, map[string]any{"op": "replace", "old": "hola", "new": "adios"}), false)
	if !rr.OK || rr.Data["tracked_changes"] != false {
		t.Fatalf("own doc: %+v", rr)
	}
}

func TestRedlineWritesCopyAndTableAndNeverTouchesTheOriginal(t *testing.T) {
	e := newAgentEnv(t)
	d, _ := officedoc.Parse(map[string]any{"blocks": []any{
		map[string]any{"type": "paragraph", "text": "8.2 La penalidad sera del 10% mensual sin tope."},
		map[string]any{"type": "paragraph", "text": "12.1 Jurisdiccion en Madrid."},
	}})
	docx, _ := officedoc.Build(officedoc.FormatDOCX, d)
	if _, err := e.svc.Write(e.ctx, drive.Human("u"), drive.WriteInput{Path: "/Agents/sales/contrato.docx", Data: docx}); err != nil {
		t.Fatal(err)
	}
	args := map[string]any{"path": "/Agents/sales/contrato.docx", "issues": []any{
		map[string]any{"clause": "8.2 Penalidad", "risk": "alto", "deviation": "sin tope", "original_text": "10% mensual sin tope", "suggested_text": "2% mensual con tope del 10%", "page": 4.0, "playbook_clause": "Penalidades"},
		map[string]any{"clause": "12.1 Jurisdiccion", "risk": "medio", "deviation": "fuera de la sede", "original_text": "Jurisdiccion en Madrid", "page": 7.0},
		map[string]any{"clause": "20 Fuerza mayor", "risk": "bajo", "deviation": "no existe", "original_text": "texto que no esta", "page": 12.0},
	}}
	if pl := e.plan("sales", "redline", args); pl.Deny != "" || pl.Approval {
		t.Fatalf("plan: %+v", pl)
	}
	rr := e.fs.Run(e.ctx, "sales", "redline", args, false)
	if !rr.OK || rr.Data["proposed"] != 1 || rr.Data["comment_only"] != 1 || rr.Data["not_located"] != 1 {
		t.Fatalf("run: %+v", rr)
	}
	orig, f := e.bytesOf(t, "/Agents/sales/contrato.docx")
	if !bytes.Equal(orig, docx) || f.CurrentVersion != 1 {
		t.Fatal("the original contract was modified")
	}
	red, _ := e.bytesOf(t, "/Agents/sales/contrato - revisión.docx")
	ch, err := officedoc.ListChanges(red)
	if err != nil {
		t.Fatal(err)
	}
	kinds := map[string]int{}
	var body string
	for _, c := range ch {
		kinds[c.Kind]++
		if c.Kind == "comment" {
			body += c.Text
		}
	}
	if kinds["deletion"] != 1 || kinds["insertion"] != 1 || kinds["comment"] != 2 {
		t.Fatalf("changes: %+v", ch)
	}
	if !strings.Contains(body, "8.2 Penalidad, p. 4") || !strings.Contains(body, "Riesgo Alto") {
		t.Fatalf("comments must cite the clause and the page: %q", body)
	}
	tb, _ := e.bytesOf(t, "/Agents/sales/contrato - revisión - tabla de riesgos.xlsx")
	if x := drive.Extract("t.xlsx", tb, 0).Text; !strings.Contains(x, "No localizada") || !strings.Contains(x, "12.1 Jurisdiccion, p. 7") {
		t.Fatalf("table: %s", x)
	}
	// nothing locatable: refused, nothing written
	none := map[string]any{"path": "/Agents/sales/contrato.docx", "output_path": "/Agents/sales/otra.docx", "issues": []any{map[string]any{"clause": "x", "deviation": "y", "original_text": "no existe"}}}
	if rr := e.fs.Run(e.ctx, "sales", "redline", none, false); rr.OK || rr.Code != "edit_not_found" {
		t.Fatalf("none: %+v", rr)
	}
	// another agent's desk is not readable; the output outside the agent's zones needs approval
	if pl := e.plan("sales", "redline", map[string]any{"path": "/Agents/legal/ajeno.md", "issues": args["issues"]}); pl.Deny == "" {
		t.Fatal("redline of a file outside the areas must be refused")
	}
	out := map[string]any{"path": "/Agents/sales/contrato.docx", "output_path": "/Shared/revision.docx", "issues": args["issues"]}
	if pl := e.plan("sales", "redline", out); pl.Deny != "" || !pl.Approval {
		t.Fatalf("shared output must ask: %+v", pl)
	}
	if pl := e.plan("sales", "redline", map[string]any{"path": "/Agents/sales/contrato.docx"}); pl.Deny != "invalid_args" {
		t.Fatalf("no issues: %+v", pl)
	}
}
