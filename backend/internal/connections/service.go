package connections

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"fmt"
	"net/http"
	"regexp"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"

	"github.com/google/uuid"

	"aiworkforce/backend/internal/sanitize"
	"aiworkforce/backend/internal/tracectx"
	"aiworkforce/backend/internal/vault"
)

// AuditFunc records an audit log entry (metadata only).
type AuditFunc func(ctx context.Context, org, actor, action, entity, entityID string, details map[string]any)

// EmitFunc publishes a realtime event for the organization. Payloads never
// contain secrets or message content.
type EmitFunc func(ctx context.Context, org, eventType string, payload map[string]any)

// Config wires a Service.
type Config struct {
	Store     Store
	Vault     *vault.Vault
	Providers map[string]Provider
	// Apps are the OAuth clients by provider id, set once for the whole
	// deployment. A connection may instead bring its own app (oauth_client_id +
	// sealed client secret); see appFor.
	Apps map[string]OAuthApp
	// RedirectURL is the OAuth callback URL used with per-connection apps.
	RedirectURL string
	// IsMember says whether a person is still an active member of the organization (nil = always). A person who is not never
	// has their personal credential used (personal.go).
	IsMember func(ctx context.Context, org, userID string) bool
	Suspects *sanitize.Suspects
	Audit    AuditFunc
	Emit     EmitFunc
	// AdminCount returns how many humans can administer the org (owner+admin).
	AdminCount func(ctx context.Context, org string) int
	// UIBase is where the OAuth callback redirects the browser (default "/").
	UIBase string
	Now    func() time.Time
	// Transport is the base HTTP transport of provider calls (tests).
	Transport http.RoundTripper
	// SourceTransport is the base transport of generic HTTP sources (custom_api):
	// their URL is chosen by an admin, so production wires a transport whose
	// dialer refuses private addresses. Nil falls back to Transport.
	SourceTransport http.RoundTripper
	// OnRevoke runs when a connection stops being usable (suspend/revoke) so
	// held actions can be cancelled.
	OnRevoke func(ctx context.Context, org, connID, reason string)
	// ProviderEnabled is the v1 switch of vendor-specific integrations (internal/integrations, VENDOR_INTEGRATIONS).
	// A provider it refuses is absent from the catalog, cannot be connected, and its existing connections are kept
	// but unusable. nil = every provider enabled (the server always wires it; nil is for package tests).
	ProviderEnabled func(provider string) bool
	// AgentOffice answers the department (office) of an agent, "" for General (D3). A connection of an office serves
	// only the agents of that office: when this is nil or fails, the office cannot be told and such a connection
	// serves nobody (fail closed). Connections without an office never ask.
	AgentOffice func(ctx context.Context, org, agentID string) (string, error)
	// Connectors carries MCP requests through a company's network connector (sources with connector_id). nil: such
	// sources cannot be created and existing ones answer "connector offline".
	Connectors ConnectorRelay
}

// Service implements the connection use cases.
type Service struct {
	Config
	manifests map[string]Manifest

	tokMu  sync.Mutex
	tokens map[string]AccessToken
	force  map[string]bool // MCP OAuth connections whose access token the server rejected: renew before the next use
	locks  map[string]*sync.Mutex
	wlocks map[string]*sync.Mutex // writeLock

	emitMu   sync.Mutex
	lastEmit map[string]time.Time

	discMu sync.Mutex
	discAt map[string][]time.Time // MCP discoveries per organization (rate limit)
}

// NewService builds a Service; manifests come from the embedded providers.
func NewService(c Config) (*Service, error) {
	if c.Store == nil {
		return nil, errors.New("connections: store required")
	}
	ms, err := LoadManifests()
	if err != nil {
		return nil, err
	}
	if c.Now == nil {
		c.Now = time.Now
	}
	if c.Audit == nil {
		c.Audit = func(context.Context, string, string, string, string, string, map[string]any) {}
	}
	if c.Emit == nil {
		c.Emit = func(context.Context, string, string, map[string]any) {}
	}
	if c.AdminCount == nil {
		c.AdminCount = func(context.Context, string) int { return 1 }
	}
	if c.UIBase == "" {
		c.UIBase = "/"
	}
	if c.Providers == nil {
		c.Providers = map[string]Provider{}
	}
	return &Service{Config: c, manifests: ms, tokens: map[string]AccessToken{}, locks: map[string]*sync.Mutex{}, lastEmit: map[string]time.Time{}}, nil
}

// AdminCount returns how many humans can administer the organization.
func (s *Service) AdminCount(ctx context.Context, org string) int {
	return s.Config.AdminCount(ctx, org)
}

// ProviderEnabled reports whether a provider may be used (VENDOR_INTEGRATIONS, v1).
func (s *Service) ProviderEnabled(provider string) bool {
	return s.Config.ProviderEnabled == nil || s.Config.ProviderEnabled(provider)
}

// GeneralOffice is the id of the virtual office of the whole company (offices.GeneralID): a connection of General
// is a connection without an office.
const GeneralOffice = "general"

// NormOffice normalizes the office of a connection: "" and General are no office.
func NormOffice(id string) string {
	id = strings.TrimSpace(id)
	if id == GeneralOffice {
		return ""
	}
	return id
}

// AgentFits reports whether an agent may use a connection by its office: always for a connection without office,
// else only when the agent is one of the office's agents. It fails closed when the agent's office cannot be told.
func (s *Service) AgentFits(ctx context.Context, org string, c Connection, agentID string) bool {
	if c.OfficeID == "" {
		return true
	}
	if s.AgentOffice == nil {
		return false
	}
	off, err := s.AgentOffice(ctx, org, agentID)
	return err == nil && off == c.OfficeID
}

// officeFit is AgentFits for granting: nil when the agent may hold a grant on c, errOtherOffice when it is of another
// office, ErrOfficeUnknown when its office cannot be told (fail closed, and said as what it is).
func (s *Service) officeFit(ctx context.Context, org string, c Connection, agentID string) error {
	if c.OfficeID == "" {
		return nil
	}
	if s.AgentOffice == nil {
		return ErrOfficeUnknown
	}
	off, err := s.AgentOffice(ctx, org, agentID)
	switch {
	case err != nil:
		return fmt.Errorf("%w: %v", ErrOfficeUnknown, err)
	case off != c.OfficeID:
		return errOtherOffice
	}
	return nil
}

func validOffice(id string) error {
	if len(id) > 120 || strings.ContainsAny(id, "/\\ \t\r\n") {
		return invalid("office_id is not valid")
	}
	return nil
}

// usable refuses a connection whose provider is switched off.
func (s *Service) usable(c Connection) error {
	if !s.ProviderEnabled(c.Provider) {
		return ErrProviderDisabled
	}
	return nil
}

// Manifests returns the loaded provider manifests.
func (s *Service) Manifests() map[string]Manifest { return s.manifests }

// Manifest returns one manifest.
func (s *Service) Manifest(id string) (Manifest, bool) { m, ok := s.manifests[id]; return m, ok }

func newID() string { return "cn_" + strings.ReplaceAll(uuid.NewString(), "-", "")[:20] }

func invalid(format string, a ...any) error {
	return fmt.Errorf("%w: %s", ErrInvalid, fmt.Sprintf(format, a...))
}

// ---- catalog ----

// ProviderInfo is the public description of a provider.
type ProviderInfo struct {
	ID       string `json:"id"`
	LabelKey string `json:"label_key"`
	Phase    string `json:"phase"`
	// Available is false for providers announced but not implemented yet.
	Available bool `json:"available"`
	// Auth lists the ways to connect: "oauth2_byo_app" (bring your own OAuth
	// app, self-hosted) and/or "api_key".
	Auth            []string             `json:"auth"`
	Capabilities    []CapabilityInfo     `json:"capabilities"`
	ResourceFilters []ResourceFilterInfo `json:"resource_filters"`
	NeverOffered    []string             `json:"never_offered"`
	Limits          Limits               `json:"default_limits"`
	// LiveAvailable is false when live credentials cannot be stored (no KEK) or
	// the OAuth app is not configured: the UI then offers simulated mode only.
	LiveAvailable bool `json:"live_available"`
	// SplitReadWrite: read and write capabilities live in different connections.
	SplitReadWrite bool `json:"split_read_write"`
}

// ResourceFilterInfo describes a resource filter the UI can offer.
type ResourceFilterInfo struct {
	Key     string `json:"key"`
	Type    string `json:"type"` // list | number
	Default any    `json:"default,omitempty"`
}

// CapabilityInfo is the public part of CapabilitySpec.
type CapabilityInfo struct {
	ID             string   `json:"id"`
	Profile        string   `json:"profile"` // read | write
	Risk           string   `json:"risk"`
	SideEffects    bool     `json:"side_effects"`
	Reversibility  string   `json:"reversibility,omitempty"`
	Default        bool     `json:"default"`
	AlwaysApproval bool     `json:"always_approval"`
	HoldSeconds    int      `json:"hold_seconds,omitempty"`
	LabelKey       string   `json:"label_key"`
	Tools          []string `json:"tools"`
	// RiskClass is READ | DRAFT | WRITE | DESTRUCTIVE (riskclass.go); an MCP action is WRITE here and per tool when called.
	RiskClass string `json:"risk_class"`
}

// Catalog lists the provider catalog.
func (s *Service) Catalog() []ProviderInfo {
	var out []ProviderInfo
	for _, id := range s.sortedProviderIDs() {
		if !s.ProviderEnabled(id) {
			continue // v1: vendor-specific connectors are not offered unless VENDOR_INTEGRATIONS turns them on
		}
		m := s.manifests[id]
		pi := ProviderInfo{ID: m.ID, LabelKey: m.LabelKey, Phase: m.Phase, Available: m.Phase == "available", Capabilities: []CapabilityInfo{},
			ResourceFilters: []ResourceFilterInfo{}, Auth: []string{}, NeverOffered: m.NeverOffered, Limits: m.DefaultLimits, SplitReadWrite: true}
		for _, f := range m.ResourceFilters {
			rf := ResourceFilterInfo{Key: f, Type: "list"}
			if f == "max_age_days" {
				rf.Type = "number"
			}
			pi.ResourceFilters = append(pi.ResourceFilters, rf)
		}
		if pi.NeverOffered == nil {
			pi.NeverOffered = []string{}
		}
		for _, a := range m.Auth {
			switch a.Method {
			case "oauth2_pkce":
				pi.Auth = append(pi.Auth, "oauth2_byo_app")
				// live OAuth needs a KEK and an OAuth app (env-wide or brought per connection)
				pi.LiveAvailable = pi.LiveAvailable || (s.Vault.Enabled() && s.Providers[id] != nil)
			case "api_key":
				pi.Auth = append(pi.Auth, "api_key")
				pi.LiveAvailable = pi.LiveAvailable || s.Vault.Enabled()
			}
		}
		for _, name := range m.CapabilityNames() {
			c := m.Capabilities[name]
			ci := CapabilityInfo{ID: name, Profile: c.Class, Risk: c.Risk, SideEffects: c.SideEffects, Reversibility: c.Reversibility,
				Default: c.Default, AlwaysApproval: c.AlwaysApproval, HoldSeconds: c.HoldSecondsDefault, LabelKey: c.LabelKey, Tools: c.Tools, RiskClass: c.RiskClass()}
			if ci.Tools == nil {
				ci.Tools = []string{}
			}
			pi.Capabilities = append(pi.Capabilities, ci)
		}
		out = append(out, pi)
	}
	return out
}

func (s *Service) sortedProviderIDs() []string {
	ids := make([]string, 0, len(s.manifests))
	for id := range s.manifests {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	return ids
}

// ---- create / read ----

// CreateInput creates a connection.
type CreateInput struct {
	Provider      string
	Kind          string // oauth2 | api_key
	Label         string
	Capabilities  []string
	ResourceScope ResourceScope
	Mode          string // live (default) | simulated
	Secret        *vault.Secret
	ExpiresAt     *time.Time
	Actor         string
	// OAuthClientID / OAuthClientSecret: the owner's own OAuth app ("bring your
	// own app", self-hosted). Both or none. The secret is write-only.
	OAuthClientID     string
	OAuthClientSecret *vault.Secret
	// Source configures a generic HTTP source (custom_api only).
	Source *Source
	// Database configures a read-only database source (provider database only). The password is Secret.
	Database *Database
	// OfficeID is the department (office) the connection belongs to ("" or "general" = General). The caller checks
	// that the office exists and that the actor may manage it.
	OfficeID string
}

// SourceProvider is the provider whose connections carry a Source.
const SourceProvider = "custom_api"

// normSource validates the source of a provider: required shape for
// custom_api, refused for every other provider.
func normSource(provider string, src *Source) (*Source, error) {
	if src == nil {
		if provider == MCPProvider {
			return nil, invalid("source is required for %s connections", MCPProvider)
		}
		return nil, nil
	}
	if provider == MCPProvider {
		n, err := src.NormalizeMCP()
		if err != nil {
			return nil, err
		}
		return &n, nil
	}
	if provider != SourceProvider {
		return nil, invalid("only %s and %s connections take a source", SourceProvider, MCPProvider)
	}
	if len(src.Tools) > 0 || src.NoKey || src.ConnectorID != "" {
		return nil, invalid("tools and no_key belong to %s sources", MCPProvider)
	}
	n, err := src.Normalize()
	if err != nil {
		return nil, err
	}
	return &n, nil
}

// normDatabase validates the database configuration: required for the database provider, refused for others.
func normDatabase(provider string, d *Database) (*Database, error) {
	if provider != DatabaseProvider {
		if d != nil {
			return nil, invalid("only %s connections take a database", DatabaseProvider)
		}
		return nil, nil
	}
	if d == nil {
		return nil, invalid("database is required for %s connections", DatabaseProvider)
	}
	n, err := d.Normalize()
	if err != nil {
		return nil, err
	}
	return &n, nil
}

var secretlessKinds = map[string]bool{"oauth2": true, "api_key": true}

// Create registers a connection. Nothing is granted to any agent (D1).
func (s *Service) Create(ctx context.Context, org string, in CreateInput) (Connection, error) {
	m, ok := s.manifests[in.Provider]
	if !ok {
		return Connection{}, invalid("unknown provider %q", in.Provider)
	}
	if !s.ProviderEnabled(in.Provider) {
		return Connection{}, ErrProviderDisabled
	}
	label := strings.TrimSpace(in.Label)
	if label == "" || len(label) > 80 {
		return Connection{}, invalid("label is required (max 80 chars)")
	}
	if len(in.Capabilities) == 0 {
		in.Capabilities = defaultCaps(m)
	}
	in.Capabilities = dedupe(in.Capabilities)
	for _, c := range in.Capabilities {
		if _, ok := m.Capability(c); !ok || slices.Contains(m.NeverOffered, c) {
			return Connection{}, invalid("capability %q is not offered by %s", c, in.Provider)
		}
	}
	// Decision 1: the read connection is SEPARATE from the write connection.
	if m.ClassOf(in.Capabilities) == "mixed" {
		return Connection{}, invalid("read_write_must_be_separate: create one connection for reading and another for writing")
	}
	src, err := normSource(in.Provider, in.Source)
	if err != nil {
		return Connection{}, err
	}
	if src != nil {
		if err := s.checkConnector(ctx, org, *src); err != nil {
			return Connection{}, err
		}
	}
	dbc, err := normDatabase(in.Provider, in.Database)
	if err != nil {
		return Connection{}, err
	}
	office := NormOffice(in.OfficeID)
	if err := validOffice(office); err != nil {
		return Connection{}, err
	}
	if in.Mode == "" {
		in.Mode = ModeLive
	}
	if in.Mode != ModeLive && in.Mode != ModeSimulated {
		return Connection{}, invalid("mode must be live or simulated")
	}
	if in.Kind == "" {
		in.Kind = "oauth2"
		if _, ok := m.AuthMethodFor("oauth2_pkce"); !ok {
			in.Kind = "api_key"
		}
		if (in.Provider == MCPProvider || in.Provider == SourceProvider) && src != nil && src.Auth.Style == AuthOAuth {
			in.Kind = "oauth2"
		}
	}
	if !secretlessKinds[in.Kind] {
		return Connection{}, invalid("kind must be oauth2 or api_key")
	}
	mcpLogin := in.Provider == MCPProvider && src != nil && src.Auth.Style == AuthOAuth && in.Mode == ModeLive
	if in.Provider == MCPProvider && in.Mode == ModeLive && (in.Kind == "oauth2") != mcpLogin {
		return Connection{}, invalid("an MCP server that logs in with OAuth takes kind oauth2 and source.auth.style oauth (and the other way round)")
	}
	apiLogin := in.Provider == SourceProvider && src != nil && src.Auth.Style == AuthOAuth && in.Mode == ModeLive
	if in.Provider == SourceProvider && in.Mode == ModeLive && (in.Kind == "oauth2") != apiLogin {
		return Connection{}, invalid("an API that logs in with OAuth takes kind oauth2 and source.auth.style oauth (and the other way round)")
	}
	now := s.Now().UTC()
	c := Connection{ID: newID(), OrgID: org, Provider: in.Provider, Kind: in.Kind, Label: label, Mode: in.Mode,
		Status: StatusPending, Class: m.ClassOf(in.Capabilities), RequestedCapabilities: in.Capabilities,
		GrantedCapabilities: []string{}, ProviderScopes: []string{}, ResourceScope: in.ResourceScope, Limits: m.DefaultLimits,
		CreatedBy: in.Actor, CreatedAt: now, UpdatedAt: now, ExpiresAt: in.ExpiresAt, Source: src, Database: dbc, OfficeID: office}
	if c.Limits.OnExceed == "" {
		c.Limits.OnExceed = "deny"
	}

	switch {
	case apiLogin:
		// A custom API with an OAuth login: the addresses and the client are given by the admin (no discovery).
		if in.Secret != nil {
			return Connection{}, invalid("OAuth connections take no secret")
		}
		if err := s.apiOAuthSetup(ctx, &c, in); err != nil {
			return Connection{}, err
		}
	case mcpLogin:
		// An MCP server with an OAuth login: discovery and the client now; the admin logs in afterwards (OAuthStart).
		if in.Secret != nil {
			return Connection{}, invalid("OAuth connections take no secret")
		}
		if err := s.mcpOAuthSetup(ctx, &c, in); err != nil {
			return Connection{}, err
		}
	case in.Mode == ModeSimulated:
		// D12: simulated connections store no secret and use the fake adapter.
		c.Status, c.AccountLabel, c.GrantedCapabilities = StatusActive, "simulated@example.test", in.Capabilities
		c.ProviderScopes = []string{}
		if in.Secret != nil {
			return Connection{}, invalid("a simulated connection stores no secret")
		}
	case in.Kind == "api_key":
		am, ok := m.AuthMethodFor("api_key")
		if !ok {
			return Connection{}, invalid("%s does not support API keys", in.Provider)
		}
		if in.Provider == MCPProvider && src != nil && src.NoKey {
			// An MCP server that takes no key: nothing is stored in the vault, nothing is injected.
			if in.Secret != nil && in.Secret.Len() > 0 {
				return Connection{}, invalid("a source marked no_key takes no secret")
			}
			if err := s.Store.CreateConnection(ctx, c); err != nil { // the update below stores the active state
				return Connection{}, err
			}
			c.Status, c.GrantedCapabilities, c.AccountLabel = StatusActive, in.Capabilities, "no key"
			break
		}
		if in.Secret == nil || in.Secret.Len() == 0 {
			return Connection{}, invalid("secret is required for api_key connections")
		}
		if !s.Vault.Enabled() {
			return Connection{}, ErrNoKEK
		}
		if am.SecretRegex != "" && !regexp.MustCompile(am.SecretRegex).Match(in.Secret.Reveal()) {
			return Connection{}, invalid("secret has an unexpected format")
		}
		if err := s.Store.CreateConnection(ctx, c); err != nil {
			return Connection{}, err
		}
		if _, err := s.Vault.Put(ctx, org, c.ID, vault.KindAPIKey, *in.Secret, in.Actor, in.ExpiresAt); err != nil {
			c.Status, c.StatusReason = StatusError, "vault_error"
			_ = s.Store.UpdateConnection(ctx, c)
			return Connection{}, err
		}
		c.Status, c.GrantedCapabilities, c.AccountLabel = StatusActive, in.Capabilities, "api key"
		if dbc != nil {
			c.AccountLabel = dbc.Account() // user@host:port/db, never the password
		}
	default: // live oauth2
		if in.Secret != nil {
			return Connection{}, invalid("OAuth connections take no secret")
		}
		if !s.Vault.Enabled() {
			return Connection{}, ErrNoKEK
		}
		if (in.OAuthClientID != "") != (in.OAuthClientSecret != nil && in.OAuthClientSecret.Len() > 0) {
			return Connection{}, invalid("oauth_client_id and oauth_client_secret must be provided together")
		}
		if in.OAuthClientID != "" {
			if len(in.OAuthClientID) > 300 {
				return Connection{}, invalid("oauth_client_id is too long")
			}
			enc, err := s.Vault.Seal(ctx, org, "oauthapp:"+c.ID, in.OAuthClientSecret.Reveal())
			if err != nil {
				return Connection{}, err
			}
			c.OAuthClientID, c.OAuthClientSecretEnc = in.OAuthClientID, enc
			s.Suspects.Add(string(in.OAuthClientSecret.Reveal()))
		}
	}
	if in.Kind != "api_key" || in.Mode == ModeSimulated {
		if err := s.Store.CreateConnection(ctx, c); err != nil {
			return Connection{}, err
		}
	} else if err := s.Store.UpdateConnection(ctx, c); err != nil {
		return Connection{}, err
	}
	s.Audit(ctx, org, in.Actor, "connection.created", "connection", c.ID,
		map[string]any{"provider": c.Provider, "mode": c.Mode, "kind": c.Kind, "capabilities": c.RequestedCapabilities, "office_id": c.OfficeID})
	s.Emit(ctx, org, "connection.created", map[string]any{"connection": s.brief(c)})
	return s.view(ctx, c), nil
}

func defaultCaps(m Manifest) []string {
	var out []string
	for _, n := range m.CapabilityNames() {
		if m.Capabilities[n].Default {
			out = append(out, n)
		}
	}
	return out
}

func dedupe(in []string) []string {
	seen := map[string]bool{}
	var out []string
	for _, s := range in {
		s = strings.TrimSpace(s)
		if s != "" && !seen[s] {
			seen[s] = true
			out = append(out, s)
		}
	}
	return out
}

func (s *Service) brief(c Connection) map[string]any {
	return map[string]any{"id": c.ID, "provider": c.Provider, "label": c.Label, "status": c.Status,
		"granted_capabilities": c.GrantedCapabilities, "office_id": NormOffice(c.OfficeID)}
}

// view decorates a connection for API responses (credential metadata, grants).
func (s *Service) view(ctx context.Context, c Connection) Connection {
	if c.GrantedCapabilities == nil {
		c.GrantedCapabilities = []string{}
	}
	if c.RequestedCapabilities == nil {
		c.RequestedCapabilities = []string{}
	}
	if c.ProviderScopes == nil {
		c.ProviderScopes = []string{}
	}
	if meta, err := s.Vault.Meta(ctx, c.OrgID, c.ID); err == nil {
		if meta.Kind == vault.KindOAuthRefresh || c.Provider == DatabaseProvider || IsWarehouse(c.Provider) {
			meta.Hint = "" // never reveal even a fragment of an OAuth token or a database password
		}
		c.Credential = &meta
	}
	c.ProviderDisabled = !s.ProviderEnabled(c.Provider)
	if gs, err := s.Store.ListGrantsByConnection(ctx, c.OrgID, c.ID); err == nil {
		for _, g := range gs {
			if g.Status == GrantActive || g.Status == GrantPendingApproval {
				c.GrantsCount++
			}
		}
	}
	return c
}

// Get returns one connection.
func (s *Service) Get(ctx context.Context, org, id string) (Connection, error) {
	c, err := s.Store.GetConnection(ctx, org, id)
	if err != nil {
		return Connection{}, err
	}
	return s.view(ctx, c), nil
}

// List returns connections (metadata only).
func (s *Service) List(ctx context.Context, org, provider, status string) ([]Connection, error) {
	cs, err := s.Store.ListConnections(ctx, org, provider, status)
	if err != nil {
		return nil, err
	}
	for i := range cs {
		cs[i] = s.view(ctx, cs[i])
	}
	if cs == nil {
		cs = []Connection{}
	}
	return cs, nil
}

// PatchInput changes mutable fields (nil = unchanged).
type PatchInput struct {
	Label         *string
	Limits        *Limits
	ResourceScope *ResourceScope
	ReadOnly      *bool
	// Source replaces the whole source configuration (custom_api only).
	Source *Source
	// Database replaces the database configuration (database only; the password is rotated apart).
	Database *Database
	// OfficeID moves the connection to a department (office); "" or "general" = General. The caller checks the
	// office and the actor's rights; grants of agents of other offices stay but no longer serve (AgentFits).
	OfficeID *string
	// Secret, optional, replaces the stored secret of a live api_key connection in the same change (write-only).
	Secret *vault.Secret
	// SecretToMove: changing where the credential goes (a source's base URL; a database's host, port or user) needs
	// Secret in the same call. The API sets it for whoever is not an admin, so the secret an admin stored is never
	// sent to a server somebody else chose.
	SecretToMove bool
	Actor        string
}

// credentialTarget is where a connection's stored secret is sent: a source's base URL, a database's host, port, user
// and TLS mode (sslmode decides whether the password travels encrypted and to a verified server) ("" for every other
// provider).
func credentialTarget(c Connection) string {
	switch {
	case c.Source != nil && c.Source.ConnectorID != "":
		return c.Source.BaseURL + "|connector:" + c.Source.ConnectorID
	case c.Source != nil:
		return c.Source.BaseURL
	case c.Database != nil:
		return fmt.Sprintf("%s|%d|%s|%s", strings.ToLower(c.Database.Host), c.Database.Port, c.Database.User, c.Database.SSLMode)
	}
	return ""
}

// Patch updates label, limits, resource scope and the read-only switch.
func (s *Service) Patch(ctx context.Context, org, id string, in PatchInput) (Connection, error) {
	defer s.writeLock(id)()
	c, err := s.Store.GetConnection(ctx, org, id)
	if err != nil {
		return Connection{}, err
	}
	if c.Status == StatusRevoked {
		return Connection{}, fmt.Errorf("%w: connection is revoked", ErrConflict)
	}
	target := credentialTarget(c)
	hasSecret := in.Secret != nil && in.Secret.Len() > 0
	stored := c.Kind == "api_key" && c.Mode == ModeLive && !(c.Source != nil && c.Source.NoKey) // a simulated or keyless connection keeps no secret
	if hasSecret {
		if err := s.usable(c); err != nil {
			return Connection{}, err
		}
		if !stored {
			return Connection{}, invalid("only live api_key connections take a secret")
		}
		if am, _ := s.manifests[c.Provider].AuthMethodFor("api_key"); am.SecretRegex != "" && !regexp.MustCompile(am.SecretRegex).Match(in.Secret.Reveal()) {
			return Connection{}, invalid("secret has an unexpected format")
		}
	}
	if in.Label != nil {
		l := strings.TrimSpace(*in.Label)
		if l == "" || len(l) > 80 {
			return Connection{}, invalid("label is required (max 80 chars)")
		}
		c.Label = l
	}
	if in.Limits != nil {
		if err := validateLimits(*in.Limits); err != nil {
			return Connection{}, err
		}
		c.Limits = *in.Limits
	}
	if in.ResourceScope != nil {
		c.ResourceScope = *in.ResourceScope
	}
	if in.ReadOnly != nil {
		c.ReadOnly = *in.ReadOnly
	}
	if in.Source != nil {
		src, err := normSource(c.Provider, in.Source)
		if err != nil {
			return Connection{}, err
		}
		if err := s.checkConnector(ctx, org, *src); err != nil {
			return Connection{}, err
		}
		if c.IsMCPOAuth() {
			// the login belongs to the server it was made for: the address, the way of logging in and what was
			// discovered stay; to point elsewhere, connect a new server
			if src.BaseURL != c.Source.BaseURL || src.Auth.Style != AuthOAuth {
				return Connection{}, invalid("an MCP server with an OAuth login keeps its address and login: connect a new one instead")
			}
			keep := *c.Source.OAuth
			keep.CredMode = c.Source.OAuth.CredMode // changed only through SetCredMode
			src.OAuth = &keep
		} else if src.Auth.Style == AuthOAuth {
			return Connection{}, invalid("an existing connection cannot switch to an OAuth login: connect it again")
		}
		if c.Provider == MCPProvider && c.Source != nil {
			// fingerprints and the changed flag are the server's: a patch never writes them
			for i, t := range src.Tools {
				old, _ := c.Source.Tool(t.Name)
				src.Tools[i].Hash, src.Tools[i].Changed = old.Hash, old.Changed
			}
		}
		c.Source = src
	}
	if in.Database != nil {
		dbc, err := normDatabase(c.Provider, in.Database)
		if err != nil {
			return Connection{}, err
		}
		c.Database = dbc
		if c.Mode == ModeLive {
			c.AccountLabel = dbc.Account()
		}
	}
	officeBefore := c.OfficeID
	if in.OfficeID != nil {
		office := NormOffice(*in.OfficeID)
		if err := validOffice(office); err != nil {
			return Connection{}, err
		}
		c.OfficeID = office
	}
	moved := credentialTarget(c) != target
	if moved && stored && in.SecretToMove && !hasSecret {
		return Connection{}, invalid("%s: changing where this connection sends its secret needs the secret again", CodeCredentialRequired)
	}
	if hasSecret {
		// the new secret is stored before the connection points elsewhere: the old one never follows it
		if _, err := s.Vault.Put(ctx, org, id, vault.KindAPIKey, *in.Secret, in.Actor, c.ExpiresAt); err != nil {
			return Connection{}, err
		}
		s.purgeToken(id)
		if c.Status == StatusExpired || c.Status == StatusError { // a new secret revives it, like RotateCredential
			c.Status, c.StatusReason = StatusActive, ""
		}
	}
	c.UpdatedAt = s.Now().UTC()
	if err := s.Store.UpdateConnection(ctx, c); err != nil {
		if hasSecret { // the vault already holds the new secret: that change is on the record even if the rest failed
			s.Audit(ctx, org, in.Actor, "connection.secret_replaced", "connection", id, map[string]any{"saved": false, "target_changed": moved})
		}
		return Connection{}, err
	}
	details := map[string]any{"read_only": c.ReadOnly, "source_changed": in.Source != nil, "database_changed": in.Database != nil,
		"target_changed": moved, "secret_replaced": hasSecret}
	if c.OfficeID != officeBefore {
		details["office_before"], details["office_id"] = officeBefore, c.OfficeID
	}
	s.Audit(ctx, org, in.Actor, "connection.updated", "connection", id, details)
	s.Emit(ctx, org, "connection.updated", map[string]any{"connection": s.brief(c)})
	return s.view(ctx, c), nil
}

func validateLimits(l Limits) error {
	if l.PerMinute < 0 || l.PerHour < 0 || l.PerDay < 0 || l.WritePerDay < 0 || l.MaxItemsPerCall < 0 || l.MaxBytesPerDay < 0 || l.MonthlyBudgetUSD < 0 {
		return invalid("limits cannot be negative")
	}
	if l.OnExceed != "" && l.OnExceed != "deny" {
		return invalid("on_exceed must be deny")
	}
	return nil
}

// PutLimits replaces the limits of a connection.
func (s *Service) PutLimits(ctx context.Context, org, id string, l Limits, actor string) (Connection, error) {
	return s.Patch(ctx, org, id, PatchInput{Limits: &l, Actor: actor})
}

// ---- OAuth ----

const stateTTL = 10 * time.Minute

func randB64(n int) string {
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return base64.RawURLEncoding.EncodeToString(b)
}

func hashState(s string) string {
	h := sha256.Sum256([]byte(s))
	return hex.EncodeToString(h[:])
}

// appFor returns the OAuth app of a connection: its own (bring your own app)
// or the deployment-wide one. The client secret never leaves this package.
func (s *Service) appFor(ctx context.Context, c Connection) OAuthApp {
	if c.OAuthClientID != "" && len(c.OAuthClientSecretEnc) > 0 {
		plain, err := s.Vault.Unseal(ctx, c.OrgID, "oauthapp:"+c.ID, c.OAuthClientSecretEnc)
		if err != nil {
			return OAuthApp{} // unreadable: treated as "not configured" (fails closed)
		}
		s.Suspects.Add(string(plain))
		redirect := s.RedirectURL
		if redirect == "" {
			redirect = s.Apps[c.Provider].RedirectURL
		}
		return OAuthApp{ClientID: c.OAuthClientID, ClientSecret: string(plain), RedirectURL: redirect}
	}
	return s.Apps[c.Provider]
}

// OAuthStart begins authorization: single-use state + PKCE; the verifier is
// sealed with the vault. Returns the provider consent URL.
func (s *Service) OAuthStart(ctx context.Context, org, id, userID string) (string, time.Time, error) {
	c, err := s.Store.GetConnection(ctx, org, id)
	if err != nil {
		return "", time.Time{}, err
	}
	if err := s.usable(c); err != nil {
		return "", time.Time{}, err
	}
	if c.Mode != ModeLive || c.Kind != "oauth2" {
		return "", time.Time{}, invalid("connection does not use OAuth")
	}
	// an MCP login that failed (error) can be tried again: nothing else would ever fix it
	if c.Status != StatusPending && c.Status != StatusNeedsReauth && c.Status != StatusActive && !(c.Status == StatusError && c.IsMCPOAuth()) {
		return "", time.Time{}, fmt.Errorf("%w: connection is %s", ErrConflict, c.Status)
	}
	if c.IsMCPOAuth() {
		return s.mcpOAuthStart(ctx, c, userID)
	}
	p, ok := s.Providers[c.Provider]
	app := s.appFor(ctx, c)
	if !ok || !app.Configured() {
		return "", time.Time{}, ErrOAuthUnavailable
	}
	m := p.Manifest()
	am, _ := m.AuthMethodFor("oauth2_pkce")
	state, verifier := randB64(32), randB64(48)
	sum := sha256.Sum256([]byte(verifier))
	enc, err := s.Vault.Seal(ctx, org, "pkce:"+hashState(state), []byte(verifier))
	if err != nil {
		return "", time.Time{}, err
	}
	exp := s.Now().UTC().Add(stateTTL)
	if err := s.Store.PutOAuthState(ctx, OAuthState{StateHash: hashState(state), OrgID: org, ConnectionID: id, UserID: userID,
		VerifierEnc: enc, RedirectURI: app.RedirectURL, Capabilities: c.RequestedCapabilities, ExpiresAt: exp}); err != nil {
		return "", time.Time{}, err
	}
	url, err := p.AuthStart(AuthStartIn{App: app, State: state, Challenge: base64.RawURLEncoding.EncodeToString(sum[:]),
		Scopes: m.ScopesFor(c.RequestedCapabilities, am)})
	return url, exp, err
}

// OAuthCallback completes the flow. It returns the UI path to redirect to.
// Provider error text is never forwarded; only stable codes.
func (s *Service) OAuthCallback(ctx context.Context, code, state, providerErr string) (string, error) {
	st, err := s.Store.ConsumeOAuthState(ctx, hashState(state), s.Now().UTC())
	if err != nil {
		return "", invalid("invalid_state")
	}
	if st.Personal { // a person connecting their own account: nothing of the company's login changes
		return s.PersonalFinish(ctx, st, code, providerErr), nil
	}
	c, err := s.Store.GetConnection(ctx, st.OrgID, st.ConnectionID)
	if err != nil {
		return "", err
	}
	fail := func(reason string) (string, error) {
		c.Status, c.StatusReason, c.LastErrorCode, c.UpdatedAt = StatusError, reason, reason, s.Now().UTC()
		if prevActive := c.GrantedCapabilities != nil && len(c.GrantedCapabilities) > 0 && c.AccountRef != ""; prevActive {
			c.Status = StatusNeedsReauth
		}
		_ = s.Store.UpdateConnection(ctx, c)
		s.Audit(ctx, c.OrgID, st.UserID, "connection.error", "connection", c.ID, map[string]any{"reason": reason})
		s.Emit(ctx, c.OrgID, "connection.status_changed", map[string]any{"connection_id": c.ID, "office_id": NormOffice(c.OfficeID), "to": c.Status, "reason": reason})
		return s.uiPath(c.ID, "error="+reason), nil
	}
	if providerErr != "" || code == "" {
		return fail("consent_denied")
	}
	if s.usable(c) != nil {
		return fail(CodeProviderDisabled)
	}
	if c.IsMCPOAuth() {
		return s.mcpOAuthFinish(ctx, c, st, code, fail)
	}
	p, ok := s.Providers[c.Provider]
	app := s.appFor(ctx, c)
	if !ok || !app.Configured() {
		return fail("oauth_unavailable")
	}
	verifier, err := s.Vault.Unseal(ctx, st.OrgID, "pkce:"+st.StateHash, st.VerifierEnc)
	if err != nil {
		return fail("state_corrupt")
	}
	bundle, ident, err := p.AuthFinish(ctx, AuthFinishIn{App: app, Code: code, Verifier: string(verifier)})
	if err != nil {
		return fail(Classify(err).Code)
	}
	m := p.Manifest()
	am, _ := m.AuthMethodFor("oauth2_pkce")
	allowed := m.ScopesFor(c.RequestedCapabilities, am)
	allowedNorm := make([]string, len(allowed))
	for i, a := range allowed {
		allowedNorm[i] = NormalizeScope(a)
	}
	for _, sc := range bundle.Scopes {
		if !slices.Contains(allowedNorm, NormalizeScope(sc)) {
			// The token is broader than requested (would break read/write
			// separation): refuse it and close it at the provider.
			_ = p.Revoke(ctx, app, firstNonEmpty(bundle.RefreshToken, bundle.Access.Value))
			return fail("scope_overreach")
		}
	}
	ref := hashState("acct:" + ident.Ref)
	if c.AccountRef != "" && c.AccountRef != ref {
		_ = p.Revoke(ctx, app, firstNonEmpty(bundle.RefreshToken, bundle.Access.Value))
		return fail("account_mismatch")
	}
	if bundle.RefreshToken == "" {
		return fail("no_refresh_token")
	}
	if _, err := s.Vault.Put(ctx, c.OrgID, c.ID, vault.KindOAuthRefresh, vault.SecretFromString(bundle.RefreshToken), st.UserID, nil); err != nil {
		return fail("vault_error")
	}
	if bundle.Access.Value != "" {
		s.setToken(c.ID, bundle.Access)
	}
	c.AccountLabel, c.AccountRef = ident.Email, ref
	c.ProviderScopes = bundle.Scopes
	c.GrantedCapabilities = m.CapabilitiesGrantedBy(c.RequestedCapabilities, bundle.Scopes)
	c.Status, c.StatusReason, c.LastErrorCode, c.UpdatedAt = StatusActive, "", "", s.Now().UTC()
	if err := s.Store.UpdateConnection(ctx, c); err != nil {
		return "", err
	}
	s.Audit(ctx, c.OrgID, st.UserID, "connection.connected", "connection", c.ID,
		map[string]any{"granted_capabilities": c.GrantedCapabilities, "account_label": c.AccountLabel})
	s.Emit(ctx, c.OrgID, "connection.status_changed", map[string]any{"connection_id": c.ID, "office_id": NormOffice(c.OfficeID), "from": "pending", "to": StatusActive, "reason": ""})
	_, _ = s.Test(ctx, c.OrgID, c.ID, st.UserID)
	return s.uiPath(c.ID, "connected=1"), nil
}

func firstNonEmpty(a, b string) string {
	if a != "" {
		return a
	}
	return b
}

func (s *Service) uiPath(id, q string) string {
	// The UI has no /connections/{id} page: connections live under Settings.
	return strings.TrimRight(s.UIBase, "/") + "/settings?s=connections&connection=" + id + "&" + q
}

// AddCapabilities requests more capabilities (incremental consent). The
// connection class cannot change: a read connection cannot gain write.
func (s *Service) AddCapabilities(ctx context.Context, org, id string, add []string, actor string) (Connection, error) {
	c, err := s.Store.GetConnection(ctx, org, id)
	if err != nil {
		return Connection{}, err
	}
	if err := s.usable(c); err != nil {
		return Connection{}, err
	}
	m := s.manifests[c.Provider]
	next := dedupe(append(append([]string{}, c.RequestedCapabilities...), add...))
	for _, a := range add {
		if _, ok := m.Capability(a); !ok || slices.Contains(m.NeverOffered, a) {
			return Connection{}, invalid("capability %q is not offered", a)
		}
	}
	if m.ClassOf(next) == "mixed" {
		return Connection{}, invalid("read_write_must_be_separate: use a separate connection")
	}
	c.RequestedCapabilities, c.UpdatedAt = next, s.Now().UTC()
	if c.Mode == ModeSimulated {
		c.GrantedCapabilities = next
	}
	if err := s.Store.UpdateConnection(ctx, c); err != nil {
		return Connection{}, err
	}
	s.Audit(ctx, org, actor, "connection.scope_upgraded", "connection", id, map[string]any{"added": add})
	return s.view(ctx, c), nil
}

// ---- tokens / handle ----

func (s *Service) setToken(connID string, t AccessToken) {
	s.tokMu.Lock()
	s.tokens[connID] = t
	s.tokMu.Unlock()
	s.Suspects.Add(t.Value)
}

func (s *Service) purgeToken(connID string) {
	s.tokMu.Lock()
	delete(s.tokens, connID)
	s.tokMu.Unlock()
}

// writeLock serializes the read-modify-write of one connection inside this process (the test result, the lifecycle
// and the edits), so a slow writer never stores a copy older than another writer's. It returns the unlock.
func (s *Service) writeLock(connID string) func() {
	s.tokMu.Lock()
	if s.wlocks == nil {
		s.wlocks = map[string]*sync.Mutex{}
	}
	l, ok := s.wlocks[connID]
	if !ok {
		l = &sync.Mutex{}
		s.wlocks[connID] = l
	}
	s.tokMu.Unlock()
	l.Lock()
	return l.Unlock
}

func (s *Service) lockFor(connID string) *sync.Mutex {
	s.tokMu.Lock()
	defer s.tokMu.Unlock()
	l, ok := s.locks[connID]
	if !ok {
		l = &sync.Mutex{}
		s.locks[connID] = l
	}
	return l
}

// accessToken returns a valid access token, refreshing it (one refresh at a
// time per connection) through the vault.
func (s *Service) accessToken(ctx context.Context, c Connection) (string, error) {
	l := s.lockFor(c.ID)
	l.Lock()
	defer l.Unlock()
	if c.IsMCPOAuth() { // keeps its own cache: a token the server rejected is renewed before it expires
		if tok, use, err := s.credentialFor(ctx, c); err != nil {
			return "", err
		} else if use {
			return tok, nil
		}
		return s.mcpAccessToken(ctx, c)
	}
	s.tokMu.Lock()
	t, ok := s.tokens[c.ID]
	s.tokMu.Unlock()
	if ok && t.Expiry.After(s.Now().Add(60*time.Second)) {
		return t.Value, nil
	}
	p, ok := s.Providers[c.Provider]
	if !ok {
		return "", &ProviderError{Code: CodeProviderError}
	}
	var out AccessToken
	err := s.Vault.Use(ctx, c.OrgID, c.ID, func(sec vault.Secret) error {
		var rerr error
		out, rerr = p.Refresh(ctx, s.appFor(ctx, c), string(sec.Reveal()))
		return rerr
	})
	if err != nil {
		if errors.Is(err, vault.ErrNoKEK) || errors.Is(err, vault.ErrDestroyed) || errors.Is(err, vault.ErrNotFound) {
			return "", &ProviderError{Code: CodeConnectionUnavailable}
		}
		return "", err
	}
	s.setToken(c.ID, out)
	return out.Value, nil
}

// authTransport injects the Authorization header inside the gateway and
// scrubs everything else: callers (provider adapters) never see the token and
// transport errors never carry URLs or headers.
type authTransport struct {
	base  http.RoundTripper
	token func(ctx context.Context) (string, error)
	// auth says where the token goes (zero value: Authorization: Bearer).
	auth SourceAuth
	// on401, when set, is called once when the server rejects the token: it makes token() renew it, and the request
	// is repeated once with the new one (an OAuth access token that expired or was revoked early).
	on401 func()
}

// fail classifies a transport error without leaking addresses or headers.
func (t authTransport) fail(err error) error {
	if errors.Is(err, context.Canceled) || errors.Is(err, context.DeadlineExceeded) {
		return err
	}
	var pe *ProviderError
	if errors.As(err, &pe) {
		return &ProviderError{Code: pe.Code} // a classified dial refusal (address_not_allowed); never the address
	}
	return &ProviderError{Code: CodeProviderError}
}

func (t authTransport) RoundTrip(r *http.Request) (*http.Response, error) {
	tok, err := t.token(r.Context())
	if err != nil {
		return nil, err
	}
	r2 := r.Clone(r.Context())
	tracectx.Inject(r2) // W3C traceparent of the request the call serves (audit record of the execution)
	switch {
	case tok == "": // a source without a key (MCP, no_key): there is nothing to inject
	case t.auth.Style == AuthHeader:
		r2.Header.Set(t.auth.Name, tok)
	case t.auth.Style == AuthQuery:
		q := r2.URL.Query()
		q.Set(t.auth.Name, tok)
		r2.URL.RawQuery = q.Encode()
	default:
		r2.Header.Set("Authorization", "Bearer "+tok)
	}
	base := t.base
	if base == nil {
		base = http.DefaultTransport
	}
	resp, err := base.RoundTrip(r2)
	if err != nil {
		return nil, t.fail(err)
	}
	if resp.StatusCode == http.StatusUnauthorized && t.on401 != nil && tok != "" && (r.Body == nil || r.Body == http.NoBody || r.GetBody != nil) {
		t.on401()
		tok2, terr := t.token(r.Context())
		if terr != nil {
			_ = resp.Body.Close()
			return nil, terr // the login is gone: the caller sees reauth_required
		}
		if tok2 != "" && tok2 != tok {
			r3 := r.Clone(r.Context())
			if r.GetBody != nil {
				b, berr := r.GetBody()
				if berr != nil {
					return resp, nil
				}
				r3.Body = b
			}
			r3.Header.Set("Authorization", "Bearer "+tok2)
			tracectx.Inject(r3)
			_ = resp.Body.Close()
			resp2, err := base.RoundTrip(r3)
			if err != nil {
				return nil, t.fail(err)
			}
			return resp2, nil
		}
	}
	return resp, nil
}

// Handle builds the provider handle of a connection.
func (s *Service) Handle(c Connection) Handle {
	h := Handle{Org: c.OrgID, ConnectionID: c.ID, Mode: c.Mode, ResourceScope: c.ResourceScope, Source: c.Source, Database: c.Database}
	if c.Mode == ModeLive && (c.Database != nil || IsWarehouse(c.Provider)) {
		// A database source logs in with its password: lent by the vault for the duration of one call, and
		// registered as a suspect so that no output (error, row, log) can ever carry it.
		org, id := c.OrgID, c.ID
		h.Secret = func(ctx context.Context, fn func([]byte) error) error {
			err := s.Vault.Use(ctx, org, id, func(sec vault.Secret) error {
				s.Suspects.Add(string(sec.Reveal()))
				return fn(sec.Reveal())
			})
			if errors.Is(err, vault.ErrNoKEK) || errors.Is(err, vault.ErrDestroyed) || errors.Is(err, vault.ErrNotFound) {
				return &ProviderError{Code: CodeConnectionUnavailable}
			}
			return err
		}
		return h
	}
	if c.Mode == ModeLive {
		token := func(ctx context.Context) (string, error) { return s.accessToken(ctx, c) }
		if c.Source != nil && c.Source.NoKey {
			token = func(context.Context) (string, error) { return "", nil } // keyless MCP server: nothing is injected
		}
		auth := SourceAuth{}
		if c.Source != nil {
			auth = c.Source.Auth
		}
		if c.Source != nil && c.Source.ConnectorID != "" {
			h.HTTP = s.clientVia(s.sourceBase(c.OrgID, *c.Source), auth, token)
		} else {
			h.HTTP = s.clientFor(c.Source != nil, auth, token)
		}
		if c.IsMCPOAuth() {
			id := c.ID
			h.HTTP.Transport = authTransport{base: s.directBase(), auth: auth, token: token, on401: func() { s.mcpForceRefresh(id) }}
		}
	}
	return h
}

// sourceClient is the HTTP client of a generic source: the network guard transport, the key injected by the
// transport (never visible to the caller) and no redirects (a key must never follow a 3xx to another host).
func (s *Service) sourceClient(auth SourceAuth, token func(ctx context.Context) (string, error)) *http.Client {
	return s.clientFor(true, auth, token)
}

// directBase is the base transport of direct (non-connector) generic sources (the network guard in production).
func (s *Service) directBase() http.RoundTripper {
	if s.SourceTransport != nil {
		return s.SourceTransport
	}
	return s.Transport
}

func (s *Service) clientFor(isSource bool, auth SourceAuth, token func(ctx context.Context) (string, error)) *http.Client {
	base := s.Transport
	if isSource && s.SourceTransport != nil {
		base = s.SourceTransport
	}
	return s.clientVia(base, auth, token)
}

// clientVia is the HTTP client over base: key injected by the transport, no redirects, 20 s.
func (s *Service) clientVia(base http.RoundTripper, auth SourceAuth, token func(ctx context.Context) (string, error)) *http.Client {
	return &http.Client{Timeout: 20 * time.Second, Transport: authTransport{base: base, auth: auth, token: token},
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
}

// Executor returns the tool executor of a connection.
func (s *Service) Executor(c Connection) (Executor, error) {
	if err := s.usable(c); err != nil {
		return nil, err
	}
	p, ok := s.Providers[c.Provider]
	if !ok {
		return nil, ErrUnknownProvider
	}
	return p.Open(s.Handle(c)), nil
}

// ---- test / lifecycle ----

// Test runs the provider's no-side-effect check and records the result.
func (s *Service) Test(ctx context.Context, org, id, actor string) (TestResult, error) {
	c, err := s.Store.GetConnection(ctx, org, id)
	if err != nil {
		return TestResult{}, err
	}
	if err := s.usable(c); err != nil {
		return TestResult{}, err
	}
	res := TestResult{OK: true, Account: c.AccountLabel}
	now := s.Now().UTC()
	_, hasAdapter := s.Providers[c.Provider]
	if c.Mode == ModeLive && (c.Kind == "oauth2" || (c.Kind == "api_key" && hasAdapter)) {
		p, ok := s.Providers[c.Provider]
		if !ok {
			return TestResult{}, ErrUnknownProvider
		}
		start := time.Now()
		res = p.Test(WithCaller(ctx, actor), s.Handle(c))
		res.LatencyMS = int(time.Since(start).Milliseconds())
	}
	// The provider call takes a while: what changed meanwhile (a suspension, a revocation, an edit) is kept. Only the
	// result of the test is written, on the connection as it is now, and no other change of it slips in between.
	unlock := s.writeLock(id)
	defer unlock()
	if c, err = s.Store.GetConnection(ctx, org, id); err != nil {
		return res, err
	}
	c.LastTestedAt = &now
	c.LastTestStatus = "ok"
	if res.OK {
		c.LastErrorCode = "" // a healthy test clears the stale code of an earlier failure
	}
	if !res.OK {
		c.LastTestStatus, c.LastErrorCode = "failed", res.Code
		if res.Code == CodeReauthRequired && c.Status == StatusActive {
			c.Status, c.StatusReason = StatusNeedsReauth, CodeReauthRequired
			s.purgeToken(c.ID)
			s.Emit(ctx, org, "connection.status_changed", map[string]any{"connection_id": id, "office_id": NormOffice(c.OfficeID), "from": StatusActive, "to": StatusNeedsReauth, "reason": CodeReauthRequired})
		}
	}
	c.UpdatedAt = now
	if err := s.Store.UpdateConnection(ctx, c); err != nil {
		return res, err
	}
	s.Audit(ctx, org, actor, "connection.tested", "connection", id, map[string]any{"ok": res.OK, "code": res.Code})
	s.Emit(ctx, org, "connection.tested", map[string]any{"connection_id": id, "office_id": NormOffice(c.OfficeID), "status": c.LastTestStatus, "latency_ms": res.LatencyMS})
	return res, nil
}

// MarkNeedsReauth is called by the gateway when the provider rejects the token.
func (s *Service) MarkNeedsReauth(ctx context.Context, org, id string) {
	defer s.writeLock(id)()
	s.markNeedsReauthLocked(ctx, org, id)
}

// markNeedsReauthLocked is MarkNeedsReauth for a caller that already holds the connection's write lock.
func (s *Service) markNeedsReauthLocked(ctx context.Context, org, id string) {
	c, err := s.Store.GetConnection(ctx, org, id)
	if err != nil || c.Status != StatusActive || CredModeOf(c) == CredPersonRequired {
		return // with personal accounts only, one person without a login is not a connection that needs the admin
	}
	c.Status, c.StatusReason, c.LastErrorCode, c.UpdatedAt = StatusNeedsReauth, CodeReauthRequired, CodeReauthRequired, s.Now().UTC()
	_ = s.Store.UpdateConnection(ctx, c)
	s.purgeToken(id)
	s.Emit(ctx, org, "connection.status_changed", map[string]any{"connection_id": id, "office_id": NormOffice(c.OfficeID), "from": StatusActive, "to": StatusNeedsReauth, "reason": CodeReauthRequired})
}

// Suspend blocks new uses at once (reversible; the secret is kept).
func (s *Service) Suspend(ctx context.Context, org, id, actor, reason string) (Connection, error) {
	defer s.writeLock(id)()
	c, err := s.Store.GetConnection(ctx, org, id)
	if err != nil {
		return Connection{}, err
	}
	if c.Status == StatusRevoked {
		return Connection{}, fmt.Errorf("%w: connection is revoked", ErrConflict)
	}
	if c.Status != StatusSuspended {
		from := c.Status
		c.Status, c.StatusReason, c.UpdatedAt = StatusSuspended, firstNonEmpty(reason, "manual"), s.Now().UTC()
		if err := s.Store.UpdateConnection(ctx, c); err != nil {
			return Connection{}, err
		}
		s.purgeToken(id)
		if s.OnRevoke != nil {
			s.OnRevoke(ctx, org, id, "suspended")
		}
		s.Audit(ctx, org, actor, "connection.suspended", "connection", id, map[string]any{"reason": c.StatusReason})
		s.Emit(ctx, org, "connection.status_changed", map[string]any{"connection_id": id, "office_id": NormOffice(c.OfficeID), "from": from, "to": StatusSuspended, "reason": c.StatusReason})
	}
	return s.view(ctx, c), nil
}

// Resume re-enables a suspended connection. The caller enforces who may
// resume after a kill switch (owner).
func (s *Service) Resume(ctx context.Context, org, id, actor string) (Connection, error) {
	defer s.writeLock(id)()
	c, err := s.Store.GetConnection(ctx, org, id)
	if err != nil {
		return Connection{}, err
	}
	if c.Status != StatusSuspended {
		return Connection{}, fmt.Errorf("%w: connection is %s, not suspended", ErrConflict, c.Status)
	}
	if err := s.usable(c); err != nil {
		return Connection{}, err
	}
	c.Status, c.StatusReason, c.UpdatedAt = StatusActive, "", s.Now().UTC()
	if err := s.Store.UpdateConnection(ctx, c); err != nil {
		return Connection{}, err
	}
	s.Audit(ctx, org, actor, "connection.resumed", "connection", id, nil)
	s.Emit(ctx, org, "connection.status_changed", map[string]any{"connection_id": id, "office_id": NormOffice(c.OfficeID), "from": StatusSuspended, "to": StatusActive, "reason": ""})
	return s.view(ctx, c), nil
}

// Revoke is the red button (integrations-credentials.md 6.4): suspend, cancel
// held sends, revoke at the provider, crypto-shred, revoke grants. If the
// provider call fails the ciphertext is kept so SweepRevocations can retry.
func (s *Service) Revoke(ctx context.Context, org, id, confirmName, actor string) (Connection, error) {
	defer s.writeLock(id)()
	c, err := s.Store.GetConnection(ctx, org, id)
	if err != nil {
		return Connection{}, err
	}
	if strings.TrimSpace(confirmName) != c.Label {
		return Connection{}, invalid("confirm_name must equal the connection label")
	}
	if c.Status == StatusRevoked {
		return s.view(ctx, c), nil // idempotent
	}
	from := c.Status
	c.Status, c.StatusReason = StatusSuspended, "revoking"
	_ = s.Store.UpdateConnection(ctx, c)
	s.purgeToken(id)
	if s.OnRevoke != nil {
		s.OnRevoke(ctx, org, id, "revoked")
	}
	s.revokeConnectionTokens(ctx, c) // the people's own logins of this connection end with it
	pending := !s.revokeAtProvider(ctx, c)
	now := s.Now().UTC()
	if !pending {
		_ = s.Vault.Destroy(ctx, org, id)
	}
	n, _ := s.Store.RevokeGrants(ctx, org, id, actor, now)
	c.Status, c.StatusReason, c.RevokedAt, c.RevokedBy, c.UpdatedAt = StatusRevoked, "user_revoked", &now, actor, now
	c.PendingProviderRevocation = pending
	if err := s.Store.UpdateConnection(ctx, c); err != nil {
		return Connection{}, err
	}
	s.Audit(ctx, org, actor, "connection.revoked", "connection", id, map[string]any{"grants_revoked": n, "pending_provider_revocation": pending})
	s.Emit(ctx, org, "connection.status_changed", map[string]any{"connection_id": id, "office_id": NormOffice(c.OfficeID), "from": from, "to": StatusRevoked, "reason": "user_revoked"})
	s.Emit(ctx, org, "connection.revoked", map[string]any{"connection_id": id, "office_id": NormOffice(c.OfficeID), "pending_provider_revocation": pending})
	return s.view(ctx, c), nil
}

// revokeAtProvider returns true when nothing is left to revoke remotely.
func (s *Service) revokeAtProvider(ctx context.Context, c Connection) bool {
	if c.Mode != ModeLive || c.Kind != "oauth2" {
		return true
	}
	if c.IsMCPOAuth() {
		return s.mcpOAuthRevoke(ctx, c)
	}
	p, ok := s.Providers[c.Provider]
	if !ok {
		return true
	}
	ok = false
	err := s.Vault.Use(ctx, c.OrgID, c.ID, func(sec vault.Secret) error {
		rerr := p.Revoke(ctx, s.appFor(ctx, c), string(sec.Reveal()))
		ok = rerr == nil
		return nil
	})
	if errors.Is(err, vault.ErrDestroyed) || errors.Is(err, vault.ErrNotFound) {
		return true
	}
	return err == nil && ok
}

// SweepRevocations retries provider-side revocations that failed earlier.
func (s *Service) SweepRevocations(ctx context.Context, org string) {
	cs, err := s.Store.ListConnections(ctx, org, "", StatusRevoked)
	if err != nil {
		return
	}
	for _, c := range cs {
		if !c.PendingProviderRevocation {
			continue
		}
		if s.revokeAtProvider(ctx, c) {
			_ = s.Vault.Destroy(ctx, org, c.ID)
			c.PendingProviderRevocation, c.UpdatedAt = false, s.Now().UTC()
			_ = s.Store.UpdateConnection(ctx, c)
			s.Audit(ctx, org, "system", "connection.provider_revocation_done", "connection", c.ID, nil)
		}
	}
}

// RotateCredential replaces an API key (write-only). OAuth connections are
// re-authorized instead.
func (s *Service) RotateCredential(ctx context.Context, org, id string, secret vault.Secret, actor string, destroyPrevious bool) (Connection, error) {
	defer s.writeLock(id)()
	c, err := s.Store.GetConnection(ctx, org, id)
	if err != nil {
		return Connection{}, err
	}
	if err := s.usable(c); err != nil {
		return Connection{}, err
	}
	if c.Kind != "api_key" || c.Mode != ModeLive {
		return Connection{}, invalid("only live api_key connections rotate a pasted secret; re-authorize OAuth connections")
	}
	addedKey := c.Provider == MCPProvider && c.Source != nil && c.Source.NoKey
	if addedKey && (!s.Vault.Enabled() || secret.Len() == 0) {
		return Connection{}, invalid("a key is required")
	}
	if c.Status == StatusRevoked {
		return Connection{}, fmt.Errorf("%w: connection is revoked", ErrConflict)
	}
	am, _ := s.manifests[c.Provider].AuthMethodFor("api_key")
	if am.SecretRegex != "" && !regexp.MustCompile(am.SecretRegex).Match(secret.Reveal()) {
		return Connection{}, invalid("secret has an unexpected format")
	}
	meta, err := s.Vault.Put(ctx, org, id, vault.KindAPIKey, secret, actor, c.ExpiresAt)
	if err != nil {
		return Connection{}, err
	}
	if c.Status == StatusExpired || c.Status == StatusError {
		c.Status, c.StatusReason = StatusActive, ""
	}
	if addedKey {
		// a keyless MCP server that now takes a key: from here on the transport injects it
		src := *c.Source
		src.NoKey = false
		c.Source, c.AccountLabel = &src, ""
		if c.Status == StatusNeedsReauth { // the server started asking for a key: this is the fix
			c.Status, c.StatusReason, c.LastErrorCode = StatusActive, "", ""
		}
	}
	c.UpdatedAt = s.Now().UTC()
	_ = s.Store.UpdateConnection(ctx, c)
	s.Audit(ctx, org, actor, "connection.rotated", "connection", id, map[string]any{"version": meta.Version, "destroy_previous": destroyPrevious, "key_added": addedKey})
	s.Emit(ctx, org, "connection.rotated", map[string]any{"connection_id": id, "office_id": NormOffice(c.OfficeID), "version": meta.Version})
	return s.view(ctx, c), nil
}

// SuspendAll suspends every active connection of an organization (lockdown).
func (s *Service) SuspendAll(ctx context.Context, org, actor, reason string) int {
	cs, err := s.Store.ListConnections(ctx, org, "", "")
	if err != nil {
		return 0
	}
	n := 0
	for _, c := range cs {
		if c.Status == StatusActive || c.Status == StatusPending || c.Status == StatusNeedsReauth {
			if _, err := s.Suspend(ctx, org, c.ID, actor, reason); err == nil {
				n++
			}
		}
	}
	return n
}

// ResumeAll resumes the connections that a kill switch suspended.
func (s *Service) ResumeAll(ctx context.Context, org, actor string) int {
	cs, err := s.Store.ListConnections(ctx, org, "", StatusSuspended)
	if err != nil {
		return 0
	}
	n := 0
	for _, c := range cs {
		if c.StatusReason == "kill_switch" {
			if _, err := s.Resume(ctx, org, c.ID, actor); err == nil {
				n++
			}
		}
	}
	return n
}
