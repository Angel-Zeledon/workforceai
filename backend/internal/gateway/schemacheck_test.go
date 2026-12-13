package gateway

import (
	"context"
	"encoding/json"
	"strings"
	"testing"

	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/connections/gmail"
)

// A call whose arguments do not fit the schema the tool declared is refused with a plain explanation, before any
// approval card is made and before anything leaves.
func TestMCPArgumentsMustFitTheDeclaredSchema(t *testing.T) {
	c := newMCPEnv(t)
	f := newFakeMCP(t)
	src := mcpSource(f.srv.URL)
	src.Tools[2].InputSchema = json.RawMessage(`{"type":"object","required":["name","amount"],"additionalProperties":false,
		"properties":{"name":{"type":"string","minLength":1},"amount":{"type":"number","minimum":0}}}`)
	c.mcpConn("CRM acciones", "mcp.act", src)
	act := func(args map[string]any) (out struct {
		d, code, why string
	}) {
		o := c.exec(call("mcp", "act", map[string]any{"tool": "create_deal", "arguments": args}))
		out.d, out.code, out.why = o.Decision, o.DenyReason, o.Summary
		return out
	}
	for _, bad := range []map[string]any{
		{"name": "Acme"},                      // missing amount
		{"name": "Acme", "amount": "12000"},   // a string where a number goes
		{"name": "Acme", "amount": -5},        // below the minimum
		{"name": "Acme", "amount": 1, "x": 1}, // an argument nobody declared
		{"name": "", "amount": 1},             // empty
	} {
		o := act(bad)
		if o.d != "denied" || o.code != connections.CodeArgsSchema || o.why == "" {
			t.Errorf("%v must be refused with an explanation: %+v", bad, o)
		}
		if strings.Contains(o.why, "12000") {
			t.Errorf("the explanation repeats a value: %s", o.why)
		}
	}
	if o := act(map[string]any{"name": "Acme", "amount": 12000}); o.d != "needs_approval" {
		t.Fatalf("a valid call goes on to its approval: %+v", o)
	}
	// the arguments may also come as a JSON text: they are checked the same
	o := c.exec(call("mcp", "act", map[string]any{"tool": "create_deal", "arguments": `{"name":"Acme"}`}))
	if o.Decision != "denied" || o.DenyReason != connections.CodeArgsSchema {
		t.Fatalf("a JSON text must be checked too: %+v", o)
	}
	if len(f.toolCalls()) != 0 {
		t.Fatal("something reached the server")
	}
}

func TestMCPReadArgumentsAreValidatedToo(t *testing.T) {
	c := newMCPEnv(t)
	f := newFakeMCP(t)
	src := mcpSource(f.srv.URL)
	src.Tools[0].InputSchema = json.RawMessage(`{"type":"object","properties":{"query":{"type":"string"},"limit":{"type":"integer","maximum":50}},"required":["query"]}`)
	c.mcpConn("CRM", "mcp.read", src)
	o := c.exec(call("mcp", "read", map[string]any{"tool": "search_contacts", "arguments": map[string]any{"query": "ana", "limit": 500}}))
	if o.Decision != "denied" || o.DenyReason != connections.CodeArgsSchema {
		t.Fatalf("%+v", o)
	}
	o = c.exec(call("mcp", "read", map[string]any{"tool": "search_contacts", "arguments": map[string]any{"query": "ana", "limit": 5}}))
	if o.Decision != "allowed" {
		t.Fatalf("%+v", o)
	}
}

func TestDeclaredSchemaOfPlatformTools(t *testing.T) {
	e := newEnv(t, gmail.Config{})
	writeConn(e, "mail.draft")
	for _, bad := range []map[string]any{{"to": 5}, {"to": "a@b.com", "subject": []any{"x"}}, {"to": "a@b.com", "body": map[string]any{"x": 1}}} {
		o := e.exec(call("email", "draft", bad))
		if o.Decision != "denied" || o.DenyReason != connections.CodeArgsSchema {
			t.Errorf("%v: %+v", bad, o)
		}
	}
	if o := e.exec(call("email", "draft", map[string]any{"to": []any{"a@b.com"}, "subject": "x", "body": "y"})); o.Decision != "allowed" {
		t.Fatalf("%+v", o)
	}
	_ = context.Background()
}
