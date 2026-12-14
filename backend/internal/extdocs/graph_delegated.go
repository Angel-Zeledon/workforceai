package extdocs

import (
	"context"
	"encoding/json"
	"net/http"
	"net/url"
	"strings"
	"time"
)

// Microsoft 365 on behalf of a person: the same app registration the company already made, with DELEGATED permissions
// (Files.Read.All, Sites.Read.All, User.Read, offline_access) and the platform's callback registered as a redirect.
// Two ways in, both producing a Graph token of the person:
//
//   - the consent flow (authorization code with PKCE): the person signs in at Microsoft and agrees;
//   - On-Behalf-Of (OnBehalfOf): the person's Entra access token for this platform's API is traded for a Graph token,
//     with no extra consent screen when the company consented for everybody.
//
// Microsoft Graph then answers every question about a document as that person: a document they cannot open is a 403/404.

const graphDelegatedScopes = "offline_access User.Read Files.Read.All Sites.Read.All"

var _ Delegator = (*Graph)(nil)

// Ready: a personal account needs the app registration (client and secret).
func (g *Graph) Ready() bool { return g.TenantID != "" && g.ClientID != "" && g.ClientSecret != "" }

func (g *Graph) authRoot() string {
	base := g.AuthBase
	if base == "" {
		base = graphAuthBase
	}
	return strings.TrimRight(base, "/") + "/" + url.PathEscape(g.TenantID) + "/oauth2/v2.0"
}

func (g *Graph) AuthURL(redirect, state, challenge, loginHint string) (string, error) {
	if !g.Ready() {
		return "", ErrInvalid
	}
	q := url.Values{"client_id": {g.ClientID}, "response_type": {"code"}, "redirect_uri": {redirect}, "response_mode": {"query"},
		"scope": {graphDelegatedScopes}, "state": {state}, "code_challenge": {challenge}, "code_challenge_method": {"S256"}, "login_hint": {loginHint}}
	return authURL(g.authRoot()+"/authorize", q), nil
}

// tokenCall posts a form to the token endpoint and reads the answer. A refusal of the grant is ErrAuth (the person has to
// connect again); the provider's own text never leaves.
func (g *Graph) tokenCall(ctx context.Context, form url.Values) (UserToken, error) {
	form.Set("client_id", g.ClientID)
	form.Set("client_secret", g.ClientSecret)
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, g.authRoot()+"/token", strings.NewReader(form.Encode()))
	if err != nil {
		return UserToken{}, ErrInvalid
	}
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	resp, err := g.client().Do(req)
	if err != nil {
		return UserToken{}, ErrUnavailable
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusBadRequest || resp.StatusCode == http.StatusUnauthorized || resp.StatusCode == http.StatusForbidden {
		return UserToken{}, ErrAuth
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
	return UserToken{Access: out.Access, Refresh: out.Refresh, Expiry: g.now().Add(time.Duration(out.Expires) * time.Second)}, nil
}

func (g *Graph) Exchange(ctx context.Context, code, verifier, redirect string) (UserToken, error) {
	return g.tokenCall(ctx, url.Values{"grant_type": {"authorization_code"}, "code": {code}, "redirect_uri": {redirect},
		"code_verifier": {verifier}, "scope": {graphDelegatedScopes}})
}

func (g *Graph) Refresh(ctx context.Context, refresh string) (UserToken, error) {
	return g.tokenCall(ctx, url.Values{"grant_type": {"refresh_token"}, "refresh_token": {refresh}, "scope": {graphDelegatedScopes}})
}

// OnBehalfOf trades the person's Entra access token (issued for this platform's API) for a Graph token of the same person.
func (g *Graph) OnBehalfOf(ctx context.Context, assertion string) (UserToken, error) {
	return g.tokenCall(ctx, url.Values{"grant_type": {"urn:ietf:params:oauth:grant-type:jwt-bearer"}, "assertion": {assertion},
		"requested_token_use": {"on_behalf_of"}, "scope": {graphDelegatedScopes}})
}

// Revoke: Microsoft has no per-token revocation for a person's refresh token (an administrator revokes the sessions).
// What is done is deleting it here; the access token dies within the hour.
func (g *Graph) Revoke(context.Context, UserToken) error { return nil }

// asUser sends a GET with the person's token.
func (g *Graph) asUser(ctx context.Context, access, u string) (*http.Response, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, u, nil)
	if err != nil {
		return nil, ErrInvalid
	}
	req.Header.Set("Authorization", "Bearer "+access)
	req.Header.Set("Accept", "application/json")
	resp, err := g.client().Do(req)
	if err != nil {
		return nil, ErrUnavailable
	}
	return resp, nil
}

func (g *Graph) userJSON(ctx context.Context, access, u string, out any) error {
	resp, err := g.asUser(ctx, access, u)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return statusErr(resp.StatusCode)
	}
	if json.NewDecoder(resp.Body).Decode(out) != nil {
		return ErrUnavailable
	}
	return nil
}

type graphMe struct {
	ID       string `json:"id"`
	Mail     string `json:"mail"`
	UPN      string `json:"userPrincipalName"`
	UserType string `json:"userType"`
}

func (g *Graph) me(ctx context.Context, access string) (graphMe, error) {
	var m graphMe
	err := g.userJSON(ctx, access, g.base()+"/me?$select=id,mail,userPrincipalName,userType", &m)
	return m, err
}

func (g *Graph) WhoAmI(ctx context.Context, access string) ([]string, error) {
	m, err := g.me(ctx, access)
	if err != nil {
		return nil, err
	}
	var out []string
	for _, a := range []string{m.Mail, m.UPN} {
		if strings.Contains(a, "@") {
			out = append(out, strings.ToLower(a))
		}
	}
	if len(out) == 0 {
		return nil, ErrAuth
	}
	return out, nil
}

// IdentityAs reads the person's keys with their own token: their address, directory id and every group they are in.
func (g *Graph) IdentityAs(ctx context.Context, access string) (Identity, error) {
	m, err := g.me(ctx, access)
	if err != nil {
		return Identity{}, err
	}
	keys := []string{UserIDKey(m.ID), UserKey(m.Mail), UserKey(m.UPN), KeyAnyone}
	if !strings.EqualFold(m.UserType, "Guest") {
		keys = append(keys, KeyOrg)
	}
	next := g.base() + "/me/transitiveMemberOf?$select=id,mail&$top=999"
	for i := 0; next != "" && i < maxPages; i++ {
		var page struct {
			Value []struct {
				ID   string `json:"id"`
				Mail string `json:"mail"`
			} `json:"value"`
			Next string `json:"@odata.nextLink"`
		}
		if err := g.userJSON(ctx, access, next, &page); err != nil {
			return Identity{}, err
		}
		for _, v := range page.Value {
			if v.ID != "" {
				keys = append(keys, GroupKey(v.ID))
			}
			if v.Mail != "" {
				keys = append(keys, GroupKey(v.Mail))
			}
		}
		next = page.Next
	}
	return Identity{Keys: uniq(lowerAll(keys))}, nil
}

// CanReadAs asks Graph for the item with the person's token: Graph itself answers with their permissions.
func (g *Graph) CanReadAs(ctx context.Context, access, id string) (bool, error) {
	d, i, ok := splitRef(id)
	if !ok {
		return false, ErrGone
	}
	resp, err := g.asUser(ctx, access, g.base()+"/drives/"+url.PathEscape(d)+"/items/"+url.PathEscape(i)+"?$select=id,deleted")
	if err != nil {
		return false, err
	}
	defer resp.Body.Close()
	switch resp.StatusCode {
	case http.StatusOK:
		var it struct {
			Deleted json.RawMessage `json:"deleted"`
		}
		if json.NewDecoder(resp.Body).Decode(&it) != nil {
			return false, ErrUnavailable
		}
		if len(it.Deleted) > 0 && string(it.Deleted) != "null" {
			return false, ErrGone
		}
		return true, nil
	case http.StatusNotFound:
		return false, ErrGone // not there for this person (Graph hides what one cannot open)
	case http.StatusForbidden:
		return false, nil
	case http.StatusUnauthorized:
		return false, ErrAuth
	default:
		return false, ErrUnavailable
	}
}
