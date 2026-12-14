package m365

import (
	"context"
	"crypto"
	"crypto/rsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"slices"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/sso"
)

// Microsoft's public endpoints (overridable for tests).
const (
	BotKeysURL   = "https://login.botframework.com/v1/.well-known/keys"
	BotIssuer    = "https://api.botframework.com"
	EntraKeysURL = "https://login.microsoftonline.com/common/discovery/v2.0/keys"
)

// Errors of token validation. They are coarse on the wire: the caller only learns "unauthorized".
var (
	ErrToken      = errors.New("m365: invalid token")
	ErrExpired    = errors.New("m365: token expired")
	ErrIssuer     = errors.New("m365: unexpected issuer")
	ErrAudience   = errors.New("m365: unexpected audience")
	ErrServiceURL = errors.New("m365: the service URL does not match the token")
	ErrScope      = errors.New("m365: missing scope")
)

var b64 = base64.RawURLEncoding

// Keys fetches and caches Microsoft's signing keys: an hour, and at most one forced refresh a minute when a token names a
// key we do not know (rotation), so a forged kid cannot make the server hammer Microsoft.
type Keys struct {
	HC  *http.Client
	Now func() time.Time

	mu    sync.Mutex
	cache map[string]keyEntry
}

type keyEntry struct {
	ks      sso.KeySet
	fetched time.Time
}

func (k *Keys) now() time.Time {
	if k.Now != nil {
		return k.Now()
	}
	return time.Now()
}

func (k *Keys) get(ctx context.Context, uri string, force bool) (sso.KeySet, error) {
	k.mu.Lock()
	e, ok := k.cache[uri]
	k.mu.Unlock()
	age := k.now().Sub(e.fetched)
	if ok && age < time.Hour && (!force || age < time.Minute) {
		return e.ks, nil
	}
	hc := k.HC
	if hc == nil {
		hc = &http.Client{Timeout: 10 * time.Second}
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, uri, nil)
	if err != nil {
		return sso.KeySet{}, err
	}
	resp, err := hc.Do(req)
	if err == nil {
		defer resp.Body.Close()
		if resp.StatusCode != http.StatusOK {
			err = fmt.Errorf("m365: keys: HTTP %d", resp.StatusCode)
		}
	}
	var raw []byte
	if err == nil {
		raw, err = io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	}
	var ks sso.KeySet
	if err == nil {
		ks, err = sso.ParseJWKS(raw)
	}
	if err != nil {
		if ok {
			return e.ks, nil // keep serving the last good set while Microsoft is unreachable
		}
		return sso.KeySet{}, err
	}
	k.mu.Lock()
	if k.cache == nil {
		k.cache = map[string]keyEntry{}
	}
	k.cache[uri] = keyEntry{ks: ks, fetched: k.now()}
	k.mu.Unlock()
	return ks, nil
}

// verify checks the signature (RS256 only: never "none", never HMAC) and the time window, and returns the claims.
func (k *Keys) verify(ctx context.Context, raw, keysURL string) (map[string]any, error) {
	parts := strings.Split(raw, ".")
	if len(parts) != 3 || len(raw) > 16<<10 {
		return nil, ErrToken
	}
	hb, e1 := b64.DecodeString(parts[0])
	pb, e2 := b64.DecodeString(parts[1])
	sb, e3 := b64.DecodeString(parts[2])
	if e1 != nil || e2 != nil || e3 != nil {
		return nil, ErrToken
	}
	var hdr struct {
		Alg  string   `json:"alg"`
		Kid  string   `json:"kid"`
		Crit []string `json:"crit"`
	}
	if json.Unmarshal(hb, &hdr) != nil || hdr.Alg != "RS256" || len(hdr.Crit) > 0 || hdr.Kid == "" {
		return nil, ErrToken
	}
	find := func(ks sso.KeySet) *rsa.PublicKey {
		for _, key := range ks.Keys {
			if key.ID == hdr.Kid && key.Alg == "RS256" {
				if pub, ok := key.Pub.(*rsa.PublicKey); ok {
					return pub
				}
			}
		}
		return nil
	}
	ks, err := k.get(ctx, keysURL, false)
	if err != nil {
		return nil, ErrToken
	}
	pub := find(ks)
	if pub == nil {
		if ks, err = k.get(ctx, keysURL, true); err != nil {
			return nil, ErrToken
		}
		if pub = find(ks); pub == nil {
			return nil, ErrToken
		}
	}
	digest := sha256.Sum256([]byte(parts[0] + "." + parts[1]))
	if rsa.VerifyPKCS1v15(pub, crypto.SHA256, digest[:], sb) != nil {
		return nil, ErrToken
	}
	var claims map[string]any
	if json.Unmarshal(pb, &claims) != nil {
		return nil, ErrToken
	}
	const skew = 2 * time.Minute
	now := k.now()
	exp, ok := numClaim(claims, "exp")
	if !ok || !now.Before(time.Unix(exp, 0).Add(skew)) {
		return nil, ErrExpired
	}
	if nbf, ok := numClaim(claims, "nbf"); ok && time.Unix(nbf, 0).After(now.Add(skew)) {
		return nil, ErrToken
	}
	return claims, nil
}

func numClaim(c map[string]any, name string) (int64, bool) {
	f, ok := c[name].(float64)
	return int64(f), ok
}

func strClaim(c map[string]any, name string) string {
	s, _ := c[name].(string)
	return s
}

func audClaim(c map[string]any) []string {
	switch v := c["aud"].(type) {
	case string:
		return []string{v}
	case []any:
		var out []string
		for _, a := range v {
			if s, ok := a.(string); ok {
				out = append(out, s)
			}
		}
		return out
	}
	return nil
}

// NormalizeServiceURL makes two spellings of the same service URL equal (case, trailing slash).
func NormalizeServiceURL(u string) string {
	return strings.TrimRight(strings.ToLower(strings.TrimSpace(u)), "/")
}

// Verifier validates the two kinds of Microsoft token this package accepts.
type Verifier struct {
	Keys *Keys
	// BotAppID is the application (client) id of the bot registration: the audience of every Bot Framework token.
	BotAppID string
	// AddinAudiences are the audiences an add-in token may carry (the application id of the add-in and its api:// URI).
	AddinAudiences []string
	BotKeysURL     string
	EntraKeysURL   string
	// AuthorityURL is the sign-in host of Microsoft (tests point it at a fake).
	AuthorityURL string
}

func (v *Verifier) authority() string {
	if v.AuthorityURL != "" {
		return strings.TrimRight(v.AuthorityURL, "/")
	}
	return "https://login.microsoftonline.com"
}

func (v *Verifier) botKeys() string {
	if v.BotKeysURL != "" {
		return v.BotKeysURL
	}
	return BotKeysURL
}

func (v *Verifier) entraKeys() string {
	if v.EntraKeysURL != "" {
		return v.EntraKeysURL
	}
	return EntraKeysURL
}

// BotToken validates the "Authorization: Bearer" of an activity posted by the Bot Framework: signed by Microsoft's keys, issued by
// the Bot Framework for THIS bot, and for the very service URL the activity names (so a token cannot be replayed with an activity
// that points our replies somewhere else).
func (v *Verifier) BotToken(ctx context.Context, authorization, serviceURL string) error {
	raw, ok := bearerOf(authorization)
	if !ok || v.BotAppID == "" {
		return ErrToken
	}
	c, err := v.Keys.verify(ctx, raw, v.botKeys())
	if err != nil {
		return err
	}
	if strClaim(c, "iss") != BotIssuer {
		return ErrIssuer
	}
	if !slices.Contains(audClaim(c), v.BotAppID) {
		return ErrAudience
	}
	if su := strClaim(c, "serviceurl"); su == "" || NormalizeServiceURL(su) != NormalizeServiceURL(serviceURL) {
		return ErrServiceURL
	}
	return nil
}

// Caller is who an add-in token says is calling.
type Caller struct {
	TenantID string
	OID      string
	Email    string
	Name     string
}

// AddinToken validates the Entra access token an add-in obtains with Office SSO: signed by Microsoft, a v2 token whose issuer is the
// tenant it names (tid), for the add-in's own audience, with the delegated scope access_as_user.
func (v *Verifier) AddinToken(ctx context.Context, authorization string) (Caller, error) {
	raw, ok := bearerOf(authorization)
	if !ok || len(v.AddinAudiences) == 0 {
		return Caller{}, ErrToken
	}
	c, err := v.Keys.verify(ctx, raw, v.entraKeys())
	if err != nil {
		return Caller{}, err
	}
	tid := strings.ToLower(strClaim(c, "tid"))
	if tid == "" || strClaim(c, "iss") != "https://login.microsoftonline.com/"+strClaim(c, "tid")+"/v2.0" {
		return Caller{}, ErrIssuer
	}
	okAud := false
	for _, a := range audClaim(c) {
		if slices.Contains(v.AddinAudiences, a) {
			okAud = true
		}
	}
	if !okAud {
		return Caller{}, ErrAudience
	}
	if !slices.Contains(strings.Fields(strClaim(c, "scp")), "access_as_user") {
		return Caller{}, ErrScope
	}
	oid := strings.ToLower(strClaim(c, "oid"))
	if oid == "" {
		return Caller{}, ErrToken
	}
	email := firstNonEmpty(strClaim(c, "preferred_username"), strClaim(c, "upn"), strClaim(c, "email"))
	return Caller{TenantID: tid, OID: oid, Email: strings.ToLower(strings.TrimSpace(email)), Name: strClaim(c, "name")}, nil
}

func bearerOf(h string) (string, bool) {
	h = strings.TrimSpace(h)
	if len(h) > 7 && strings.EqualFold(h[:7], "bearer ") {
		return strings.TrimSpace(h[7:]), true
	}
	return "", false
}

func firstNonEmpty(v ...string) string {
	for _, s := range v {
		if strings.TrimSpace(s) != "" {
			return s
		}
	}
	return ""
}
