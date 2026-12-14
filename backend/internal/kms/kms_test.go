package kms

import (
	"context"
	"crypto/rand"
	"crypto/rsa"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"encoding/pem"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"aiworkforce/backend/internal/byok"
	"aiworkforce/backend/internal/vault"
)

const arn = "arn:aws:kms:eu-west-1:123456789012:key/1234abcd-12ab-34cd-56ef-1234567890ab"

// The signing test vector of AWS ("get-vanilla" of the Signature Version 4 test suite).
func TestSigV4Vector(t *testing.T) {
	r, _ := http.NewRequest("GET", "https://example.amazonaws.com/", nil)
	signV4(r, nil, AWSCreds{AccessKeyID: "AKIDEXAMPLE", SecretAccessKey: "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY"}, "us-east-1", "service",
		time.Date(2015, 8, 30, 12, 36, 0, 0, time.UTC))
	want := "AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/20150830/us-east-1/service/aws4_request, SignedHeaders=host;x-amz-date, Signature=5fa00fa31553b73ebf1942676e86291e8372ff2a2260956d9b8aae1d763fbf31"
	if got := r.Header.Get("Authorization"); got != want {
		t.Fatalf("signature\n got %s\nwant %s", got, want)
	}
}

// ---- fakes ----

type fakeAWS struct {
	srv  *httptest.Server
	fail atomic.Value // string: the __type to answer with ("" = work)
	seen atomic.Int32
}

func newFakeAWS(t *testing.T) (*fakeAWS, *AWS) {
	f := &fakeAWS{}
	f.fail.Store("")
	f.srv = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		f.seen.Add(1)
		if !strings.HasPrefix(r.Header.Get("Authorization"), "AWS4-HMAC-SHA256 Credential=AKID/") || r.Header.Get("X-Amz-Date") == "" {
			http.Error(w, "unsigned", 403)
			return
		}
		if typ := f.fail.Load().(string); typ != "" {
			w.WriteHeader(400)
			_ = json.NewEncoder(w).Encode(map[string]string{"__type": typ})
			return
		}
		var in map[string]any
		_ = json.NewDecoder(r.Body).Decode(&in)
		if in["KeyId"] != arn {
			t.Errorf("KeyId = %v", in["KeyId"])
		}
		switch r.Header.Get("X-Amz-Target") {
		case "TrentService.Encrypt":
			p, _ := in["Plaintext"].(string)
			_ = json.NewEncoder(w).Encode(map[string]string{"CiphertextBlob": base64.StdEncoding.EncodeToString([]byte("ct:" + p))})
		case "TrentService.Decrypt":
			c, _ := base64.StdEncoding.DecodeString(in["CiphertextBlob"].(string))
			_ = json.NewEncoder(w).Encode(map[string]string{"Plaintext": strings.TrimPrefix(string(c), "ct:")})
		}
	}))
	t.Cleanup(f.srv.Close)
	return f, &AWS{Endpoint: f.srv.URL, Creds: func(context.Context) (AWSCreds, error) {
		return AWSCreds{AccessKeyID: "AKID", SecretAccessKey: "s"}, nil
	}}
}

func TestAWSRoundTripAndErrors(t *testing.T) {
	f, a := newFakeAWS(t)
	ctx := context.Background()
	ct, err := a.Encrypt(ctx, arn, []byte("data-key"))
	if err != nil {
		t.Fatal(err)
	}
	if pt, err := a.Decrypt(ctx, arn, ct); err != nil || string(pt) != "data-key" {
		t.Fatalf("round trip = %q %v", pt, err)
	}
	for typ, want := range map[string]error{"DisabledException": ErrRevoked, "KMSInvalidStateException": ErrRevoked, "AccessDeniedException": ErrRevoked,
		"NotFoundException": ErrRevoked, "ThrottlingException": ErrUnavailable, "UnrecognizedClientException": ErrUnavailable, "KeyUnavailableException": ErrUnavailable} {
		f.fail.Store(typ)
		if _, err := a.Decrypt(ctx, arn, ct); !errors.Is(err, want) {
			t.Errorf("%s -> %v, want %v", typ, err, want)
		}
	}
	// a key reference that is not a KMS ARN is never sent anywhere
	f.fail.Store("")
	before := f.seen.Load()
	for _, bad := range []string{"", "http://evil", "arn:aws:s3:::bucket", "arn:aws:kms:../../x:123456789012:key/a"} {
		if _, err := a.Encrypt(ctx, bad, []byte("x")); !errors.Is(err, ErrBadKeyRef) {
			t.Errorf("%q -> %v", bad, err)
		}
	}
	if f.seen.Load() != before {
		t.Fatal("a bad key reference reached the network")
	}
	// the answer of an outage (no server at all) is unavailable, not revoked
	f.srv.Close()
	if _, err := a.Decrypt(ctx, arn, ct); !errors.Is(err, ErrUnavailable) {
		t.Fatalf("server down -> %v", err)
	}
}

func TestGCP(t *testing.T) {
	const key = "projects/acme-prod/locations/europe/keyRings/ring/cryptoKeys/k1"
	var mode atomic.Value
	mode.Store("")
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer tok" {
			w.WriteHeader(401)
			return
		}
		switch mode.Load().(string) {
		case "denied":
			w.WriteHeader(403)
			_, _ = w.Write([]byte(`{"error":{"status":"PERMISSION_DENIED","message":"secret detail"}}`))
			return
		case "disabled":
			w.WriteHeader(400)
			_, _ = w.Write([]byte(`{"error":{"status":"FAILED_PRECONDITION"}}`))
			return
		case "down":
			w.WriteHeader(503)
			return
		}
		var in map[string]string
		_ = json.NewDecoder(r.Body).Decode(&in)
		if in["additionalAuthenticatedData"] == "" {
			t.Error("no aad")
		}
		switch {
		case strings.HasSuffix(r.URL.Path, ":encrypt"):
			_ = json.NewEncoder(w).Encode(map[string]string{"ciphertext": base64.StdEncoding.EncodeToString([]byte("c:" + in["plaintext"]))})
		case strings.HasSuffix(r.URL.Path, ":decrypt"):
			c, _ := base64.StdEncoding.DecodeString(in["ciphertext"])
			_ = json.NewEncoder(w).Encode(map[string]string{"plaintext": strings.TrimPrefix(string(c), "c:")})
		}
	}))
	defer srv.Close()
	g := &GCP{Endpoint: srv.URL, Token: func(context.Context) (string, error) { return "tok", nil }}
	ctx := context.Background()
	ct, err := g.Encrypt(ctx, key, []byte("dek"))
	if err != nil {
		t.Fatal(err)
	}
	if pt, err := g.Decrypt(ctx, key, ct); err != nil || string(pt) != "dek" {
		t.Fatalf("round trip = %q %v", pt, err)
	}
	for m, want := range map[string]error{"denied": ErrRevoked, "disabled": ErrRevoked, "down": ErrUnavailable} {
		mode.Store(m)
		_, err := g.Decrypt(ctx, key, ct)
		if !errors.Is(err, want) {
			t.Errorf("%s -> %v", m, err)
		}
		if err != nil && strings.Contains(err.Error(), "secret detail") {
			t.Error("the service's message leaked into the error")
		}
	}
	if _, err := g.Encrypt(ctx, "projects/x/../../etc", []byte("x")); !errors.Is(err, ErrBadKeyRef) {
		t.Fatalf("bad ref -> %v", err)
	}
}

func TestServiceAccountTokenCachesAndSigns(t *testing.T) {
	pk, _ := rsa.GenerateKey(rand.Reader, 2048)
	der, _ := x509.MarshalPKCS8PrivateKey(pk)
	pemKey := string(pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: der}))
	var calls atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		_ = r.ParseForm()
		parts := strings.Split(r.Form.Get("assertion"), ".")
		if r.Form.Get("grant_type") != "urn:ietf:params:oauth:grant-type:jwt-bearer" || len(parts) != 3 {
			w.WriteHeader(400)
			return
		}
		claims, _ := base64.RawURLEncoding.DecodeString(parts[1])
		if !strings.Contains(string(claims), "svc@acme.iam") || !strings.Contains(string(claims), "cloudkms") {
			t.Errorf("claims = %s", claims)
		}
		_, _ = w.Write([]byte(`{"access_token":"abc","expires_in":3600}`))
	}))
	defer srv.Close()
	js, _ := json.Marshal(map[string]string{"client_email": "svc@acme.iam", "private_key": pemKey})
	tok, err := ServiceAccountToken(js, "https://www.googleapis.com/auth/cloudkms", srv.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 3; i++ {
		if v, err := tok(context.Background()); err != nil || v != "abc" {
			t.Fatalf("token = %q %v", v, err)
		}
	}
	if calls.Load() != 1 {
		t.Fatalf("token requested %d times, want 1 (cached)", calls.Load())
	}
	if _, err := ServiceAccountToken([]byte(`{"client_email":"x"}`), "s", "", nil); err == nil {
		t.Fatal("a key file without a private key must be refused")
	}
}

func TestAzureKeepsKeyVersionAndRefusesOtherVaults(t *testing.T) {
	var version atomic.Value
	version.Store("a1111111111111111111111111111111")
	var gone atomic.Bool
	var srvURL string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer tok" || r.URL.Query().Get("api-version") == "" {
			w.WriteHeader(401)
			return
		}
		if gone.Load() {
			w.WriteHeader(403)
			_, _ = w.Write([]byte(`{"error":{"code":"Forbidden"}}`))
			return
		}
		var in map[string]string
		_ = json.NewDecoder(r.Body).Decode(&in)
		switch {
		case strings.HasSuffix(r.URL.Path, "/wrapkey"):
			v := version.Load().(string)
			_ = json.NewEncoder(w).Encode(map[string]string{"kid": srvURL + "/keys/k1/" + v, "value": base64.RawURLEncoding.EncodeToString([]byte(v + ":" + in["value"]))})
		case strings.HasSuffix(r.URL.Path, "/unwrapkey"):
			if !strings.Contains(r.URL.Path, "/keys/k1/a1111111111111111111111111111111/") { // the old version, whatever the key is now
				w.WriteHeader(404)
				return
			}
			raw, _ := base64.RawURLEncoding.DecodeString(in["value"])
			_ = json.NewEncoder(w).Encode(map[string]string{"value": strings.SplitN(string(raw), ":", 2)[1]})
		}
	}))
	defer srv.Close()
	srvURL = srv.URL
	host := strings.TrimPrefix(srv.URL, "http://")
	az := &Azure{Token: func(context.Context) (string, error) { return "tok", nil }, AllowHost: func(h string) bool { return h == host }}
	ctx := context.Background()
	ref := srv.URL + "/keys/k1"
	ct, err := az.Encrypt(ctx, ref, []byte("dek"))
	if err != nil {
		t.Fatal(err)
	}
	version.Store("b2222222222222222222222222222222") // the company rotates its key
	if pt, err := az.Decrypt(ctx, ref, ct); err != nil || string(pt) != "dek" {
		t.Fatalf("after rotation = %q %v", pt, err)
	}
	// a stored ciphertext cannot send the platform's token to another vault
	evil := append([]byte("https://evil.example.com/keys/k1/a1111111111111111111111111111111\x00"), 'x')
	if _, err := az.Decrypt(ctx, ref, evil); !errors.Is(err, ErrBadKeyRef) {
		t.Fatalf("foreign kid -> %v", err)
	}
	if _, err := az.Encrypt(ctx, "https://evil.example.com/keys/k1", []byte("x")); !errors.Is(err, ErrBadKeyRef) {
		t.Fatalf("foreign host -> %v", err)
	}
	gone.Store(true)
	if _, err := az.Decrypt(ctx, ref, ct); !errors.Is(err, ErrRevoked) {
		t.Fatalf("access removed -> %v", err)
	}
}

func TestVaultTransit(t *testing.T) {
	var tokenOK atomic.Bool
	tokenOK.Store(true)
	var denied, deleted atomic.Bool
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("X-Vault-Token") != "s.tok" {
			w.WriteHeader(403)
			return
		}
		if r.URL.Path == "/v1/auth/token/lookup-self" {
			if tokenOK.Load() {
				_, _ = w.Write([]byte(`{"data":{}}`))
			} else {
				w.WriteHeader(403)
			}
			return
		}
		if denied.Load() {
			w.WriteHeader(403)
			_, _ = w.Write([]byte(`{"errors":["permission denied"]}`))
			return
		}
		if deleted.Load() {
			w.WriteHeader(400)
			_, _ = w.Write([]byte(`{"errors":["encryption key not found"]}`))
			return
		}
		var in map[string]string
		_ = json.NewDecoder(r.Body).Decode(&in)
		if !strings.HasPrefix(r.URL.Path, "/v1/transit/") && !strings.HasPrefix(r.URL.Path, "/v1/kv-ti/") {
			t.Errorf("path %s", r.URL.Path)
		}
		switch {
		case strings.Contains(r.URL.Path, "/encrypt/"):
			_, _ = w.Write([]byte(`{"data":{"ciphertext":"vault:v1:` + in["plaintext"] + `"}}`))
		case strings.Contains(r.URL.Path, "/decrypt/"):
			_, _ = w.Write([]byte(`{"data":{"plaintext":"` + strings.TrimPrefix(in["ciphertext"], "vault:v1:") + `"}}`))
		}
	}))
	defer srv.Close()
	v := &VaultTransit{Addr: srv.URL, Token: func(context.Context) (string, error) { return "s.tok", nil }}
	ctx := context.Background()
	for _, ref := range []string{"orgkey", "kv-ti/orgkey"} {
		ct, err := v.Encrypt(ctx, ref, []byte("dek"))
		if err != nil {
			t.Fatal(err)
		}
		if pt, err := v.Decrypt(ctx, ref, ct); err != nil || string(pt) != "dek" {
			t.Fatalf("%s round trip = %q %v", ref, pt, err)
		}
	}
	ct, _ := v.Encrypt(ctx, "orgkey", []byte("dek"))
	denied.Store(true)
	if _, err := v.Decrypt(ctx, "orgkey", ct); !errors.Is(err, ErrRevoked) {
		t.Fatalf("policy removed -> %v", err)
	}
	tokenOK.Store(false) // our own token expired: the same "permission denied" is NOT the company's decision
	if _, err := v.Decrypt(ctx, "orgkey", ct); !errors.Is(err, ErrUnavailable) {
		t.Fatalf("expired platform token -> %v", err)
	}
	denied.Store(false)
	deleted.Store(true)
	if _, err := v.Decrypt(ctx, "orgkey", ct); !errors.Is(err, ErrRevoked) {
		t.Fatalf("key deleted -> %v", err)
	}
	if _, err := v.Encrypt(ctx, "../etc/passwd", []byte("x")); !errors.Is(err, ErrBadKeyRef) {
		t.Fatalf("bad ref -> %v", err)
	}
}

// BYOK end to end: a company's data sealed under its AWS key stops opening, and the company is marked revoked, as soon as the
// company disables the key in its own account; an outage is NOT a revocation and ends when the service is back.
func TestBYOKRevokedCustomerKey(t *testing.T) {
	f, a := newFakeAWS(t)
	st := byok.NewMemStore()
	m := &byok.Manager{Store: st, KMS: map[string]byok.KMS{KindAWS: BYOK{B: a, Revoked: byok.ErrKeyRevoked}}, TTL: time.Nanosecond}
	ctx := context.Background()
	if _, err := m.Enable(ctx, "org-a", "u-ti", KindAWS, arn); err != nil {
		t.Fatal(err)
	}
	sealed, err := m.Seal(ctx, "org-a", "file", []byte("contract"))
	if err != nil {
		t.Fatal(err)
	}
	f.fail.Store("ThrottlingException") // an outage: fail closed for now, but not revoked
	time.Sleep(time.Millisecond)
	if _, err := m.Open(ctx, "org-a", "file", sealed); !errors.Is(err, byok.ErrKeyUnavailable) {
		t.Fatalf("outage -> %v", err)
	}
	if !m.Enabled(ctx, "org-a") {
		t.Fatal("an outage must not revoke the company")
	}
	f.fail.Store("")
	time.Sleep(time.Millisecond)
	if pt, err := m.Open(ctx, "org-a", "file", sealed); err != nil || string(pt) != "contract" {
		t.Fatalf("after the outage = %q %v", pt, err)
	}
	f.fail.Store("DisabledException") // the company disables its key
	time.Sleep(time.Millisecond)
	if _, err := m.Open(ctx, "org-a", "file", sealed); !errors.Is(err, byok.ErrKeyRevoked) {
		t.Fatalf("revoked key -> %v", err)
	}
	if m.Enabled(ctx, "org-a") {
		t.Fatal("the company must be marked revoked")
	}
	f.fail.Store("")
	if _, err := m.Restore(ctx, "org-a", "u-ti"); err != nil {
		t.Fatalf("restore = %v", err)
	}
}

// The platform key: the vault keeps its data keys under a KMS key, and a rotation to another key keeps the old data readable.
func TestPlatformWrapperUnderVault(t *testing.T) {
	_, a := newFakeAWS(t)
	w := NewWrapper(KindAWS, a, arn)
	v := vault.New(vault.NewMemRepo(), w)
	if !v.Enabled() {
		t.Fatal("vault not enabled")
	}
	ctx := context.Background()
	if _, err := v.Put(ctx, "org-a", "conn-1", "api_key", vault.SecretFromString("sk-live-123456789"), "u1", nil); err != nil {
		t.Fatal(err)
	}
	var got string
	if err := v.Use(ctx, "org-a", "conn-1", func(s vault.Secret) error { got = string(s.Reveal()); return nil }); err != nil || got != "sk-live-123456789" {
		t.Fatalf("use = %q %v", got, err)
	}
	wrapped, id, err := w.Wrap(ctx, []byte("0123456789abcdef0123456789abcdef"))
	if err != nil || id != "kms:aws-kms:"+arn {
		t.Fatalf("wrap = %v %q", err, id)
	}
	// rotation: the current key is another one, the old one only unwraps
	const arn2 = "arn:aws:kms:eu-west-1:123456789012:key/ffffffff-12ab-34cd-56ef-1234567890ab"
	w2 := NewWrapper(KindAWS, a, arn2)
	w2.Previous["aws-kms:"+arn] = a
	if pt, err := w2.Unwrap(ctx, id, wrapped); err != nil || len(pt) != 32 {
		t.Fatalf("the previous key must still unwrap: %v", err)
	}
	if _, err := w2.Unwrap(ctx, "kms:gcp-kms:projects/x", wrapped); err == nil {
		t.Fatal("an unknown key must not unwrap")
	}
	if _, err := w2.Unwrap(ctx, "env:abcd", wrapped); err == nil {
		t.Fatal("an environment key id must not be accepted")
	}
}

func TestEnvAndPlatformWrapper(t *testing.T) {
	env := map[string]string{"AWS_ACCESS_KEY_ID": "AKID", "AWS_SECRET_ACCESS_KEY": "s", "VAULT_ADDR": "https://v:8200", "VAULT_TOKEN": "t",
		"PLATFORM_KMS_KIND": "aws-kms", "PLATFORM_KMS_KEY": arn, "PLATFORM_KMS_PREVIOUS": "vault-transit:old"}
	get := func(k string) string { return env[k] }
	b, err := Backends(get, func(string) ([]byte, error) { return nil, io.EOF })
	if err != nil {
		t.Fatal(err)
	}
	if got := strings.Join(Kinds(b), ","); got != "aws-kms,vault-transit" {
		t.Fatalf("kinds = %s", got)
	}
	w, err := PlatformWrapper(get, b)
	if err != nil || w == nil || len(w.Previous) != 1 {
		t.Fatalf("wrapper = %v %v", w, err)
	}
	env["PLATFORM_KMS_KIND"] = "azure-keyvault"
	if _, err := PlatformWrapper(get, b); err == nil {
		t.Fatal("a platform key on a service without credentials must be an error, not a silent fallback")
	}
	env["PLATFORM_KMS_KIND"], env["PLATFORM_KMS_KEY"] = "", ""
	if w, err := PlatformWrapper(get, b); w != nil || err != nil {
		t.Fatal("not configured must be (nil, nil)")
	}
}
