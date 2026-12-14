// Package mcpoauth is the OAuth 2.1 client of MCP servers (the MCP authorization spec): it finds out that a server
// asks for a login, discovers the authorization server (RFC 9728 protected resource metadata, RFC 8414 server
// metadata), registers a client when the server allows it (RFC 7591), builds the authorization URL (PKCE S256, RFC
// 7636, resource indicator RFC 8707), exchanges the code, refreshes and revokes tokens.
//
// It never decides who may connect and never stores anything: the caller (connections.Service) owns state, the vault
// and the audit. Every request goes through the *http.Client it is given: in production that client's transport is the
// network guard of MCP URLs (private addresses refused at dial time, no redirects followed). On top of that, every URL
// this package learns from a remote document is checked here (https only, plain http just for localhost, no
// credentials, no private IP literals) before anything is requested or sent to the browser.
package mcpoauth

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/netip"
	"net/url"
	"regexp"
	"strings"
	"time"
)

// Stable codes of this package (the UI translates them; never server text).
const (
	CodeNotRequired     = "oauth_not_required"     // the server asks for no OAuth login
	CodeDiscovery       = "oauth_discovery_failed" // the server's OAuth documents are missing or wrong
	CodeInsecureURL     = "oauth_insecure_url"     // a discovered address is not https (or is a private literal)
	CodePKCE            = "oauth_pkce_unsupported" // the authorization server does not offer S256
	CodeClientRequired  = "oauth_client_required"  // no dynamic registration: the admin must give a client id
	CodeRegistration    = "oauth_registration_failed"
	CodeInvalidGrant    = "oauth_invalid_grant" // the refresh token or code was refused: a person must log in again
	CodeTokenFailed     = "oauth_token_failed"  // the token endpoint answered something else
	CodeUnreachable     = "oauth_unreachable"   // network failure or a 5xx: try again later
	CodeResourceMatches = "oauth_resource_mismatch"
	CodeTooLarge        = "oauth_response_too_large"
	// CodeBlocked: the network guard refused the address (private or not allowed); same code as the MCP transport.
	CodeBlocked = "address_not_allowed"
)

// Error is a classified failure. It never carries server text.
type Error struct{ Code string }

func (e *Error) Error() string { return "mcp oauth: " + e.Code }

// IsReauth reports whether err means a person has to authorise again.
func IsReauth(err error) bool {
	var e *Error
	return errors.As(err, &e) && e.Code == CodeInvalidGrant
}

const (
	maxBody        = 1 << 20
	maxScopes      = 40
	maxScopeLen    = 120
	maxURLLen      = 500
	defaultExpires = time.Hour
)

var scopeTokenRe = regexp.MustCompile(`^[\x21\x23-\x5b\x5d-\x7e]{1,120}$`)

// ValidScope reports whether s is a legal scope token (RFC 6749 section 3.3).
func ValidScope(s string) bool { return scopeTokenRe.MatchString(s) }

// Metadata is what discovery learned about one MCP server. Nothing in it is a secret.
type Metadata struct {
	// Resource is the canonical URI of the MCP server (RFC 8707 "resource" parameter).
	Resource              string
	Issuer                string
	AuthorizationEndpoint string
	TokenEndpoint         string
	RegistrationEndpoint  string
	RevocationEndpoint    string
	// AuthMethods are the client authentication methods the token endpoint accepts (empty: not said).
	AuthMethods []string
	// ScopesSupported are the scopes the server or its authorization server says it understands.
	ScopesSupported []string
	// Recommended are the scopes to propose to the admin: the server's challenge, else what it advertises.
	Recommended []string
}

// Client is the OAuth client the app uses at the authorization server.
type Client struct {
	ID         string
	Secret     string // "" for a public client (PKCE only)
	AuthMethod string // none | client_secret_post | client_secret_basic
}

// Token is what a token endpoint returns.
type Token struct {
	Access  string
	Refresh string
	Expiry  time.Time
	Scopes  []string
}

// ---- URL rules ----

func isLocalHost(h string) bool {
	h = strings.ToLower(h)
	return h == "localhost" || h == "127.0.0.1" || h == "::1"
}

// CheckURL applies the rules of MCP URLs to an address learned from a remote document: https (plain http only for
// localhost, for development and tests), a host, no credentials, no fragment, a sane length, and no IP literal of a
// private, loopback, link-local or unspecified address. Names are resolved at dial time by the network guard.
func CheckURL(raw string) error {
	if len(raw) == 0 || len(raw) > maxURLLen {
		return &Error{Code: CodeInsecureURL}
	}
	u, err := url.Parse(raw)
	if err != nil || u.Host == "" || u.Opaque != "" || u.User != nil || u.Fragment != "" {
		return &Error{Code: CodeInsecureURL}
	}
	host := u.Hostname()
	switch {
	case u.Scheme == "http" && isLocalHost(host):
		return nil
	case u.Scheme != "https":
		return &Error{Code: CodeInsecureURL}
	}
	if isLocalHost(host) {
		return &Error{Code: CodeInsecureURL}
	}
	if ip, err := netip.ParseAddr(host); err == nil {
		ip = ip.Unmap()
		if ip.IsPrivate() || ip.IsLoopback() || ip.IsLinkLocalUnicast() || ip.IsLinkLocalMulticast() || ip.IsMulticast() || ip.IsUnspecified() {
			return &Error{Code: CodeInsecureURL}
		}
	}
	return nil
}

// ---- HTTP ----

func transportErr(ctx context.Context, err error) error {
	if ctx.Err() != nil {
		return ctx.Err()
	}
	if strings.Contains(err.Error(), CodeBlocked) { // the guard's classified refusal travels in the message
		return &Error{Code: CodeBlocked}
	}
	return &Error{Code: CodeUnreachable}
}

// do sends req and reads at most maxBody bytes. A 3xx is never followed (the client refuses) and is returned as is.
func do(ctx context.Context, hc *http.Client, req *http.Request) (int, http.Header, []byte, error) {
	resp, err := hc.Do(req.WithContext(ctx))
	if err != nil {
		return 0, nil, nil, transportErr(ctx, err)
	}
	defer resp.Body.Close()
	raw, err := io.ReadAll(io.LimitReader(resp.Body, maxBody+1))
	if err != nil {
		return 0, nil, nil, transportErr(ctx, err)
	}
	if len(raw) > maxBody {
		return 0, nil, nil, &Error{Code: CodeTooLarge}
	}
	return resp.StatusCode, resp.Header, raw, nil
}

func getJSON(ctx context.Context, hc *http.Client, raw string, out any) (int, error) {
	if err := CheckURL(raw); err != nil {
		return 0, err
	}
	req, err := http.NewRequest(http.MethodGet, raw, nil)
	if err != nil {
		return 0, &Error{Code: CodeInsecureURL}
	}
	req.Header.Set("Accept", "application/json")
	st, _, body, err := do(ctx, hc, req)
	if err != nil {
		return 0, err
	}
	if st != http.StatusOK {
		return st, &Error{Code: CodeDiscovery}
	}
	if json.Unmarshal(body, out) != nil {
		return st, &Error{Code: CodeDiscovery}
	}
	return st, nil
}

// ---- challenge ----

// Challenge is what a 401 answer of the MCP server says in WWW-Authenticate.
type Challenge struct {
	ResourceMetadata string
	Scope            []string
}

var authParamRe = regexp.MustCompile(`([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*(?:"((?:[^"\\]|\\.)*)"|([^\s,]+))`)

// ParseChallenge reads resource_metadata and scope from a WWW-Authenticate header value (Bearer scheme).
func ParseChallenge(header string) Challenge {
	var c Challenge
	i := strings.Index(strings.ToLower(header), "bearer")
	if i < 0 {
		return c
	}
	for _, m := range authParamRe.FindAllStringSubmatch(header[i+len("bearer"):], -1) {
		v := m[2]
		if v == "" {
			v = m[3]
		}
		switch strings.ToLower(m[1]) {
		case "resource_metadata":
			c.ResourceMetadata = v
		case "scope":
			c.Scope = splitScopes(v)
		}
	}
	return c
}

func splitScopes(s string) []string {
	var out []string
	seen := map[string]bool{}
	for _, f := range strings.Fields(s) {
		if ValidScope(f) && !seen[f] && len(out) < maxScopes {
			seen[f] = true
			out = append(out, f)
		}
	}
	return out
}

// ---- discovery ----

// canonical lower-cases scheme and host and drops a trailing slash and the default port: the form compared and sent as
// the "resource" parameter.
func canonical(raw string) string {
	u, err := url.Parse(raw)
	if err != nil {
		return raw
	}
	u.Scheme, u.Host = strings.ToLower(u.Scheme), strings.ToLower(u.Host)
	if (u.Scheme == "https" && u.Port() == "443") || (u.Scheme == "http" && u.Port() == "80") {
		u.Host = u.Hostname()
	}
	u.RawQuery, u.Fragment = "", ""
	u.Path = strings.TrimRight(u.Path, "/")
	return u.String()
}

// resourceMatches: the protected resource must name the MCP server it was found for (same origin, and a path that is
// the server's or a parent of it). A document that claims another resource is refused.
func resourceMatches(claimed, mcpURL string) bool {
	a, b := canonical(claimed), canonical(mcpURL)
	return a == b || strings.HasPrefix(b, a+"/")
}

// wellKnown builds /.well-known/<suffix> for a URL, inserting it between host and path (RFC 8414 and 9728).
func wellKnown(base, suffix string, insert bool) string {
	u, err := url.Parse(base)
	if err != nil {
		return ""
	}
	p := strings.TrimRight(u.Path, "/")
	u.RawQuery, u.Fragment = "", ""
	if insert {
		u.Path = "/.well-known/" + suffix + p
	} else {
		u.Path = p + "/.well-known/" + suffix
	}
	return u.String()
}

// Probe asks the MCP server with no credentials and reports what its challenge says. required is true for a 401.
func Probe(ctx context.Context, hc *http.Client, mcpURL string) (required bool, ch Challenge, err error) {
	if err := CheckURL(mcpURL); err != nil {
		return false, ch, err
	}
	body, _ := json.Marshal(map[string]any{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": map[string]any{
		"protocolVersion": "2025-03-26", "capabilities": map[string]any{}, "clientInfo": map[string]any{"name": "mymlflow-office", "version": "1"}}})
	req, err := http.NewRequest(http.MethodPost, mcpURL, bytes.NewReader(body))
	if err != nil {
		return false, ch, &Error{Code: CodeInsecureURL}
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Accept", "application/json, text/event-stream")
	st, hdr, _, err := do(ctx, hc, req)
	if err != nil {
		return false, ch, err
	}
	if st == http.StatusUnauthorized {
		for _, v := range hdr.Values("Www-Authenticate") {
			if strings.Contains(strings.ToLower(v), "bearer") {
				ch = ParseChallenge(v)
				break
			}
		}
		return true, ch, nil
	}
	return false, ch, nil
}

type protectedResource struct {
	Resource             string   `json:"resource"`
	AuthorizationServers []string `json:"authorization_servers"`
	ScopesSupported      []string `json:"scopes_supported"`
}

type serverMetadata struct {
	Issuer                        string   `json:"issuer"`
	AuthorizationEndpoint         string   `json:"authorization_endpoint"`
	TokenEndpoint                 string   `json:"token_endpoint"`
	RegistrationEndpoint          string   `json:"registration_endpoint"`
	RevocationEndpoint            string   `json:"revocation_endpoint"`
	ScopesSupported               []string `json:"scopes_supported"`
	CodeChallengeMethods          []string `json:"code_challenge_methods_supported"`
	TokenEndpointAuthMethods      []string `json:"token_endpoint_auth_methods_supported"`
	GrantTypesSupported           []string `json:"grant_types_supported"`
	ResponseTypesSupported        []string `json:"response_types_supported"`
	RevocationEndpointAuthMethods []string `json:"revocation_endpoint_auth_methods_supported"`
}

func contains(l []string, v string) bool {
	for _, x := range l {
		if x == v {
			return true
		}
	}
	return false
}

// Discover finds the authorization server of an MCP server that asks for a login. It returns CodeNotRequired when the
// server answers its probe without a 401 and publishes no protected resource metadata.
func Discover(ctx context.Context, hc *http.Client, mcpURL string) (*Metadata, error) {
	required, ch, err := Probe(ctx, hc, mcpURL)
	if err != nil {
		return nil, err
	}
	// 1. protected resource metadata: the one the challenge names, then the well-known places.
	var candidates []string
	if ch.ResourceMetadata != "" {
		candidates = append(candidates, ch.ResourceMetadata)
	}
	candidates = append(candidates, wellKnown(mcpURL, "oauth-protected-resource", true), wellKnown(mcpURL, "oauth-protected-resource", false))
	u, _ := url.Parse(mcpURL)
	if u != nil && strings.Trim(u.Path, "/") != "" {
		root := *u
		root.Path = ""
		candidates = append(candidates, wellKnown(root.String(), "oauth-protected-resource", true))
	}
	var prm protectedResource
	found := false
	for _, c := range candidates {
		if c == "" {
			continue
		}
		var p protectedResource
		if _, err := getJSON(ctx, hc, c, &p); err != nil {
			if isHardErr(err) {
				return nil, err
			}
			continue
		}
		if p.Resource == "" || !resourceMatches(p.Resource, mcpURL) {
			return nil, &Error{Code: CodeResourceMatches}
		}
		prm, found = p, true
		break
	}
	if !found && !required {
		return nil, &Error{Code: CodeNotRequired}
	}
	// 2. the authorization server: the first one the resource names, or (older servers) the MCP server's own origin.
	var issuer string
	if found {
		for _, a := range prm.AuthorizationServers {
			if CheckURL(a) == nil {
				issuer = a
				break
			}
		}
		if issuer == "" {
			return nil, &Error{Code: CodeInsecureURL}
		}
	} else {
		root := *u
		root.Path, root.RawQuery, root.Fragment = "", "", ""
		issuer = root.String()
	}
	sm, err := serverMeta(ctx, hc, issuer)
	if err != nil {
		return nil, err
	}
	if !contains(sm.CodeChallengeMethods, "S256") {
		return nil, &Error{Code: CodePKCE}
	}
	if len(sm.GrantTypesSupported) > 0 && !contains(sm.GrantTypesSupported, "authorization_code") {
		return nil, &Error{Code: CodeDiscovery}
	}
	md := &Metadata{Resource: canonical(mcpURL), Issuer: sm.Issuer, AuthorizationEndpoint: sm.AuthorizationEndpoint, TokenEndpoint: sm.TokenEndpoint,
		RegistrationEndpoint: sm.RegistrationEndpoint, RevocationEndpoint: sm.RevocationEndpoint, AuthMethods: sm.TokenEndpointAuthMethods}
	for _, e := range []*string{&md.AuthorizationEndpoint, &md.TokenEndpoint, &md.RegistrationEndpoint, &md.RevocationEndpoint} {
		if *e == "" {
			continue
		}
		if err := CheckURL(*e); err != nil {
			return nil, err
		}
	}
	md.ScopesSupported = splitScopes(strings.Join(append(append([]string{}, prm.ScopesSupported...), sm.ScopesSupported...), " "))
	switch {
	case len(ch.Scope) > 0:
		md.Recommended = ch.Scope
	case len(prm.ScopesSupported) > 0:
		md.Recommended = splitScopes(strings.Join(prm.ScopesSupported, " "))
	}
	// a refresh token is only issued with offline_access at the servers that ask for it
	if contains(md.ScopesSupported, "offline_access") && !contains(md.Recommended, "offline_access") {
		md.Recommended = append(md.Recommended, "offline_access")
	}
	return md, nil
}

func isHardErr(err error) bool {
	// a bad address or a refusal of the network guard must not be papered over by trying another candidate
	var e *Error
	return errors.As(err, &e) && (e.Code == CodeInsecureURL || e.Code == CodeTooLarge || e.Code == CodeBlocked)
}

func serverMeta(ctx context.Context, hc *http.Client, issuer string) (*serverMetadata, error) {
	u, err := url.Parse(issuer)
	if err != nil {
		return nil, &Error{Code: CodeInsecureURL}
	}
	var places []string
	if strings.Trim(u.Path, "/") == "" {
		places = []string{wellKnown(issuer, "oauth-authorization-server", true), wellKnown(issuer, "openid-configuration", true)}
	} else {
		places = []string{wellKnown(issuer, "oauth-authorization-server", true), wellKnown(issuer, "openid-configuration", true), wellKnown(issuer, "openid-configuration", false)}
	}
	for _, p := range places {
		var sm serverMetadata
		if _, err := getJSON(ctx, hc, p, &sm); err != nil {
			if isHardErr(err) {
				return nil, err
			}
			continue
		}
		// the document must be about the issuer it was asked for (RFC 8414 section 3.3)
		if strings.TrimRight(sm.Issuer, "/") != strings.TrimRight(issuer, "/") {
			return nil, &Error{Code: CodeDiscovery}
		}
		if sm.AuthorizationEndpoint == "" || sm.TokenEndpoint == "" {
			return nil, &Error{Code: CodeDiscovery}
		}
		return &sm, nil
	}
	return nil, &Error{Code: CodeDiscovery}
}

// ---- registration ----

// Register creates a public (or secret-holding) client at the authorization server (RFC 7591).
func Register(ctx context.Context, hc *http.Client, md *Metadata, redirectURI, name string, scopes []string) (Client, error) {
	if md.RegistrationEndpoint == "" {
		return Client{}, &Error{Code: CodeClientRequired}
	}
	method := "none"
	if len(md.AuthMethods) > 0 && !contains(md.AuthMethods, "none") {
		method = "client_secret_basic"
		if !contains(md.AuthMethods, method) {
			method = "client_secret_post"
		}
	}
	reg := map[string]any{"client_name": name, "redirect_uris": []string{redirectURI}, "grant_types": []string{"authorization_code", "refresh_token"},
		"response_types": []string{"code"}, "token_endpoint_auth_method": method}
	if len(scopes) > 0 {
		reg["scope"] = strings.Join(scopes, " ")
	}
	b, _ := json.Marshal(reg)
	req, err := http.NewRequest(http.MethodPost, md.RegistrationEndpoint, bytes.NewReader(b))
	if err != nil {
		return Client{}, &Error{Code: CodeInsecureURL}
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Accept", "application/json")
	st, _, body, err := do(ctx, hc, req)
	if err != nil {
		return Client{}, err
	}
	if st != http.StatusOK && st != http.StatusCreated {
		return Client{}, &Error{Code: CodeRegistration}
	}
	var out struct {
		ClientID   string `json:"client_id"`
		Secret     string `json:"client_secret"`
		AuthMethod string `json:"token_endpoint_auth_method"`
	}
	if json.Unmarshal(body, &out) != nil || out.ClientID == "" || len(out.ClientID) > 300 || len(out.Secret) > 1000 {
		return Client{}, &Error{Code: CodeRegistration}
	}
	c := Client{ID: out.ClientID, Secret: out.Secret, AuthMethod: method}
	if out.AuthMethod == "none" || out.AuthMethod == "client_secret_post" || out.AuthMethod == "client_secret_basic" {
		c.AuthMethod = out.AuthMethod
	}
	if c.Secret == "" {
		c.AuthMethod = "none"
	}
	return c, nil
}

// ManualClient builds the client of an admin who registered the app by hand: with a secret it is confidential.
func ManualClient(md *Metadata, id, secret string) Client {
	if secret == "" {
		return Client{ID: id, AuthMethod: "none"}
	}
	method := "client_secret_post"
	if len(md.AuthMethods) == 0 || contains(md.AuthMethods, "client_secret_basic") {
		method = "client_secret_basic"
	}
	return Client{ID: id, Secret: secret, AuthMethod: method}
}

// ---- authorization ----

// AuthURL builds the address the admin is sent to (authorization code + PKCE S256 + resource indicator).
func AuthURL(endpoint, resource string, c Client, redirectURI, state, challenge string, scopes []string) (string, error) {
	if err := CheckURL(endpoint); err != nil {
		return "", err
	}
	u, err := url.Parse(endpoint)
	if err != nil {
		return "", &Error{Code: CodeInsecureURL}
	}
	q := u.Query()
	q.Set("response_type", "code")
	q.Set("client_id", c.ID)
	q.Set("redirect_uri", redirectURI)
	q.Set("state", state)
	q.Set("code_challenge", challenge)
	q.Set("code_challenge_method", "S256")
	if len(scopes) > 0 {
		q.Set("scope", strings.Join(scopes, " "))
	}
	if resource != "" {
		q.Set("resource", resource)
	}
	u.RawQuery = q.Encode()
	return u.String(), nil
}

// ---- tokens ----

func tokenRequest(ctx context.Context, hc *http.Client, endpoint string, c Client, form url.Values) (int, []byte, error) {
	if err := CheckURL(endpoint); err != nil {
		return 0, nil, err
	}
	basic := false
	switch c.AuthMethod {
	case "client_secret_basic":
		basic = c.Secret != ""
	case "client_secret_post":
		form.Set("client_secret", c.Secret)
		form.Set("client_id", c.ID)
	default:
		form.Set("client_id", c.ID)
	}
	req, err := http.NewRequest(http.MethodPost, endpoint, strings.NewReader(form.Encode()))
	if err != nil {
		return 0, nil, &Error{Code: CodeInsecureURL}
	}
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	req.Header.Set("Accept", "application/json")
	if basic {
		req.Header.Set("Authorization", "Basic "+base64.StdEncoding.EncodeToString([]byte(url.QueryEscape(c.ID)+":"+url.QueryEscape(c.Secret))))
	}
	st, _, body, err := do(ctx, hc, req)
	return st, body, err
}

func parseToken(st int, body []byte, now time.Time) (Token, error) {
	var out struct {
		Access    string `json:"access_token"`
		Type      string `json:"token_type"`
		Refresh   string `json:"refresh_token"`
		ExpiresIn any    `json:"expires_in"`
		Scope     string `json:"scope"`
		Error     string `json:"error"`
	}
	_ = json.Unmarshal(body, &out)
	switch {
	case st == http.StatusOK && out.Access != "" && (out.Type == "" || strings.EqualFold(out.Type, "bearer")):
		exp := defaultExpires
		switch v := out.ExpiresIn.(type) {
		case float64:
			if v > 0 {
				exp = time.Duration(v) * time.Second
			}
		case string:
			if n, err := time.ParseDuration(v + "s"); err == nil && n > 0 {
				exp = n
			}
		}
		return Token{Access: out.Access, Refresh: out.Refresh, Expiry: now.Add(exp), Scopes: splitScopes(out.Scope)}, nil
	case st == http.StatusOK:
		return Token{}, &Error{Code: CodeTokenFailed}
	case st >= 500 || st == http.StatusTooManyRequests || st == 0:
		return Token{}, &Error{Code: CodeUnreachable}
	case st == http.StatusUnauthorized || out.Error == "invalid_grant" || out.Error == "invalid_client" || out.Error == "unauthorized_client":
		return Token{}, &Error{Code: CodeInvalidGrant}
	}
	return Token{}, &Error{Code: CodeTokenFailed}
}

// Exchange trades the authorization code (and the PKCE verifier) for tokens.
func Exchange(ctx context.Context, hc *http.Client, md *Metadata, c Client, redirectURI, code, verifier string, now time.Time) (Token, error) {
	form := url.Values{"grant_type": {"authorization_code"}, "code": {code}, "redirect_uri": {redirectURI}, "code_verifier": {verifier}}
	if md.Resource != "" {
		form.Set("resource", md.Resource)
	}
	st, body, err := tokenRequest(ctx, hc, md.TokenEndpoint, c, form)
	if err != nil {
		return Token{}, err
	}
	return parseToken(st, body, now)
}

// Refresh trades a refresh token for a new access token. CodeInvalidGrant means a person must authorise again; the
// other codes are transient or a server problem and change nothing.
func Refresh(ctx context.Context, hc *http.Client, md *Metadata, c Client, refresh string, now time.Time) (Token, error) {
	form := url.Values{"grant_type": {"refresh_token"}, "refresh_token": {refresh}}
	if md.Resource != "" {
		form.Set("resource", md.Resource)
	}
	st, body, err := tokenRequest(ctx, hc, md.TokenEndpoint, c, form)
	if err != nil {
		return Token{}, err
	}
	return parseToken(st, body, now)
}

// Revoke asks the authorization server to invalidate a token (RFC 7009). ok is false when there is no revocation
// endpoint; err is set when the request failed.
func Revoke(ctx context.Context, hc *http.Client, endpoint string, c Client, token, hint string) (bool, error) {
	if endpoint == "" {
		return false, nil
	}
	st, _, err := tokenRequest(ctx, hc, endpoint, c, url.Values{"token": {token}, "token_type_hint": {hint}})
	if err != nil {
		return true, err
	}
	if st/100 != 2 {
		return true, &Error{Code: CodeTokenFailed}
	}
	return true, nil
}

// Hostname of a URL, for what the admin reads ("login.example.com"); "" when it cannot be told.
func Hostname(raw string) string {
	u, err := url.Parse(raw)
	if err != nil {
		return ""
	}
	h, _, err := net.SplitHostPort(u.Host)
	if err != nil {
		return u.Host
	}
	return h
}
