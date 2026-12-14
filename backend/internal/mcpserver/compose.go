package mcpserver

import (
	"context"
	"net/http"
	"net/url"
	"strings"
)

// Compositions: a tool that is several routes of the product in a row. Each step goes through inner(), so it is still
// the same tool catalog, the same switches and the same router that decide: a composition cannot reach anything its
// parts cannot.

func (s *Server) compose(ctx context.Context, a Actor, t Tool, args map[string]any) (any, int, error) {
	switch t.Compose {
	case "search_everything":
		return s.searchEverything(ctx, a, args)
	case "request_deliverables":
		return s.requestDeliverables(ctx, a, args)
	case "department_summary":
		return s.departmentSummary(ctx, a, args)
	case "submit_guided_request":
		return s.submitGuided(ctx, a, args)
	}
	return nil, http.StatusNotFound, nil
}

// items finds the list inside an answer (an array, or an object that holds it under a usual key).
func items(v any, keys ...string) []any {
	switch x := v.(type) {
	case []any:
		return x
	case map[string]any:
		for _, k := range append(keys, "items", "hits", "results") {
			if l, ok := x[k].([]any); ok {
				return l
			}
		}
	}
	return nil
}

func containsFold(v any, q string) bool {
	return strings.Contains(strings.ToLower(scalar(v)), q)
}

// kind of search: the tool it goes through, the route and where the list sits in the answer.
type searchKind struct {
	name, tool, path string
	query            func(q string) map[string]any
	keys             []string
	serverSide       bool // the route already filters by the text
}

var searchKinds = []searchKind{
	{name: "agents", tool: "list_agents", path: "/agents"},
	{name: "requests", tool: "list_requests", path: "/requests"},
	{name: "deliverables", tool: "get_request_deliverables", path: "/reports"},
	{name: "files", tool: "search_files", path: "/drive/search", keys: []string{"hits"}, serverSide: true},
	{name: "approvals", tool: "list_approvals", path: "/approvals"},
	{name: "departments", tool: "list_departments", path: "/offices", keys: []string{"offices"}},
	{name: "people", tool: "people_directory", path: "/people-chat/directory", keys: []string{"people", "members"}},
	{name: "traces", tool: "get_request_trace", path: "/session-traces"},
}

func (s *Server) get(ctx context.Context, a Actor, tool, path string, q url.Values) (any, int, bool) {
	t, ok := Lookup(tool)
	if !ok || !t.offered(a) {
		return nil, http.StatusForbidden, false
	}
	rep, err := s.Backend.Do(ctx, a, http.MethodGet, path, q, nil, "")
	if err != nil {
		return nil, http.StatusInternalServerError, true
	}
	return decode(rep.Body), rep.Status, true
}

func (s *Server) searchEverything(ctx context.Context, a Actor, args map[string]any) (any, int, error) {
	q := strings.ToLower(strings.TrimSpace(scalar(args["query"])))
	if len([]rune(q)) < 2 {
		return map[string]any{"error": "Escribe al menos 2 caracteres para buscar."}, http.StatusBadRequest, nil
	}
	limit := 5
	if f, ok := args["limit"].(float64); ok && f >= 1 && f <= 20 {
		limit = int(f)
	}
	want := map[string]bool{}
	if ks, ok := args["kinds"].([]any); ok {
		for _, k := range ks {
			want[scalar(k)] = true
		}
	}
	results := map[string]any{}
	unavailable := []string{}
	for _, k := range searchKinds {
		if len(want) > 0 && !want[k.name] {
			continue
		}
		qs := url.Values{}
		if k.serverSide {
			qs.Set("q", q)
			qs.Set("limit", scalar(limit))
		}
		v, status, ok := s.get(ctx, a, k.tool, k.path, qs)
		if !ok || status >= 400 {
			unavailable = append(unavailable, k.name)
			continue
		}
		hits := []any{}
		for _, it := range items(v, k.keys...) {
			if k.serverSide || containsFold(it, q) {
				hits = append(hits, it)
				if len(hits) >= limit {
					break
				}
			}
		}
		results[k.name] = hits
	}
	return map[string]any{"query": q, "results": results, "not_available": unavailable}, http.StatusOK, nil
}

func (s *Server) requestDeliverables(ctx context.Context, a Actor, args map[string]any) (any, int, error) {
	id := scalar(args["request_id"])
	req, status, ok := s.get(ctx, a, "get_request", "/requests/"+url.PathEscape(id), nil)
	if !ok {
		return nil, http.StatusForbidden, nil
	}
	if status >= 400 {
		return req, status, nil
	}
	out := map[string]any{"request": req}
	if rid := findString(req, "report_id"); rid != "" {
		rep, st, _ := s.get(ctx, a, "get_request_deliverables", "/reports/"+url.PathEscape(rid), nil)
		if st < 400 {
			out["deliverable"] = rep
		}
	} else {
		out["deliverable"] = nil
		out["note"] = "Esta solicitud todavía no tiene un entregable."
	}
	return out, http.StatusOK, nil
}

// findString looks for a string field at the top of an answer or one level down.
func findString(v any, key string) string {
	mm, ok := v.(map[string]any)
	if !ok {
		return ""
	}
	if s, ok := mm[key].(string); ok {
		return s
	}
	for _, x := range mm {
		if in, ok := x.(map[string]any); ok {
			if s, ok := in[key].(string); ok {
				return s
			}
		}
	}
	return ""
}

func (s *Server) departmentSummary(ctx context.Context, a Actor, args map[string]any) (any, int, error) {
	office := scalar(args["office_id"])
	deps, status, ok := s.get(ctx, a, "list_departments", "/offices", nil)
	if !ok || status >= 400 {
		return map[string]any{"error": "No encontré ese departamento, o no tienes acceso."}, http.StatusNotFound, nil
	}
	var found any
	for _, o := range items(deps, "offices") {
		if mm, ok := o.(map[string]any); ok && scalar(mm["id"]) == office {
			found = o
		}
	}
	if found == nil {
		return map[string]any{"error": "No encontré ese departamento, o no tienes acceso."}, http.StatusNotFound, nil
	}
	reqs, st, _ := s.get(ctx, a, "list_requests", "/requests", url.Values{"office_id": {office}})
	if st >= 400 {
		return map[string]any{"error": "No tienes acceso al trabajo de ese departamento."}, http.StatusForbidden, nil
	}
	by := map[string]int{}
	total := 0
	for _, r := range items(reqs) {
		if mm, ok := r.(map[string]any); ok {
			by[scalar(mm["status"])]++
			total++
		}
	}
	out := map[string]any{"department": found, "requests": map[string]any{"total": total, "by_status": by}}
	if b, st, ok := s.get(ctx, a, "department_budget", "/offices/"+url.PathEscape(office)+"/budget-split", nil); ok && st < 400 {
		out["budget"] = b
	}
	return out, http.StatusOK, nil
}

func (s *Server) submitGuided(ctx context.Context, a Actor, args map[string]any) (any, int, error) {
	gid := scalar(args["guided_id"])
	fill, ok := Lookup("fill_guided_request")
	if !ok || !fill.offered(a) {
		return nil, http.StatusForbidden, nil
	}
	body := map[string]any{"answers": args["answers"]}
	rep, err := s.Backend.Do(ctx, a, http.MethodPost, "/request-library/"+url.PathEscape(gid)+"/fill", nil, jsonBytes(body), "application/json")
	if err != nil {
		return nil, 0, err
	}
	filled := decode(rep.Body)
	if rep.Status >= 400 {
		return filled, rep.Status, nil
	}
	txt := findString(filled, "text")
	if txt == "" {
		return map[string]any{"error": "El formulario no produjo un texto para enviar."}, http.StatusBadRequest, nil
	}
	req := map[string]any{"text": txt}
	if o := scalar(args["office_id"]); o != "" {
		req["office_id"] = o
	}
	sub, ok := Lookup("submit_request")
	if !ok || !sub.offered(a) || !s.officeOK(ctx, a, sub, req) {
		return nil, http.StatusForbidden, nil
	}
	rep2, err := s.Backend.Do(ctx, a, http.MethodPost, "/requests", nil, jsonBytes(req), "application/json")
	if err != nil {
		return nil, 0, err
	}
	return map[string]any{"filled_text": txt, "request": decode(rep2.Body)}, rep2.Status, nil
}
