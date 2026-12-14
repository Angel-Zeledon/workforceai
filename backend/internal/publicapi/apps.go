// Package publicapi is the identity side of the public API for a company's OWN applications: an app has a key with
// scopes, limits per department and a request rate, and it acts either
//
//   - as a SERVICE with an explicit «on behalf of» person per call (X-On-Behalf-Of: the e-mail of a member), audited, or
//   - as the PERSON who authorized it (OAuth 2.0 authorization code with PKCE; the app never sees a password).
//
// Whatever the mode, the app can never do more than the person can do today: the call runs with the person's own rights
// (the same checks as the web app), and the scopes of the app only NARROW that. A sandbox key (aiwk_test_…) never touches
// the organization's data: it answers with sample data.
package publicapi

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"fmt"
	"net/url"
	"slices"
	"sort"
	"strings"
	"time"

	"github.com/google/uuid"
)

// Scopes an app can hold. None reaches administration (members, tokens, webhooks, retention).
const (
	ScopeRequestsRead    = "requests:read"
	ScopeRequestsWrite   = "requests:write"
	ScopeChatWrite       = "chat:write"
	ScopeDeliverablesRd  = "deliverables:read"
	ScopeFilesRead       = "files:read"
	ScopeFilesWrite      = "files:write"
	ScopeApprovalsDecide = "approvals:decide"
	ScopeTracesRead      = "traces:read"
	ScopeAgentsRead      = "agents:read"
	ScopeUsageRead       = "usage:read"
	// The MCP server (internal/mcpserver): read < draft < write. They only narrow what the person can do.
	ScopeMCPRead  = "mcp:read"
	ScopeMCPDraft = "mcp:draft"
	ScopeMCPWrite = "mcp:write"
)

// AllScopes lists the valid scopes of an app.
var AllScopes = []string{ScopeRequestsRead, ScopeRequestsWrite, ScopeChatWrite, ScopeDeliverablesRd, ScopeFilesRead, ScopeFilesWrite,
	ScopeApprovalsDecide, ScopeTracesRead, ScopeAgentsRead, ScopeUsageRead, ScopeMCPRead, ScopeMCPDraft, ScopeMCPWrite}

// Kinds of app.
const (
	KindLive    = "live"
	KindSandbox = "sandbox"
)

// Key and token prefixes (secret scanners and humans recognize them).
const (
	PrefixLive    = "aiwk_live_"
	PrefixSandbox = "aiwk_test_"
	PrefixUser    = "aiwu_" // OAuth access token of a person
	PrefixRefresh = "aiwr_"
)

// Limits.
const (
	MaxAppsPerOrg = 50
	DefaultRPM    = 120
	MaxRPM        = 1200
)

// Errors.
var (
	ErrNotFound     = errors.New("publicapi: not found")
	ErrInvalid      = errors.New("publicapi: invalid")
	ErrUnauthorized = errors.New("publicapi: invalid, expired or revoked credential")
	ErrLimit        = errors.New("publicapi: too many apps")
	// ErrScope: the call needs more than the app (or the person's authorization) grants.
	ErrScope = errors.New("publicapi: scope not granted")
)

// App is a company's own application that uses the public API.
type App struct {
	ID            string     `json:"id"`
	OrgID         string     `json:"-"`
	Name          string     `json:"name"`
	Kind          string     `json:"kind"`
	Scopes        []string   `json:"scopes"`
	OfficeIDs     []string   `json:"office_ids"` // department limit; empty = no limit beyond the acting person's rights
	RPM           int        `json:"rpm"`
	OnBehalf      bool       `json:"on_behalf"`       // may act as a named member (X-On-Behalf-Of)
	OnBehalfUsers []string   `json:"on_behalf_users"` // optional allowlist (user ids); empty = any member who is not an administrator
	RedirectURIs  []string   `json:"redirect_uris"`   // OAuth: exact match
	KeyPrefix     string     `json:"key_prefix"`
	KeyLast4      string     `json:"key_last4"`
	CreatedBy     string     `json:"created_by"`
	CreatedAt     time.Time  `json:"created_at"`
	RevokedAt     *time.Time `json:"revoked_at,omitempty"`
	LastUsedAt    *time.Time `json:"last_used_at,omitempty"`
}

// Active reports whether the app can authenticate.
func (a App) Active() bool { return a.RevokedAt == nil }

// HasScope reports whether the app holds scope (requests:write implies requests:read).
func HasScope(granted []string, need string) bool {
	for _, g := range granted {
		if g == need || (need == ScopeRequestsRead && g == ScopeRequestsWrite) {
			return true
		}
	}
	return false
}

// Input creates an app.
type Input struct {
	Name          string   `json:"name"`
	Kind          string   `json:"kind"`
	Scopes        []string `json:"scopes"`
	OfficeIDs     []string `json:"office_ids"`
	RPM           int      `json:"rpm"`
	OnBehalf      bool     `json:"on_behalf"`
	OnBehalfUsers []string `json:"on_behalf_users"`
	RedirectURIs  []string `json:"redirect_uris"`
}

// UsageDay is the calls of one app in one day.
type UsageDay struct {
	AppID  string    `json:"app_id"`
	Day    time.Time `json:"day"`
	Calls  int       `json:"calls"`
	Errors int       `json:"errors"`
}

// Code is an authorization code waiting to be exchanged.
type Code struct {
	OrgID, AppID, UserID, RedirectURI, Challenge string
	Scopes                                       []string
	Expires                                      time.Time
}

// Token is an OAuth access or refresh token of a person (hash only is stored).
type Token struct {
	OrgID, AppID, UserID, Family string
	Kind                         string // access | refresh
	Scopes                       []string
	Expires                      time.Time
	Revoked                      bool
	Used                         bool // refresh tokens: already rotated
}

// Store persists apps, authorization codes and tokens.
type Store interface {
	Insert(ctx context.Context, a App, keyHash string) error
	List(ctx context.Context, org string) ([]App, error)
	Get(ctx context.Context, org, id string) (App, error)
	Revoke(ctx context.Context, org, id string, at time.Time) error
	// Lookup finds an app by key hash across organizations (the bearer does not say which one it belongs to).
	Lookup(ctx context.Context, keyHash string) (App, string, error)
	Touch(ctx context.Context, org, id string, at time.Time) error
	Count(ctx context.Context, org, appID string, day time.Time, failed bool) error
	Usage(ctx context.Context, org string, since time.Time) ([]UsageDay, error)

	PutCode(ctx context.Context, hash string, c Code) error
	// TakeCode returns and consumes the code in one step (a code works once).
	TakeCode(ctx context.Context, org, hash string) (Code, error)
	PutToken(ctx context.Context, hash string, t Token) error
	LookupToken(ctx context.Context, hash string) (Token, error)
	// MarkUsed marks a refresh token as rotated; RevokeFamily revokes every token of a family.
	MarkUsed(ctx context.Context, org, hash string) error
	RevokeFamily(ctx context.Context, org, family string) error
	RevokeAppTokens(ctx context.Context, org, appID string) error
}

// Service manages apps and authenticates their credentials.
type Service struct {
	Store Store
	Now   func() time.Time
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

// HashSecret is the stored form of any key, code or token.
func HashSecret(raw string) string {
	h := sha256.Sum256([]byte(raw))
	return hex.EncodeToString(h[:])
}

func randomToken(prefix string) (string, error) {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return prefix + base64.RawURLEncoding.EncodeToString(b), nil
}

// ValidateScopes de-duplicates, sorts and checks the scopes.
func ValidateScopes(in []string) ([]string, error) {
	seen := map[string]bool{}
	out := []string{}
	for _, sc := range in {
		sc = strings.TrimSpace(sc)
		if sc == "" || seen[sc] {
			continue
		}
		if !slices.Contains(AllScopes, sc) {
			return nil, fmt.Errorf("%w: unknown scope %q", ErrInvalid, sc)
		}
		seen[sc] = true
		out = append(out, sc)
	}
	if len(out) == 0 {
		return nil, fmt.Errorf("%w: at least one scope is required", ErrInvalid)
	}
	sort.Strings(out)
	return out, nil
}

func cleanList(in []string, max, maxLen int) ([]string, error) {
	out := []string{}
	seen := map[string]bool{}
	for _, x := range in {
		x = strings.TrimSpace(x)
		if x == "" || seen[x] {
			continue
		}
		if len(x) > maxLen || len(out) >= max {
			return nil, fmt.Errorf("%w: list too long", ErrInvalid)
		}
		seen[x] = true
		out = append(out, x)
	}
	return out, nil
}

// ValidRedirect accepts https URLs (and http only for localhost, for development) without credentials or fragments.
func ValidRedirect(raw string) bool {
	u, err := url.Parse(raw)
	if err != nil || u.User != nil || u.Fragment != "" || u.Host == "" {
		return false
	}
	if u.Scheme == "https" {
		return true
	}
	h := u.Hostname()
	return u.Scheme == "http" && (h == "localhost" || h == "127.0.0.1" || h == "::1")
}

// Create makes an app and returns its key once (only its hash is stored).
func (s *Service) Create(ctx context.Context, org, actor string, in Input) (App, string, error) {
	name := strings.TrimSpace(in.Name)
	if name == "" || len(name) > 80 {
		return App{}, "", fmt.Errorf("%w: the name must have 1 to 80 characters", ErrInvalid)
	}
	kind := in.Kind
	if kind == "" {
		kind = KindLive
	}
	if kind != KindLive && kind != KindSandbox {
		return App{}, "", fmt.Errorf("%w: kind must be live or sandbox", ErrInvalid)
	}
	sc, err := ValidateScopes(in.Scopes)
	if err != nil {
		return App{}, "", err
	}
	offices, err := cleanList(in.OfficeIDs, 200, 80)
	if err != nil {
		return App{}, "", err
	}
	users, err := cleanList(in.OnBehalfUsers, 200, 80)
	if err != nil {
		return App{}, "", err
	}
	uris, err := cleanList(in.RedirectURIs, 10, 300)
	if err != nil {
		return App{}, "", err
	}
	for _, u := range uris {
		if !ValidRedirect(u) {
			return App{}, "", fmt.Errorf("%w: redirect URIs must be https (or http://localhost)", ErrInvalid)
		}
	}
	if kind == KindSandbox && (in.OnBehalf || len(uris) > 0) {
		return App{}, "", fmt.Errorf("%w: a sandbox key only reads sample data; it cannot act for people", ErrInvalid)
	}
	rpm := in.RPM
	if rpm == 0 {
		rpm = DefaultRPM
	}
	if rpm < 1 || rpm > MaxRPM {
		return App{}, "", fmt.Errorf("%w: rpm must be between 1 and %d", ErrInvalid, MaxRPM)
	}
	existing, err := s.Store.List(ctx, org)
	if err != nil {
		return App{}, "", err
	}
	active := 0
	for _, a := range existing {
		if a.Active() {
			active++
		}
	}
	if active >= MaxAppsPerOrg {
		return App{}, "", ErrLimit
	}
	prefix := PrefixLive
	if kind == KindSandbox {
		prefix = PrefixSandbox
	}
	key, err := randomToken(prefix)
	if err != nil {
		return App{}, "", err
	}
	a := App{ID: uuid.NewString(), OrgID: org, Name: name, Kind: kind, Scopes: sc, OfficeIDs: offices, RPM: rpm, OnBehalf: in.OnBehalf,
		OnBehalfUsers: users, RedirectURIs: uris, KeyPrefix: prefix, KeyLast4: key[len(key)-4:], CreatedBy: actor, CreatedAt: s.now()}
	if err := s.Store.Insert(ctx, a, HashSecret(key)); err != nil {
		return App{}, "", err
	}
	return a, key, nil
}

// Revoke stops the app and every token of the people who authorized it (idempotent).
func (s *Service) Revoke(ctx context.Context, org, id string) error {
	if err := s.Store.Revoke(ctx, org, id, s.now()); err != nil {
		return err
	}
	return s.Store.RevokeAppTokens(ctx, org, id)
}

// Principal is who a public API call is made by, once authenticated.
type Principal struct {
	Org    string
	App    App
	UserID string // the person who authorized the app (OAuth); "" for a service key
	Scopes []string
	// TokenID identifies the credential (rate limit key).
	TokenID string
}

// Authenticate resolves a bearer (an app key or an OAuth access token). Every failure is ErrUnauthorized.
func (s *Service) Authenticate(ctx context.Context, raw string) (Principal, error) {
	raw = strings.TrimSpace(raw)
	if len(raw) < 20 || len(raw) > 200 {
		return Principal{}, ErrUnauthorized
	}
	hash := HashSecret(raw)
	switch {
	case strings.HasPrefix(raw, PrefixLive) || strings.HasPrefix(raw, PrefixSandbox):
		a, stored, err := s.Store.Lookup(ctx, hash)
		if err != nil {
			if errors.Is(err, ErrNotFound) {
				return Principal{}, ErrUnauthorized
			}
			return Principal{}, err
		}
		wantKind := KindLive
		if strings.HasPrefix(raw, PrefixSandbox) {
			wantKind = KindSandbox
		}
		if subtle.ConstantTimeCompare([]byte(stored), []byte(hash)) != 1 || !a.Active() || a.Kind != wantKind {
			return Principal{}, ErrUnauthorized
		}
		if a.LastUsedAt == nil || s.now().Sub(*a.LastUsedAt) > time.Minute {
			_ = s.Store.Touch(ctx, a.OrgID, a.ID, s.now())
		}
		return Principal{Org: a.OrgID, App: a, Scopes: a.Scopes, TokenID: a.ID}, nil
	case strings.HasPrefix(raw, PrefixUser):
		t, err := s.Store.LookupToken(ctx, hash)
		if err != nil || t.Kind != "access" || t.Revoked || s.now().After(t.Expires) {
			return Principal{}, ErrUnauthorized
		}
		a, err := s.Store.Get(ctx, t.OrgID, t.AppID)
		if err != nil || !a.Active() || a.Kind != KindLive {
			return Principal{}, ErrUnauthorized
		}
		// the person's grant can only narrow what the app holds today (a scope removed from the app disappears at once)
		sc := []string{}
		for _, x := range t.Scopes {
			if slices.Contains(a.Scopes, x) {
				sc = append(sc, x)
			}
		}
		return Principal{Org: t.OrgID, App: a, UserID: t.UserID, Scopes: sc, TokenID: "u:" + hash[:16]}, nil
	}
	return Principal{}, ErrUnauthorized
}

// Member is a person of the organization with the role they hold now.
type Member struct {
	UserID string
	Email  string
	Role   string
}

// Directory resolves the person a service key acts for.
type Directory interface {
	// ByVerifiedEmail finds the member whose e-mail is this one AND was verified on the platform.
	ByVerifiedEmail(ctx context.Context, org, email string) (Member, error)
	ByID(ctx context.Context, org, userID string) (Member, error)
}

// ErrOnBehalf: the app may not act for that person.
var ErrOnBehalf = errors.New("publicapi: this app may not act on behalf of that person")

// ActingUser decides WHO a call runs as. An OAuth token runs as its person (the header is ignored if it names the same
// person and refused if it names another). A service key runs as nobody unless the app is allowed to act on behalf of
// someone AND names a member of its own organization who is not an administrator (unless that person is on the app's
// explicit list). Never returns a person of another organization.
func (s *Service) ActingUser(ctx context.Context, p Principal, header string, dir Directory) (Member, error) {
	header = strings.TrimSpace(header)
	if p.UserID != "" {
		m, err := dir.ByID(ctx, p.Org, p.UserID)
		if err != nil {
			return Member{}, ErrOnBehalf // the person left the company: the token is dead
		}
		if header != "" && !strings.EqualFold(header, m.Email) && header != m.UserID {
			return Member{}, ErrOnBehalf
		}
		return m, nil
	}
	if header == "" {
		return Member{}, nil // no acting person: only organization-level routes
	}
	if !p.App.OnBehalf || p.App.Kind != KindLive {
		return Member{}, ErrOnBehalf
	}
	var m Member
	var err error
	if strings.Contains(header, "@") {
		m, err = dir.ByVerifiedEmail(ctx, p.Org, strings.ToLower(header))
	} else {
		m, err = dir.ByID(ctx, p.Org, header)
	}
	if err != nil {
		return Member{}, ErrOnBehalf
	}
	listed := slices.Contains(p.App.OnBehalfUsers, m.UserID)
	if len(p.App.OnBehalfUsers) > 0 && !listed {
		return Member{}, ErrOnBehalf
	}
	if !listed && (m.Role == "owner" || m.Role == "admin") {
		return Member{}, ErrOnBehalf // an app never acts as an administrator unless a person put that administrator on its list
	}
	return m, nil
}

// OfficeAllowed reports whether the app may touch a department (empty limit = any the acting person can reach).
func (a App) OfficeAllowed(office string) bool {
	return len(a.OfficeIDs) == 0 || slices.Contains(a.OfficeIDs, office)
}
