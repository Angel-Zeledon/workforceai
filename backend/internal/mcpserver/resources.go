package mcpserver

import (
	"context"
	"encoding/json"
	"strings"
)

func jsonBytes(v any) []byte { b, _ := json.Marshal(v); return b }

func decode(b []byte) any {
	var v any
	if len(b) == 0 {
		return nil
	}
	if json.Unmarshal(b, &v) != nil {
		return string(b)
	}
	return v
}

// Resources are read-only views that clients can attach to a conversation. Each one is served by a READ tool of the
// catalog, through the same pipeline (scope, permission, switches, DLP, audit): a resource is never a second way in.

const uriPrefix = "aiworkforce://"

func resourceTemplates(a Actor) []m {
	out := []m{}
	add := func(tool string, tpl m) {
		if t, ok := Lookup(tool); ok && t.offered(a) {
			out = append(out, tpl)
		}
	}
	add("department_summary", m{"uriTemplate": uriPrefix + "departments/{id}/summary", "name": "department-summary", "title": "Resumen de un departamento",
		"description": "Datos, trabajo por estado y presupuesto de un departamento.", "mimeType": "application/json"})
	add("get_request_deliverables", m{"uriTemplate": uriPrefix + "requests/{id}/deliverables", "name": "request-deliverables", "title": "Entregables de una solicitud",
		"description": "Estado de una solicitud y su entregable.", "mimeType": "application/json"})
	return out
}

func (s *Server) listResources(ctx context.Context, a Actor) []m {
	out := []m{}
	if t, ok := Lookup("get_needs_you"); ok && t.offered(a) {
		out = append(out, m{"uri": uriPrefix + "me/needs-you", "name": "needs-you", "title": "Te necesitan",
			"description": "Lo que espera a la persona: aprobaciones, preguntas y sugerencias.", "mimeType": "application/json"})
	}
	if t, ok := Lookup("list_departments"); ok && t.offered(a) {
		out = append(out, m{"uri": uriPrefix + "departments", "name": "departments", "title": "Departamentos",
			"description": "Los departamentos que la persona puede ver.", "mimeType": "application/json"})
	}
	if sum, ok := Lookup("department_summary"); ok && sum.offered(a) {
		if v, st, ok := s.get(ctx, a, "list_departments", "/offices", nil); ok && st < 400 {
			n := 0
			for _, o := range items(v, "offices") {
				mm, _ := o.(map[string]any)
				id := scalar(mm["id"])
				if id == "" || n >= 30 {
					continue
				}
				if len(a.AppOffices) > 0 && !s.officeOK(ctx, a, sum, map[string]any{"office_id": id}) {
					continue
				}
				name := scalar(mm["name"])
				if name == "" {
					name = id
				}
				out = append(out, m{"uri": uriPrefix + "departments/" + id + "/summary", "name": "department-" + id, "title": "Resumen: " + name,
					"description": "Resumen del departamento " + name + ".", "mimeType": "application/json"})
				n++
			}
		}
	}
	return out
}

// readResource maps a URI to its tool. ok=false: unknown, or not offered to this actor.
func (s *Server) readResource(ctx context.Context, a Actor, uri string) (m, bool) {
	if !strings.HasPrefix(uri, uriPrefix) {
		return nil, false
	}
	parts := strings.Split(strings.TrimPrefix(uri, uriPrefix), "/")
	var tool string
	args := map[string]any{}
	switch {
	case len(parts) == 2 && parts[0] == "me" && parts[1] == "needs-you":
		tool = "get_needs_you"
	case len(parts) == 1 && parts[0] == "departments":
		tool = "list_departments"
	case len(parts) == 3 && parts[0] == "departments" && parts[2] == "summary" && parts[1] != "":
		tool, args["office_id"] = "department_summary", parts[1]
	case len(parts) == 3 && parts[0] == "requests" && parts[2] == "deliverables" && parts[1] != "":
		tool, args["request_id"] = "get_request_deliverables", parts[1]
	default:
		return nil, false
	}
	t, ok := Lookup(tool)
	if !ok || !t.offered(a) {
		return nil, false
	}
	res := s.run(ctx, a, t, args, true, false)
	if res.IsError {
		return nil, false
	}
	return m{"contents": []m{{"uri": uri, "mimeType": "text/plain", "text": res.Content[0]["text"]}}}, true
}

// ---- prompts: the guided requests of the person's departments ----

const maxPrompts, maxPromptsPerOffice = 40, 5

func promptName(id string) string { return "guided_" + id }

func (s *Server) listPrompts(ctx context.Context, a Actor) []m {
	out := []m{}
	t, ok := Lookup("list_guided_requests")
	if !ok || !t.offered(a) {
		return out
	}
	v, st, ok := s.get(ctx, a, "list_guided_requests", "/request-library", nil)
	if !ok || st >= 400 {
		return out
	}
	names := map[string]string{}
	if d, st, ok := s.get(ctx, a, "list_departments", "/offices", nil); ok && st < 400 {
		for _, o := range items(d, "offices") {
			if mm, ok := o.(map[string]any); ok {
				names[scalar(mm["id"])] = scalar(mm["name"])
			}
		}
	}
	perOffice := map[string]int{}
	for _, it := range items(v) {
		mm, ok := it.(map[string]any)
		if !ok || len(out) >= maxPrompts {
			continue
		}
		id := scalar(mm["id"])
		office := scalar(mm["office_id"])
		if id == "" || (mm["status"] != nil && scalar(mm["status"]) != "published") || perOffice[office] >= maxPromptsPerOffice {
			continue
		}
		perOffice[office]++
		args := []m{}
		for _, f := range items(mm["form"]) {
			if fm, ok := f.(map[string]any); ok {
				label := scalar(fm["label"])
				if h := scalar(fm["help"]); h != "" {
					label += " — " + h
				}
				args = append(args, m{"name": scalar(fm["name"]), "description": label, "required": fm["required"] == true})
			}
		}
		dept := names[office]
		if dept == "" {
			dept = "General"
		}
		out = append(out, m{"name": promptName(id), "title": scalar(mm["title"]), "description": "Departamento " + dept + ". Solicitud guiada.", "arguments": args})
	}
	return out
}

func (s *Server) getPrompt(ctx context.Context, a Actor, name string, args map[string]string) (m, bool) {
	if !strings.HasPrefix(name, "guided_") {
		return nil, false
	}
	t, ok := Lookup("fill_guided_request")
	if !ok || !t.offered(a) {
		return nil, false
	}
	ans := map[string]any{}
	for k, v := range args {
		ans[k] = v
	}
	res := s.run(ctx, a, t, map[string]any{"guided_id": strings.TrimPrefix(name, "guided_"), "answers": ans}, true, false)
	if res.IsError {
		return nil, false
	}
	// the filled text is the answer of the fill route; the user message carries it as plain text
	raw, _ := res.Content[0]["text"].(string)
	var v any
	txt := raw
	if json.Unmarshal([]byte(raw), &v) == nil {
		if f := findString(v, "text"); f != "" {
			txt = f
		}
	}
	return m{"description": "Solicitud guiada lista para enviar", "messages": []m{{"role": "user", "content": m{"type": "text", "text": txt}}}}, true
}
