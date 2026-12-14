package gmailaddon

import (
	"context"
	"crypto"
	"crypto/rsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"math/big"
	"net/http"
	"strings"
	"sync"
	"time"
)

// Claims are the parts of a Google ID token the add-on identity uses.
type Claims struct {
	Issuer        string
	Audience      string
	Subject       string
	Email         string
	EmailVerified bool
	HostedDomain  string // hd: the Google Workspace domain of the account ("" for a consumer account)
	Expires       time.Time
	IssuedAt      time.Time
}

// Verifier checks a Google ID token and returns its claims. The Apps Script glue of the add-on sends the token of
// ScriptApp.getIdentityToken(): it proves who the person is without the platform ever holding a Gmail credential.
type Verifier interface {
	Verify(ctx context.Context, token, audience string) (Claims, error)
}

// Errors of the token check. None says which part failed to the caller.
var ErrToken = errors.New("gmailaddon: invalid Google identity token")

// GoogleVerifier verifies RS256 ID tokens against Google's published keys (JWKS), caching them.
type GoogleVerifier struct {
	JWKSURL string // default https://www.googleapis.com/oauth2/v3/certs (tests point it to a fake)
	HTTP    *http.Client
	Now     func() time.Time

	mu      sync.Mutex
	keys    map[string]*rsa.PublicKey
	fetched time.Time
}

const (
	defaultJWKS = "https://www.googleapis.com/oauth2/v3/certs"
	keysTTL     = time.Hour
	minRefetch  = time.Minute
	maxSkew     = 2 * time.Minute
)

func (v *GoogleVerifier) now() time.Time {
	if v.Now != nil {
		return v.Now()
	}
	return time.Now()
}

func (v *GoogleVerifier) key(ctx context.Context, kid string) (*rsa.PublicKey, error) {
	v.mu.Lock()
	defer v.mu.Unlock()
	if k, ok := v.keys[kid]; ok && v.now().Sub(v.fetched) < keysTTL {
		return k, nil
	}
	// unknown kid or stale: refetch, but not more than once a minute (a forged kid must not make us hammer Google)
	if v.keys != nil && v.now().Sub(v.fetched) < minRefetch {
		return nil, ErrToken
	}
	u := v.JWKSURL
	if u == "" {
		u = defaultJWKS
	}
	cl := v.HTTP
	if cl == nil {
		cl = &http.Client{Timeout: 6 * time.Second}
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, u, nil)
	if err != nil {
		return nil, err
	}
	res, err := cl.Do(req)
	if err != nil {
		return nil, errors.New("gmailaddon: Google keys unreachable")
	}
	defer res.Body.Close()
	raw, err := io.ReadAll(io.LimitReader(res.Body, 1<<20))
	if err != nil || res.StatusCode != 200 {
		return nil, errors.New("gmailaddon: Google keys unavailable")
	}
	var set struct {
		Keys []struct {
			Kid string `json:"kid"`
			Kty string `json:"kty"`
			N   string `json:"n"`
			E   string `json:"e"`
		} `json:"keys"`
	}
	if err := json.Unmarshal(raw, &set); err != nil {
		return nil, errors.New("gmailaddon: Google keys unreadable")
	}
	keys := map[string]*rsa.PublicKey{}
	for _, k := range set.Keys {
		if k.Kty != "RSA" {
			continue
		}
		n, err1 := base64.RawURLEncoding.DecodeString(k.N)
		e, err2 := base64.RawURLEncoding.DecodeString(k.E)
		if err1 != nil || err2 != nil || len(e) == 0 || len(e) > 4 {
			continue
		}
		ei := 0
		for _, b := range e {
			ei = ei<<8 | int(b)
		}
		keys[k.Kid] = &rsa.PublicKey{N: new(big.Int).SetBytes(n), E: ei}
	}
	v.keys, v.fetched = keys, v.now()
	if k, ok := keys[kid]; ok {
		return k, nil
	}
	return nil, ErrToken
}

// Verify checks the signature, the issuer, the audience (the OAuth client id the administrator registered), the
// expiry and returns the claims. The e-mail and the workspace are checked by the caller against the organization.
func (v *GoogleVerifier) Verify(ctx context.Context, token, audience string) (Claims, error) {
	parts := strings.Split(strings.TrimSpace(token), ".")
	if len(parts) != 3 || audience == "" || len(token) > 8192 {
		return Claims{}, ErrToken
	}
	hb, err1 := base64.RawURLEncoding.DecodeString(parts[0])
	pb, err2 := base64.RawURLEncoding.DecodeString(parts[1])
	sb, err3 := base64.RawURLEncoding.DecodeString(parts[2])
	if err1 != nil || err2 != nil || err3 != nil {
		return Claims{}, ErrToken
	}
	var h struct {
		Alg string `json:"alg"`
		Kid string `json:"kid"`
	}
	if json.Unmarshal(hb, &h) != nil || h.Alg != "RS256" || h.Kid == "" { // "none" and HMAC tokens are never accepted
		return Claims{}, ErrToken
	}
	key, err := v.key(ctx, h.Kid)
	if err != nil {
		if errors.Is(err, ErrToken) {
			return Claims{}, ErrToken
		}
		return Claims{}, err
	}
	sum := sha256.Sum256([]byte(parts[0] + "." + parts[1]))
	if rsa.VerifyPKCS1v15(key, crypto.SHA256, sum[:], sb) != nil {
		return Claims{}, ErrToken
	}
	var p struct {
		Iss           string          `json:"iss"`
		Aud           json.RawMessage `json:"aud"`
		Sub           string          `json:"sub"`
		Email         string          `json:"email"`
		EmailVerified any             `json:"email_verified"`
		HD            string          `json:"hd"`
		Exp           int64           `json:"exp"`
		Iat           int64           `json:"iat"`
	}
	if json.Unmarshal(pb, &p) != nil {
		return Claims{}, ErrToken
	}
	if p.Iss != "accounts.google.com" && p.Iss != "https://accounts.google.com" {
		return Claims{}, ErrToken
	}
	var aud string
	if json.Unmarshal(p.Aud, &aud) != nil {
		var many []string
		if json.Unmarshal(p.Aud, &many) != nil || len(many) != 1 {
			return Claims{}, ErrToken
		}
		aud = many[0]
	}
	if aud != audience {
		return Claims{}, ErrToken
	}
	now := v.now()
	exp := time.Unix(p.Exp, 0)
	iat := time.Unix(p.Iat, 0)
	if p.Exp == 0 || now.After(exp.Add(maxSkew)) || (p.Iat != 0 && iat.After(now.Add(maxSkew))) {
		return Claims{}, ErrToken
	}
	verified := false
	switch x := p.EmailVerified.(type) {
	case bool:
		verified = x
	case string:
		verified = x == "true"
	}
	return Claims{Issuer: p.Iss, Audience: aud, Subject: p.Sub, Email: strings.ToLower(strings.TrimSpace(p.Email)), EmailVerified: verified,
		HostedDomain: strings.ToLower(strings.TrimSpace(p.HD)), Expires: exp, IssuedAt: iat}, nil
}
