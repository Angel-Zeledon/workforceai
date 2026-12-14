package api_test

import (
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"net/http"
	"net/url"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/auth"
)

const m365AdminRole = "62e90394-69f5-4237-9190-012177145e10"

// idToken is the id_token Microsoft posts to the proof callback.
func (e *m365Env) idToken(tid, nonce string, wids []string) string {
	c := map[string]any{"iss": "https://login.microsoftonline.com/" + tid + "/v2.0", "aud": "addin-app", "tid": tid, "oid": "oid-root",
		"preferred_username": "root@corp-a.com", "name": "Root", "nonce": nonce, "wids": wids, "exp": time.Now().Add(time.Hour).Unix()}
	h, _ := json.Marshal(map[string]any{"alg": "RS256", "kid": "k1"})
	p, _ := json.Marshal(c)
	in := base64.RawURLEncoding.EncodeToString(h) + "." + base64.RawURLEncoding.EncodeToString(p)
	d := sha256.Sum256([]byte(in))
	sig, _ := rsa.SignPKCS1v15(rand.Reader, e.key, crypto.SHA256, d[:])
	return in + "." + base64.RawURLEncoding.EncodeToString(sig)
}

// startProof asks for the sign-in address and returns its state and nonce.
func (e *m365Env) startProof(token string) (state, nonce string) {
	e.t.Helper()
	resp, raw := e.do("POST", "/api/v1/m365/verify/start", token, nil, nil)
	var out struct {
		URL string `json:"url"`
	}
	_ = json.Unmarshal(raw, &out)
	if resp.StatusCode != 200 || !strings.Contains(out.URL, "/oauth2/v2.0/authorize?") {
		e.t.Fatalf("verify/start = %d %s", resp.StatusCode, raw)
	}
	u, _ := url.Parse(out.URL)
	return u.Query().Get("state"), u.Query().Get("nonce")
}

// callback posts what Microsoft posts (form_post) and returns the result the browser is sent back with.
func (e *m365Env) callback(state, idToken string) (int, string) {
	e.t.Helper()
	cl := &http.Client{CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	resp, err := cl.PostForm(e.srv.URL+"/api/v1/m365/verify/callback", url.Values{"state": {state}, "id_token": {idToken}})
	if err != nil {
		e.t.Fatal(err)
	}
	defer resp.Body.Close()
	loc, _ := url.Parse(resp.Header.Get("Location"))
	return resp.StatusCode, loc.Query().Get("proof")
}

func (e *m365Env) auditActions() map[string]int {
	out := map[string]int{}
	for _, a := range e.mem.Audit() {
		out[a.Action]++
	}
	return out
}

func TestM365UnprovenTenantIsRefusedByAddinAndPackages(t *testing.T) {
	e := newM365Env(t)
	ownerA := e.register("owner-a@corp-a.com", "A")
	e.member(ownerA, "ana@corp-a.com", auth.RoleMember)
	if c := e.status("PUT", "/api/v1/m365/settings", ownerA.AccessToken, map[string]any{"tenant_id": m365TenantA}); c != 200 {
		t.Fatal(c)
	}
	resp, raw := e.do("GET", "/api/v1/m365/settings", ownerA.AccessToken, nil, nil)
	if resp.StatusCode != 200 || !strings.Contains(string(raw), `"verified":false`) || !strings.Contains(string(raw), `"proof_available":true`) {
		t.Fatalf("pending view: %s", raw)
	}
	me := "/api/v1/m365/addin/me"
	// Office SSO with a perfectly valid token of that very tenant, and the app's own session: both refused while pending
	for name, tok := range map[string]string{"entra": e.entra(m365TenantA, "oid-ana", "ana@corp-a.com", nil), "session": ownerA.AccessToken} {
		resp, raw := e.do("GET", me, tok, nil, nil)
		if resp.StatusCode != 403 || !strings.Contains(string(raw), "m365_not_connected") {
			t.Fatalf("%s on an unproven tenant = %d %s", name, resp.StatusCode, raw)
		}
	}
	for _, p := range []string{"/api/v1/m365/teams-app", "/api/v1/m365/addin-manifests"} {
		if c := e.status("GET", p, ownerA.AccessToken, nil); c != 400 {
			t.Fatalf("%s for an unproven tenant = %d", p, c)
		}
	}
	// a member cannot start the proof
	memberTok := e.member(ownerA, "m2@corp-a.com", auth.RoleMember)
	if c := e.status("POST", "/api/v1/m365/verify/start", memberTok, nil); c != 403 {
		t.Fatalf("a member starts the proof = %d", c)
	}
}

func TestM365ProofNeedsAnAdministratorOfTheClaimedTenant(t *testing.T) {
	e := newM365Env(t)
	ownerA := e.register("owner-a@corp-a.com", "A")
	e.member(ownerA, "ana@corp-a.com", auth.RoleMember)
	if c := e.status("POST", "/api/v1/m365/verify/start", ownerA.AccessToken, nil); c != 400 {
		t.Fatalf("a proof with nothing claimed = %d", c)
	}
	e.status("PUT", "/api/v1/m365/settings", ownerA.AccessToken, map[string]any{"tenant_id": m365TenantA})
	state, nonce := e.startProof(ownerA.AccessToken)

	// an administrator of ANOTHER tenant (they really are an admin, of their own directory)
	if c, r := e.callback(state, e.idToken(m365TenantB, nonce, []string{m365AdminRole})); c != 303 || r != "wrong_tenant" {
		t.Fatalf("proof with another tid = %d %s", c, r)
	}
	// a plain user of the right tenant
	if _, r := e.callback(state, e.idToken(m365TenantA, nonce, []string{"b79fbf4d-3ef9-4689-8143-76b194e85509"})); r != "not_admin" {
		t.Fatalf("proof by a plain user = %s", r)
	}
	// a forged state, and a state of one organization used with a token for another nonce
	if _, r := e.callback("forged.state", e.idToken(m365TenantA, nonce, []string{m365AdminRole})); r != "expired" {
		t.Fatalf("forged state = %s", r)
	}
	if _, r := e.callback(state, e.idToken(m365TenantA, "another-nonce", []string{m365AdminRole})); r != "expired" {
		t.Fatalf("another nonce = %s", r)
	}
	if _, r := e.callback(state, "not-a-token"); r != "failed" && r != "expired" {
		t.Fatalf("garbage = %s", r)
	}
	// nothing was bound by any of that, and the refusals are in the audit log
	if c, _ := e.do("GET", "/api/v1/m365/addin/me", e.entra(m365TenantA, "oid-ana", "ana@corp-a.com", nil), nil, nil); c.StatusCode != 403 {
		t.Fatalf("add-in after refused proofs = %d", c.StatusCode)
	}
	if n := e.auditActions()["m365.proof_refused"]; n < 2 {
		t.Fatalf("audited proof refusals = %d", n)
	}
	// the right administrator proves it, once
	if c, r := e.callback(state, e.idToken(m365TenantA, nonce, []string{m365AdminRole})); c != 303 || r != "ok" {
		t.Fatalf("proof = %d %s", c, r)
	}
	if resp, raw := e.do("GET", "/api/v1/m365/addin/me", e.entra(m365TenantA, "oid-ana", "ana@corp-a.com", nil), nil, nil); resp.StatusCode != 200 {
		t.Fatalf("add-in after the proof = %d %s", resp.StatusCode, raw)
	}
	if _, r := e.callback(state, e.idToken(m365TenantA, nonce, []string{m365AdminRole})); r != "expired" {
		t.Fatalf("replayed proof = %s", r)
	}
	if e.auditActions()["m365.verified"] != 1 {
		t.Fatalf("audit: %v", e.auditActions())
	}
}

func TestM365DoubleClaimIsRefusedAndAudited(t *testing.T) {
	e := newM365Env(t)
	ownerA := e.register("owner-a@corp-a.com", "A")
	ownerB := e.register("owner-b@corp-b.com", "B")
	e.status("PUT", "/api/v1/m365/settings", ownerA.AccessToken, map[string]any{"tenant_id": m365TenantA})
	// B claims the same tenant while it is only pending: allowed (nobody has proven it), but B can never prove it once A has
	if c := e.status("PUT", "/api/v1/m365/settings", ownerB.AccessToken, map[string]any{"tenant_id": m365TenantA}); c != 200 {
		t.Fatalf("pending claim of B = %d", c)
	}
	stateB, nonceB := e.startProof(ownerB.AccessToken)
	stateA, nonceA := e.startProof(ownerA.AccessToken)
	if _, r := e.callback(stateA, e.idToken(m365TenantA, nonceA, []string{m365AdminRole})); r != "ok" {
		t.Fatalf("A proves = %s", r)
	}
	if _, r := e.callback(stateB, e.idToken(m365TenantA, nonceB, []string{m365AdminRole})); r != "taken" {
		t.Fatalf("B proves a tenant A already proved = %s", r)
	}
	// and now nobody else can even claim it
	resp, raw := e.do("PUT", "/api/v1/m365/settings", ownerB.AccessToken, map[string]any{"tenant_id": m365TenantA}, nil)
	if resp.StatusCode != 409 || !strings.Contains(string(raw), "m365_tenant_taken") {
		t.Fatalf("claim of a proven tenant = %d %s", resp.StatusCode, raw)
	}
	a := e.auditActions()
	if a["m365.claim_refused"] < 1 || a["m365.proof_refused"] < 1 {
		t.Fatalf("a conflicting claim must be audited: %v", a)
	}
}
