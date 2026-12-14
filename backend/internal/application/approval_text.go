package application

import (
	"aiworkforce/backend/internal/sanitize"
	"fmt"
	"regexp"
	"slices"
	"strings"
)

// argLabelIn is the readable name of an argument key in the language (known keys translated; others without underscores).
func argLabelIn(loc, k string) string {
	if l, ok := approvalArgLabels3[strings.ToLower(k)]; ok {
		return l[idx(loc)]
	}
	if k == "" {
		return k
	}
	return strings.ToUpper(k[:1]) + strings.ReplaceAll(k[1:], "_", " ")
}

func argLabel(k string) string { return argLabelIn("es", k) }

// ApprovalVerb names an action in words a person reads ("email", "send" -> "Enviar correo"); unknown actions keep
// their own words without underscores.
func ApprovalVerb(tool, action string) string { return ApprovalVerbIn("es", tool, action) }

// ApprovalVerbIn is ApprovalVerb in the language of the person (es, en or pt).
func ApprovalVerbIn(loc, tool, action string) string {
	if v, ok := approvalVerbs3[tool+":"+action]; ok {
		return v[idx(loc)]
	}
	if v, ok := actionVerbs3[action]; ok {
		return v[idx(loc)]
	}
	return strings.ReplaceAll(action, "_", " ")
}

// approvalText is the title and the details of an approval card: what the action does, readable, never JSON.
func approvalText(tr ToolRequest, taskTitle string) (title, details string) {
	return approvalTextIn("es", tr, taskTitle)
}

// approvalTextIn is approvalText in the language of the run (es, en or pt).
func approvalTextIn(loc string, tr ToolRequest, taskTitle string) (title, details string) {
	if tr.Tool == "mcp" && tr.Action == "act" {
		return MCPApprovalTextIn(loc, tr.Args, nil)
	}
	title = fmt.Sprintf("%s: %s", ApprovalVerbIn(loc, tr.Tool, tr.Action), taskTitle)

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
				lines = append(lines, fmt.Sprintf("%s: %d", ApprovalWord(loc, "attachments"), len(xs)))
			}
			continue
		}
		label := argLabelIn(loc, k)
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
		details = ApprovalWord(loc, "gaps") + ": " + strings.Join(gaps, ", ") + "\n\n" + details
	}
	return title, details
}

// MCPApprovalText is the approval card of an MCP action (mcp.act): the tool and its arguments exactly as the human
// is going to authorize them, as "name: value" lines, never JSON. inline cleans one value (the gateway passes its
// sanitizer); nil only strips control characters. Values and lines are bounded so a card cannot be flooded.
func MCPApprovalText(args map[string]any, inline func(string) string) (title, details string) {
	return MCPApprovalTextIn("es", args, inline)
}

// MCPApprovalTextIn is MCPApprovalText in the language of the run (es, en or pt).
func MCPApprovalTextIn(loc string, args map[string]any, inline func(string) string) (title, details string) {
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
	lines := []string{ApprovalWord(loc, "tool") + ": " + tool}
	params, _ := args["arguments"].(map[string]any)
	if params == nil {
		if s, ok := args["arguments"].(string); ok && strings.TrimSpace(s) != "" {
			lines = append(lines, ApprovalWord(loc, "arguments")+": "+clip(s, 300))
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
			lines = append(lines, ApprovalMore(loc, len(keys)-maxLines))
			break
		}
		v := clip(exactString(params[k]), 300)
		if v == "" {
			v = ApprovalWord(loc, "empty")
		}
		lines = append(lines, clip(k, 64)+": "+v)
	}
	return ApprovalWord(loc, "external_tool") + ": " + tool, strings.Join(lines, "\n")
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
