package connections

import (
	"context"
	"net/url"
	"regexp"
	"strings"
	"time"

	"aiworkforce/backend/internal/vault"
)

// MCPProvider is the provider of MCP servers (Model Context Protocol). Its connections carry a Source too: the
// server URL, how the key travels and the tools an admin discovered and classified.
const MCPProvider = "mcp"

const (
	maxMCPTools       = 100
	maxMCPToolParams  = 12
	maxMCPDescription = 300
)

// mcpToolNameRe is the name of an MCP tool (the spec allows letters, digits, _ - and .).
var mcpToolNameRe = regexp.MustCompile(`^[A-Za-z0-9_.-]{1,64}$`)

// ValidMCPToolName reports whether name can be a tool name.
func ValidMCPToolName(name string) bool { return mcpToolNameRe.MatchString(name) }

// Tool returns the stored tool called name.
func (s Source) Tool(name string) (MCPTool, bool) {
	for _, t := range s.Tools {
		if t.Name == name {
			return t, true
		}
	}
	return MCPTool{}, false
}

// NormalizeMCP validates the source of an MCP connection and returns it trimmed. The URL is the MCP endpoint
// itself (kept exactly as written: a trailing slash can matter). It must be https; plain http is only accepted for
// localhost (development and tests; the network guard still decides what can be reached). The key never travels in
// the query string (it would end up in logs) and an MCP source has no endpoints (agents name tools, not paths).
func (s Source) NormalizeMCP() (Source, error) {
	s.BaseURL = strings.TrimSpace(s.BaseURL)
	u, err := url.Parse(s.BaseURL)
	switch {
	case s.BaseURL == "" || err != nil || u.Host == "" || u.Opaque != "":
		return Source{}, invalid("source.base_url must be an absolute https URL")
	case u.Scheme != "https" && !(u.Scheme == "http" && isLocalHost(u.Hostname())):
		return Source{}, invalid("source.base_url must use https")
	case u.User != nil:
		return Source{}, invalid("source.base_url must not carry credentials; use the key")
	case u.RawQuery != "" || u.Fragment != "":
		return Source{}, invalid("source.base_url must not have a query or fragment")
	case len(s.BaseURL) > 500:
		return Source{}, invalid("source.base_url is too long")
	}
	s.Auth.Style = strings.ToLower(strings.TrimSpace(s.Auth.Style))
	s.Auth.Name = strings.TrimSpace(s.Auth.Name)
	switch s.Auth.Style {
	case "", AuthBearer:
		s.Auth = SourceAuth{Style: AuthBearer}
	case AuthHeader:
		if !authNameRe.MatchString(s.Auth.Name) || reservedHeaders[strings.ToLower(s.Auth.Name)] {
			return Source{}, invalid("source.auth.name must be a valid header name")
		}
	default:
		return Source{}, invalid("source.auth.style must be bearer or header")
	}
	s.Description = strings.TrimSpace(s.Description)
	if len([]rune(s.Description)) > maxSourceDescription {
		return Source{}, invalid("source.description is too long (max %d)", maxSourceDescription)
	}
	if len(s.Endpoints) > 0 {
		return Source{}, invalid("an MCP source has no endpoints")
	}
	if len(s.Tools) > maxMCPTools {
		return Source{}, invalid("an MCP source has at most %d tools", maxMCPTools)
	}
	s.Tools = append([]MCPTool(nil), s.Tools...) // never write into the caller's slice
	seen := map[string]bool{}
	for i, t := range s.Tools {
		t.Name = strings.TrimSpace(t.Name)
		if !mcpToolNameRe.MatchString(t.Name) {
			return Source{}, invalid("tool name %q is not valid", Truncate(t.Name, 40))
		}
		if seen[t.Name] {
			return Source{}, invalid("tool %q is repeated", t.Name)
		}
		seen[t.Name] = true
		t.Description = Truncate(strings.Join(strings.Fields(t.Description), " "), maxMCPDescription)
		t.Params = dedupe(t.Params)
		if len(t.Params) > maxMCPToolParams {
			t.Params = t.Params[:maxMCPToolParams]
		}
		for _, p := range t.Params {
			if !paramNameRe.MatchString(p) {
				return Source{}, invalid("tool %q: invalid param name", t.Name)
			}
		}
		s.Tools[i] = t
	}
	return s, nil
}

func isLocalHost(h string) bool {
	h = strings.ToLower(h)
	return h == "localhost" || h == "127.0.0.1" || h == "::1"
}

// MCPExplorer is implemented by the MCP provider: it lists the tools of a server through the handle's transport.
type MCPExplorer interface {
	Discover(ctx context.Context, h Handle) ([]MCPTool, error)
}

// MCPDiscover lists the tools of an MCP server BEFORE a connection exists (the connect wizard): same transport
// as the connection will have (network guard, no redirects, key injected by the transport, never returned).
// key may be nil for a server without one. Nothing is stored.
func (s *Service) MCPDiscover(ctx context.Context, org, actor string, src Source, key *vault.Secret) ([]MCPTool, error) {
	n, err := src.NormalizeMCP()
	if err != nil {
		return nil, err
	}
	ex, ok := s.Providers[MCPProvider].(MCPExplorer)
	if !ok || !s.ProviderEnabled(MCPProvider) {
		return nil, ErrUnknownProvider
	}
	token := func(context.Context) (string, error) { return "", nil }
	if key != nil && key.Len() > 0 {
		k := string(key.Reveal())
		token = func(context.Context) (string, error) { return k, nil }
	}
	h := Handle{Org: org, Mode: ModeLive, Source: &n, HTTP: s.sourceClient(n.Auth, token)}
	cctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	tools, err := ex.Discover(cctx, h)
	host := ""
	if u, perr := url.Parse(n.BaseURL); perr == nil {
		host = u.Host
	}
	s.Audit(ctx, org, actor, "connection.mcp_discovered", "connection", "", map[string]any{"host": host, "tools": len(tools), "code": errCode(err)})
	return tools, err
}

// MCPDiscoverConnection lists the tools of an existing connection's server (it uses the stored key).
func (s *Service) MCPDiscoverConnection(ctx context.Context, org, id, actor string) ([]MCPTool, error) {
	c, err := s.Store.GetConnection(ctx, org, id)
	if err != nil {
		return nil, err
	}
	if c.Provider != MCPProvider || c.Source == nil {
		return nil, invalid("not an MCP connection")
	}
	if err := s.usable(c); err != nil {
		return nil, err
	}
	ex, ok := s.Providers[MCPProvider].(MCPExplorer)
	if !ok {
		return nil, ErrUnknownProvider
	}
	cctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	tools, err := ex.Discover(cctx, s.Handle(c))
	s.Audit(ctx, org, actor, "connection.mcp_discovered", "connection", id, map[string]any{"tools": len(tools), "code": errCode(err)})
	return tools, err
}
