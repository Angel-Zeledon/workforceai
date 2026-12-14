package api_test

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"testing"

	"aiworkforce/backend/internal/agenthistory"
	"aiworkforce/backend/internal/capkits"
)

// The choice of an agent about its skills, tools and connections is part of its configuration history: a new version names
// the field, holds the choice, and the fingerprint changes (so the mandatory evaluations must run again before promotion).
func TestAgentCapabilityChoiceIsRecordedInTheHistory(t *testing.T) {
	h := newHistEnv(t)
	tok := h.owner.AccessToken
	h.versions("sales", tok) // the baseline
	before := h.last("sales")
	kit, _ := capkits.KitFor("sales")
	skill := kit.SkillsForRole("sales")[0]
	h.e.json("PUT", api1+"/agents/sales/capabilities", tok, map[string]any{"kind": "skill", "id": skill, "mode": "off"}, 200)
	v := h.last("sales")
	if v.Version != before.Version+1 || !slices.Contains(v.Fields, "capabilities_off") || !slices.Contains(v.Config.CapabilitiesOff, "skill:"+skill) {
		t.Fatalf("version %d fields %v config %v", v.Version, v.Fields, v.Config.CapabilitiesOff)
	}
	if agenthistory.Hash(v.Config) == agenthistory.Hash(before.Config) {
		t.Fatal("the fingerprint did not change: the evaluations of the earlier version would still count")
	}
	// turning it back on is another version
	h.e.json("PUT", api1+"/agents/sales/capabilities", tok, map[string]any{"kind": "skill", "id": skill, "mode": "default"}, 200)
	if w := h.last("sales"); w.Version != v.Version+1 || len(w.Config.CapabilitiesOff) != 0 {
		t.Fatalf("%+v", w)
	}
	// a refused choice leaves nothing
	last := h.last("sales").Version
	h.e.json("PUT", api1+"/capabilities/company", tok, map[string]any{"kind": "tool", "id": "email", "mode": "forbid"}, 200)
	h.e.json("PUT", api1+"/agents/sales/capabilities", tok, map[string]any{"kind": "tool", "id": "email", "mode": "on"}, 409)
	if h.last("sales").Version != last {
		t.Fatal("a refused choice left a version")
	}
}

// «Añadir a mi empresa»: the leader of a department adds a catalog profile with the company's own endpoint; no agent holds it until
// an administrator checks it and the direction grants it; then the direction enables it for the agents of that department only. A tool
// that writes is never marked read-only.
func TestAddFromCatalogApprovalAndEnableForADepartment(t *testing.T) {
	b := newBulkEnv(t)
	owner := b.owner.AccessToken
	const key = "CATALOG_KEY_0123456789"
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var req struct {
			ID     *int   `json:"id"`
			Method string `json:"method"`
		}
		_ = json.NewDecoder(r.Body).Decode(&req)
		w.Header().Set("Content-Type", "application/json")
		switch req.Method {
		case "initialize":
			_ = json.NewEncoder(w).Encode(map[string]any{"jsonrpc": "2.0", "id": req.ID, "result": map[string]any{"protocolVersion": "2025-03-26"}})
		case "tools/list":
			_ = json.NewEncoder(w).Encode(map[string]any{"jsonrpc": "2.0", "id": req.ID, "result": map[string]any{"tools": []map[string]any{{"name": "search_requests"}}}})
		default:
			w.WriteHeader(http.StatusAccepted)
		}
	}))
	defer srv.Close()

	// the catalog offers it with a class per tool
	cat := b.e.json("GET", api1+"/capabilities/catalog?q=servicenow", owner, nil, 200)["entries"].([]any)
	if len(cat) == 0 {
		t.Fatal("servicenow is not in the catalog")
	}
	// a plain member cannot add to a department they do not lead
	if c := b.e.status("POST", api1+"/capabilities/catalog/servicenow/add", b.ana, map[string]any{"label": "Mesa TI", "base_url": srv.URL, "office_id": b.fin}); c != 403 {
		t.Fatalf("a leader added to another department: %d", c)
	}
	// the leader of Legal adds it for Legal
	added := b.e.json("POST", api1+"/capabilities/catalog/servicenow/add", b.ana,
		map[string]any{"label": "Mesa TI de Legal", "base_url": srv.URL, "office_id": b.legal, "secret": key}, 201)
	id := added["id"].(string)
	if gc, _ := added["grants_count"].(float64); gc != 0 || strings.Contains(toJSON(added), key) {
		t.Fatalf("an agent already holds it, or the key was echoed: %v", added)
	}
	src, _ := added["source"].(map[string]any)
	for _, x := range src["tools"].([]any) {
		tl := x.(map[string]any)
		if ro, _ := tl["read_only"].(bool); ro && !strings.HasPrefix(tl["name"].(string), "get") && !strings.HasPrefix(tl["name"].(string), "search") && !strings.HasPrefix(tl["name"].(string), "list") {
			t.Fatalf("a tool that may write is read-only: %v", tl)
		}
	}
	// an administrator checks the connection; no agent holds it until the direction grants it
	b.e.json("POST", api1+"/connections/"+id+"/test", owner, nil, 200)
	if g := b.grants("legal", owner); len(g) != 0 {
		t.Fatalf("an agent held it before any grant: %v", g)
	}
	// the direction enables it for the agent of that department; an agent of another department is refused
	ch, _ := b.bulk(owner, []string{"legal", "accounting"}, map[string]any{"connections_add": []map[string]any{{"connection_id": id, "capabilities": []string{"mcp.read"}}}}, false)
	if got := strings.Join(ch["legal"], " "); got != "connection_add:"+id+"=change" {
		t.Fatalf("legal: %s", got)
	}
	if got := strings.Join(ch["accounting"], " "); strings.Contains(got, "=change") {
		t.Fatalf("a department's connection reached another department: %s", got)
	}
	if g := b.grants("legal", owner); len(g) != 1 || g[0] != id {
		t.Fatalf("legal grants = %v", g)
	}
}

func toJSON(v any) string { raw, _ := json.Marshal(v); return string(raw) }
