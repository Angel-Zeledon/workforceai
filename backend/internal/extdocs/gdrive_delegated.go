package extdocs

import (
	"context"
	"encoding/json"
	"net/http"
	"net/url"
	"strings"
	"time"
)

// Google Drive on behalf of a person: their own OAuth grant (authorization code with PKCE, offline access, read-only
// Drive). The company registers an OAuth client in its Google Cloud project and gives its id and secret; people then
// consent for themselves. Drive answers every question about a file as that person.

const (
	gOAuthAuth   = "https://accounts.google.com/o/oauth2/v2/auth"
	gOAuthRevoke = "https://oauth2.googleapis.com/revoke"
	gUserInfo    = "https://openidconnect.googleapis.com/v1/userinfo"
	gUserScopes  = scopeDrive + " openid email"
)

var _ Delegator = (*DriveAPI)(nil)

func (d *DriveAPI) Ready() bool { return d.OAuthClientID != "" && d.OAuthClientSecret != "" }

func (d *DriveAPI) oauthURL(override, def string) string {
	if override != "" {
		return override
	}
	return def
}

func (d *DriveAPI) AuthURL(redirect, state, challenge, loginHint string) (string, error) {
	if !d.Ready() {
		return "", ErrInvalid
	}
	q := url.Values{"client_id": {d.OAuthClientID}, "response_type": {"code"}, "redirect_uri": {redirect}, "scope": {gUserScopes},
		"state": {state}, "code_challenge": {challenge}, "code_challenge_method": {"S256"}, "access_type": {"offline"}, "prompt": {"consent"},
		"login_hint": {loginHint}, "include_granted_scopes": {"false"}}
	return authURL(d.oauthURL(d.OAuthAuthURL, gOAuthAuth), q), nil
}

func (d *DriveAPI) tokenCall(ctx context.Context, form url.Values) (UserToken, error) {
	form.Set("client_id", d.OAuthClientID)
	form.Set("client_secret", d.OAuthClientSecret)
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, d.TokenURL, strings.NewReader(form.Encode()))
	if err != nil {
		return UserToken{}, ErrInvalid
	}
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	resp, err := d.client().Do(req)
	if err != nil {
		return UserToken{}, ErrUnavailable
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusBadRequest || resp.StatusCode == http.StatusUnauthorized || resp.StatusCode == http.StatusForbidden {
		return UserToken{}, ErrAuth // invalid_grant: the person revoked it, or the code was used
	}
	if resp.StatusCode != http.StatusOK {
		return UserToken{}, ErrUnavailable
	}
	var out struct {
		Access  string `json:"access_token"`
		Refresh string `json:"refresh_token"`
		Expires int    `json:"expires_in"`
	}
	if json.NewDecoder(resp.Body).Decode(&out) != nil || out.Access == "" {
		return UserToken{}, ErrUnavailable
	}
	if out.Expires <= 0 {
		out.Expires = 3600
	}
	return UserToken{Access: out.Access, Refresh: out.Refresh, Expiry: d.now().Add(time.Duration(out.Expires) * time.Second)}, nil
}

func (d *DriveAPI) Exchange(ctx context.Context, code, verifier, redirect string) (UserToken, error) {
	return d.tokenCall(ctx, url.Values{"grant_type": {"authorization_code"}, "code": {code}, "redirect_uri": {redirect}, "code_verifier": {verifier}})
}

func (d *DriveAPI) Refresh(ctx context.Context, refresh string) (UserToken, error) {
	return d.tokenCall(ctx, url.Values{"grant_type": {"refresh_token"}, "refresh_token": {refresh}})
}

// Revoke closes the grant at Google (the refresh token, which also ends the access tokens made from it).
func (d *DriveAPI) Revoke(ctx context.Context, t UserToken) error {
	tok := t.Refresh
	if tok == "" {
		tok = t.Access
	}
	if tok == "" {
		return nil
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, d.oauthURL(d.OAuthRevokeURL, gOAuthRevoke), strings.NewReader(url.Values{"token": {tok}}.Encode()))
	if err != nil {
		return ErrInvalid
	}
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	resp, err := d.client().Do(req)
	if err != nil {
		return ErrUnavailable
	}
	_ = resp.Body.Close()
	return nil
}

func (d *DriveAPI) asUser(ctx context.Context, access, u string) (*http.Response, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, u, nil)
	if err != nil {
		return nil, ErrInvalid
	}
	req.Header.Set("Authorization", "Bearer "+access)
	resp, err := d.client().Do(req)
	if err != nil {
		return nil, ErrUnavailable
	}
	return resp, nil
}

func (d *DriveAPI) WhoAmI(ctx context.Context, access string) ([]string, error) {
	resp, err := d.asUser(ctx, access, d.oauthURL(d.UserInfoURL, gUserInfo))
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, statusErr(resp.StatusCode)
	}
	var u struct {
		Email    string `json:"email"`
		Verified bool   `json:"email_verified"`
	}
	if json.NewDecoder(resp.Body).Decode(&u) != nil || u.Email == "" || !u.Verified {
		return nil, ErrAuth
	}
	return []string{strings.ToLower(u.Email)}, nil
}

// IdentityAs: with their own token a person's address and Workspace domain are known; their groups are read by the
// company's app (see GroupsViaApp), and every result is still asked at Drive with the person's token.
func (d *DriveAPI) IdentityAs(ctx context.Context, access string) (Identity, error) {
	accts, err := d.WhoAmI(ctx, access)
	if err != nil {
		return Identity{}, err
	}
	keys := []string{UserKey(accts[0]), KeyAnyone}
	if _, dom, ok := strings.Cut(accts[0], "@"); ok && (d.Domain == "" || dom == d.Domain) {
		keys = append(keys, DomainKey(dom))
	}
	return Identity{Keys: uniq(lowerAll(keys))}, nil
}

// GroupsViaApp marks that the person's groups come from the company's app.
func (d *DriveAPI) GroupsViaApp() bool { return true }

func (d *DriveAPI) CanReadAs(ctx context.Context, access, id string) (bool, error) {
	resp, err := d.asUser(ctx, access, d.driveBase()+"/files/"+url.PathEscape(id)+"?supportsAllDrives=true&fields=id,trashed")
	if err != nil {
		return false, err
	}
	defer resp.Body.Close()
	switch resp.StatusCode {
	case http.StatusOK:
		var f struct {
			Trashed bool `json:"trashed"`
		}
		if json.NewDecoder(resp.Body).Decode(&f) != nil {
			return false, ErrUnavailable
		}
		if f.Trashed {
			return false, ErrGone
		}
		return true, nil
	case http.StatusNotFound:
		return false, ErrGone
	case http.StatusForbidden:
		return false, nil
	case http.StatusUnauthorized:
		return false, ErrAuth
	default:
		return false, ErrUnavailable
	}
}
