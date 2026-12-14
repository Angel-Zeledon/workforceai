package kms

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"net/http"
	"net/url"
	"regexp"
	"strings"
	"sync"
	"time"
)

// Azure is Azure Key Vault (wrap / unwrap with an RSA key, RSA-OAEP-256). The key reference is the customer's key URL
// (https://VAULT.vault.azure.net/keys/NAME[/VERSION]). A ciphertext carries the exact key version that wrapped it, so a key the
// customer rotates still opens what it wrapped before.
type Azure struct {
	// Token returns an access token for https://vault.azure.net of the platform's application.
	Token func(ctx context.Context) (string, error)
	HTTP  *http.Client
	// AllowHost relaxes the host check (tests only).
	AllowHost func(host string) bool
}

var azHost = regexp.MustCompile(`^[a-z0-9][a-z0-9\-]{1,22}[a-z0-9]\.(vault\.azure\.net|vault\.azure\.cn|vault\.usgovcloudapi\.net|vault\.microsoftazure\.de|managedhsm\.azure\.net)$`)
var azPath = regexp.MustCompile(`^/keys/[A-Za-z0-9\-]{1,127}(/[A-Za-z0-9]{32})?$`)

func (a *Azure) parse(ref string) (*url.URL, error) {
	u, err := url.Parse(ref)
	if err != nil || (u.Scheme != "https" && !(a.AllowHost != nil && u.Scheme == "http")) || u.RawQuery != "" || u.User != nil || !azPath.MatchString(u.Path) {
		return nil, ErrBadKeyRef
	}
	if !azHost.MatchString(u.Host) && !(a.AllowHost != nil && a.AllowHost(u.Host)) {
		return nil, ErrBadKeyRef
	}
	return u, nil
}

func (a *Azure) call(ctx context.Context, u *url.URL, op string, in map[string]any) (map[string]any, error) {
	tok, err := a.Token(ctx)
	if err != nil || tok == "" {
		return nil, unavailable("azure: the platform has no Azure credentials", 0)
	}
	req, _, err := jsonReq(ctx, http.MethodPost, u.Scheme+"://"+u.Host+u.Path+"/"+op+"?api-version=7.4", in)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Authorization", "Bearer "+tok)
	status, body, err := newHTTP(a.HTTP).do(req)
	if err != nil {
		return nil, err
	}
	if status == http.StatusOK {
		var out map[string]any
		if json.Unmarshal(body, &out) != nil {
			return nil, unavailable("azure: unreadable answer", status)
		}
		return out, nil
	}
	var e struct {
		Error struct{ Code string } `json:"error"`
	}
	_ = json.Unmarshal(body, &e)
	switch {
	case status == http.StatusForbidden, status == http.StatusNotFound,
		status == http.StatusBadRequest && (e.Error.Code == "BadParameter" || e.Error.Code == "KeyDisabled" || e.Error.Code == "Forbidden"):
		return nil, revoked("azure: " + e.Error.Code)
	}
	return nil, unavailable("azure: "+e.Error.Code, status)
}

func (a *Azure) Encrypt(ctx context.Context, keyRef string, plain []byte) ([]byte, error) {
	u, err := a.parse(keyRef)
	if err != nil {
		return nil, err
	}
	out, err := a.call(ctx, u, "wrapkey", map[string]any{"alg": "RSA-OAEP-256", "value": base64.RawURLEncoding.EncodeToString(plain)})
	if err != nil {
		return nil, err
	}
	v, _ := out["value"].(string)
	kid, _ := out["kid"].(string)
	raw, err := base64.RawURLEncoding.DecodeString(v)
	if err != nil || len(raw) == 0 || kid == "" {
		return nil, unavailable("azure: no ciphertext", 200)
	}
	return append([]byte(kid+"\x00"), raw...), nil
}

func (a *Azure) Decrypt(ctx context.Context, keyRef string, ct []byte) ([]byte, error) {
	ref, err := a.parse(keyRef)
	if err != nil {
		return nil, err
	}
	kid, raw, ok := strings.Cut(string(ct), "\x00")
	if !ok {
		return nil, unavailable("azure: the wrapped key has no key version", 0)
	}
	ku, err := a.parse(kid)
	if err != nil || ku.Host != ref.Host || keyBase(ku.Path) != keyBase(ref.Path) {
		return nil, ErrBadKeyRef // a ciphertext cannot point the call at another vault or key
	}
	out, err := a.call(ctx, ku, "unwrapkey", map[string]any{"alg": "RSA-OAEP-256", "value": base64.RawURLEncoding.EncodeToString([]byte(raw))})
	if err != nil {
		return nil, err
	}
	v, _ := out["value"].(string)
	b, err := base64.RawURLEncoding.DecodeString(v)
	if err != nil || len(b) == 0 {
		return nil, unavailable("azure: no plaintext", 200)
	}
	return b, nil
}

// keyBase is "/keys/NAME" of a key path (without the version).
func keyBase(p string) string { return strings.Join(strings.SplitN(p, "/", 4)[:3], "/") }

// AzureClientCredentials is the token source of an Azure AD application (client credentials) for Key Vault. loginURL "" is
// https://login.microsoftonline.com.
func AzureClientCredentials(tenant, clientID, secret, loginURL string, hc *http.Client) func(context.Context) (string, error) {
	if loginURL == "" {
		loginURL = "https://login.microsoftonline.com"
	}
	var mu sync.Mutex
	var tok string
	var exp time.Time
	h := newHTTP(hc)
	return func(ctx context.Context) (string, error) {
		mu.Lock()
		defer mu.Unlock()
		if tok != "" && time.Now().Before(exp.Add(-time.Minute)) {
			return tok, nil
		}
		form := url.Values{"grant_type": {"client_credentials"}, "client_id": {clientID}, "client_secret": {secret}, "scope": {"https://vault.azure.net/.default"}}
		return fetchToken(ctx, h, loginURL+"/"+url.PathEscape(tenant)+"/oauth2/v2.0/token", form, &tok, &exp)
	}
}
