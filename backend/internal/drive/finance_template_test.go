package drive_test

import (
	"errors"
	"strings"
	"testing"

	"aiworkforce/backend/internal/drive"
)

func TestReconciliationComesOutInTheDepartmentsTemplate(t *testing.T) {
	e := newAgentEnv(t)
	h := drive.Human("u")
	for p, c := range map[string]string{
		"/Agents/sales/banco.csv":  "Fecha,Descripcion,Importe\n2026-11-03,Cobro,1500.00\n",
		"/Agents/sales/libros.csv": "Fecha,Descripcion,Importe\n2026-11-03,Cobro,1500.00\n",
	} {
		if _, err := e.svc.Write(e.ctx, h, drive.WriteInput{Path: p, Data: []byte(c)}); err != nil {
			t.Fatal(err)
		}
	}
	mine := tinyXLSX(t)
	ft := &fakeTemplates{fill: drive.TemplateFill{Data: mine, Ext: ".xlsx", Template: "Mi conciliación", TemplateID: "tpl_1", Version: 3, Report: "ok"}}
	e.fs.Templates = ft
	args := map[string]any{"kind": "reconcile", "path": "/Agents/sales/conc.xlsx",
		"sources": []any{map[string]any{"path": "/Agents/sales/banco.csv", "role": "bank"}, map[string]any{"path": "/Agents/sales/libros.csv", "role": "ledger"}}}
	r := e.fs.Run(e.ctx, "sales", drive.ActFinanceReport, args, false)
	if !r.OK || !strings.Contains(r.Summary, "Mi conciliación") || len(ft.got) != 1 || !strings.HasSuffix(ft.got[0], "|conciliacion") {
		t.Fatalf("the department's template was not used by default: %+v %v", r, ft.got)
	}
	f, err := e.svc.FileByPath(e.ctx, "/Agents/sales/conc.xlsx")
	if err != nil || f.Size != int64(len(mine)) {
		t.Fatalf("the delivered file is not the filled template: %v %+v", err, f)
	}
	// no template of that kind: the standard workbook is delivered, nothing breaks
	e.fs.Templates = &fakeTemplates{err: errors.New("there is no template")}
	args["path"] = "/Agents/sales/conc2.xlsx"
	if r := e.fs.Run(e.ctx, "sales", drive.ActFinanceReport, args, false); !r.OK {
		t.Fatalf("%+v", r)
	}
	// a template the person named that fails is an error, not a silent fallback
	args["path"], args["template"] = "/Agents/sales/conc3.xlsx", "otra"
	if r := e.fs.Run(e.ctx, "sales", drive.ActFinanceReport, args, false); r.OK {
		t.Fatalf("a named template that cannot be used must not fall back silently: %+v", r)
	}
}
