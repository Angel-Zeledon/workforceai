package gateway

import (
	"context"
	"encoding/json"
	"strings"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/jsonvalid"
)

// Strict validation of what an agent sends to a tool, before anything leaves and before any person is asked to approve
// it: the arguments must fit the schema the tool declared (the inputSchema of an MCP tool as the admin saw it, or the
// schema the platform declares for its own connection tools). An approval card for a call that could never work only
// wastes the approver's time, and a malformed call must not reach a system.

// declaredSchemas are the platform's own schemas for connection tools ("tool.action"). They are deliberately loose:
// the types of what is sent and the fields without which the call means nothing, never a list of the only allowed fields.
var declaredSchemas = map[string]string{
	"db.query": `{"type":"object","properties":{"sql":{"type":"string","maxLength":20000},"query":{"type":"string","maxLength":20000}},
		"anyOf":[{"required":["sql"]},{"required":["query"]}]}`,
	"db.schema": `{"type":"object","properties":{"schema":{"type":"string","maxLength":200},"table":{"type":"string","maxLength":200}}}`,
	"email.send": `{"type":"object","properties":{"to":{"type":["string","array"],"items":{"type":"string"}},"subject":{"type":"string","maxLength":2000},
		"body":{"type":"string"}}}`,
	"email.draft": `{"type":"object","properties":{"to":{"type":["string","array"],"items":{"type":"string"}},"subject":{"type":"string","maxLength":2000},
		"body":{"type":"string"}}}`,
	"slack.post_message":  `{"type":"object","properties":{"channel":{"type":"string"},"text":{"type":"string"},"body":{"type":"string"},"thread_ts":{"type":"string"}}}`,
	"github.create_issue": `{"type":"object","properties":{"repo":{"type":"string"},"title":{"type":"string","minLength":1,"maxLength":512},"body":{"type":"string"}},"required":["title"]}`,
	"calendar.create_event": `{"type":"object","properties":{"title":{"type":"string"},"summary":{"type":"string"},"start":{"type":"string"},"end":{"type":"string"},
		"attendees":{"type":["string","array"]}}}`,
}

// schemaCheck returns a deny code and a plain explanation when the arguments do not fit the declared schema ("" = fine,
// or nothing declared). A schema that cannot be used (broken, too large) is not enforced: the rest of the gateway still is.
func (g *Gateway) schemaCheck(c application.GatewayCall, t target, cd candidate) (code, why string) {
	var raw []byte
	var args any = map[string]any{}
	switch {
	case t.provider.ID == connections.MCPProvider:
		if strings.ToLower(c.Action) == "list_tools" || cd.conn.Source == nil {
			return "", ""
		}
		name, _ := c.Args["tool"].(string)
		mt, ok := cd.conn.Source.Tool(strings.TrimSpace(name))
		if !ok || len(mt.InputSchema) == 0 {
			return "", ""
		}
		raw = mt.InputSchema
		switch v := c.Args["arguments"].(type) {
		case nil:
		case string:
			var m any
			if strings.TrimSpace(v) != "" && json.Unmarshal([]byte(v), &m) == nil {
				args = m
			} else if strings.TrimSpace(v) != "" {
				return connections.CodeArgsSchema, "los argumentos de la herramienta no son datos válidos"
			}
		default:
			args = v
		}
	default:
		s, ok := declaredSchemas[strings.ToLower(c.Tool+"."+c.Action)]
		if !ok {
			return "", ""
		}
		raw = []byte(s)
		clean := map[string]any{}
		for k, v := range c.Args {
			if k != "connection_alias" {
				clean[k] = v
			}
		}
		args = clean
	}
	sc, err := jsonvalid.Compile(raw)
	if err != nil {
		return "", ""
	}
	if problems := sc.Validate(args); len(problems) > 0 {
		return connections.CodeArgsSchema, "Los datos enviados a la herramienta no son válidos: " + strings.Join(problems, "; ") + "."
	}
	return "", ""
}

// denyWhy is deny plus the plain explanation the agent reads (and the audit keeps).
func (g *Gateway) denyWhy(ctx context.Context, c application.GatewayCall, t target, cd candidate, code, why string) application.GatewayOutcome {
	out := g.deny(ctx, c, t, cd, code)
	out.Summary = why
	return out
}
