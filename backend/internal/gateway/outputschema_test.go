package gateway

import (
	"encoding/json"
	"testing"

	"aiworkforce/backend/internal/connections"
)

// A result that does not fit the schema the server declared for it is not handed to the agent.
func TestMCPResultMustFitTheDeclaredOutputSchema(t *testing.T) {
	c := newMCPEnv(t)
	f := newFakeMCP(t)
	src := mcpSource(f.srv.URL)
	src.Tools[0].OutputSchema = json.RawMessage(`{"type":"object","required":["count"],"properties":{"count":{"type":"integer"}}}`)
	c.mcpConn("CRM", "mcp.read", src)
	read := func() string {
		o := c.exec(call("mcp", "read", map[string]any{"tool": "search_contacts", "arguments": map[string]any{"query": "ana"}}))
		if o.Decision == "allowed" && o.Status == "succeeded" {
			return "ok"
		}
		return o.DenyReason
	}
	f.structured = map[string]any{"count": "many"}
	if got := read(); got != connections.CodeOutputSchema {
		t.Fatalf("a result that does not fit must be refused, got %q", got)
	}
	f.structured = map[string]any{"count": 3}
	if got := read(); got != "ok" {
		t.Fatalf("a result that fits goes through, got %q", got)
	}
}
