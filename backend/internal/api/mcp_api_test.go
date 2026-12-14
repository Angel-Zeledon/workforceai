package api_test

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/connections/mcp"
)

// The connect wizard of an MCP server: discover the tools with the key (never stored nor echoed), then create the
// connection with the tools the admin marked read-only.
func TestMCPDiscoverThenCreateConnection(t *testing.T) {
	e := newConnEnv(t, false, true)
	p, err := mcp.New()
	if err != nil {
		t.Fatal(err)
	}
	e.conns.Providers[connections.MCPProvider] = p
	const key = "CANARY_MCP_API_KEY_0123456789"
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var req struct {
			ID     *int   `json:"id"`
			Method string `json:"method"`
		}
		_ = json.NewDecoder(r.Body).Decode(&req)
		if r.Header.Get("Authorization") != "Bearer "+key {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		switch req.Method {
		case "initialize":
			_ = json.NewEncoder(w).Encode(map[string]any{"jsonrpc": "2.0", "id": req.ID, "result": map[string]any{"protocolVersion": "2025-03-26"}})
		case "tools/list":
			_ = json.NewEncoder(w).Encode(map[string]any{"jsonrpc": "2.0", "id": req.ID, "result": map[string]any{"tools": []map[string]any{
				{"name": "list_orders", "description": "Orders"}, {"name": "refund", "description": "Refund an order"}}}})
		default:
			w.WriteHeader(http.StatusAccepted)
		}
	}))
	defer srv.Close()

	resp, raw := e.do("POST", "/api/v1/connections/mcp/discover", "", map[string]any{"source": map[string]any{"base_url": srv.URL}, "key": key}, nil)
	if resp.StatusCode != 200 || strings.Contains(string(raw), key) || !strings.Contains(string(raw), "list_orders") || !strings.Contains(string(raw), "refund") {
		t.Fatalf("discover = %d %s", resp.StatusCode, raw)
	}
	// a rejected key: a stable code, no server text
	resp, raw = e.do("POST", "/api/v1/connections/mcp/discover", "", map[string]any{"source": map[string]any{"base_url": srv.URL}, "key": "wrong-key-0123456789"}, nil)
	if resp.StatusCode != 422 || !strings.Contains(string(raw), "reauth_required") {
		t.Fatalf("wrong key = %d %s", resp.StatusCode, raw)
	}
	// plain http to a public host is refused before anything is dialled
	resp, _ = e.do("POST", "/api/v1/connections/mcp/discover", "", map[string]any{"source": map[string]any{"base_url": "http://mcp.example.test/mcp"}, "key": key}, nil)
	if resp.StatusCode != 400 {
		t.Fatalf("http url = %d", resp.StatusCode)
	}

	resp, raw = e.do("POST", "/api/v1/connections", "", map[string]any{"provider": "mcp", "kind": "api_key", "label": "Tienda", "secret": key,
		"capabilities": []string{"mcp.read"}, "source": map[string]any{"base_url": srv.URL, "tools": []map[string]any{
			{"name": "list_orders", "read_only": true}, {"name": "refund"}}}}, nil)
	if resp.StatusCode != 201 || strings.Contains(string(raw), key) {
		t.Fatalf("create = %d %s", resp.StatusCode, raw)
	}
	var c struct {
		ID     string              `json:"id"`
		Source *connections.Source `json:"source"`
	}
	_ = json.Unmarshal(raw, &c)
	if c.Source == nil || len(c.Source.Tools) != 2 || !c.Source.Tools[0].ReadOnly || c.Source.Tools[1].ReadOnly {
		t.Fatalf("source %+v", c.Source)
	}
	resp, raw = e.do("POST", "/api/v1/connections/"+c.ID+"/test", "", nil, nil)
	if resp.StatusCode != 200 || !strings.Contains(string(raw), `"ok"`) {
		t.Fatalf("test = %d %s", resp.StatusCode, raw)
	}
	resp, raw = e.do("POST", "/api/v1/connections/"+c.ID+"/mcp/tools", "", nil, nil)
	if resp.StatusCode != 200 || !strings.Contains(string(raw), "refund") || strings.Contains(string(raw), key) {
		t.Fatalf("tools of the connection = %d %s", resp.StatusCode, raw)
	}
}
