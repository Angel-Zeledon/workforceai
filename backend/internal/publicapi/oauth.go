package publicapi

import (
	"context"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/base64"
	"errors"
	"fmt"
	"net/url"
	"slices"
	"strings"
	"time"
)

// OAuth 2.0 authorization code with PKCE (RFC 6749 + RFC 7636) for apps that act as the person who signs in.
//
//  1. The app sends the person's browser to the consent page of the platform with client_id (the app id), redirect_uri,
//     scope, state and a code_challenge (S256 only: "plain" is refused).
//  2. The person, already signed in to the platform, approves: Authorize runs as THAT person and returns the redirect with a
//     single-use code (5 minutes).
//  3. The app exchanges the code with the code_verifier: an access token (1 hour) and a refresh token (30 days, rotated at
//     each use; reusing an already rotated one revokes the whole family, the sign that it leaked).
//
// There are no client secrets: the apps are public clients, which is why PKCE and the exact redirect match are mandatory.

// Lifetimes.
const (
	CodeTTL    = 5 * time.Minute
	AccessTTL  = time.Hour
	RefreshTTL = 30 * 24 * time.Hour
)

// OAuth error codes (RFC 6749 section 5.2).
var (
	ErrInvalidRequest = errors.New("invalid_request")
	ErrInvalidGrant   = errors.New("invalid_grant")
	ErrInvalidScope   = errors.New("invalid_scope")
	ErrInvalidClient  = errors.New("invalid_client")
	ErrUnsupported    = errors.New("unsupported_grant_type")
)

// AuthorizeInput is what the consent page submits.
type AuthorizeInput struct {
	ClientID            string `json:"client_id"`
	RedirectURI         string `json:"redirect_uri"`
	Scope               string `json:"scope"` // space separated
	State               string `json:"state"`
	CodeChallenge       string `json:"code_challenge"`
	CodeChallengeMethod string `json:"code_challenge_method"`
}

// ConsentInfo is what the consent page shows before the person decides.
type ConsentInfo struct {
	AppName string   `json:"app_name"`
	Scopes  []string `json:"scopes"`
}

// Preview validates a request and returns what to show on the consent page.
func (s *Service) Preview(ctx context.Context, org string, in AuthorizeInput) (ConsentInfo, App, []string, error) {
	app, err := s.Store.Get(ctx, org, in.ClientID)
	if err != nil || !app.Active() || app.Kind != KindLive {
		return ConsentInfo{}, App{}, nil, ErrInvalidClient
	}
	// the redirect is compared exactly: an open redirect would hand the code to an attacker
	if !slices.Contains(app.RedirectURIs, in.RedirectURI) {
		return ConsentInfo{}, App{}, nil, ErrInvalidRequest
	}
	if in.CodeChallengeMethod != "S256" || len(in.CodeChallenge) < 43 || len(in.CodeChallenge) > 128 {
		return ConsentInfo{}, App{}, nil, ErrInvalidRequest
	}
	scopes := strings.Fields(in.Scope)
	if len(scopes) == 0 {
		scopes = slices.Clone(app.Scopes)
	}
	for _, sc := range scopes {
		if !slices.Contains(app.Scopes, sc) { // a person cannot authorize more than the administrator gave the app
			return ConsentInfo{}, App{}, nil, ErrInvalidScope
		}
	}
	return ConsentInfo{AppName: app.Name, Scopes: scopes}, app, scopes, nil
}

// Authorize records the person's approval and returns the URL to send the browser back to.
func (s *Service) Authorize(ctx context.Context, org, userID string, in AuthorizeInput) (string, error) {
	_, app, scopes, err := s.Preview(ctx, org, in)
	if err != nil {
		return "", err
	}
	code, err := randomToken("aic_")
	if err != nil {
		return "", err
	}
	if err := s.Store.PutCode(ctx, HashSecret(code), Code{OrgID: org, AppID: app.ID, UserID: userID, RedirectURI: in.RedirectURI,
		Challenge: in.CodeChallenge, Scopes: scopes, Expires: s.now().Add(CodeTTL)}); err != nil {
		return "", err
	}
	u, _ := url.Parse(in.RedirectURI)
	q := u.Query()
	q.Set("code", code)
	if in.State != "" {
		q.Set("state", in.State)
	}
	u.RawQuery = q.Encode()
	return u.String(), nil
}

// TokenInput is the body of POST /oauth/token (form encoded).
type TokenInput struct {
	GrantType    string
	Code         string
	CodeVerifier string
	RedirectURI  string
	ClientID     string
	RefreshToken string
}

// TokenSet is the answer of the token endpoint.
type TokenSet struct {
	AccessToken  string `json:"access_token"`
	TokenType    string `json:"token_type"`
	ExpiresIn    int    `json:"expires_in"`
	RefreshToken string `json:"refresh_token"`
	Scope        string `json:"scope"`
}

func s256(verifier string) string {
	h := sha256.Sum256([]byte(verifier))
	return base64.RawURLEncoding.EncodeToString(h[:])
}

func (s *Service) issue(ctx context.Context, org, appID, userID, family string, scopes []string) (TokenSet, error) {
	at, err := randomToken(PrefixUser)
	if err != nil {
		return TokenSet{}, err
	}
	rt, err := randomToken(PrefixRefresh)
	if err != nil {
		return TokenSet{}, err
	}
	now := s.now()
	if err := s.Store.PutToken(ctx, HashSecret(at), Token{OrgID: org, AppID: appID, UserID: userID, Family: family, Kind: "access", Scopes: scopes, Expires: now.Add(AccessTTL)}); err != nil {
		return TokenSet{}, err
	}
	if err := s.Store.PutToken(ctx, HashSecret(rt), Token{OrgID: org, AppID: appID, UserID: userID, Family: family, Kind: "refresh", Scopes: scopes, Expires: now.Add(RefreshTTL)}); err != nil {
		return TokenSet{}, err
	}
	return TokenSet{AccessToken: at, TokenType: "Bearer", ExpiresIn: int(AccessTTL.Seconds()), RefreshToken: rt, Scope: strings.Join(scopes, " ")}, nil
}

// Exchange handles the two grants of the token endpoint. org is not known to the caller: it comes from the code or the
// refresh token itself.
func (s *Service) Exchange(ctx context.Context, in TokenInput) (TokenSet, error) {
	switch in.GrantType {
	case "authorization_code":
		if in.Code == "" || in.CodeVerifier == "" || len(in.CodeVerifier) < 43 || len(in.CodeVerifier) > 128 {
			return TokenSet{}, ErrInvalidRequest
		}
		c, err := s.Store.TakeCode(ctx, "", HashSecret(in.Code))
		if err != nil || s.now().After(c.Expires) {
			return TokenSet{}, ErrInvalidGrant
		}
		if subtle.ConstantTimeCompare([]byte(s256(in.CodeVerifier)), []byte(c.Challenge)) != 1 || in.RedirectURI != c.RedirectURI || in.ClientID != c.AppID {
			return TokenSet{}, ErrInvalidGrant
		}
		app, err := s.Store.Get(ctx, c.OrgID, c.AppID)
		if err != nil || !app.Active() {
			return TokenSet{}, ErrInvalidClient
		}
		fam, err := randomToken("fam_")
		if err != nil {
			return TokenSet{}, err
		}
		return s.issue(ctx, c.OrgID, c.AppID, c.UserID, fam, c.Scopes)
	case "refresh_token":
		hash := HashSecret(in.RefreshToken)
		t, err := s.Store.LookupToken(ctx, hash)
		if err != nil || t.Kind != "refresh" || t.Revoked || s.now().After(t.Expires) || in.ClientID != t.AppID {
			return TokenSet{}, ErrInvalidGrant
		}
		if t.Used { // an already rotated refresh token came back: somebody copied it
			_ = s.Store.RevokeFamily(ctx, t.OrgID, t.Family)
			return TokenSet{}, ErrInvalidGrant
		}
		app, err := s.Store.Get(ctx, t.OrgID, t.AppID)
		if err != nil || !app.Active() {
			return TokenSet{}, ErrInvalidClient
		}
		if err := s.Store.MarkUsed(ctx, t.OrgID, hash); err != nil {
			return TokenSet{}, err
		}
		sc := []string{}
		for _, x := range t.Scopes { // a refresh never widens: and drops what the app no longer holds
			if slices.Contains(app.Scopes, x) {
				sc = append(sc, x)
			}
		}
		return s.issue(ctx, t.OrgID, t.AppID, t.UserID, t.Family, sc)
	}
	return TokenSet{}, fmt.Errorf("%w", ErrUnsupported)
}
