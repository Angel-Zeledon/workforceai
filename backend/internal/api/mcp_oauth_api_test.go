package api_test

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/connections/mcp"
)

// An MCP server that asks the company to log in: the wizard detects it, the connection is created without a key, the
// login starts at the authorization server, and when the login stops working the admin gets a "needs you" item.
func TestMCPOAuthDetectCreateStartAndNeedsYou(t *testing.T) {
	e := newConnEnv(t, false, true)
	p, err := mcp.New()
	if err != nil {
		t.Fatal(err)
	}
	e.conns.Providers[connections.MCPProvider] = p
	e.conns.RedirectURL = "https://app.example.test/api/v1/connections/oauth/callback"

	var base string
	mux := http.NewServeMux()
	mux.HandleFunc("/mcp", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("WWW-Authenticate", `Bearer resource_metadata="`+base+`/.well-known/oauth-protected-resource/mcp"`)
		w.WriteHeader(http.StatusUnauthorized)
	})
	mux.HandleFunc("/.well-known/oauth-protected-resource/mcp", func(w http.ResponseWriter, r *http.Request) {
		_ = json.NewEncoder(w).Encode(map[string]any{"resource": base + "/mcp", "authorization_servers": []string{base}, "scopes_supported": []string{"read"}})
	})
	mux.HandleFunc("/.well-known/oauth-authorization-server", func(w http.ResponseWriter, r *http.Request) { // no registration endpoint
		_ = json.NewEncoder(w).Encode(map[string]any{"issuer": base, "authorization_endpoint": base + "/authorize", "token_endpoint": base + "/token",
			"code_challenge_methods_supported": []string{"S256"}})
	})
	srv := httptest.NewServer(mux)
	defer srv.Close()
	base = srv.URL

	resp, raw := e.do("POST", "/api/v1/connections/mcp/oauth/detect", "", map[string]any{"base_url": base + "/mcp"}, nil)
	if resp.StatusCode != 200 || !strings.Contains(string(raw), `"required":true`) || !strings.Contains(string(raw), `"can_register":false`) || !strings.Contains(string(raw), "read") {
		t.Fatalf("detect = %d %s", resp.StatusCode, raw)
	}
	// plain http to a public host is refused before anything is requested
	resp, _ = e.do("POST", "/api/v1/connections/mcp/oauth/detect", "", map[string]any{"base_url": "http://mcp.example.test/mcp"}, nil)
	if resp.StatusCode != 400 {
		t.Fatalf("http detect = %d", resp.StatusCode)
	}

	body := map[string]any{"provider": "mcp", "kind": "oauth2", "label": "ERP", "capabilities": []string{"mcp.read"},
		"source": map[string]any{"base_url": base + "/mcp", "auth": map[string]any{"style": "oauth"}}}
	resp, raw = e.do("POST", "/api/v1/connections", "", body, nil)
	if resp.StatusCode != 400 || !strings.Contains(string(raw), "oauth_client_required") {
		t.Fatalf("create without a client = %d %s", resp.StatusCode, raw)
	}
	body["oauth_client_id"] = "company-app"
	resp, raw = e.do("POST", "/api/v1/connections", "", body, nil)
	if resp.StatusCode != 201 || strings.Contains(string(raw), "client_secret") {
		t.Fatalf("create = %d %s", resp.StatusCode, raw)
	}
	var c struct {
		ID     string `json:"id"`
		Status string `json:"status"`
	}
	_ = json.Unmarshal(raw, &c)
	if c.Status != "pending" {
		t.Fatalf("status = %s", c.Status)
	}

	resp, raw = e.do("POST", "/api/v1/connections/"+c.ID+"/oauth/start", "", nil, nil)
	if resp.StatusCode != 200 || !strings.Contains(string(raw), base+"/authorize?") || !strings.Contains(string(raw), "code_challenge_method=S256") ||
		!strings.Contains(string(raw), "redirect_uri=https%3A%2F%2Fapp.example.test") {
		t.Fatalf("start = %d %s", resp.StatusCode, raw)
	}

	// nothing waits for anybody yet; when the login stops working, the admin sees it in "Te necesitan"
	needs := func() string {
		_, raw := e.do("GET", "/api/v1/needs-you", "", nil, nil)
		return string(raw)
	}
	if strings.Contains(needs(), `"kind":"connection"`) {
		t.Fatalf("a pending connection is not a needs-you item: %s", needs())
	}
	conn, err := e.conns.Store.GetConnection(context.Background(), e.org, c.ID)
	if err != nil {
		t.Fatal(err)
	}
	conn.Status = connections.StatusNeedsReauth
	if err := e.conns.Store.UpdateConnection(context.Background(), conn); err != nil {
		t.Fatal(err)
	}
	got := needs()
	if !strings.Contains(got, `"kind":"connection"`) || !strings.Contains(got, c.ID) || !strings.Contains(got, `"signal":"oauth"`) {
		t.Fatalf("needs-you = %s", got)
	}
}
