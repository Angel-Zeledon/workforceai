// Package tickets reads the export of the help desk a company already runs (Zendesk, Freshdesk, ServiceNow or any CSV or
// JSON with similar columns) into one neutral row, so the same file can open cases (internal/cases, C5) and feed the
// knowledge base proposals (internal/kb, C7). The platform does not replace their ticket system: it reads what they export.
package tickets

import (
	"encoding/json"
	"fmt"
	"sort"
	"strings"
	"unicode"

	"golang.org/x/text/runes"
	"golang.org/x/text/transform"
	"golang.org/x/text/unicode/norm"

	"aiworkforce/backend/internal/pricelist"
	"aiworkforce/backend/internal/sdoc"
)

const MaxRows = 20000

// Row is one ticket of an export.
type Row struct {
	ExternalID  string   `json:"external_id"`
	Subject     string   `json:"subject"`
	Body        string   `json:"body"`
	Status      string   `json:"status"` // as the source says it
	Priority    string   `json:"priority"`
	Requester   string   `json:"requester"`
	Assignee    string   `json:"assignee"`
	Category    string   `json:"category"`
	Tags        []string `json:"tags"`
	CreatedAt   string   `json:"created_at"` // day when readable
	ResolvedAt  string   `json:"resolved_at"`
	Resolution  string   `json:"resolution"` // the answer that closed it (close notes, solution, last public reply)
	Channel     string   `json:"channel"`
	Source      string   `json:"source"` // zendesk | freshdesk | servicenow | generic
}

// Resolved reports whether the source considers the ticket solved or closed.
func (r Row) Resolved() bool {
	s := fold(r.Status)
	for _, w := range []string{"solved", "closed", "resolved", "resuelto", "cerrado", "resuelta", "cerrada", "complete"} {
		if strings.Contains(s, w) {
			return true
		}
	}
	return r.ResolvedAt != "" && s == ""
}

func fold(s string) string {
	t := transform.Chain(norm.NFD, runes.Remove(runes.In(unicode.Mn)), norm.NFC)
	out, _, _ := transform.String(t, strings.ToLower(s))
	return strings.TrimSpace(out)
}

func key(s string) string {
	var b strings.Builder
	for _, r := range fold(s) {
		if unicode.IsLetter(r) || unicode.IsDigit(r) {
			b.WriteRune(r)
		}
	}
	return b.String()
}

var aliases = map[string]string{
	"id": "id", "ticketid": "id", "number": "id", "numero": "id", "folio": "id", "caso": "id", "ticket": "id", "sysid": "id",
	"subject": "subject", "asunto": "subject", "shortdescription": "subject", "titulo": "subject", "title": "subject",
	"description": "body", "descripcion": "body", "body": "body", "mensaje": "body", "detalle": "body", "content": "body",
	"status": "status", "estado": "status", "state": "status", "estatus": "status",
	"priority": "priority", "prioridad": "priority",
	"requester": "requester", "solicitante": "requester", "requesteremail": "requester", "callerid": "requester", "cliente": "requester", "customer": "requester", "contactemail": "requester",
	"assignee": "assignee", "asignado": "assignee", "agent": "assignee", "agente": "assignee", "assignedto": "assignee",
	"category": "category", "categoria": "category", "type": "category", "tipo": "category", "group": "category", "grupo": "category", "subcategory": "category",
	"tags": "tags", "etiquetas": "tags", "labels": "tags",
	"createdat": "created", "created": "created", "createdtime": "created", "openedat": "created", "fechadecreacion": "created", "creado": "created",
	"solvedat": "resolved", "resolvedat": "resolved", "resolvedtime": "resolved", "closedat": "resolved", "fechaderesolucion": "resolved", "resuelto": "resolved",
	"resolution": "resolution", "resolucion": "resolution", "closenotes": "resolution", "solution": "resolution", "solucion": "resolution", "lastpubliccomment": "resolution", "respuesta": "resolution",
	"channel": "channel", "canal": "channel", "source": "channel", "via": "channel",
}

func detect(cols []string) string {
	has := func(k string) bool {
		for _, c := range cols {
			if key(c) == k {
				return true
			}
		}
		return false
	}
	switch {
	case has("shortdescription") || has("closenotes") || has("sysid"):
		return "servicenow"
	case has("requesteremail") || has("ticketid") && has("resolvedtime"):
		return "freshdesk"
	case has("solvedat") || has("requester") && has("group"):
		return "zendesk"
	}
	return "generic"
}

func str(v any) string {
	switch t := v.(type) {
	case nil:
		return ""
	case string:
		return t
	case float64:
		if t == float64(int64(t)) {
			return fmt.Sprintf("%d", int64(t))
		}
		return fmt.Sprint(t)
	case []any:
		var p []string
		for _, x := range t {
			p = append(p, str(x))
		}
		return strings.Join(p, ";")
	case map[string]any:
		for _, k := range []string{"display_value", "name", "email", "value"} {
			if s, ok := t[k]; ok {
				return str(s)
			}
		}
		return ""
	}
	return fmt.Sprint(v)
}

func build(cols []string, get func(i int) string, src string) Row {
	r := Row{Source: src}
	for i, c := range cols {
		k, ok := aliases[key(c)]
		if !ok {
			continue
		}
		v := strings.TrimSpace(get(i))
		if v == "" {
			continue
		}
		switch k {
		case "id":
			if r.ExternalID == "" {
				r.ExternalID = v
			}
		case "subject":
			r.Subject = v
		case "body":
			r.Body = v
		case "status":
			r.Status = v
		case "priority":
			r.Priority = v
		case "requester":
			r.Requester = v
		case "assignee":
			r.Assignee = v
		case "category":
			if r.Category == "" {
				r.Category = v
			}
		case "tags":
			for _, t := range strings.FieldsFunc(v, func(r rune) bool { return r == ',' || r == ';' || r == '|' }) {
				if t = strings.TrimSpace(t); t != "" {
					r.Tags = append(r.Tags, t)
				}
			}
		case "created":
			if d, ok, err := sdoc.ParseDate(v); err == nil && ok {
				r.CreatedAt = d
			} else if len(v) >= 10 {
				if d, ok, err := sdoc.ParseDate(v[:10]); err == nil && ok {
					r.CreatedAt = d
				}
			}
		case "resolved":
			if d, ok, err := sdoc.ParseDate(v); err == nil && ok {
				r.ResolvedAt = d
			} else if len(v) >= 10 {
				if d, ok, err := sdoc.ParseDate(v[:10]); err == nil && ok {
					r.ResolvedAt = d
				}
			}
		case "resolution":
			r.Resolution = v
		case "channel":
			r.Channel = v
		}
	}
	return r
}

// Parse reads a CSV, an xlsx or a JSON export (an array, or an object holding «tickets», «result» or «records»).
func Parse(name string, data []byte) ([]Row, error) {
	trim := strings.TrimSpace(string(data))
	if strings.HasPrefix(trim, "[") || strings.HasPrefix(trim, "{") {
		return parseJSON(trim)
	}
	table, err := pricelist.ReadTable(name, data)
	if err != nil {
		return nil, err
	}
	if len(table) < 2 {
		return nil, sdoc.Invalid("tickets_empty", "El archivo no trae tickets.")
	}
	cols := table[0]
	src := detect(cols)
	var out []Row
	for _, rec := range table[1:] {
		r := build(cols, func(i int) string {
			if i < len(rec) {
				return rec[i]
			}
			return ""
		}, src)
		if r.Subject == "" && r.Body == "" {
			continue
		}
		out = append(out, r)
		if len(out) > MaxRows {
			return nil, sdoc.Invalid("tickets_big", "El archivo tiene demasiados tickets; exporta por periodos.")
		}
	}
	if len(out) == 0 {
		return nil, sdoc.Invalid("tickets_columns", "No encontré columnas de asunto o descripción en el archivo.")
	}
	return out, nil
}

func parseJSON(s string) ([]Row, error) {
	var any0 any
	if err := json.Unmarshal([]byte(s), &any0); err != nil {
		return nil, sdoc.Invalid("tickets_json", "No pude leer el JSON de tickets.")
	}
	var items []any
	switch t := any0.(type) {
	case []any:
		items = t
	case map[string]any:
		for _, k := range []string{"tickets", "result", "records", "issues", "items", "results"} {
			if a, ok := t[k].([]any); ok {
				items = a
				break
			}
		}
	}
	var out []Row
	for _, it := range items {
		m, ok := it.(map[string]any)
		if !ok {
			continue
		}
		cols := make([]string, 0, len(m))
		for k := range m {
			cols = append(cols, k)
		}
		sort.Strings(cols)
		r := build(cols, func(i int) string { return str(m[cols[i]]) }, detect(cols))
		if r.Subject == "" && r.Body == "" {
			continue
		}
		out = append(out, r)
	}
	if len(out) == 0 {
		return nil, sdoc.Invalid("tickets_empty", "No encontré tickets en el JSON.")
	}
	return out, nil
}
