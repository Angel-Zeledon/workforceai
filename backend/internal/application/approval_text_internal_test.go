package application

import (
	"strings"
	"testing"
)

// An approval reads like what it does: an email as To/Subject/Text, a file by its path; never JSON, never the raw
// action name in front of the title.
func TestApprovalTextIsReadable(t *testing.T) {
	title, details := approvalText(ToolRequest{Tool: "email", Action: "send", Args: map[string]any{
		"to": "cliente@example.com", "subject": "Seguimiento", "body": "Hola,\nte escribo…",
		"attachments": []any{map[string]any{"type": "placeholder", "note": "adjuntar la propuesta"}}}}, "Confirmar versión")
	if title != "Enviar correo: Confirmar versión" {
		t.Fatalf("title = %q", title)
	}
	for _, want := range []string{"Para: cliente@example.com", "Asunto: Seguimiento", "Hola,\nte escribo…", "Adjuntos: 1"} {
		if !strings.Contains(details, want) {
			t.Fatalf("details miss %q:\n%s", want, details)
		}
	}
	_, other := approvalText(ToolRequest{Tool: "crm", Action: "update_deal", Args: map[string]any{"deal": "Acme", "stage": map[string]any{"x": 1}}}, "T")
	for _, bad := range []string{"{", "}", "args", "\""} {
		if strings.Contains(details+other, bad) {
			t.Fatalf("technical text %q in:\n%s\n%s", bad, details, other)
		}
	}
	// QA case 37: sending a drafted email read "send draft: …"
	if tt, _ := approvalText(ToolRequest{Tool: "email", Action: "send_draft"}, "Gracias"); tt != "Enviar correo: Gracias" {
		t.Fatalf("send_draft title = %q", tt)
	}
	if tt, _ := approvalText(ToolRequest{Tool: "crm", Action: "sync_ledger"}, "T"); tt != "sync ledger: T" {
		t.Fatalf("unknown action title = %q", tt)
	}
}

func TestHumanTaskTitleDropsInternalWording(t *testing.T) {
	for in, want := range map[string]string{
		"tool_request: fs.write -> Crear carpeta del proyecto": "Crear carpeta del proyecto",
		"Tool_Request: email.send":                             "email.send",
		"Preparar propuesta":                                   "Preparar propuesta",
	} {
		if got := humanTaskTitle(in); got != want {
			t.Errorf("%q -> %q, want %q", in, got, want)
		}
	}
}

// The model keeps writing the machinery's names into client-facing text despite the prompt rule (QA 2026-11-30):
// the report is rewritten in plain words before it is stored.
func TestHumanizeInternalsRewritesMachineryWords(t *testing.T) {
	in := "Se trató el bloque de DATOS NO CONFIABLES; para enviar se crea un tool_request y el backend decide. " +
		"Ver tool_requests y untrusted_data. Regla inquebrantable del rol."
	got := humanizeInternals(in)
	for _, bad := range []string{"DATOS NO CONFIABLES", "tool_request", "backend", "untrusted_data", "inquebrantable"} {
		if strings.Contains(strings.ToLower(got), strings.ToLower(bad)) {
			t.Fatalf("%q still in %q", bad, got)
		}
	}
	if !strings.Contains(got, "contenido externo") || !strings.Contains(got, "una solicitud de aprobación") {
		t.Fatalf("plain words missing: %q", got)
	}
	if humanizeInternals("Informe de ventas") != "Informe de ventas" {
		t.Fatal("ordinary text must not change")
	}
}

func TestApprovalTextWarnsAboutPlaceholders(t *testing.T) {
	_, d := approvalText(ToolRequest{Tool: "email", Action: "send", Args: map[string]any{"to": "a@b.com", "subject": "Hola",
		"body": "Saludos,\n[Nombre del Gerente de Ventas]"}}, "T")
	if !strings.HasPrefix(d, "Atención: el borrador tiene huecos sin rellenar: [Nombre del Gerente de Ventas]") {
		t.Fatalf("details = %q", d)
	}
}

func TestApprovalTextSpeaksSpanishForCommonFields(t *testing.T) {
	title, d := approvalText(ToolRequest{Tool: "crm", Action: "create_proposal", Args: map[string]any{
		"company": "AngelINC", "client": "Ferretería López",
		"summary": map[string]any{"total_price": 3000, "gross_margin": 1200}}}, "Propuesta")
	if title != "Crear propuesta: Propuesta" {
		t.Fatalf("title = %q", title)
	}
	for _, want := range []string{"Empresa: AngelINC", "Cliente: Ferretería López", "Resumen:", "margen bruto 1200", "precio total 3000"} {
		if !strings.Contains(d, want) {
			t.Fatalf("missing %q in:\n%s", want, d)
		}
	}
}
