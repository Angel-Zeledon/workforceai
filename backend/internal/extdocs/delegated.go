package extdocs

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net/url"
	"strings"
	"sync"
	"time"
)

// Per-person access (on behalf of the person).
//
// Until now the company's app read everything and the person's permissions were applied on top (their groups, then a
// live check at the source). That stays as the fallback. When a person connects their own account, the source itself
// answers for them: their delegated token is what asks "can this person open this document?", so the permissions
// are the source's own, not a copy of them.
//
// How the company chooses (Config.AuthMode):
//
//	app_only  the delegated tokens are ignored: the company's app and the live check, as before.
//	prefer    (default) a person who connected is served with their own token; anybody else, with the app.
//	required  only people who connected see documents of this source; there is no fallback to the app.
//
// What keeps one person from using another's token, and a leaver from keeping theirs:
//   - the token is sealed with the purpose "extdocs:user:<provider>:<person>": it cannot be opened under any other
//     person's name even if the row is copied;
//   - the account the person connects must be THEIR address in the company directory (checked at connect time and at
//     every use); a different account is refused and its token revoked;
//   - the state of the connect flow is single use, expires in 10 minutes and names the person who started it;
//   - a person who is no longer an active member never gets their token used, and RevokeUser (called by the leaver flow)
//     closes the grants at the source and deletes them.

// Auth modes of a connection.
const (
	AuthAppOnly  = "app_only"
	AuthPrefer   = "prefer"
	AuthRequired = "required"
)

// ModeOf is the effective mode of a connection ("" = prefer).
func ModeOf(c Connection) string {
	switch c.Config.AuthMode {
	case AuthAppOnly, AuthRequired:
		return c.Config.AuthMode
	}
	return AuthPrefer
}

// UserToken is what a person's connection holds. It exists only sealed, and in memory while it is used.
type UserToken struct {
	Access  string    `json:"access"`
	Refresh string    `json:"refresh,omitempty"`
	Expiry  time.Time `json:"expiry"`
	Account string    `json:"account"` // the address at the source
}

// UserConn is the stored (sealed) connection of one person with one source.
type UserConn struct {
	Org       string
	UserID    string
	Provider  Provider
	Sealed    []byte
	Account   string // address at the source (not secret)
	CreatedAt time.Time
	UpdatedAt time.Time
}

// OAuthState is the single-use record between "connect" and the source's redirect.
type OAuthState struct {
	Hash     string
	Org      string
	UserID   string
	Provider Provider
	Verifier string
	Expires  time.Time
}

// UserStore keeps the people's connections and the connect-flow records.
type UserStore interface {
	UserConn(ctx context.Context, org, userID string, p Provider) (UserConn, error) // ErrNotFound
	PutUserConn(ctx context.Context, c UserConn) error
	DeleteUserConn(ctx context.Context, org, userID string, p Provider) error
	// DeleteUserConns removes every connection of one person (the leaver) and returns them (to revoke at the source).
	TakeUserConns(ctx context.Context, org, userID string) ([]UserConn, error)
	// TakeProviderUserConns removes every personal connection to one source (it is being disconnected) and returns them.
	TakeProviderUserConns(ctx context.Context, org string, p Provider) ([]UserConn, error)
	CountUserConns(ctx context.Context, org string, p Provider) (int, error)

	PutOAuthState(ctx context.Context, s OAuthState) error
	// TakeOAuthState returns and deletes a record (single use). ErrNotFound when unknown, used or expired.
	TakeOAuthState(ctx context.Context, org, hash string, now time.Time) (OAuthState, error)
}

// Delegator is the part of a connector that works with a person's own token. Graph and DriveAPI implement it.
type Delegator interface {
	// Ready says whether the connector has what a personal account needs (an OAuth client).
	Ready() bool
	// AuthURL is the address the person is sent to in order to consent.
	AuthURL(redirect, state, challenge, loginHint string) (string, error)
	Exchange(ctx context.Context, code, verifier, redirect string) (UserToken, error)
	Refresh(ctx context.Context, refresh string) (UserToken, error)
	// Revoke closes the grant at the source when it offers it (best effort).
	Revoke(ctx context.Context, t UserToken) error
	// WhoAmI returns the addresses the token belongs to.
	WhoAmI(ctx context.Context, access string) ([]string, error)
	// IdentityAs returns the keys of the person, as the source says them for the token.
	IdentityAs(ctx context.Context, access string) (Identity, error)
	// CanReadAs asks the source whether the token's owner can open the document. false = no; ErrGone = not there for them.
	CanReadAs(ctx context.Context, access, id string) (bool, error)
}

// ErrAccount: the account the person connected is not their address in the company's directory.
var ErrAccount = errors.New("extdocs: that account is not yours in this company")

// ErrMode: this source does not use people's own accounts (app_only) or the source cannot.
var ErrMode = errors.New("extdocs: this source is not set up for personal accounts")

func userPurpose(p Provider, userID string) string { return "extdocs:user:" + string(p) + ":" + userID }

func hashOf(v string) string { h := sha256.Sum256([]byte(v)); return hex.EncodeToString(h[:]) }

func randB64(n int) string {
	b := make([]byte, n)
	if _, err := rand.Read(b); err != nil {
		panic("extdocs: crypto/rand unavailable")
	}
	return base64.RawURLEncoding.EncodeToString(b)
}

// PersonStatus is what a person sees of one source.
type PersonStatus struct {
	Provider  Provider `json:"provider"`
	Mode      string   `json:"mode"`
	Available bool     `json:"available"` // the company offers personal accounts for this source
	Connected bool     `json:"connected"`
	Account   string   `json:"account,omitempty"`
	Required  bool     `json:"required"` // without connecting, this source shows the person nothing
}

func (s *Service) users() UserStore { return s.cfg.Users }

func (s *Service) delegator(ctx context.Context, c Connection) (Delegator, bool) {
	if s.cfg.Users == nil || ModeOf(c) == AuthAppOnly {
		return nil, false
	}
	conn, err := s.connector(ctx, c)
	if err != nil {
		return nil, false
	}
	d, ok := conn.(Delegator)
	return d, ok && d.Ready()
}

func (s *Service) activeMember(ctx context.Context, org, userID string) bool {
	return s.cfg.IsMember == nil || s.cfg.IsMember(ctx, org, userID)
}

// MyStatus lists, for one person, the sources that offer a personal account and whether they connected.
func (s *Service) MyStatus(ctx context.Context, org, userID string) ([]PersonStatus, error) {
	conns, err := s.cfg.Store.Connections(ctx, org)
	if err != nil {
		return nil, err
	}
	out := []PersonStatus{}
	for _, c := range conns {
		d, ok := s.delegator(ctx, c)
		if !ok || d == nil {
			continue
		}
		st := PersonStatus{Provider: c.Provider, Mode: ModeOf(c), Available: true, Required: ModeOf(c) == AuthRequired}
		if uc, err := s.cfg.Users.UserConn(ctx, org, userID, c.Provider); err == nil {
			st.Connected, st.Account = true, uc.Account
		}
		out = append(out, st)
	}
	return out, nil
}

// ConnectStart begins the person's own connection: it returns the source's consent address.
func (s *Service) ConnectStart(ctx context.Context, org, userID string, p Provider) (string, error) {
	c, err := s.cfg.Store.Connection(ctx, org, p)
	if err != nil {
		return "", err
	}
	d, ok := s.delegator(ctx, c)
	if !ok || s.cfg.RedirectURL == "" || !s.activeMember(ctx, org, userID) {
		return "", ErrMode
	}
	email, err := s.personEmail(ctx, org, userID)
	if err != nil {
		return "", ErrAccount
	}
	// The organization travels in the state (it is not a secret) so that the single-use record is read under its own tenant.
	state, verifier := org+"~"+randB64(32), randB64(48)
	if err := s.cfg.Users.PutOAuthState(ctx, OAuthState{Hash: hashOf(state), Org: org, UserID: userID, Provider: p, Verifier: verifier,
		Expires: s.cfg.Now().Add(10 * time.Minute)}); err != nil {
		return "", err
	}
	ch := sha256.Sum256([]byte(verifier))
	return d.AuthURL(s.cfg.RedirectURL, state, base64.RawURLEncoding.EncodeToString(ch[:]), email)
}

func (s *Service) personEmail(ctx context.Context, org, userID string) (string, error) {
	if s.cfg.PersonEmail == nil {
		return "", ErrAccount
	}
	e, err := s.cfg.PersonEmail(ctx, org, userID)
	e = strings.ToLower(strings.TrimSpace(e))
	if err != nil || e == "" {
		return "", ErrAccount
	}
	return e, nil
}

// ConnectFinish completes the flow from the source's redirect. The state names the person; the account must be theirs.
func (s *Service) ConnectFinish(ctx context.Context, state, code string) (org, userID string, p Provider, err error) {
	if s.cfg.Users == nil || state == "" || code == "" || len(state) > 256 || len(code) > 4096 {
		return "", "", "", ErrInvalid
	}
	stOrg, _, _ := strings.Cut(state, "~")
	st, err := s.cfg.Users.TakeOAuthState(ctx, stOrg, hashOf(state), s.cfg.Now())
	if err != nil || st.Org != stOrg {
		return "", "", "", ErrInvalid
	}
	org, userID, p = st.Org, st.UserID, st.Provider
	c, err := s.cfg.Store.Connection(ctx, org, p)
	if err != nil {
		return org, userID, p, err
	}
	d, ok := s.delegator(ctx, c)
	if !ok || !s.activeMember(ctx, org, userID) {
		return org, userID, p, ErrMode
	}
	tok, err := d.Exchange(ctx, code, st.Verifier, s.cfg.RedirectURL)
	if err != nil {
		return org, userID, p, err
	}
	return org, userID, p, s.keepToken(ctx, c, d, userID, tok, "connected")
}

// ConnectOBO is the On-Behalf-Of exchange (Microsoft Entra): the person's own Entra access token, issued for this
// platform's API, is traded for a Graph token. It is used when the person signed in with the company's Entra and the
// client has that token; the result is kept exactly like a token from the consent flow.
func (s *Service) ConnectOBO(ctx context.Context, org, userID, assertion string) error {
	c, err := s.cfg.Store.Connection(ctx, org, M365)
	if err != nil {
		return err
	}
	d, ok := s.delegator(ctx, c)
	obo, can := d.(interface {
		OnBehalfOf(ctx context.Context, assertion string) (UserToken, error)
	})
	if !ok || !can || !s.activeMember(ctx, org, userID) || strings.TrimSpace(assertion) == "" || len(assertion) > 8192 {
		return ErrMode
	}
	tok, err := obo.OnBehalfOf(ctx, assertion)
	if err != nil {
		return err
	}
	return s.keepToken(ctx, c, d, userID, tok, "obo")
}

// keepToken checks the account is the person's own and seals the token under their name.
func (s *Service) keepToken(ctx context.Context, c Connection, d Delegator, userID string, tok UserToken, how string) error {
	email, err := s.personEmail(ctx, c.Org, userID)
	if err != nil {
		_ = d.Revoke(ctx, tok)
		return ErrAccount
	}
	accts, err := d.WhoAmI(ctx, tok.Access)
	if err != nil {
		_ = d.Revoke(ctx, tok)
		return err
	}
	mine := false
	for _, a := range accts {
		if strings.EqualFold(strings.TrimSpace(a), email) {
			mine = true
		}
	}
	if !mine {
		_ = d.Revoke(ctx, tok) // somebody else's account: close what was just granted
		s.audit(ctx, c.Org, userID, "extdocs.user_account_refused", map[string]any{"provider": string(c.Provider)})
		return ErrAccount
	}
	tok.Account = email
	if err := s.putToken(ctx, c, userID, tok); err != nil {
		return err
	}
	s.audit(ctx, c.Org, userID, "extdocs.user_connected", map[string]any{"provider": string(c.Provider), "via": how})
	s.forgetUser(c.Org, c.Provider, userID)
	return nil
}

func (s *Service) putToken(ctx context.Context, c Connection, userID string, tok UserToken) error {
	raw, _ := json.Marshal(tok)
	sealed, err := s.cfg.Seal(ctx, c.Org, userPurpose(c.Provider, userID), raw)
	if err != nil {
		return err
	}
	now := s.cfg.Now()
	old, oerr := s.cfg.Users.UserConn(ctx, c.Org, userID, c.Provider)
	uc := UserConn{Org: c.Org, UserID: userID, Provider: c.Provider, Sealed: sealed, Account: tok.Account, CreatedAt: now, UpdatedAt: now}
	if oerr == nil {
		uc.CreatedAt = old.CreatedAt
	}
	return s.cfg.Users.PutUserConn(ctx, uc)
}

// ConnectOff lets a person disconnect their own account: the grant is closed at the source and deleted.
func (s *Service) ConnectOff(ctx context.Context, org, userID string, p Provider) error {
	if s.cfg.Users == nil {
		return ErrMode
	}
	uc, err := s.cfg.Users.UserConn(ctx, org, userID, p)
	if err != nil {
		return err
	}
	s.revokeAtSource(ctx, uc)
	if err := s.cfg.Users.DeleteUserConn(ctx, org, userID, p); err != nil {
		return err
	}
	s.forgetUser(org, p, userID)
	s.audit(ctx, org, userID, "extdocs.user_disconnected", map[string]any{"provider": string(p)})
	return nil
}

// RevokeUser is the leaver's hook: every personal account of the person is closed at the source and deleted. It returns
// how many there were. It never fails open: whatever cannot be closed at the source is still deleted here.
func (s *Service) RevokeUser(ctx context.Context, org, userID string) (int, error) {
	if s.cfg.Users == nil {
		return 0, nil
	}
	ucs, err := s.cfg.Users.TakeUserConns(ctx, org, userID)
	if err != nil {
		return 0, err
	}
	for _, uc := range ucs {
		s.revokeAtSource(ctx, uc)
		s.forgetUser(org, uc.Provider, userID)
	}
	if len(ucs) > 0 {
		s.audit(ctx, org, "system", "extdocs.user_tokens_revoked", map[string]any{"user_id": userID, "count": len(ucs)})
	}
	return len(ucs), nil
}

// revokeProvider closes every personal account of a source that the company disconnects.
func (s *Service) revokeProvider(ctx context.Context, org string, p Provider) {
	if s.cfg.Users == nil {
		return
	}
	ucs, err := s.cfg.Users.TakeProviderUserConns(ctx, org, p)
	if err != nil {
		return
	}
	for _, uc := range ucs {
		s.revokeAtSource(ctx, uc)
		s.forgetUser(org, p, uc.UserID)
	}
}

func (s *Service) revokeAtSource(ctx context.Context, uc UserConn) {
	c, err := s.cfg.Store.Connection(ctx, uc.Org, uc.Provider)
	if err != nil {
		return
	}
	d, ok := s.delegator(ctx, c)
	if !ok {
		return
	}
	if tok, err := s.unsealToken(ctx, uc); err == nil {
		rctx, cancel := context.WithTimeout(ctx, 10*time.Second)
		defer cancel()
		_ = d.Revoke(rctx, tok)
	}
}

func (s *Service) unsealToken(ctx context.Context, uc UserConn) (UserToken, error) {
	var tok UserToken
	plain, err := s.cfg.Unseal(ctx, uc.Org, userPurpose(uc.Provider, uc.UserID), uc.Sealed)
	if err != nil || json.Unmarshal(plain, &tok) != nil {
		return tok, ErrInvalid
	}
	return tok, nil
}

func (s *Service) forgetUser(org string, p Provider, userID string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.idents, ck(org, p)+"|delegated|"+userID)
}

func (s *Service) refreshLock(key string) *sync.Mutex {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.rlocks == nil {
		s.rlocks = map[string]*sync.Mutex{}
	}
	l, ok := s.rlocks[key]
	if !ok {
		l = &sync.Mutex{}
		s.rlocks[key] = l
	}
	return l
}

// userAccess returns a usable access token of the person, or false when they have none (never connected, not a member
// any more, the account is no longer theirs, or the source refused the grant: it is then deleted, they connect again).
func (s *Service) userAccess(ctx context.Context, c Connection, d Delegator, userID string) (string, bool) {
	if !s.activeMember(ctx, c.Org, userID) {
		// A person who is gone must not have their token used, whatever the leaver flow did or did not manage to do.
		_, _ = s.RevokeUser(ctx, c.Org, userID)
		return "", false
	}
	l := s.refreshLock(c.Org + "|" + string(c.Provider) + "|" + userID)
	l.Lock()
	defer l.Unlock()
	uc, err := s.cfg.Users.UserConn(ctx, c.Org, userID, c.Provider)
	if err != nil {
		return "", false
	}
	email, err := s.personEmail(ctx, c.Org, userID)
	if err != nil || !strings.EqualFold(email, uc.Account) { // their address changed: the grant was made for another account
		s.dropUser(ctx, uc, "account_changed")
		return "", false
	}
	tok, err := s.unsealToken(ctx, uc)
	if err != nil {
		s.dropUser(ctx, uc, "unreadable")
		return "", false
	}
	if tok.Access != "" && s.cfg.Now().Before(tok.Expiry.Add(-time.Minute)) {
		return tok.Access, true
	}
	if tok.Refresh == "" {
		s.dropUser(ctx, uc, "expired")
		return "", false
	}
	fresh, err := d.Refresh(ctx, tok.Refresh)
	if err != nil {
		if errors.Is(err, ErrAuth) { // the source closed the grant (the person revoked it, or the company did)
			s.dropUser(ctx, uc, "grant_closed")
		}
		return "", false
	}
	if fresh.Refresh == "" {
		fresh.Refresh = tok.Refresh
	}
	fresh.Account = uc.Account
	if err := s.putToken(ctx, c, userID, fresh); err != nil {
		return "", false // a rotated refresh token we could not keep must not be handed out
	}
	return fresh.Access, true
}

func (s *Service) dropUser(ctx context.Context, uc UserConn, reason string) {
	_ = s.cfg.Users.DeleteUserConn(ctx, uc.Org, uc.UserID, uc.Provider)
	s.forgetUser(uc.Org, uc.Provider, uc.UserID)
	s.audit(ctx, uc.Org, "system", "extdocs.user_token_dropped", map[string]any{"user_id": uc.UserID, "provider": string(uc.Provider), "reason": reason})
}

// delegatedKeys is the person's identity at the source, from their own token (short memory).
func (s *Service) delegatedKeys(ctx context.Context, c Connection, conn Connector, d Delegator, access, userID, email string) ([]string, bool) {
	k := ck(c.Org, c.Provider) + "|delegated|" + userID
	s.mu.Lock()
	if ci, ok := s.idents[k]; ok && s.cfg.Now().Before(ci.exp) {
		s.mu.Unlock()
		return ci.id.Keys, true
	}
	s.mu.Unlock()
	id, err := d.IdentityAs(ctx, access)
	if err != nil {
		return nil, false
	}
	// Where the source cannot list a person's groups with their own token, the company's app adds them. This only
	// widens which documents are CONSIDERED; each result is still asked at the source with the person's token.
	if _, ok := conn.(interface{ GroupsViaApp() bool }); ok {
		if app, err := conn.Identity(ctx, email); err == nil {
			id.Keys = uniq(append(id.Keys, app.Keys...))
		}
	}
	s.mu.Lock()
	s.idents[k] = cachedIdentity{id: id, exp: s.cfg.Now().Add(s.cfg.IdentityTTL)}
	s.mu.Unlock()
	return id.Keys, true
}

// searchDelegated answers for a person with their own token. used is false when they have none (the caller then falls
// back to the app, or shows nothing in "required" mode).
func (s *Service) searchDelegated(ctx context.Context, c Connection, conn Connector, d Delegator, q SearchQuery) (hits []Hit, used bool) {
	access, ok := s.userAccess(ctx, c, d, q.Person)
	if !ok {
		return nil, false
	}
	email, err := s.personEmail(ctx, c.Org, q.Person)
	if err != nil {
		return nil, false
	}
	keys, ok := s.delegatedKeys(ctx, c, conn, d, access, q.Person, email)
	if !ok {
		return nil, false
	}
	check := func(id string) bool { return s.stillReadableAs(ctx, c, conn, d, access, id) }
	hits, err = s.searchOne(ctx, c, check, keys, q)
	if err != nil {
		s.cfg.Log.Warn("extdocs: delegated search failed", "org", c.Org, "provider", c.Provider, "code", code(err))
		return nil, true // their own token worked for identity: do not widen to the app because a search failed
	}
	return hits, true
}

// stillReadableAs asks the source, with the person's own token. Anything but a clear yes is a no.
func (s *Service) stillReadableAs(ctx context.Context, c Connection, conn Connector, d Delegator, access, id string) bool {
	ok, err := d.CanReadAs(ctx, access, id)
	if err == nil {
		if !ok { // the index may hold old readers: read them again so the next search is right
			if it, ierr := conn.Item(ctx, id); ierr == nil {
				_ = s.apply(ctx, c, conn, it)
			}
		}
		return ok
	}
	if errors.Is(err, ErrGone) {
		if it, ierr := conn.Item(ctx, id); errors.Is(ierr, ErrGone) {
			_ = s.deleteTree(ctx, c.Org, c.Provider, id)
		} else if ierr == nil {
			_ = s.apply(ctx, c, conn, it)
		}
	}
	return false
}

// authURLBase builds an authorization address (shared by the connectors).
func authURL(base string, q url.Values) string {
	sep := "?"
	if strings.Contains(base, "?") {
		sep = "&"
	}
	return base + sep + q.Encode()
}

// AppURL is the address of the web app the callback returns people to.
func (s *Service) AppURL() string { return s.cfg.AppURL }
