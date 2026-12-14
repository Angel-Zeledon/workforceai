package drive_test

import (
	"context"
	"errors"
	"strings"
	"testing"

	"aiworkforce/backend/internal/drive"
)

type fakeTemplates struct {
	fill drive.TemplateFill
	err  error
	got  []string
}

func (f *fakeTemplates) Fill(_ context.Context, _, office, person, selector string, _ map[string]any, _ map[string][]map[string]any) (drive.TemplateFill, error) {
	f.got = append(f.got, office+"|"+person+"|"+selector)
	return f.fill, f.err
}
func (f *fakeTemplates) Describe(_ context.Context, _, _, _ string) string {
	return "- Conciliación (xlsx)"
}

type fakeTerms struct{}

func (fakeTerms) Check(_ context.Context, _, _, text string) []string {
	if strings.Contains(text, "voucher") {
		return []string{"«voucher» no se usa: di «póliza»."}
	}
	return nil
}

func TestFillTemplateWritesInTheTemplateFormatAndNeverOnErrors(t *testing.T) {
	e := newAgentEnv(t)
	ft := &fakeTemplates{fill: drive.TemplateFill{Data: tinyXLSX(t), Ext: ".xlsx", Template: "Conciliación", TemplateID: "tpl_1", Version: 2, Report: "ok"}}
	e.fs.Templates, e.fs.Terms = ft, fakeTerms{}

	args := map[string]any{"path": "/Agents/sales/conciliacion.xlsx", "template": "conciliación", "values": map[string]any{"nota": "voucher 12"}}
	if pl := e.plan("sales", "fill_template", args); pl.Deny != "" || pl.Approval {
		t.Fatalf("a fill on the agent's desk should be free: %+v", pl)
	}
	rr := e.fs.Run(e.ctx, "sales", "fill_template", args, false)
	if !rr.OK {
		t.Fatalf("run: %+v", rr)
	}
	if !strings.Contains(rr.Summary, "Plantilla «Conciliación» (versión 2)") || !strings.Contains(rr.Summary, "voucher") {
		t.Fatalf("the result should name the template and flag the forbidden word: %q", rr.Summary)
	}
	if _, err := e.svc.FileByPath(e.ctx, "/Agents/sales/conciliacion.xlsx"); err != nil {
		t.Fatalf("the file was not written: %v", err)
	}

	// the extension must be the template's
	bad := map[string]any{"path": "/Agents/sales/otra.docx", "template": "conciliación"}
	if rr := e.fs.Run(e.ctx, "sales", "fill_template", bad, false); rr.OK || !strings.Contains(rr.Summary, ".xlsx") {
		t.Fatalf("a wrong extension must be refused with the right one: %+v", rr)
	}

	// a report with errors writes nothing and tells what to correct
	ft.fill = drive.TemplateFill{HasErrors: true, Report: "columna «Monto» sin dato"}
	miss := map[string]any{"path": "/Agents/sales/nueva.xlsx", "template": "conciliación"}
	rr = e.fs.Run(e.ctx, "sales", "fill_template", miss, false)
	if rr.OK || !strings.Contains(rr.Summary, "Monto") {
		t.Fatalf("errors must come back to the agent: %+v", rr)
	}
	if _, err := e.svc.FileByPath(e.ctx, "/Agents/sales/nueva.xlsx"); err == nil {
		t.Fatal("a failed fill wrote a file")
	}

	// an unknown template (or one of another department) is an error the agent can read
	ft.err = errors.New("there is no template «x» for your department")
	rr = e.fs.Run(e.ctx, "sales", "fill_template", map[string]any{"path": "/Agents/sales/z.xlsx", "template": "x"}, false)
	if rr.OK || !strings.Contains(rr.Summary, "no template") {
		t.Fatalf("unknown template: %+v", rr)
	}

	// outside the agent's own areas it still needs a human
	ft.err, ft.fill = nil, drive.TemplateFill{Data: tinyXLSX(t), Ext: ".xlsx", Template: "C", Version: 1}
	if pl := e.plan("sales", "fill_template", map[string]any{"path": "/Shared/c.xlsx", "template": "c"}); !pl.Approval && pl.Deny == "" {
		t.Fatalf("a write outside the agent's areas must ask: %+v", pl)
	}
	if !drive.IsWriteAction(drive.ActFillTemplate) {
		t.Fatal("fill_template is a write")
	}
	if rr := e.fs.Run(e.ctx, "sales", "templates", nil, false); !rr.OK || !strings.Contains(rr.Text, "Conciliación") {
		t.Fatalf("templates: %+v", rr)
	}
}
