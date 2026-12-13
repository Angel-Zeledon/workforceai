package kms

import (
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"regexp"
	"strings"
	"sync"
	"time"
)

// GCP is Google Cloud KMS over its REST API. The key reference is the customer's crypto key resource name
// (projects/P/locations/L/keyRings/R/cryptoKeys/K); the platform's service account is granted cryptoKeyEncrypterDecrypter on it.
type GCP struct {
	// Token returns an OAuth2 access token of the platform's service account.
	Token func(ctx context.Context) (string, error)
	// Endpoint overrides https://cloudkms.googleapis.com (tests).
	Endpoint string
	HTTP     *http.Client
}

var gcpKey = regexp.MustCompile(`^projects/[a-z][a-z0-9:.\-]{4,60}/locations/[a-z0-9\-]{2,40}/keyRings/[A-Za-z0-9_\-]{1,63}/cryptoKeys/[A-Za-z0-9_\-]{1,63}$`)

var gcpAAD = base64.StdEncoding.EncodeToString([]byte("aiworkforce"))

func (g *GCP) call(ctx context.Context, keyRef, op string, in map[string]any) (map[string]any, error) {
	if !gcpKey.MatchString(keyRef) {
		return nil, ErrBadKeyRef
	}
	ep := g.Endpoint
	if ep == "" {
		ep = "https://cloudkms.googleapis.com"
	}
	tok, err := g.Token(ctx)
	if err != nil || tok == "" {
		return nil, fmt.Errorf("%w: the platform has no Google credentials", ErrUnavailable)
	}
	req, _, err := jsonReq(ctx, http.MethodPost, ep+"/v1/"+keyRef+":"+op, in)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Authorization", "Bearer "+tok)
	status, body, err := newHTTP(g.HTTP).do(req)
	if err != nil {
		return nil, err
	}
	if status == http.StatusOK {
		var out map[string]any
		if json.Unmarshal(body, &out) != nil {
			return nil, unavailable("gcp: unreadable answer", status)
		}
		return out, nil
	}
	var e struct {
		Error struct {
			Status  string `json:"status"`
			Message string `json:"message"`
		} `json:"error"`
	}
	_ = json.Unmarshal(body, &e)
	switch {
	case status == http.StatusNotFound, status == http.StatusForbidden && e.Error.Status == "PERMISSION_DENIED":
		return nil, revoked("gcp: " + e.Error.Status)
	case status == http.StatusBadRequest && e.Error.Status == "FAILED_PRECONDITION": // disabled / destroyed key version
		return nil, revoked("gcp: FAILED_PRECONDITION")
	}
	return nil, unavailable("gcp: "+e.Error.Status, status)
}

func (g *GCP) Encrypt(ctx context.Context, keyRef string, plain []byte) ([]byte, error) {
	out, err := g.call(ctx, keyRef, "encrypt", map[string]any{"plaintext": base64.StdEncoding.EncodeToString(plain), "additionalAuthenticatedData": gcpAAD})
	if err != nil {
		return nil, err
	}
	s, _ := out["ciphertext"].(string)
	b, err := base64.StdEncoding.DecodeString(s)
	if err != nil || len(b) == 0 {
		return nil, unavailable("gcp: no ciphertext", 200)
	}
	return b, nil
}

func (g *GCP) Decrypt(ctx context.Context, keyRef string, ct []byte) ([]byte, error) {
	out, err := g.call(ctx, keyRef, "decrypt", map[string]any{"ciphertext": base64.StdEncoding.EncodeToString(ct), "additionalAuthenticatedData": gcpAAD})
	if err != nil {
		return nil, err
	}
	s, _ := out["plaintext"].(string)
	b, err := base64.StdEncoding.DecodeString(s)
	if err != nil || len(b) == 0 {
		return nil, unavailable("gcp: no plaintext", 200)
	}
	return b, nil
}

// ServiceAccountToken returns a token source for a Google service-account key file (JSON): the signed-JWT bearer flow, cached
// until a minute before it expires. tokenURL "" is Google's.
func ServiceAccountToken(keyJSON []byte, scope, tokenURL string, hc *http.Client) (func(context.Context) (string, error), error) {
	var sa struct {
		Email      string `json:"client_email"`
		PrivateKey string `json:"private_key"`
		TokenURI   string `json:"token_uri"`
	}
	if err := json.Unmarshal(keyJSON, &sa); err != nil || sa.Email == "" || sa.PrivateKey == "" {
		return nil, errors.New("kms: the Google service account key is not valid")
	}
	blk, _ := pem.Decode([]byte(sa.PrivateKey))
	if blk == nil {
		return nil, errors.New("kms: the Google service account key has no private key")
	}
	pk, err := x509.ParsePKCS8PrivateKey(blk.Bytes)
	if err != nil {
		return nil, errors.New("kms: the Google service account private key cannot be read")
	}
	rk, ok := pk.(*rsa.PrivateKey)
	if !ok {
		return nil, errors.New("kms: the Google service account private key is not RSA")
	}
	if tokenURL == "" {
		tokenURL = sa.TokenURI
	}
	if tokenURL == "" {
		tokenURL = "https://oauth2.googleapis.com/token"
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
		now := time.Now().Unix()
		enc := func(v any) string { b, _ := json.Marshal(v); return base64.RawURLEncoding.EncodeToString(b) }
		in := enc(map[string]string{"alg": "RS256", "typ": "JWT"}) + "." +
			enc(map[string]any{"iss": sa.Email, "scope": scope, "aud": tokenURL, "iat": now, "exp": now + 3600})
		sum := sha256.Sum256([]byte(in))
		sig, err := rsa.SignPKCS1v15(rand.Reader, rk, crypto.SHA256, sum[:])
		if err != nil {
			return "", err
		}
		form := url.Values{"grant_type": {"urn:ietf:params:oauth:grant-type:jwt-bearer"}, "assertion": {in + "." + base64.RawURLEncoding.EncodeToString(sig)}}
		return fetchToken(ctx, h, tokenURL, form, &tok, &exp)
	}, nil
}

// fetchToken posts an OAuth2 token request and stores the token and its expiry.
func fetchToken(ctx context.Context, h httpDo, tokenURL string, form url.Values, tok *string, exp *time.Time) (string, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, tokenURL, strings.NewReader(form.Encode()))
	if err != nil {
		return "", err
	}
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	status, body, err := h.do(req)
	if err != nil {
		return "", err
	}
	var out struct {
		AccessToken string `json:"access_token"`
		ExpiresIn   int    `json:"expires_in"`
	}
	if status != http.StatusOK || json.Unmarshal(body, &out) != nil || out.AccessToken == "" {
		return "", unavailable("the login to the key service failed", status)
	}
	*tok, *exp = out.AccessToken, time.Now().Add(time.Duration(max(out.ExpiresIn, 60))*time.Second)
	return *tok, nil
}
