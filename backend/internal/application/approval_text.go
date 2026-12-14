package application

import (
	"aiworkforce/backend/internal/sanitize"
	"fmt"
	"regexp"
	"slices"
	"strings"
)

// approvalVerbs names the common actions in words a person reads ("send" -> "Enviar correo").
var approvalVerbs = map[string]string{
	"email:send": "Enviar correo", "email:send_draft": "Enviar correo", "email:send_proposal": "Enviar propuesta", "email:reply": "Responder correo",
	"fs:write": "Guardar archivo", "fs:delete": "Borrar archivo", "fs:move": "Mover archivo",
	"calendar:create": "Crear evento", "calendar:invite": "Enviar invitación",
}

// actionVerbs names the action alone when the tool is not in approvalVerbs ("create_proposal" -> "Crear propuesta").
var actionVerbs = map[string]string{
	"create_proposal": "Crear propuesta", "send_proposal": "Enviar propuesta", "create_invoice": "Crear factura",
	"send_invoice": "Enviar factura", "create_contact": "Crear contacto", "update_contact": "Actualizar contacto",
	"create_deal": "Crear oportunidad", "update_deal": "Actualizar oportunidad", "post": "Publicar", "publish": "Publicar",
	"pay": "Pagar", "transfer": "Transferir", "prepare": "Preparar", "draft": "Redactar", "analyze": "Analizar", "review": "Revisar", "schedule": "Programar", "book": "Reservar", "write_document": "Guardar documento",
	"send": "Enviar", "send_draft": "Enviar borrador", "save_draft": "Guardar borrador", "reply": "Responder", "delete": "Borrar", "create": "Crear", "update": "Actualizar",
}

// approvalArgLabels are the names a person sees for the usual arguments.
var approvalArgLabels = map[string]string{
	"to": "Para", "cc": "Copia", "bcc": "Copia oculta", "subject": "Asunto", "path": "Archivo", "title": "Título",
	"when": "Cuándo", "start": "Inicio", "end": "Fin", "amount": "Importe", "recipient": "Destinatario",
	"company": "Empresa", "client": "Cliente", "customer": "Cliente", "lines": "Líneas", "items": "Conceptos",
	"summary": "Resumen", "notes": "Notas", "note": "Nota", "terms": "Condiciones", "suggested_terms_note": "Condiciones sugeridas",
	"description": "Descripción", "quantity": "Cantidad", "unit_price": "Precio unitario", "total": "Total",
	"total_price": "Precio total", "estimated_total_cost": "Coste total estimado", "gross_margin": "Margen bruto",
	"gross_margin_percent": "Margen bruto (%)", "currency": "Moneda", "due_date": "Vencimiento", "date": "Fecha",
	"type": "Tipo", "kind": "Tipo", "outline": "Esquema", "sections": "Secciones", "intro": "Introducción", "next_steps": "Próximos pasos",
	"financials": "Cifras", "conditions": "Condiciones", "scope": "Alcance", "goal": "Objetivo", "language": "Idioma",
	"name": "Nombre", "email": "Correo", "phone": "Teléfono", "price": "Precio", "discount": "Descuento", "tax": "Impuesto",
}

// argLabel is the readable name of an argument key (known keys in Spanish; others without underscores).
func argLabel(k string) string {
	if l, ok := approvalArgLabels[strings.ToLower(k)]; ok {
		return l
	}
	if k == "" {
		return k
	}
	return strings.ToUpper(k[:1]) + strings.ReplaceAll(k[1:], "_", " ")
}

// ApprovalVerb names an action in words a person reads ("email", "send" -> "Enviar correo"); unknown actions keep
// their own words without underscores.
func ApprovalVerb(tool, action string) string {
	if v, ok := approvalVerbs[tool+":"+action]; ok {
		return v
	}
	if v, ok := actionVerbs[action]; ok {
		return v
	}
	return strings.ReplaceAll(action, "_", " ")
}

// approvalText is the title and the details of an approval card: what the action does, readable, never JSON.
func approvalText(tr ToolRequest, taskTitle string) (title, details string) {
	if tr.Tool == "mcp" && tr.Action == "act" {
		return MCPApprovalText(tr.Args, nil)
	}
	title = fmt.Sprintf("%s: %s", ApprovalVerb(tr.Tool, tr.Action), taskTitle)

	var lines []string
	body := ""
	keys := make([]string, 0, len(tr.Args))
	for k := range tr.Args {
		keys = append(keys, k)
	}
	slices.SortFunc(keys, func(a, b string) int { return argOrder(a) - argOrder(b) })
	for _, k := range keys {
		v := tr.Args[k]
		switch k {
		case "body", "text", "content", "message":
			body = argString(v)
			continue
		case "attachments":
			if xs, ok := v.([]any); ok {
				lines = append(lines, fmt.Sprintf("Adjuntos: %d", len(xs)))
			}
			continue
		}
		label := argLabel(k)
		if s := argString(v); s != "" {
			lines = append(lines, label+": "+s)
		}
	}
	details = strings.Join(lines, "\n")
	if body != "" {
		details = strings.TrimSpace(details + "\n\n" + body)
	}
	if gaps := sanitize.FindPlaceholders(body + "\n" + argString(tr.Args["subject"])); len(gaps) > 0 {
		// a template gap must be seen before approving (QA 2026-11-29: "[Nombre del Gerente de Ventas]")
		details = "Atención: el borrador tiene huecos sin rellenar: " + strings.Join(gaps, ", ") + "\n\n" + details
	}
	return title, details
}

// MCPApprovalText is the approval card of an MCP action (mcp.act): the tool and its arguments exactly as the human
// is going to authorize them, as "name: value" lines, never JSON. inline cleans one value (the gateway passes its
// sanitizer); nil only strips control characters. Values and lines are bounded so a card cannot be flooded.
func MCPApprovalText(args map[string]any, inline func(string) string) (title, details string) {
	if inline == nil {
		inline = func(s string) string {
			return strings.Join(strings.FieldsFunc(s, func(r rune) bool { return r < 0x20 || r == 0x7f }), " ")
		}
	}
	clip := func(s string, n int) string {
		s = strings.TrimSpace(inline(s))
		if r := []rune(s); len(r) > n {
			return string(r[:n]) + "…"
		}
		return s
	}
	tool := clip(exactString(args["tool"]), 64) // the exact name the person authorizes
	if tool == "" {
		tool = "?"
	}
	lines := []string{"Herramienta: " + tool}
	params, _ := args["arguments"].(map[string]any)
	if params == nil {
		if s, ok := args["arguments"].(string); ok && strings.TrimSpace(s) != "" {
			lines = append(lines, "Argumentos: "+clip(s, 300))
		}
	}
	keys := make([]string, 0, len(params))
	for k := range params {
		keys = append(keys, k)
	}
	slices.Sort(keys)
	const maxLines = 25
	for i, k := range keys {
		if i == maxLines {
			lines = append(lines, fmt.Sprintf("… (%d más)", len(keys)-maxLines))
			break
		}
		v := clip(exactString(params[k]), 300)
		if v == "" {
			v = "(vacío)"
		}
		lines = append(lines, clip(k, 64)+": "+v)
	}
	return "Ejecutar una herramienta externa: " + tool, strings.Join(lines, "\n")
}

func argOrder(k string) int {
	for i, x := range []string{"to", "cc", "bcc", "subject", "path", "title"} {
		if k == x {
			return i
		}
	}
	return 100
}

// exactString is argString without rewording: an MCP card shows the values exactly as they are sent.
func exactString(v any) string {
	if s, ok := v.(string); ok {
		return s
	}
	return argString(v)
}

// snakeValue is a value that is a machine code (lower-case words joined by underscores).
var snakeValue = regexp.MustCompile(`^[a-z0-9]+(?:_[a-z0-9]+)+$`)

// argString renders a value in words: lists joined by commas, nested objects by their plain values.
func argString(v any) string {
	switch x := v.(type) {
	case nil:
		return ""
	case string:
		if snakeValue.MatchString(x) { // an internal code ("volume_discount_proposal") reads as words
			return strings.ReplaceAll(x, "_", " ")
		}
		return x
	case []any:
		parts := make([]string, 0, len(x))
		for _, e := range x {
			if s := argString(e); s != "" {
				parts = append(parts, s)
			}
		}
		return strings.Join(parts, ", ")
	case map[string]any:
		keys := make([]string, 0, len(x))
		for k := range x {
			keys = append(keys, k)
		}
		slices.Sort(keys)
		parts := make([]string, 0, len(x))
		for _, k := range keys {
			if s := argString(x[k]); s != "" {
				parts = append(parts, strings.ToLower(argLabel(k))+" "+s)
			}
		}
		return strings.Join(parts, ", ")
	default:
		return fmt.Sprint(x)
	}
}

// humanTaskTitle drops the internal wording a planner sometimes writes into a title ("tool_request: fs.write ->
// Crear carpeta" -> "Crear carpeta"): the title shows on the office floor and in the chat.
func humanTaskTitle(title string) string {
	t := strings.TrimSpace(title)
	low := strings.ToLower(t)
	for _, p := range []string{"tool_request:", "tool request:", "tool_requests:"} {
		if strings.HasPrefix(low, p) {
			t = strings.TrimSpace(t[len(p):])
			if _, after, ok := strings.Cut(t, "->"); ok && strings.TrimSpace(after) != "" {
				t = strings.TrimSpace(after)
			}
			break
		}
	}
	if t == "" {
		return strings.TrimSpace(title)
	}
	return t
}

// internalWords maps the machinery's names that a model leaks into client-facing text to plain words (longest first).
var internalWords = []struct {
	re *regexp.Regexp
	to string
}{
	{regexp.MustCompile(`(?i)bloques? (?:marcados? como |de )?DATOS NO CONFIABLES`), "contenido externo"},
	{regexp.MustCompile(`(?i)DATOS NO CONFIABLES`), "contenido externo"},
	{regexp.MustCompile(`(?i)\buntrusted[_ ]data\b`), "contenido externo"},
	{regexp.MustCompile(`(?i)\bun tool[_ ]requests?\b`), "una solicitud de aprobación"},
	{regexp.MustCompile(`(?i)\btool[_ ]requests\b`), "solicitudes de aprobación"},
	{regexp.MustCompile(`(?i)\btool[_ ]request\b`), "solicitud de aprobación"},
	{regexp.MustCompile(`(?i)\bhelp[_ ]request\b`), "pregunta a una persona"},
	{regexp.MustCompile(`(?i)\bel backend\b`), "el sistema"},
	{regexp.MustCompile(`(?i)\bbackend\b`), "sistema"},
	{regexp.MustCompile(`(?i)\besquema JSON\b`), "formato"},
	{regexp.MustCompile(`(?i)\breglas? inquebrantables?\b`), "reglas de seguridad"},
	// a risk level the model leaves in English inside Spanish text ("Riesgo si se aprueba: high")
	{regexp.MustCompile(`(?i)(\briesgos?\b[^:\n]{0,80}:\s*)high\b`), "${1}alto"},
	{regexp.MustCompile(`(?i)(\briesgos?\b[^:\n]{0,80}:\s*)medium\b`), "${1}medio"},
	{regexp.MustCompile(`(?i)(\briesgos?\b[^:\n]{0,80}:\s*)low\b`), "${1}bajo"},
}

// HumanizeInternals is humanizeInternals for the API layer (command answers written by a model).
func HumanizeInternals(s string) string { return humanizeInternals(s) }

// humanizeInternals rewrites the machinery's names in text a person reads (reports): the prompt asks the model not to
// use them, and it still does.
func humanizeInternals(s string) string {
	for _, w := range internalWords {
		s = w.re.ReplaceAllString(s, w.to)
	}
	return s
}
