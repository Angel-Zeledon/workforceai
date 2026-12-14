package connections

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"sync"
	"time"

	"aiworkforce/backend/internal/connections/mcpoauth"
)

// Per-person credentials for connections that log in with OAuth (MCP servers and custom APIs).
//
// How the company chooses, per connection (Source.OAuth.CredMode):
//
//	company          (default) one login of the company; every call uses it.
//	person           a person who connected their own account is served with it, so the company's system enforces THEIR
//	                 permissions; anybody else (and calls that work for no person) falls back to the company login.
//	person_required  only a person's own account is used; without one the call is refused (reauth_required), and a call
//	                 that works for nobody in particular is refused too. There is no company login to fall back to.
//
// The gateway tells the connection whom the call works for (WithCaller). What keeps one person from using another's token
// and a leaver from keeping theirs:
//   - the token is sealed with the purpose "connuser:<connection>:<person>": a row copied under another person's name
//     cannot be opened, and the cache is keyed by connection and person;
//   - the state of the login is single use, expires in 10 minutes and names the person who started it and the connection;
//   - IsMember (set by the server) is checked at every use: a person who is no longer an active member is never served
//     with their token, which is deleted; RevokeUser (the leaver flow) closes the grants at the server and deletes them.

// Credential modes.
const (
	CredCompany        = "company"
	CredPerson         = "person"
	CredPersonRequired = "person_required"
)

// CredModeOf is the effective mode of a connection ("" = company).
func CredModeOf(c Connection) string {
	if c.Source == nil || c.Source.OAuth == nil {
		return CredCompany
	}
	switch c.Source.OAuth.CredMode {
	case CredPerson, CredPersonRequired:
		return c.Source.OAuth.CredMode
	}
	return CredCompany
}

type callerKey struct{}

// WithCaller marks ctx with the person a call works for.
func WithCaller(ctx context.Context, userID string) context.Context {
	if userID == "" {
		return ctx
	}
	return context.WithValue(ctx, callerKey{}, userID)
}

// CallerFrom is the person ctx works for ("" = nobody in particular).
func CallerFrom(ctx context.Context) string { s, _ := ctx.Value(callerKey{}).(string); return s }

// UserToken is one person's sealed token of one connection.
type UserToken struct {
	OrgID, ConnectionID, UserID string
	Sealed                      []byte
	CreatedAt, UpdatedAt        time.Time
}

// UserTokenStore keeps the people's tokens (implemented by the stores next to Store).
type UserTokenStore interface {
	GetUserToken(ctx context.Context, org, connID, userID string) (UserToken, error) // ErrNotFound
	PutUserToken(ctx context.Context, t UserToken) error
	DeleteUserToken(ctx context.Context, org, connID, userID string) error
	// Take* delete and return what they matched (to close it at the server).
	TakeUserTokens(ctx context.Context, org, userID string) ([]UserToken, error)
	TakeConnectionTokens(ctx context.Context, org, connID string) ([]UserToken, error)
	ListUserTokens(ctx context.Context, org, userID string) ([]UserToken, error)
	CountConnectionTokens(ctx context.Context, org, connID string) (int, error)
}

func (s *Service) utStore() UserTokenStore { u, _ := s.Store.(UserTokenStore); return u }

func userPurpose(connID, userID string) string { return "connuser:" + connID + ":" + userID }

func (s *Service) active(ctx context.Context, org, userID string) bool {
	return s.IsMember == nil || s.IsMember(ctx, org, userID)
}

var ptMu sync.Mutex
var ptLocks = map[string]*sync.Mutex{}

func ptLock(k string) *sync.Mutex {
	ptMu.Lock()
	defer ptMu.Unlock()
	l, ok := ptLocks[k]
	if !ok {
		l = &sync.Mutex{}
		ptLocks[k] = l
	}
	return l
}

// personalToken returns the caller's access token. ok is false when the caller has none (never connected, left the
// company, or the server closed the grant: it is then deleted and the person connects again).
func (s *Service) personalToken(ctx context.Context, c Connection, userID string) (string, bool, error) {
	ut := s.utStore()
	if ut == nil || userID == "" {
		return "", false, nil
	}
	if !s.active(ctx, c.OrgID, userID) {
		_, _ = s.RevokeUser(ctx, c.OrgID, userID) // gone: whatever the leaver flow did or did not manage, nothing is served
		return "", false, nil
	}
	l := ptLock(c.OrgID + "|" + c.ID + "|" + userID)
	l.Lock()
	defer l.Unlock()
	row, err := ut.GetUserToken(ctx, c.OrgID, c.ID, userID)
	if errors.Is(err, ErrNotFound) {
		return "", false, nil
	}
	if err != nil {
		return "", false, err
	}
	plain, err := s.Vault.Unseal(ctx, c.OrgID, userPurpose(c.ID, userID), row.Sealed)
	var t mcpToken
	if err != nil || json.Unmarshal(plain, &t) != nil {
		_ = ut.DeleteUserToken(ctx, c.OrgID, c.ID, userID) // not theirs, or unreadable: removed
		s.Audit(ctx, c.OrgID, "system", "connection.user_token_dropped", "connection", c.ID, map[string]any{"user_id": userID, "reason": "unreadable"})
		return "", false, nil
	}
	now := s.Now()
	if t.Access != "" && t.Expiry.After(now.Add(60*time.Second)) {
		return t.Access, true, nil
	}
	if t.Refresh == "" {
		_ = ut.DeleteUserToken(ctx, c.OrgID, c.ID, userID)
		return "", false, nil
	}
	md, cl, err := s.mcpParts(ctx, c)
	if err != nil {
		return "", false, err
	}
	cctx, cancel := context.WithTimeout(ctx, 20*time.Second)
	defer cancel()
	fresh, err := mcpoauth.Refresh(cctx, s.oauthHTTP(), md, cl, t.Refresh, now.UTC())
	if err != nil {
		if mcpoauth.IsReauth(err) { // the person (or the company's system) closed the grant
			_ = ut.DeleteUserToken(ctx, c.OrgID, c.ID, userID)
			s.Audit(ctx, c.OrgID, "system", "connection.user_token_dropped", "connection", c.ID, map[string]any{"user_id": userID, "reason": "invalid_grant"})
			return "", false, nil
		}
		return "", false, oauthErr(err)
	}
	s.Suspects.Add(fresh.Access)
	s.Suspects.Add(fresh.Refresh)
	next := mcpToken{Access: fresh.Access, Refresh: firstNonEmpty(fresh.Refresh, t.Refresh), Expiry: fresh.Expiry}
	if err := s.putUserToken(ctx, c, userID, next); err != nil {
		return "", false, err // a rotated refresh token we could not keep must not be handed out
	}
	return fresh.Access, true, nil
}

func (s *Service) putUserToken(ctx context.Context, c Connection, userID string, t mcpToken) error {
	b, _ := json.Marshal(t)
	sealed, err := s.Vault.Seal(ctx, c.OrgID, userPurpose(c.ID, userID), b)
	if err != nil {
		return err
	}
	now := s.Now().UTC()
	row := UserToken{OrgID: c.OrgID, ConnectionID: c.ID, UserID: userID, Sealed: sealed, CreatedAt: now, UpdatedAt: now}
	if old, err := s.utStore().GetUserToken(ctx, c.OrgID, c.ID, userID); err == nil {
		row.CreatedAt = old.CreatedAt
	}
	return s.utStore().PutUserToken(ctx, row)
}

// credentialFor decides which credential serves a call: the caller's own, or the company's. It is what accessToken
// asks first. use=false means "the company's login".
func (s *Service) credentialFor(ctx context.Context, c Connection) (token string, use bool, err error) {
	mode := CredModeOf(c)
	if mode == CredCompany {
		return "", false, nil
	}
	caller := CallerFrom(ctx)
	if tok, ok, err := s.personalToken(ctx, c, caller); err != nil {
		return "", false, err
	} else if ok {
		return tok, true, nil
	}
	if mode == CredPersonRequired {
		return "", false, &ProviderError{Code: CodeReauthRequired} // this person has not connected their own account
	}
	return "", false, nil
}

// ---- the person connects and disconnects ----

// PersonalOffer is what a person sees of a connection that takes personal accounts.
type PersonalOffer struct {
	ConnectionID string `json:"connection_id"`
	Label        string `json:"label"`
	Provider     string `json:"provider"`
	Mode         string `json:"mode"`
	Connected    bool   `json:"connected"`
	Required     bool   `json:"required"`
}

// PersonalList lists, for one person, the live connections of the organization that take a personal account.
func (s *Service) PersonalList(ctx context.Context, org, userID string, visible func(Connection) bool) ([]PersonalOffer, error) {
	cs, err := s.Store.ListConnections(ctx, org, "", "")
	if err != nil {
		return nil, err
	}
	mine := map[string]bool{}
	if ut := s.utStore(); ut != nil {
		rows, err := ut.ListUserTokens(ctx, org, userID)
		if err != nil {
			return nil, err
		}
		for _, r := range rows {
			mine[r.ConnectionID] = true
		}
	}
	out := []PersonalOffer{}
	for _, c := range cs {
		if !c.IsMCPOAuth() || CredModeOf(c) == CredCompany || c.Status == StatusRevoked || s.usable(c) != nil || (visible != nil && !visible(c)) {
			continue
		}
		out = append(out, PersonalOffer{ConnectionID: c.ID, Label: c.Label, Provider: c.Provider, Mode: CredModeOf(c), Connected: mine[c.ID],
			Required: CredModeOf(c) == CredPersonRequired})
	}
	return out, nil
}

// PersonalStart begins the person's own login: single-use state + PKCE; returns the consent address.
func (s *Service) PersonalStart(ctx context.Context, org, id, userID string) (string, error) {
	c, err := s.Store.GetConnection(ctx, org, id)
	if err != nil {
		return "", err
	}
	if err := s.usable(c); err != nil {
		return "", err
	}
	if !c.IsMCPOAuth() || CredModeOf(c) == CredCompany || c.Status == StatusRevoked || s.utStore() == nil {
		return "", invalid("this connection does not take personal accounts")
	}
	if s.RedirectURL == "" || !s.Vault.Enabled() {
		return "", ErrOAuthUnavailable
	}
	if !s.active(ctx, org, userID) {
		return "", invalid("only active members connect their account")
	}
	md, cl, err := s.mcpParts(ctx, c)
	if err != nil {
		return "", err
	}
	state, verifier := randB64(32), randB64(48)
	sum := sha256.Sum256([]byte(verifier))
	enc, err := s.Vault.Seal(ctx, org, "pkce:"+hashState(state), []byte(verifier))
	if err != nil {
		return "", err
	}
	if err := s.Store.PutOAuthState(ctx, OAuthState{StateHash: hashState(state), OrgID: org, ConnectionID: c.ID, UserID: userID, Personal: true,
		VerifierEnc: enc, RedirectURI: s.RedirectURL, ExpiresAt: s.Now().UTC().Add(stateTTL)}); err != nil {
		return "", err
	}
	u, err := mcpoauth.AuthURL(md.AuthorizationEndpoint, md.Resource, cl, s.RedirectURL, state, base64.RawURLEncoding.EncodeToString(sum[:]), c.Source.OAuth.Scopes)
	if err != nil {
		return "", oauthErr(err)
	}
	s.Audit(ctx, org, userID, "connection.user_oauth_started", "connection", c.ID, nil)
	return u, nil
}

// PersonalFinish completes the person's login from the redirect (state already consumed). It returns the UI path.
func (s *Service) PersonalFinish(ctx context.Context, st OAuthState, code, providerErr string) string {
	ui := func(q string) string { return s.personalPath(q) }
	c, err := s.Store.GetConnection(ctx, st.OrgID, st.ConnectionID)
	if err != nil || !c.IsMCPOAuth() || CredModeOf(c) == CredCompany || s.usable(c) != nil || s.utStore() == nil {
		return ui("error=unavailable")
	}
	if providerErr != "" || code == "" {
		return ui("error=consent_denied")
	}
	if !s.active(ctx, st.OrgID, st.UserID) {
		return ui("error=not_member")
	}
	md, cl, err := s.mcpParts(ctx, c)
	if err != nil {
		return ui("error=unavailable")
	}
	verifier, err := s.Vault.Unseal(ctx, st.OrgID, "pkce:"+st.StateHash, st.VerifierEnc)
	if err != nil {
		return ui("error=state_corrupt")
	}
	cctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	tok, err := mcpoauth.Exchange(cctx, s.oauthHTTP(), md, cl, st.RedirectURI, code, string(verifier), s.Now().UTC())
	if err != nil {
		return ui("error=" + errCode(oauthErr(err)))
	}
	s.Suspects.Add(tok.Access)
	s.Suspects.Add(tok.Refresh)
	for _, sc := range tok.Scopes { // a token broader than the admin accepted is refused and closed at the server
		if len(c.Source.OAuth.Scopes) > 0 && !containsStr(c.Source.OAuth.Scopes, sc) {
			_, _ = mcpoauth.Revoke(cctx, s.oauthHTTP(), md.RevocationEndpoint, cl, firstNonEmpty(tok.Refresh, tok.Access), "refresh_token")
			return ui("error=scope_overreach")
		}
	}
	if err := s.putUserToken(ctx, c, st.UserID, mcpToken{Access: tok.Access, Refresh: tok.Refresh, Expiry: tok.Expiry}); err != nil {
		return ui("error=vault_error")
	}
	s.Audit(ctx, st.OrgID, st.UserID, "connection.user_connected", "connection", c.ID, map[string]any{"refreshable": tok.Refresh != ""})
	return ui("connected=" + c.ID)
}

func containsStr(l []string, v string) bool {
	for _, x := range l {
		if x == v {
			return true
		}
	}
	return false
}

func (s *Service) personalPath(q string) string {
	return trimSlash(s.UIBase) + "/settings?s=connections&personal=1&" + q
}

func trimSlash(s string) string {
	for len(s) > 0 && s[len(s)-1] == '/' {
		s = s[:len(s)-1]
	}
	return s
}

// PersonalDisconnect closes the person's own login at the server and deletes it.
func (s *Service) PersonalDisconnect(ctx context.Context, org, id, userID string) error {
	ut := s.utStore()
	if ut == nil {
		return ErrNotFound
	}
	row, err := ut.GetUserToken(ctx, org, id, userID)
	if err != nil {
		return err
	}
	if c, cerr := s.Store.GetConnection(ctx, org, id); cerr == nil {
		s.revokeUserToken(ctx, c, row)
	}
	if err := ut.DeleteUserToken(ctx, org, id, userID); err != nil {
		return err
	}
	s.Audit(ctx, org, userID, "connection.user_disconnected", "connection", id, nil)
	return nil
}

func (s *Service) revokeUserToken(ctx context.Context, c Connection, row UserToken) {
	if !c.IsMCPOAuth() {
		return
	}
	plain, err := s.Vault.Unseal(ctx, row.OrgID, userPurpose(row.ConnectionID, row.UserID), row.Sealed)
	if err != nil {
		return
	}
	var t mcpToken
	if json.Unmarshal(plain, &t) != nil {
		return
	}
	md, cl, err := s.mcpParts(ctx, c)
	if err != nil || md.RevocationEndpoint == "" {
		return
	}
	cctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	if t.Refresh != "" {
		_, _ = mcpoauth.Revoke(cctx, s.oauthHTTP(), md.RevocationEndpoint, cl, t.Refresh, "refresh_token")
	} else if t.Access != "" {
		_, _ = mcpoauth.Revoke(cctx, s.oauthHTTP(), md.RevocationEndpoint, cl, t.Access, "access_token")
	}
}

// RevokeUser is the leaver's hook: every personal credential of the person is closed at the server and deleted. It returns
// how many there were. What cannot be closed at the server is still deleted here.
func (s *Service) RevokeUser(ctx context.Context, org, userID string) (int, error) {
	ut := s.utStore()
	if ut == nil {
		return 0, nil
	}
	rows, err := ut.TakeUserTokens(ctx, org, userID)
	if err != nil {
		return 0, err
	}
	for _, r := range rows {
		if c, cerr := s.Store.GetConnection(ctx, org, r.ConnectionID); cerr == nil {
			s.revokeUserToken(ctx, c, r)
		}
	}
	if len(rows) > 0 {
		s.Audit(ctx, org, "system", "connection.user_tokens_revoked", "connection", "", map[string]any{"user_id": userID, "count": len(rows)})
	}
	return len(rows), nil
}

// revokeConnectionTokens closes every personal credential of a connection that is being revoked.
func (s *Service) revokeConnectionTokens(ctx context.Context, c Connection) {
	ut := s.utStore()
	if ut == nil {
		return
	}
	rows, err := ut.TakeConnectionTokens(ctx, c.OrgID, c.ID)
	if err != nil {
		return
	}
	for _, r := range rows {
		s.revokeUserToken(ctx, c, r)
	}
}

// SetCredMode changes how a connection's credentials work. Going back to the company's login keeps the personal ones in
// place (they are simply not used) so a change of mind does not make everybody sign in again.
func (s *Service) SetCredMode(ctx context.Context, org, id, actor, mode string) (Connection, error) {
	defer s.writeLock(id)()
	c, err := s.Store.GetConnection(ctx, org, id)
	if err != nil {
		return Connection{}, err
	}
	if !c.IsMCPOAuth() {
		return Connection{}, invalid("only connections that log in with OAuth take personal accounts")
	}
	switch mode {
	case CredCompany, CredPerson, CredPersonRequired:
	default:
		return Connection{}, invalid("mode must be company, person or person_required")
	}
	if mode != CredCompany && s.utStore() == nil {
		return Connection{}, invalid("personal accounts are not available on this server")
	}
	src := *c.Source
	o := *src.OAuth
	o.CredMode = mode
	src.OAuth = &o
	c.Source = &src
	if mode == CredPersonRequired && c.Status == StatusPending {
		c.Status, c.StatusReason = StatusActive, "" // there is no company login to wait for: each person connects their own
	}
	c.UpdatedAt = s.Now().UTC()
	if err := s.Store.UpdateConnection(ctx, c); err != nil {
		return Connection{}, err
	}
	s.purgeToken(c.ID)
	s.Audit(ctx, org, actor, "connection.cred_mode_changed", "connection", id, map[string]any{"mode": mode})
	return s.view(ctx, c), nil
}
