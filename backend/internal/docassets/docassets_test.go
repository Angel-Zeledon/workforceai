package docassets_test

import (
	"archive/zip"
	"bytes"
	"context"
	"errors"
	"strings"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/docassets"
	"aiworkforce/backend/internal/officedoc"
)

var tree = map[string][]string{ // department -> ancestors, nearest first
	"legal":        {},
	"legal-contr":  {"legal"},
	"finanzas":     {},
	"finanzas-cxp": {"finanzas"},
}

func newSvc() *docassets.Service {
	s := docassets.New(docassets.NewMemStore())
	agents := map[string]string{"a-legal": "legal", "a-contr": "legal-contr", "a-fin": "finanzas-cxp", "a-gen": ""}
	s.SetOffices(func(_ context.Context, _, d string) []string { return tree[d] },
		func(_ context.Context, _, agent string) (string, error) {
			if d, ok := agents[agent]; ok {
				return d, nil
			}
			return "", errors.New("unknown agent")
		})
	return s
}

func clauses() []docassets.Clause {
	return []docassets.Clause{{Type: "Limitación de responsabilidad", Standard: "Tope de 12 meses de honorarios", Fallbacks: []string{"Tope de 24 meses"}, RedLines: []string{"Responsabilidad ilimitada"}}}
}

func TestPlaybookVersionsAndInheritance(t *testing.T) {
	ctx := context.Background()
	s := newSvc()
	p1, err := s.SavePlaybook(ctx, "o1", "legal", "Contratos", "primera", "ana", clauses())
	if err != nil || p1.Version != 1 {
		t.Fatalf("%+v %v", p1, err)
	}
	cs := clauses()
	cs[0].Standard = "Tope de 6 meses"
	p2, _ := s.SavePlaybook(ctx, "o1", "legal", "Contratos", "baja el tope", "ana", cs)
	if p2.Version != 2 {
		t.Fatalf("version = %d", p2.Version)
	}
	// the old version is intact
	old, ok, _ := s.PlaybookVersion(ctx, "o1", "legal", 1)
	if !ok || old.Clauses[0].Standard != "Tope de 12 meses de honorarios" {
		t.Fatalf("v1 changed: %+v", old)
	}
	// a sub-department inherits; another branch sees nothing
	got, ok, _ := s.PlaybookForAgent(ctx, "o1", "a-contr")
	if !ok || got.Version != 2 || got.FromDepartment != "legal" {
		t.Fatalf("inherit: %+v", got)
	}
	if _, ok, _ := s.PlaybookForAgent(ctx, "o1", "a-fin"); ok {
		t.Fatal("another office's playbook is visible")
	}
	if _, ok, _ := s.PlaybookForAgent(ctx, "o2", "a-legal"); ok {
		t.Fatal("another organization's playbook is visible")
	}
	// a department's own wins over the inherited one
	own, _ := s.SavePlaybook(ctx, "o1", "legal-contr", "Propio", "", "ana", clauses())
	if g, _, _ := s.PlaybookForAgent(ctx, "o1", "a-contr"); g.Version != own.Version || g.DepartmentID != "legal-contr" || g.FromDepartment != "" {
		t.Fatalf("own: %+v", g)
	}
	// the company-wide playbook reaches everybody who has none
	if _, err := s.SavePlaybook(ctx, "o1", docassets.GeneralID, "General", "", "dir", clauses()); err != nil {
		t.Fatal(err)
	}
	if g, ok, _ := s.PlaybookForAgent(ctx, "o1", "a-fin"); !ok || g.DepartmentID != docassets.GeneralID {
		t.Fatalf("general: %+v", g)
	}
	// an unknown agent fails closed
	if _, _, err := s.PlaybookForAgent(ctx, "o1", "a-x"); err == nil {
		t.Fatal("unknown agent served")
	}
}

func TestPlaybookValidation(t *testing.T) {
	ctx := context.Background()
	s := newSvc()
	bad := [][]docassets.Clause{
		nil,
		{{Type: "", Standard: "x"}},
		{{Type: "A", Standard: "x"}, {Type: "a", Standard: "y"}}, // repeated type
		{{Type: "A"}}, // nothing to compare with
	}
	for i, c := range bad {
		if _, err := s.SavePlaybook(ctx, "o1", "legal", "n", "", "u", c); !errors.Is(err, docassets.ErrInvalid) {
			t.Errorf("case %d: %v", i, err)
		}
	}
	many := make([]docassets.Clause, docassets.MaxClauses+1)
	for i := range many {
		many[i] = docassets.Clause{Type: strings.Repeat("x", i+1), Standard: "s"}
	}
	if _, err := s.SavePlaybook(ctx, "o1", "legal", "n", "", "u", many); err == nil {
		t.Fatal("too many clauses")
	}
	// control characters never reach the playbook
	p, err := s.SavePlaybook(ctx, "o1", "legal", "n\x00", "", "u", []docassets.Clause{{Type: "T\x07ipo", Standard: "ok\x1b[31m"}})
	if err != nil || strings.ContainsAny(p.Clauses[0].Type+p.Clauses[0].Standard+p.Name, "\x00\x07\x1b") {
		t.Fatalf("%+v %v", p, err)
	}
}

func tpl(t *testing.T) []byte {
	t.Helper()
	b, err := officedoc.BuildPPTX(officedoc.Deck{Slides: []officedoc.Slide{{Title: "Plantilla"}}}, nil)
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func TestTemplateUploadAndBreakIt(t *testing.T) {
	ctx := context.Background()
	s := newSvc()
	good := tpl(t)
	tp, err := s.UploadTemplate(ctx, "o1", "legal", "legal.potx", "ana", good)
	if err != nil || len(tp.Layouts) != 5 {
		t.Fatalf("%+v %v", tp, err)
	}
	// sub-department inherits, other branch does not
	if b := s.TemplateForAgent(ctx, "o1", "a-contr"); !bytes.Equal(b, good) {
		t.Fatal("inherited template not served")
	}
	if b := s.TemplateForAgent(ctx, "o1", "a-fin"); b != nil {
		t.Fatal("another office's template served")
	}
	// refusals
	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	w, _ := zw.Create("ppt/vbaProject.bin")
	_, _ = w.Write([]byte("x"))
	w, _ = zw.Create("[Content_Types].xml")
	_, _ = w.Write([]byte("<Types/>"))
	_ = zw.Close()
	for name, c := range map[string]struct {
		file string
		data []byte
	}{
		"pptm":      {"x.pptm", good},
		"potm":      {"x.potm", good},
		"txt":       {"x.txt", good},
		"empty":     {"x.potx", nil},
		"corrupt":   {"x.potx", []byte("PK\x03\x04garbage")},
		"macros":    {"x.pptx", buf.Bytes()},
		"not a zip": {"x.potx", []byte("hello")},
	} {
		if _, err := s.UploadTemplate(ctx, "o1", "finanzas", c.file, "u", c.data); !errors.Is(err, docassets.ErrInvalid) {
			t.Errorf("%s accepted: %v", name, err)
		}
	}
	if err := s.DeleteTemplate(ctx, "o1", "legal"); err != nil {
		t.Fatal(err)
	}
	if b := s.TemplateForAgent(ctx, "o1", "a-legal"); b != nil {
		t.Fatal("deleted template still served")
	}
}

func TestPlaybookToolServesOnlyTheAgentsBranch(t *testing.T) {
	ctx := context.Background()
	s := newSvc()
	_, _ = s.SavePlaybook(ctx, "o1", "legal", "Contratos", "", "ana", clauses())
	_, _ = s.SavePlaybook(ctx, "o1", "finanzas", "Finanzas", "", "ana", []docassets.Clause{{Type: "Pagos", Standard: "SECRETO-FINANZAS"}})
	tool := &docassets.Tool{Svc: s, AgentTools: func(_ context.Context, _, agent string) ([]string, error) {
		if agent == "a-gen" {
			return []string{"web"}, nil
		}
		return []string{"fs"}, nil
	}}
	run := func(agent string) application.NativeResult {
		return tool.Run(ctx, application.GatewayCall{Org: "o1", AgentID: agent, Tool: "playbook", Action: "get"}, false)
	}
	r := run("a-contr")
	if r.Status != "succeeded" || len(r.Blocks) != 1 || !strings.Contains(r.Blocks[0], "Limitación de responsabilidad") || !strings.Contains(r.Blocks[0], "LÍNEA ROJA") || !strings.Contains(r.Blocks[0], "versión 1") {
		t.Fatalf("legal agent: %+v", r)
	}
	if strings.Contains(r.Blocks[0], "SECRETO-FINANZAS") {
		t.Fatal("another office's playbook leaked")
	}
	if r := run("a-fin"); strings.Contains(strings.Join(r.Blocks, ""), "Limitación de responsabilidad") || !strings.Contains(strings.Join(r.Blocks, ""), "SECRETO-FINANZAS") {
		t.Fatalf("finance agent: %+v", r)
	}
	if r := run("a-gen"); r.Status != "failed" || r.Code != "tool_not_granted" {
		t.Fatalf("an agent without the tool: %+v", r)
	}
	if r := run("a-x"); r.Status != "failed" {
		t.Fatalf("unknown agent must fail closed: %+v", r)
	}
	if a := tool.Assess(ctx, application.GatewayCall{Org: "o1", AgentID: "a-legal", Action: "delete"}); a.DenyCode == "" {
		t.Fatal("unknown action allowed")
	}
	if side, ok := tool.SideEffect("get"); side || !ok {
		t.Fatal("get must be a read")
	}
}
