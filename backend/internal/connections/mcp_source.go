package connections

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"regexp"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/connections/mcpoauth"
	"aiworkforce/backend/internal/erpprofiles"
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

var connectorIDRe = regexp.MustCompile(`^[A-Za-z0-9_-]{1,64}$`)

var mcpHashRe = regexp.MustCompile(`^[0-9a-f]{64}$`)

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
	s.ConnectorID = strings.TrimSpace(s.ConnectorID)
	if s.ConnectorID != "" && !connectorIDRe.MatchString(s.ConnectorID) {
		return Source{}, invalid("source.connector_id is not valid")
	}
	u, err := url.Parse(s.BaseURL)
	switch {
	case s.BaseURL == "" || err != nil || u.Host == "" || u.Opaque != "":
		return Source{}, invalid("source.base_url must be an absolute https URL")
	// Through a connector the address is internal and the connector's own allow-list decides: http is normal there.
	case s.ConnectorID != "" && u.Scheme != "https" && u.Scheme != "http":
		return Source{}, invalid("source.base_url must use http or https")
	case s.ConnectorID == "" && u.Scheme != "https" && !(u.Scheme == "http" && isLocalHost(u.Hostname())):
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
	case AuthOAuth:
		if s.NoKey {
			return Source{}, invalid("an OAuth source takes no_key=false")
		}
		s.Auth = SourceAuth{Style: AuthOAuth}
		o, err := normMCPOAuth(s.OAuth)
		if err != nil {
			return Source{}, err
		}
		s.OAuth = &o
	default:
		return Source{}, invalid("source.auth.style must be bearer, header or oauth")
	}
	if s.Auth.Style != AuthOAuth {
		s.OAuth = nil
	}
	s.Description = strings.TrimSpace(s.Description)
	if len([]rune(s.Description)) > maxSourceDescription {
		return Source{}, invalid("source.description is too long (max %d)", maxSourceDescription)
	}
	s.Profile = strings.ToLower(strings.TrimSpace(s.Profile))
	if s.Profile != "" && !erpprofiles.Valid(s.Profile) {
		return Source{}, invalid("source.profile is not a known ERP profile")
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
		if !mcpHashRe.MatchString(t.Hash) {
			t.Hash = ""
		}
		if t.ReadOnly && MCPToolWritesDespiteLabel(s.Profile, t.Name, t.Description) {
			return Source{}, invalid("mcp_tool_not_read: tool %q reads as an action by its name or description (%s): it cannot be marked read-only", t.Name, ClassifyMCPTool(s.Profile, t.Name, t.Description, true))
		}
		if t.ReadOnly && s.Profile != "" {
			// An ERP profile never lets a tool that writes (or that it cannot tell is a read) pass as read-only: the
			// name, the profile and the first word of the description are read, the strictest reading wins.
			if ok, r := erpprofiles.CanBeReadOnly(s.Profile, t.Name, t.Description); !ok {
				return Source{}, invalid("erp_tool_not_read: tool %q reads as %s for the %s profile (%s): it cannot be marked read-only", t.Name, r.Kind, s.Profile, r.Reason)
			}
		}
		if len(t.InputSchema) > MaxToolSchemaBytes {
			t.InputSchema = nil
		}
		if len(t.OutputSchema) > MaxToolSchemaBytes {
			t.OutputSchema = nil
		}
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

const maxOAuthScopes = 40

// normMCPOAuth validates the OAuth part of a source: addresses must pass the same rules as the MCP URL (https), the
// auth method must be one we speak and every scope must be a legal token.
func normMCPOAuth(o *MCPOAuth) (MCPOAuth, error) {
	if o == nil {
		return MCPOAuth{}, nil
	}
	n := *o
	for _, u := range []string{n.Issuer, n.AuthorizationEndpoint, n.TokenEndpoint, n.RevocationEndpoint, n.Resource} {
		if u != "" && mcpoauth.CheckURL(u) != nil {
			return MCPOAuth{}, invalid("source.oauth has an address that is not https")
		}
	}
	switch n.AuthMethod {
	case "", "none", "client_secret_post", "client_secret_basic":
	default:
		return MCPOAuth{}, invalid("source.oauth.auth_method is not supported")
	}
	if n.Registered != "" && n.Registered != "dynamic" && n.Registered != "manual" {
		return MCPOAuth{}, invalid("source.oauth.registered is not valid")
	}
	switch n.CredMode {
	case "", CredCompany, CredPerson, CredPersonRequired:
	default:
		return MCPOAuth{}, invalid("source.oauth.cred_mode is not valid")
	}
	n.Scopes = dedupe(n.Scopes)
	if len(n.Scopes) > maxOAuthScopes {
		return MCPOAuth{}, invalid("source.oauth.scopes has too many scopes")
	}
	for _, sc := range n.Scopes {
		if !mcpoauth.ValidScope(sc) {
			return MCPOAuth{}, invalid("source.oauth.scopes has an invalid scope")
		}
	}
	return n, nil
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
	if err := s.checkConnector(ctx, org, n); err != nil {
		return nil, err
	}
	if err := s.discoverAllowed(org); err != nil {
		return nil, err
	}
	token := func(context.Context) (string, error) { return "", nil }
	if key != nil && key.Len() > 0 {
		k := string(key.Reveal())
		token = func(context.Context) (string, error) { return k, nil }
	}
	h := Handle{Org: org, Mode: ModeLive, Source: &n, HTTP: s.clientVia(s.sourceBase(org, n), n.Auth, token)}
	cctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	tools, err := ex.Discover(cctx, h)
	host := ""
	if u, perr := url.Parse(n.BaseURL); perr == nil {
		host = u.Host
	}
	s.Audit(ctx, org, actor, "connection.mcp_discovered", "connection", "", map[string]any{"host": host, "tools": len(tools), "code": errCode(err), "connector": n.ConnectorID})
	return tools, err
}

// MCPDiscoverPerMinute bounds the discoveries one organization can start in a minute: each one opens a session on a
// third-party server.
const MCPDiscoverPerMinute = 10

// discoverAllowed counts one discovery against the organization's minute window.
func (s *Service) discoverAllowed(org string) error {
	s.discMu.Lock()
	defer s.discMu.Unlock()
	if s.discAt == nil {
		s.discAt = map[string][]time.Time{}
	}
	now := s.Now()
	var keep []time.Time
	for _, t := range s.discAt[org] {
		if now.Sub(t) < time.Minute {
			keep = append(keep, t)
		}
	}
	if len(keep) >= MCPDiscoverPerMinute {
		s.discAt[org] = keep
		return ErrDiscoverRateLimited
	}
	s.discAt[org] = append(keep, now)
	return nil
}

// MCPToolStatus is a freshly discovered tool of an existing connection, set against what the admin saved.
type MCPToolStatus struct {
	MCPTool
	// New: the tool was not in the saved list (it can only be an action until the admin says otherwise).
	New bool `json:"new,omitempty"`
}

// MCPDiscovery is the answer of a re-discovery: the live tools (read-only marks as saved; Changed when the server's
// version differs from the saved one) and the saved tools the server no longer lists.
type MCPDiscovery struct {
	Tools   []MCPToolStatus `json:"tools"`
	Missing []string        `json:"missing"`
}

// liveMCP lists the live tools of an MCP connection with its stored key (never returned).
func (s *Service) liveMCP(ctx context.Context, c Connection) ([]MCPTool, error) {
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
	if err := s.discoverAllowed(c.OrgID); err != nil {
		return nil, err
	}
	cctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	return ex.Discover(cctx, s.Handle(c))
}

// MCPDiscoverConnection lists the tools of an existing connection's server (it uses the stored key) and compares
// them with what the admin saved.
func (s *Service) MCPDiscoverConnection(ctx context.Context, org, id, actor string) (MCPDiscovery, error) {
	c, err := s.Store.GetConnection(ctx, org, id)
	if err != nil {
		return MCPDiscovery{}, err
	}
	live, err := s.liveMCP(WithCaller(ctx, actor), c)
	s.Audit(ctx, org, actor, "connection.mcp_discovered", "connection", id, map[string]any{"tools": len(live), "code": errCode(err)})
	if err != nil {
		if needsReauthCode(err) && c.IsMCPOAuth() && CredModeOf(c) == CredCompany {
			s.MarkNeedsReauth(ctx, org, id) // the login is gone: say so on the connection, not only in this answer
		}
		return MCPDiscovery{}, err
	}
	out := MCPDiscovery{Tools: []MCPToolStatus{}, Missing: []string{}}
	seen := map[string]bool{}
	for _, t := range live {
		seen[t.Name] = true
		st := MCPToolStatus{MCPTool: t}
		if old, ok := c.Source.Tool(t.Name); ok {
			st.ReadOnly = old.ReadOnly
			st.Changed = old.Changed || (old.Hash != "" && old.Hash != t.Hash)
		} else {
			st.New = true
		}
		out.Tools = append(out.Tools, st)
	}
	for _, t := range c.Source.Tools {
		if !seen[t.Name] {
			out.Missing = append(out.Missing, t.Name)
		}
	}
	return out, nil
}

// MCPSaveTools is the admin's confirmation: it discovers the tools again (the browser's list is never trusted: names
// and fingerprints come from the server), marks as read-only exactly the names given and saves. Tools the server no
// longer lists are dropped; new ones start as actions. The audit keeps the before and after lists.
func (s *Service) MCPSaveTools(ctx context.Context, org, id, actor string, readOnly []string) (Connection, error) {
	defer s.writeLock(id)()
	c, err := s.Store.GetConnection(ctx, org, id)
	if err != nil {
		return Connection{}, err
	}
	if c.Status == StatusRevoked {
		return Connection{}, fmt.Errorf("%w: connection is revoked", ErrConflict)
	}
	live, err := s.liveMCP(ctx, c)
	if err != nil {
		if needsReauthCode(err) && c.IsMCPOAuth() && CredModeOf(c) == CredCompany {
			s.markNeedsReauthLocked(ctx, org, id)
		}
		return Connection{}, err
	}
	want := map[string]bool{}
	for _, n := range readOnly {
		want[n] = true
	}
	var before, after, added, removed, changed []string
	tools := make([]MCPTool, 0, len(live))
	seen := map[string]bool{}
	for _, t := range live {
		seen[t.Name] = true
		old, had := c.Source.Tool(t.Name)
		switch {
		case !had:
			added = append(added, t.Name)
		case old.Changed || (old.Hash != "" && old.Hash != t.Hash):
			changed = append(changed, t.Name)
		}
		t.ReadOnly, t.Changed = want[t.Name], false
		delete(want, t.Name)
		if t.ReadOnly {
			after = append(after, t.Name)
		}
		tools = append(tools, t)
	}
	if len(want) > 0 {
		return Connection{}, invalid("a tool marked read-only is not on the server")
	}
	for _, t := range c.Source.Tools {
		if t.ReadOnly {
			before = append(before, t.Name)
		}
		if !seen[t.Name] {
			removed = append(removed, t.Name)
		}
	}
	src := *c.Source
	src.Tools = tools
	n, err := src.NormalizeMCP()
	if err != nil {
		return Connection{}, err
	}
	c.Source = &n
	c.UpdatedAt = s.Now().UTC()
	if err := s.Store.UpdateConnection(ctx, c); err != nil {
		return Connection{}, err
	}
	for _, l := range [][]string{before, after, added, removed, changed} {
		sort.Strings(l)
	}
	s.Audit(ctx, org, actor, "connection.mcp_tools_saved", "connection", id, map[string]any{"read_only_before": before, "read_only_after": after,
		"added": added, "removed": removed, "reconfirmed": changed, "tools": len(tools)})
	s.Emit(ctx, org, "connection.updated", map[string]any{"connection": s.brief(c)})
	return s.view(ctx, c), nil
}

// MCPSetProfile changes (or removes, with "") the ERP profile of an existing MCP connection. Every tool that is marked
// read-only is classified again under the new profile: one that the profile says writes is demoted to an action (it needs a
// person from then on) and named in the answer and in the audit. Nothing already granted is widened.
func (s *Service) MCPSetProfile(ctx context.Context, org, id, actor, profile string) (Connection, []string, error) {
	defer s.writeLock(id)()
	c, err := s.Store.GetConnection(ctx, org, id)
	if err != nil {
		return Connection{}, nil, err
	}
	if c.Status == StatusRevoked {
		return Connection{}, nil, fmt.Errorf("%w: connection is revoked", ErrConflict)
	}
	if c.Source == nil || c.Provider != MCPProvider {
		return Connection{}, nil, invalid("only an MCP connection has an ERP profile")
	}
	profile = strings.ToLower(strings.TrimSpace(profile))
	if profile != "" && !erpprofiles.Valid(profile) {
		return Connection{}, nil, invalid("unknown ERP profile")
	}
	src := *c.Source
	was := src.Profile
	src.Profile = profile
	src.Tools = append([]MCPTool(nil), src.Tools...)
	var demoted []string
	for i, t := range src.Tools {
		if t.ReadOnly && profile != "" {
			if ok, _ := erpprofiles.CanBeReadOnly(profile, t.Name, t.Description); !ok {
				src.Tools[i].ReadOnly = false
				demoted = append(demoted, t.Name)
			}
		}
	}
	n, err := src.NormalizeMCP()
	if err != nil {
		return Connection{}, nil, err
	}
	c.Source = &n
	c.UpdatedAt = s.Now().UTC()
	if err := s.Store.UpdateConnection(ctx, c); err != nil {
		return Connection{}, nil, err
	}
	sort.Strings(demoted)
	s.Audit(ctx, org, actor, "connection.erp_profile_changed", "connection", id, map[string]any{"was": was, "now": profile, "demoted_to_action": demoted})
	s.Emit(ctx, org, "connection.updated", map[string]any{"connection": s.brief(c)})
	return s.view(ctx, c), demoted, nil
}

// MarkMCPToolChanged is called by the gateway when a call found a tool gone or different on the server: the tool stays
// refused until an admin confirms the list again.
func (s *Service) MarkMCPToolChanged(ctx context.Context, org, id, tool string) {
	defer s.writeLock(id)()
	c, err := s.Store.GetConnection(ctx, org, id)
	if err != nil || c.Source == nil {
		return
	}
	tools := append([]MCPTool(nil), c.Source.Tools...)
	for i := range tools {
		if tools[i].Name == tool && !tools[i].Changed {
			tools[i].Changed = true
			src := *c.Source
			src.Tools = tools
			c.Source = &src
			c.UpdatedAt = s.Now().UTC()
			if s.Store.UpdateConnection(ctx, c) == nil {
				s.Audit(ctx, org, "", "connection.mcp_tool_changed", "connection", id, map[string]any{"tool": tool})
			}
			return
		}
	}
}

// ConnectorRelay is what the connections service needs from the company connectors (internal/connectors): to know that
// a connector belongs to the organization, and the HTTP transport that carries a request through it. The relay itself
// checks again that the connector is the organization's: a connection can never reach another organization's connector.
type ConnectorRelay interface {
	// Usable returns ErrConnectorUnknown unless the connector exists in the organization and is not revoked.
	Usable(ctx context.Context, org, id string) error
	// Transport carries requests through the connector; it never dials anything from this server.
	Transport(org, id string) http.RoundTripper
}

// checkConnector refuses a source that names a connector the organization does not have.
func (s *Service) checkConnector(ctx context.Context, org string, src Source) error {
	if src.ConnectorID == "" {
		return nil
	}
	if src.Auth.Style == AuthOAuth {
		// the company login (OAuth) is made from this server and the user's browser, which cannot reach an internal
		// authorization server: through a connector only a key (or no key) is supported
		return invalid("connector_oauth_unsupported: a login with OAuth is not available through a network connector")
	}
	if s.Connectors == nil {
		return invalid("connector_unknown: connectors are not available in this installation")
	}
	if err := s.Connectors.Usable(ctx, org, src.ConnectorID); err != nil {
		if errors.Is(err, ErrConnectorUnknown) {
			return invalid("connector_unknown: that connector does not exist or was revoked")
		}
		return err
	}
	return nil
}

// sourceBase is the transport under the key injection: through the connector when the source names one (the network
// guard does not apply: the address is internal and is resolved by the connector, never by this server), otherwise
// the guarded direct transport.
func (s *Service) sourceBase(org string, src Source) http.RoundTripper {
	if src.ConnectorID == "" {
		if s.SourceTransport != nil {
			return s.SourceTransport
		}
		return s.Transport
	}
	if s.Connectors == nil {
		return offlineTransport{}
	}
	return s.Connectors.Transport(org, src.ConnectorID)
}

// offlineTransport answers every request as a connector that is not there.
type offlineTransport struct{}

func (offlineTransport) RoundTrip(*http.Request) (*http.Response, error) {
	return nil, &ProviderError{Code: CodeConnectorOffline}
}
