package mcpoauth

import (
	"strings"
	"testing"
)

func TestParseChallenge(t *testing.T) {
	c := ParseChallenge(`Bearer realm="mcp", resource_metadata="https://mcp.example.com/.well-known/oauth-protected-resource/mcp", scope="files:read files:write"`)
	if c.ResourceMetadata != "https://mcp.example.com/.well-known/oauth-protected-resource/mcp" || strings.Join(c.Scope, ",") != "files:read,files:write" {
		t.Fatalf("challenge = %+v", c)
	}
	if c := ParseChallenge(`Basic realm="x"`); c.ResourceMetadata != "" || len(c.Scope) != 0 {
		t.Fatalf("a non-bearer challenge = %+v", c)
	}
}

func TestCheckURL(t *testing.T) {
	ok := []string{"https://login.example.com/authorize", "https://login.example.com:8443/token", "http://localhost:9000/token", "http://127.0.0.1:1/x"}
	bad := []string{"", "http://login.example.com/token", "ftp://login.example.com/", "https://user:pw@login.example.com/", "https://login.example.com/x#frag",
		"https://10.0.0.5/token", "https://192.168.1.1/", "https://169.254.169.254/latest", "https://[::1]/x", "https://127.0.0.1/x", "https://localhost/x", "javascript:alert(1)", "//evil.example.com/x"}
	for _, u := range ok {
		if err := CheckURL(u); err != nil {
			t.Errorf("%q refused: %v", u, err)
		}
	}
	for _, u := range bad {
		if err := CheckURL(u); err == nil {
			t.Errorf("%q accepted", u)
		}
	}
}

func TestResourceMatches(t *testing.T) {
	if !resourceMatches("https://mcp.example.com", "https://mcp.example.com/mcp") || !resourceMatches("https://MCP.example.com/mcp/", "https://mcp.example.com/mcp") {
		t.Fatal("the server's own resource and its parent must match")
	}
	if resourceMatches("https://other.example.com/mcp", "https://mcp.example.com/mcp") || resourceMatches("https://mcp.example.com/mcp2", "https://mcp.example.com/mcp") {
		t.Fatal("another resource must not match")
	}
}

func TestAuthURLCarriesPKCEAndResource(t *testing.T) {
	u, err := AuthURL("https://login.example.com/authorize?tenant=a", "https://mcp.example.com/mcp", Client{ID: "c1"}, "https://app.example.com/cb", "st", "ch", []string{"a", "b"})
	if err != nil {
		t.Fatal(err)
	}
	for _, want := range []string{"tenant=a", "response_type=code", "client_id=c1", "code_challenge=ch", "code_challenge_method=S256", "state=st", "scope=a+b", "resource=https%3A%2F%2Fmcp.example.com%2Fmcp"} {
		if !strings.Contains(u, want) {
			t.Errorf("%q missing in %s", want, u)
		}
	}
	if _, err := AuthURL("http://login.example.com/authorize", "", Client{ID: "c1"}, "x", "s", "c", nil); err == nil {
		t.Fatal("a plain http authorization endpoint must be refused")
	}
}
