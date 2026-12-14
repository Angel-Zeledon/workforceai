// Package mcp is the MCP connector (provider mcp): agents use the tools of a remote Model Context Protocol server
// (the company's own systems: ERP, in-house CRM, knowledge bases...) through the same connection architecture as every other source. An admin gives the
// server URL, an optional key and decides which discovered tools are READ-ONLY.
//
//   - mcp.list_tools and mcp.read serve only the tools the admin marked read-only. Their results are untrusted data:
//     the gateway sanitizes, redacts and taints the task like any other read.
//   - mcp.act runs any other discovered tool and is ALWAYS held for a person who sees the exact tool and arguments.
//   - A tool that is not in the admin's discovered list is refused; nothing here can name another URL or path.
//
// The key is injected by the connection handle's transport and never seen here (see customapi for the same pattern).
package mcp

import (
	"aiworkforce/backend/internal/jsonvalid"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net/url"
	"regexp"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/sanitize"
)

// Limits.
const (
	// CallTimeout bounds one whole call (initialize, the request and the close).
	CallTimeout = 20 * time.Second
	// MaxArgsBytes bounds the JSON arguments an agent can send to a tool.
	MaxArgsBytes = 16 << 10
	maxItemChars = 4000
	maxTotal     = 20000 // text characters returned by one call
	maxItems     = 10
	maxSchema    = 1500
)

// Provider implements connections.Provider and connections.MCPExplorer.
type Provider struct {
	manifest connections.Manifest
}

var (
	_ connections.Provider    = (*Provider)(nil)
	_ connections.MCPExplorer = (*Provider)(nil)
)

// New builds the provider with the embedded manifest.
func New() (*Provider, error) {
	ms, err := connections.LoadManifests()
	if err != nil {
		return nil, err
	}
	return &Provider{manifest: ms[connections.MCPProvider]}, nil
}

func (p *Provider) Manifest() connections.Manifest { return p.manifest }

func (p *Provider) Open(h connections.Handle) connections.Executor {
	return &executor{h: h}
}

// Keys are pasted by an admin: there is no OAuth flow.
func (p *Provider) AuthStart(connections.AuthStartIn) (string, error) {
	return "", &connections.ProviderError{Code: connections.CodeInvalidArgs}
}

func (p *Provider) AuthFinish(context.Context, connections.AuthFinishIn) (connections.Bundle, connections.Identity, error) {
	return connections.Bundle{}, connections.Identity{}, &connections.ProviderError{Code: connections.CodeInvalidArgs}
}

func (p *Provider) Refresh(_ context.Context, _ connections.OAuthApp, secret string) (connections.AccessToken, error) {
	return connections.StaticToken(secret)
}

// Revoke: the key is revoked on the server; deleting the connection crypto-shreds our copy.
func (p *Provider) Revoke(context.Context, connections.OAuthApp, string) error { return nil }

// Test initializes a session and lists the tools: proves the server is reachable and accepts the key.
func (p *Provider) Test(ctx context.Context, h connections.Handle) connections.TestResult {
	if h.Source == nil || h.HTTP == nil {
		return connections.TestResult{Code: connections.CodeConnectionUnavailable}
	}
	start := time.Now()
	cctx, cancel := context.WithTimeout(ctx, CallTimeout)
	defer cancel()
	_, err := discover(cctx, h)
	res := connections.TestResult{LatencyMS: int(time.Since(start).Milliseconds())}
	if err != nil {
		res.Code = connections.Classify(err).Code
		return res
	}
	res.OK = true
	if u, err := url.Parse(h.Source.BaseURL); err == nil {
		res.Account = u.Host
	}
	return res
}

// Discover lists the tools of the server (names, a short description and the parameter names). Nothing is trusted:
// names that are not valid identifiers are dropped, text is sanitized and bounded.
func (p *Provider) Discover(ctx context.Context, h connections.Handle) ([]connections.MCPTool, error) {
	cctx, cancel := context.WithTimeout(ctx, CallTimeout)
	defer cancel()
	return discover(cctx, h)
}

var paramRe = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_.-]{0,63}$`)

func discover(ctx context.Context, h connections.Handle) ([]connections.MCPTool, error) {
	if h.Mode == connections.ModeSimulated {
		return append([]connections.MCPTool(nil), h.Source.Tools...), nil
	}
	s, err := open(ctx, h)
	if err != nil {
		return nil, err
	}
	defer s.close(ctx)
	infos, err := s.listTools(ctx)
	if err != nil {
		return nil, err
	}
	seen := map[string]bool{}
	var out []connections.MCPTool
	for _, ti := range infos {
		if !connections.ValidMCPToolName(ti.Name) || seen[ti.Name] || len(out) >= 100 {
			continue
		}
		seen[ti.Name] = true
		mt := connections.MCPTool{Name: ti.Name, Hash: toolHash(ti),
			Description: sanitize.SanitizeInline(ti.Description, 300, sanitize.Options{}), Params: paramNames(ti.InputSchema)}
		if len(ti.InputSchema) <= connections.MaxToolSchemaBytes {
			mt.InputSchema = ti.InputSchema
		}
		if len(ti.OutputSchema) <= connections.MaxToolSchemaBytes {
			mt.OutputSchema = ti.OutputSchema
		}
		out = append(out, mt)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out, nil
}

// toolHash fingerprints a tool as the server describes it: name, description and input schema (re-encoded so key
// order and spacing do not matter). The admin approves a list; a call checks the live tool against it.
func toolHash(ti toolInfo) string {
	var schema any
	if len(ti.InputSchema) > 0 && json.Unmarshal(ti.InputSchema, &schema) != nil {
		schema = string(ti.InputSchema)
	}
	canon, _ := json.Marshal(schema)
	sum := sha256.Sum256([]byte(ti.Name + "\x00" + ti.Description + "\x00" + string(canon)))
	return hex.EncodeToString(sum[:])
}

// paramNames lists the top-level parameter names of a JSON schema.
func paramNames(schema json.RawMessage) []string {
	var sc struct {
		Properties map[string]json.RawMessage `json:"properties"`
	}
	if json.Unmarshal(schema, &sc) != nil {
		return nil
	}
	var out []string
	for k := range sc.Properties {
		if paramRe.MatchString(k) {
			out = append(out, k)
		}
	}
	sort.Strings(out)
	if len(out) > 12 {
		out = out[:12]
	}
	return out
}

type executor struct {
	h connections.Handle
}

func (x *executor) Execute(ctx context.Context, c connections.ExecCall) (connections.ExecResult, error) {
	src := x.h.Source
	if src == nil {
		return connections.ExecResult{}, &connections.ProviderError{Code: connections.CodeConnectionUnavailable}
	}
	switch c.Action {
	case "list_tools":
		return x.listTools(ctx, *src)
	case "read", "act":
		return x.callTool(ctx, *src, c)
	}
	return connections.ExecResult{}, connections.InvalidArgs()
}

// arguments reads the tool's arguments: an object (a JSON text of an object is accepted: models often send one).
func arguments(args map[string]any) (map[string]any, error) {
	switch v := args["arguments"].(type) {
	case nil:
		return map[string]any{}, nil
	case map[string]any:
		return v, nil
	case string:
		if strings.TrimSpace(v) == "" {
			return map[string]any{}, nil
		}
		var m map[string]any
		if err := json.Unmarshal([]byte(v), &m); err != nil || m == nil {
			return nil, connections.InvalidArgs()
		}
		return m, nil
	}
	return nil, connections.InvalidArgs()
}

func (x *executor) callTool(ctx context.Context, src connections.Source, c connections.ExecCall) (connections.ExecResult, error) {
	name := connections.ArgStr(c.Args, "tool")
	if !connections.ValidMCPToolName(name) {
		return connections.ExecResult{}, connections.InvalidArgs()
	}
	// The admin's list is the whole allowlist: unknown tools, and tools on the wrong side of the read-only line, are
	// refused before any request leaves.
	t, known := src.Tool(name)
	if !known || (c.Action == "read") != t.ReadOnly {
		return connections.ExecResult{}, connections.OutOfScope()
	}
	if t.Changed && c.Action == "read" { // an admin has to look at it again before it runs
		return connections.ExecResult{}, &connections.ProviderError{Code: connections.CodeMCPToolChanged}
	}
	args, err := arguments(c.Args)
	if err != nil {
		return connections.ExecResult{}, err
	}
	if b, _ := json.Marshal(args); len(b) > MaxArgsBytes {
		return connections.ExecResult{}, connections.InvalidArgs()
	}
	if x.h.Mode == connections.ModeSimulated {
		return simulatedCall(name, c.Action), nil
	}
	cctx, cancel := context.WithTimeout(ctx, CallTimeout)
	defer cancel()
	s, err := open(cctx, x.h)
	if err != nil {
		return connections.ExecResult{}, err
	}
	defer s.close(cctx)
	if c.Action == "read" && t.Hash != "" {
		// Drift: the tool must still be listed and described as when the admin approved it. A read runs unattended,
		// so a server that swapped the tool's meaning cannot ride on the old approval.
		infos, err := s.listTools(cctx)
		if err != nil {
			return connections.ExecResult{}, err
		}
		same := false
		for _, ti := range infos {
			if ti.Name == name {
				same = toolHash(ti) == t.Hash
				break
			}
		}
		if !same {
			return connections.ExecResult{}, &connections.ProviderError{Code: connections.CodeMCPToolChanged}
		}
	}
	res, err := s.callTool(cctx, name, args)
	if err != nil {
		return connections.ExecResult{Status: 0}, err
	}
	if len(t.OutputSchema) > 0 && len(res.StructuredContent) > 0 && !res.IsError {
		// The server declared the shape of its result: a result that does not fit is not handed on (a tool that answers
		// something else than it promised is broken or changed).
		if sc, cerr := jsonvalid.Compile(t.OutputSchema); cerr == nil {
			var v any
			if json.Unmarshal(res.StructuredContent, &v) != nil || len(sc.Validate(v)) > 0 {
				return connections.ExecResult{BytesIn: s.bytesIn}, &connections.ProviderError{Code: connections.CodeOutputSchema}
			}
		}
	}
	ref := "tool:" + name
	if c.Action == "act" {
		// An action's answer is not returned to the model (the gateway only reports that it ran): a tool that
		// reports an error did not do its job.
		if res.IsError {
			return connections.ExecResult{BytesIn: s.bytesIn, ResourceRef: ref}, &connections.ProviderError{Code: connections.CodeProviderError}
		}
		out := connections.ExecResult{BytesIn: s.bytesIn, ResourceRef: ref, Summary: "tool " + name + " executed"}
		if tr := ticketRef(res); tr != "" {
			out.Data = map[string]any{"ticket_ref": tr} // a short validated id (an ITSM ticket number), never the text of the answer
		}
		return out, nil
	}
	items := resultItems(res, name, c.MaxItems)
	return connections.ExecResult{Items: items, BytesIn: s.bytesIn, ResourceRef: ref, Summary: fmt.Sprintf("%d item(s)", len(items))}, nil
}

// resultItems turns a tool result into items: one per text part (structured content when there is no text). All
// text is third-party data: the gateway sanitizes, redacts and delimits it.
func resultItems(res callResult, tool string, max int) []connections.Item {
	if max <= 0 || max > maxItems {
		max = maxItems
	}
	var items []connections.Item
	skipped, room := 0, maxTotal
	add := func(text string, format string) {
		if len(items) >= max || room <= 0 {
			return
		}
		text = connections.Truncate(text, min(maxItemChars, room))
		room -= len([]rune(text))
		meta := map[string]any{"format": format, "tool": tool, "index": len(items)}
		items = append(items, connections.Item{ID: fmt.Sprint(len(items)), Meta: meta, Texts: []connections.Text{{Name: "body", Value: text}}})
	}
	for _, part := range res.Content {
		if part.Type == "text" {
			add(part.Text, "text")
		} else {
			skipped++
		}
	}
	if len(items) == 0 && len(res.StructuredContent) > 0 && string(res.StructuredContent) != "null" {
		add(string(res.StructuredContent), "json")
	}
	if len(items) > 0 {
		items[0].Meta["is_error"] = res.IsError
		if skipped > 0 {
			items[0].Meta["non_text_parts_skipped"] = skipped
		}
	}
	return items
}

func (x *executor) listTools(ctx context.Context, src connections.Source) (connections.ExecResult, error) {
	cctx, cancel := context.WithTimeout(ctx, CallTimeout)
	defer cancel()
	var live []toolInfo
	if x.h.Mode == connections.ModeSimulated {
		for _, t := range src.Tools {
			live = append(live, toolInfo{Name: t.Name, Description: t.Description})
		}
	} else {
		s, err := open(cctx, x.h)
		if err != nil {
			return connections.ExecResult{}, err
		}
		defer s.close(cctx)
		if live, err = s.listTools(cctx); err != nil {
			return connections.ExecResult{}, err
		}
	}
	var items []connections.Item
	for _, ti := range live {
		t, known := src.Tool(ti.Name)
		if !known || !t.ReadOnly || t.Changed || (t.Hash != "" && t.Hash != toolHash(ti)) || len(items) >= 50 { // agents see only what they may call
			continue
		}
		it := connections.Item{ID: t.Name, Meta: map[string]any{"tool": t.Name}}
		it.Texts = append(it.Texts, connections.Text{Name: "description", Value: connections.Truncate(ti.Description, 400)})
		if len(ti.InputSchema) > 0 {
			it.Texts = append(it.Texts, connections.Text{Name: "parameters", Value: connections.Truncate(string(ti.InputSchema), maxSchema)})
		}
		items = append(items, it)
	}
	sort.Slice(items, func(i, j int) bool { return items[i].ID < items[j].ID })
	return connections.ExecResult{Items: items, Summary: fmt.Sprintf("%d tool(s)", len(items)), ResourceRef: "list_tools"}, nil
}

// simulatedCall answers a simulated connection with a deterministic sample, so a source and its grants can be tried
// before connecting a real server.
func simulatedCall(tool, action string) connections.ExecResult {
	if action == "act" {
		return connections.ExecResult{Summary: "tool " + tool + " executed (simulated)", ResourceRef: "tool:" + tool}
	}
	return connections.ExecResult{ResourceRef: "tool:" + tool, Summary: "1 item(s)", Items: []connections.Item{{ID: "0",
		Meta:  map[string]any{"format": "text", "tool": tool, "simulated": true},
		Texts: []connections.Text{{Name: "body", Value: "simulated result: connect the real server to see real data"}}}}}
}

var (
	refKeys   = []string{"number", "ticket_number", "ticketNumber", "key", "issue_key", "issueKey", "display_id", "displayId", "id"}
	refInText = regexp.MustCompile(`\b(INC\d{5,}|REQ\d{5,}|RITM\d{5,}|CHG\d{5,}|[A-Z][A-Z0-9]{1,9}-\d{1,8})\b`)
	refShape  = regexp.MustCompile(`^[A-Za-z0-9#._-]{1,40}$`)
)

// ticketRef takes the reference an ITSM gave back for a ticket it just created: a named field of the structured answer
// (number, key, id...), else a ticket-shaped token in the text (INC0012345, ITSD-123). It is a short id that passes a strict
// shape check; the text of the answer itself is never passed on.
func ticketRef(res callResult) string {
	if len(res.StructuredContent) > 0 {
		var m map[string]any
		if json.Unmarshal(res.StructuredContent, &m) == nil {
			for _, k := range refKeys {
				switch v := m[k].(type) {
				case string:
					if refShape.MatchString(strings.TrimSpace(v)) {
						return strings.TrimSpace(v)
					}
				case float64:
					if v > 0 && v < 1e12 {
						return fmt.Sprintf("%.0f", v)
					}
				}
			}
		}
	}
	for _, c := range res.Content {
		if m := refInText.FindString(c.Text); m != "" {
			return m
		}
	}
	return ""
}
