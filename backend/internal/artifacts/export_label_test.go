package artifacts_test

import (
	"context"
	"strings"
	"testing"

	"aiworkforce/backend/internal/artifacts"
)

// AI Act art. 50: a Word export carries the legend the company configured, at the end, and only when it is due.
func TestExportDocxCarriesTheAILabelWhenConfigured(t *testing.T) {
	label := "Contenido generado con ayuda de inteligencia artificial."
	var agentMade []bool
	e := newEnv(t, func(c *artifacts.Config) {
		c.AILabel = func(_ context.Context, _ string, _ string, made bool) string {
			agentMade = append(agentMade, made)
			return label
		}
	})
	doc := e.create(e.me, artifacts.CreateInput{Kind: artifacts.KindDoc, Title: "Informe", Content: raw(
		`{"schema":"aiw.doc/1","doc":{"type":"doc","content":[{"type":"paragraph","content":[{"type":"text","text":"Hola"}]}]}}`)})
	f, err := e.svc.Export(e.ctx, e.me, doc.ID, 0, "docx")
	if err != nil {
		t.Fatal(err)
	}
	xml := unzip(t, f.Data)["word/document.xml"]
	if !strings.Contains(xml, label) || strings.Index(xml, label) < strings.Index(xml, "Hola") {
		t.Fatalf("the legend is missing or comes before the text: %s", xml)
	}
	if len(agentMade) != 1 || agentMade[0] {
		t.Fatalf("a document written by a person is not agent-made: %v", agentMade)
	}
	// no legend configured: the export is untouched
	e2 := newEnv(t, nil)
	d2 := e2.create(e2.me, artifacts.CreateInput{Kind: artifacts.KindDoc, Title: "Informe", Content: raw(
		`{"schema":"aiw.doc/1","doc":{"type":"doc","content":[{"type":"paragraph","content":[{"type":"text","text":"Hola"}]}]}}`)})
	f2, _ := e2.svc.Export(e2.ctx, e2.me, d2.ID, 0, "docx")
	if strings.Contains(unzip(t, f2.Data)["word/document.xml"], "inteligencia artificial") {
		t.Fatal("a legend appeared with none configured")
	}
}
