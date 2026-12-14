package connections

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"net/http"
	"net/url"
	"slices"
	"time"

	"aiworkforce/backend/internal/connections/mcpoauth"
	"aiworkforce/backend/internal/vault"
)

// MCP servers that ask the company to log in with OAuth (the MCP authorization spec). The connection is provider mcp,
// kind oauth2, with Source.Auth.Style "oauth". Where things live:
//
//   - Source.OAuth: what discovery learned (addresses, resource) and the scopes the admin accepted. No secret.
//   - Connection.OAuthClientID / OAuthClientSecretEnc: the client of the app at the authorization server (registered
//     dynamically, or given by the admin); the secret, if any, is sealed with the vault.
//   - The vault credential (kind oauth_refresh): a JSON bundle with the access token, the refresh token and the
//     expiry. It never leaves the server: the transport injects the access token into MCP requests.
//
// The login is the same single-use state + PKCE flow of the other OAuth connections (OAuthStart / OAuthCallback
// branch here), fixed to the app's redirect URL. The authorization server and its endpoints are discovered by the
// server itself, never taken from the browser, and every address goes through the MCP URL rules and the network guard.

// mcpToken is the bundle kept in the vault.
type mcpToken struct {
	Access  string    `json:"a"`
	Refresh string    `json:"r,omitempty"`
	Expiry  time.Time `json:"e"`
}

// IsMCPOAuth reports whether the connection is an MCP server that logs in with OAuth.
func (c Connection) IsMCPOAuth() bool {
	return (c.Provider == MCPProvider || c.Provider == SourceProvider) && c.Kind == "oauth2" && c.Mode == ModeLive && c.Source != nil && c.Source.Auth.Style == AuthOAuth && c.Source.OAuth != nil
}

// oauthErr turns an error of the OAuth client into a ProviderError with a stable code (the network guard's own
// classification passes through).
func oauthErr(err error) error {
	if err == nil {
		return nil
	}
	var me *mcpoauth.Error
	if errors.As(err, &me) {
		return &ProviderError{Code: me.Code}
	}
	var pe *ProviderError
	if errors.As(err, &pe) {
		return pe
	}
	if errors.Is(err, context.Canceled) || errors.Is(err, context.DeadlineExceeded) {
		return err
	}
	return &ProviderError{Code: CodeProviderError}
}

// oauthHTTP is the client of every call to a discovered server: the MCP network guard, no key, no redirects.
func (s *Service) oauthHTTP() *http.Client {
	return s.sourceClient(SourceAuth{}, func(context.Context) (string, error) { return "", nil })
}

// MCPOAuthProbe is the connect wizard asking "does this server want a company login?" before any connection exists. It
// lists what the admin must see: who will log them in and the scopes. Nothing is stored.
type MCPOAuthProbe struct {
	// Required: the server asks for an OAuth login (otherwise it takes a key, or nothing).
	Required bool `json:"required"`
	// IssuerHost is the host of the authorization server (what the admin reads before agreeing).
	IssuerHost string `json:"issuer_host,omitempty"`
	// ScopesSupported are the scopes the server advertises; Recommended the ones it asks for.
	ScopesSupported []string `json:"scopes_supported,omitempty"`
	Recommended     []string `json:"recommended_scopes,omitempty"`
	// CanRegister: the app can register itself at the authorization server; otherwise the admin gives a client id.
	CanRegister bool `json:"can_register"`
}

// MCPOAuthDetect probes the server at baseURL.
func (s *Service) MCPOAuthDetect(ctx context.Context, org, actor, baseURL string) (MCPOAuthProbe, error) {
	n, err := Source{BaseURL: baseURL}.NormalizeMCP()
	if err != nil {
		return MCPOAuthProbe{}, err
	}
	if !s.ProviderEnabled(MCPProvider) {
		return MCPOAuthProbe{}, ErrUnknownProvider
	}
	if err := s.discoverAllowed(org); err != nil {
		return MCPOAuthProbe{}, err
	}
	cctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	md, err := mcpoauth.Discover(cctx, s.oauthHTTP(), n.BaseURL)
	out := MCPOAuthProbe{}
	code := ""
	switch {
	case err == nil:
		out = MCPOAuthProbe{Required: true, IssuerHost: mcpoauth.Hostname(md.Issuer), ScopesSupported: md.ScopesSupported,
			Recommended: md.Recommended, CanRegister: md.RegistrationEndpoint != ""}
	case isNotRequired(err):
		err = nil
	default:
		err = oauthErr(err)
		code = errCode(err)
	}
	host := ""
	if u, perr := url.Parse(n.BaseURL); perr == nil {
		host = u.Host
	}
	s.Audit(ctx, org, actor, "connection.mcp_oauth_detected", "connection", "", map[string]any{"host": host, "oauth": out.Required, "can_register": out.CanRegister, "code": code})
	return out, err
}

func isNotRequired(err error) bool {
	var me *mcpoauth.Error
	return errors.As(err, &me) && me.Code == mcpoauth.CodeNotRequired
}

// mcpOAuthSetup runs inside Create for an OAuth source: it discovers the authorization server, gets a client (given
// by the admin, or registered dynamically) and fills c.Source.OAuth and the client fields. The connection stays
// pending until an admin logs in.
func (s *Service) mcpOAuthSetup(ctx context.Context, c *Connection, in CreateInput) error {
	if s.RedirectURL == "" {
		return ErrOAuthUnavailable
	}
	if !s.Vault.Enabled() {
		return ErrNoKEK
	}
	if err := s.discoverAllowed(c.OrgID); err != nil {
		return err
	}
	cctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	h := s.oauthHTTP()
	md, err := mcpoauth.Discover(cctx, h, c.Source.BaseURL)
	if err != nil {
		if isNotRequired(err) {
			return invalid("oauth_not_required: this server does not ask for a login; use a key")
		}
		return oauthErr(err)
	}
	src := *c.Source
	chosen := src.OAuth.Scopes
	if len(chosen) == 0 {
		chosen = md.Recommended
	}
	var client mcpoauth.Client
	registered := "manual"
	switch {
	case in.OAuthClientID != "":
		if len(in.OAuthClientID) > 300 {
			return invalid("oauth_client_id is too long")
		}
		secret := ""
		if in.OAuthClientSecret != nil {
			secret = string(in.OAuthClientSecret.Reveal())
		}
		client = mcpoauth.ManualClient(md, in.OAuthClientID, secret)
	case md.RegistrationEndpoint != "":
		client, err = mcpoauth.Register(cctx, h, md, s.RedirectURL, "mymlflow Office", chosen)
		if err != nil {
			return oauthErr(err)
		}
		registered = "dynamic"
	default:
		return invalid("oauth_client_required: this server cannot register the app by itself; give the client id (and secret) of an app registered for it")
	}
	if client.Secret != "" {
		enc, err := s.Vault.Seal(ctx, c.OrgID, "oauthapp:"+c.ID, []byte(client.Secret))
		if err != nil {
			return err
		}
		c.OAuthClientSecretEnc = enc
		s.Suspects.Add(client.Secret)
	}
	c.OAuthClientID = client.ID
	src.OAuth = &MCPOAuth{Issuer: md.Issuer, AuthorizationEndpoint: md.AuthorizationEndpoint, TokenEndpoint: md.TokenEndpoint,
		RevocationEndpoint: md.RevocationEndpoint, Resource: md.Resource, AuthMethod: client.AuthMethod, Registered: registered, Scopes: chosen}
	n, err := src.NormalizeMCP()
	if err != nil {
		return err
	}
	c.Source = &n
	return nil
}

// mcpParts rebuilds the discovery data and the client of an OAuth connection from what is stored.
func (s *Service) mcpParts(ctx context.Context, c Connection) (*mcpoauth.Metadata, mcpoauth.Client, error) {
	o := c.Source.OAuth
	md := &mcpoauth.Metadata{Resource: o.Resource, Issuer: o.Issuer, AuthorizationEndpoint: o.AuthorizationEndpoint, TokenEndpoint: o.TokenEndpoint,
		RevocationEndpoint: o.RevocationEndpoint}
	cl := mcpoauth.Client{ID: c.OAuthClientID, AuthMethod: o.AuthMethod}
	if len(c.OAuthClientSecretEnc) > 0 {
		plain, err := s.Vault.Unseal(ctx, c.OrgID, "oauthapp:"+c.ID, c.OAuthClientSecretEnc)
		if err != nil {
			return nil, cl, &ProviderError{Code: CodeConnectionUnavailable}
		}
		cl.Secret = string(plain)
		s.Suspects.Add(cl.Secret)
	}
	if cl.ID == "" || md.TokenEndpoint == "" || md.AuthorizationEndpoint == "" {
		return nil, cl, &ProviderError{Code: CodeConnectionUnavailable}
	}
	return md, cl, nil
}

// mcpOAuthStart is OAuthStart for an MCP server: single-use state + PKCE; returns the authorization server's consent
// address. The redirect address is the app's own, fixed.
func (s *Service) mcpOAuthStart(ctx context.Context, c Connection, userID string) (string, time.Time, error) {
	if s.RedirectURL == "" || !s.Vault.Enabled() {
		return "", time.Time{}, ErrOAuthUnavailable
	}
	md, cl, err := s.mcpParts(ctx, c)
	if err != nil {
		return "", time.Time{}, err
	}
	state, verifier := randB64(32), randB64(48)
	sum := sha256.Sum256([]byte(verifier))
	enc, err := s.Vault.Seal(ctx, c.OrgID, "pkce:"+hashState(state), []byte(verifier))
	if err != nil {
		return "", time.Time{}, err
	}
	exp := s.Now().UTC().Add(stateTTL)
	if err := s.Store.PutOAuthState(ctx, OAuthState{StateHash: hashState(state), OrgID: c.OrgID, ConnectionID: c.ID, UserID: userID,
		VerifierEnc: enc, RedirectURI: s.RedirectURL, Capabilities: c.RequestedCapabilities, ExpiresAt: exp}); err != nil {
		return "", time.Time{}, err
	}
	u, err := mcpoauth.AuthURL(md.AuthorizationEndpoint, md.Resource, cl, s.RedirectURL, state, base64.RawURLEncoding.EncodeToString(sum[:]), c.Source.OAuth.Scopes)
	if err != nil {
		return "", time.Time{}, oauthErr(err)
	}
	s.Audit(ctx, c.OrgID, userID, "connection.mcp_oauth_started", "connection", c.ID, map[string]any{"issuer_host": mcpoauth.Hostname(c.Source.OAuth.Issuer), "scopes": c.Source.OAuth.Scopes})
	return u, exp, nil
}

// mcpOAuthFinish is the part of OAuthCallback of an MCP server: exchange the code, keep the tokens in the vault, and
// mark the connection active. fail records a failure and answers the UI path.
func (s *Service) mcpOAuthFinish(ctx context.Context, c Connection, st OAuthState, code string, fail func(string) (string, error)) (string, error) {
	if !s.Vault.Enabled() {
		return fail("oauth_unavailable")
	}
	md, cl, err := s.mcpParts(ctx, c)
	if err != nil {
		return fail("oauth_unavailable")
	}
	verifier, err := s.Vault.Unseal(ctx, st.OrgID, "pkce:"+st.StateHash, st.VerifierEnc)
	if err != nil {
		return fail("state_corrupt")
	}
	now := s.Now().UTC()
	cctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	tok, err := mcpoauth.Exchange(cctx, s.oauthHTTP(), md, cl, st.RedirectURI, code, string(verifier), now)
	if err != nil {
		return fail(errCode(oauthErr(err)))
	}
	s.Suspects.Add(tok.Access)
	s.Suspects.Add(tok.Refresh)
	// A token broader than what the admin accepted is refused and closed at the server.
	for _, sc := range tok.Scopes {
		if len(c.Source.OAuth.Scopes) > 0 && !slices.Contains(c.Source.OAuth.Scopes, sc) {
			_, _ = mcpoauth.Revoke(cctx, s.oauthHTTP(), md.RevocationEndpoint, cl, firstNonEmpty(tok.Refresh, tok.Access), "refresh_token")
			return fail("scope_overreach")
		}
	}
	if err := s.putMCPToken(ctx, c, mcpToken{Access: tok.Access, Refresh: tok.Refresh, Expiry: tok.Expiry}, st.UserID); err != nil {
		return fail("vault_error")
	}
	s.setToken(c.ID, AccessToken{Value: tok.Access, Expiry: tok.Expiry})
	granted := tok.Scopes
	if len(granted) == 0 {
		granted = c.Source.OAuth.Scopes
	}
	c.ProviderScopes = granted
	c.GrantedCapabilities = append([]string(nil), c.RequestedCapabilities...)
	c.AccountLabel, c.AccountRef = mcpoauth.Hostname(md.Issuer), hashState("mcpoauth:"+c.ID)
	c.Status, c.StatusReason, c.LastErrorCode, c.UpdatedAt = StatusActive, "", "", s.Now().UTC()
	if err := s.Store.UpdateConnection(ctx, c); err != nil {
		return "", err
	}
	s.Audit(ctx, c.OrgID, st.UserID, "connection.connected", "connection", c.ID,
		map[string]any{"granted_capabilities": c.GrantedCapabilities, "account_label": c.AccountLabel, "oauth": "mcp", "scopes": granted, "refreshable": tok.Refresh != ""})
	s.Emit(ctx, c.OrgID, "connection.status_changed", map[string]any{"connection_id": c.ID, "office_id": NormOffice(c.OfficeID), "from": "pending", "to": StatusActive, "reason": ""})
	_, _ = s.Test(ctx, c.OrgID, c.ID, st.UserID)
	return s.uiPath(c.ID, "connected=1"), nil
}

func (s *Service) putMCPToken(ctx context.Context, c Connection, t mcpToken, by string) error {
	b, err := json.Marshal(t)
	if err != nil {
		return err
	}
	sec := vault.NewSecret(b)
	defer sec.Zero()
	_, err = s.Vault.Put(ctx, c.OrgID, c.ID, vault.KindOAuthRefresh, sec, by, nil)
	return err
}

func (s *Service) readMCPToken(ctx context.Context, c Connection) (mcpToken, error) {
	var t mcpToken
	err := s.Vault.Use(ctx, c.OrgID, c.ID, func(sec vault.Secret) error { return json.Unmarshal(sec.Reveal(), &t) })
	return t, err
}

// mcpAccessToken returns a valid access token of an OAuth MCP connection, refreshing it when it expired. A refusal of
// the refresh token means a person must log in again (reauth_required); a transient failure changes nothing. The caller
// holds the connection's token lock.
func (s *Service) mcpAccessToken(ctx context.Context, c Connection) (string, error) {
	s.tokMu.Lock()
	t, cached := s.tokens[c.ID]
	forced := s.force[c.ID]
	s.tokMu.Unlock()
	if cached && !forced && t.Expiry.After(s.Now().Add(60*time.Second)) {
		return t.Value, nil
	}
	tok, err := s.readMCPToken(ctx, c)
	switch {
	case errors.Is(err, vault.ErrNotFound), errors.Is(err, vault.ErrDestroyed):
		return "", &ProviderError{Code: CodeReauthRequired} // never authorised (or disconnected)
	case errors.Is(err, vault.ErrNoKEK):
		return "", &ProviderError{Code: CodeConnectionUnavailable}
	case err != nil:
		return "", err
	}
	if tok.Access != "" && !forced && tok.Expiry.After(s.Now().Add(60*time.Second)) {
		s.setToken(c.ID, AccessToken{Value: tok.Access, Expiry: tok.Expiry})
		return tok.Access, nil
	}
	if tok.Refresh == "" {
		s.mcpRefreshFailed(ctx, c, "no_refresh_token")
		return "", &ProviderError{Code: CodeReauthRequired}
	}
	md, cl, err := s.mcpParts(ctx, c)
	if err != nil {
		return "", err
	}
	cctx, cancel := context.WithTimeout(ctx, 20*time.Second)
	defer cancel()
	fresh, err := mcpoauth.Refresh(cctx, s.oauthHTTP(), md, cl, tok.Refresh, s.Now().UTC())
	if err != nil {
		if mcpoauth.IsReauth(err) {
			s.mcpRefreshFailed(ctx, c, "invalid_grant")
			return "", &ProviderError{Code: CodeReauthRequired}
		}
		s.mcpRefreshFailed(ctx, c, errCode(oauthErr(err)))
		return "", oauthErr(err)
	}
	s.Suspects.Add(fresh.Access)
	s.Suspects.Add(fresh.Refresh)
	next := mcpToken{Access: fresh.Access, Refresh: firstNonEmpty(fresh.Refresh, tok.Refresh), Expiry: fresh.Expiry}
	if err := s.putMCPToken(ctx, c, next, "system"); err != nil {
		return "", err // the refresh token may have rotated: do not hand out a token we could not keep
	}
	s.setToken(c.ID, AccessToken{Value: fresh.Access, Expiry: fresh.Expiry})
	s.tokMu.Lock()
	delete(s.force, c.ID)
	s.tokMu.Unlock()
	return fresh.Access, nil
}

// mcpForceRefresh makes the next use of the connection renew its access token (the server rejected the one we had).
func (s *Service) mcpForceRefresh(connID string) {
	s.tokMu.Lock()
	if s.force == nil {
		s.force = map[string]bool{}
	}
	s.force[connID] = true
	s.tokMu.Unlock()
}

// refreshFailAuditEvery bounds the audit of transient refresh failures of one connection.
const refreshFailAuditEvery = 10 * time.Minute

// mcpRefreshFailed audits a failed refresh. A refusal (a person must log in again) is always recorded; a transient
// failure at most once per refreshFailAuditEvery per connection.
func (s *Service) mcpRefreshFailed(ctx context.Context, c Connection, reason string) {
	if reason != "invalid_grant" && reason != "no_refresh_token" {
		s.emitMu.Lock()
		key := "refreshfail:" + c.ID
		last, seen := s.lastEmit[key]
		if seen && s.Now().Sub(last) < refreshFailAuditEvery {
			s.emitMu.Unlock()
			return
		}
		s.lastEmit[key] = s.Now()
		s.emitMu.Unlock()
	}
	s.Audit(ctx, c.OrgID, "system", "connection.mcp_oauth_refresh_failed", "connection", c.ID,
		map[string]any{"reason": reason, "needs_reauth": reason == "invalid_grant" || reason == "no_refresh_token"})
}

// mcpOAuthRevoke closes the login at the authorization server when it offers revocation. It returns true when nothing
// is left to revoke remotely (the caller then destroys the stored tokens); false keeps them for a later retry.
func (s *Service) mcpOAuthRevoke(ctx context.Context, c Connection) bool {
	tok, err := s.readMCPToken(ctx, c)
	if errors.Is(err, vault.ErrNotFound) || errors.Is(err, vault.ErrDestroyed) {
		return true
	}
	if err != nil {
		return false
	}
	md, cl, err := s.mcpParts(ctx, c)
	if err != nil || md.RevocationEndpoint == "" {
		s.Audit(ctx, c.OrgID, "system", "connection.mcp_oauth_disconnected", "connection", c.ID, map[string]any{"revocation_supported": false})
		return true
	}
	cctx, cancel := context.WithTimeout(ctx, 20*time.Second)
	defer cancel()
	h := s.oauthHTTP()
	ok := true
	if tok.Refresh != "" {
		_, rerr := mcpoauth.Revoke(cctx, h, md.RevocationEndpoint, cl, tok.Refresh, "refresh_token")
		ok = rerr == nil
	}
	if ok && tok.Access != "" {
		_, _ = mcpoauth.Revoke(cctx, h, md.RevocationEndpoint, cl, tok.Access, "access_token") // best effort: it expires anyway
	}
	s.Audit(ctx, c.OrgID, "system", "connection.mcp_oauth_disconnected", "connection", c.ID, map[string]any{"revocation_supported": true, "revoked_at_server": ok})
	return ok
}

// needsReauthCode reports whether err asks for a new login.
func needsReauthCode(err error) bool {
	var pe *ProviderError
	return errors.As(err, &pe) && pe.Code == CodeReauthRequired
}

// apiOAuthSetup runs inside Create for a custom API that logs in with OAuth: the addresses are in source.oauth (given by the
// admin, https only) and the client is the admin's own app (client id, and a secret when the app is confidential).
func (s *Service) apiOAuthSetup(ctx context.Context, c *Connection, in CreateInput) error {
	if s.RedirectURL == "" {
		return ErrOAuthUnavailable
	}
	if !s.Vault.Enabled() {
		return ErrNoKEK
	}
	if in.OAuthClientID == "" || len(in.OAuthClientID) > 300 {
		return invalid("oauth_client_required: give the client id (and secret) of an app registered for this API")
	}
	src := *c.Source
	o := *src.OAuth
	o.Registered, o.AuthMethod = "manual", "none"
	if in.OAuthClientSecret != nil && in.OAuthClientSecret.Len() > 0 {
		secret := string(in.OAuthClientSecret.Reveal())
		enc, err := s.Vault.Seal(ctx, c.OrgID, "oauthapp:"+c.ID, []byte(secret))
		if err != nil {
			return err
		}
		c.OAuthClientSecretEnc = enc
		s.Suspects.Add(secret)
		o.AuthMethod = "client_secret_post"
	}
	c.OAuthClientID = in.OAuthClientID
	src.OAuth = &o
	n, err := src.Normalize()
	if err != nil {
		return err
	}
	c.Source = &n
	return nil
}
