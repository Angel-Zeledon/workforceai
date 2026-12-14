package m365

import (
	"context"
	"net/url"
	"strings"
	"testing"
	"time"
)

const (
	adminRole  = "62e90394-69f5-4237-9190-012177145e10"
	tenantNew  = "44444444-4444-4444-4444-444444444444"
	proofApp   = "addin-app"
	proofRedir = "https://api.example/api/v1/m365/verify/callback"
)

// idToken is what Microsoft returns to the proof sign-in.
func (f *fakeMS) idToken(tid, nonce string, wids []string, mod func(map[string]any)) string {
	c := map[string]any{"iss": "https://login.microsoftonline.com/" + tid + "/v2.0", "aud": proofApp, "tid": tid, "oid": "oid-admin",
		"preferred_username": "root@corp.com", "name": "Root", "nonce": nonce, "wids": wids, "ver": "2.0", "exp": time.Now().Add(time.Hour).Unix()}
	if mod != nil {
		mod(c)
	}
	return f.sign(c)
}

// startProof claims tenantNew for orgC and starts the proof; it returns the state and the nonce of the sign-in address.
func startProof(t *testing.T, e *env) (state, nonce string) {
	t.Helper()
	ctx := context.Background()
	if err := e.st.Put(ctx, Record{OrgID: "orgC", TenantID: tenantNew, Enabled: true, Locale: "es"}); err != nil {
		t.Fatal(err)
	}
	u, err := e.svc.ProofStart("orgC", "u-owner", tenantNew, proofApp, proofRedir)
	if err != nil {
		t.Fatal(err)
	}
	pu, _ := url.Parse(u)
	if !strings.HasPrefix(u, "https://login.microsoftonline.com/"+tenantNew+"/oauth2/v2.0/authorize?") {
		t.Fatalf("the sign-in must be the claimed tenant's, not common: %s", u)
	}
	q := pu.Query()
	if q.Get("response_type") != "id_token" || q.Get("client_id") != proofApp || q.Get("redirect_uri") != proofRedir {
		t.Fatalf("%v", q)
	}
	return q.Get("state"), q.Get("nonce")
}

func TestUnprovenTenantIsRefusedEverywhere(t *testing.T) {
	e := newEnv(t)
	ctx := context.Background()
	startProof(t, e) // orgC claims tenantNew and has NOT proven it
	if _, ok, _ := e.st.ByTenant(ctx, tenantNew); ok {
		t.Fatal("a pending claim is served as bound")
	}
	if _, err := e.svc.Identify(ctx, tenantNew, "oid-x", "x@corp.com", nil); err != ErrNotBound {
		t.Fatalf("Identify on an unproven tenant: %v", err)
	}
	// even a record that says verified=false but is reached by org (the session path of the add-in) is refused by the Verified flag
	if rec, _, _ := e.st.GetByOrg(ctx, "orgC"); rec.Verified {
		t.Fatal("a pending claim reads as verified")
	}
	// the Teams endpoint: a valid Bot Framework token and an activity from the unproven tenant never reach the assistant
	body := e.activity(tenantNew, "oid-x", "29:eve", "act-unproven", "<at>Workforce</at> hola", nil, nil)
	e.post(e.ms.botToken(nil), body)
	if len(e.ast.calls) != 0 {
		t.Fatal("the assistant ran for an unproven tenant")
	}
}

func TestProofWithTheRightAdministratorBindsTheTenant(t *testing.T) {
	e := newEnv(t)
	ctx := context.Background()
	state, nonce := startProof(t, e)
	st, adm, err := e.svc.ProofFinish(ctx, state, e.ms.idToken(tenantNew, nonce, []string{adminRole}, nil), proofApp)
	if err != nil || st.Org != "orgC" || adm.OID != "oid-admin" {
		t.Fatalf("%+v %+v %v", st, adm, err)
	}
	rec, ok, _ := e.st.ByTenant(ctx, tenantNew)
	if !ok || rec.OrgID != "orgC" || !rec.Verified || !strings.Contains(rec.VerifiedBy, "oid-admin") {
		t.Fatalf("%+v %v", rec, ok)
	}
	// the state is single use
	if _, _, err := e.svc.ProofFinish(ctx, state, e.ms.idToken(tenantNew, nonce, []string{adminRole}, nil), proofApp); err != ErrProofReplay {
		t.Fatalf("replayed proof: %v", err)
	}
}

func TestProofWithAnotherTenantOrWithoutAdminRoleIsRefused(t *testing.T) {
	e := newEnv(t)
	ctx := context.Background()
	state, nonce := startProof(t, e)
	cases := map[string]struct {
		tok  string
		want error
	}{
		"another tid (an admin of a tenant they own)": {e.ms.idToken(tenantA, nonce, []string{adminRole}, nil), ErrProofTenant},
		"iss of one tenant, tid of another":           {e.ms.idToken(tenantNew, nonce, []string{adminRole}, func(c map[string]any) { c["iss"] = "https://login.microsoftonline.com/" + tenantA + "/v2.0" }), ErrIssuer},
		"a plain user":                                {e.ms.idToken(tenantNew, nonce, []string{"b79fbf4d-3ef9-4689-8143-76b194e85509"}, nil), ErrProofAdmin},
		"no roles at all":                             {e.ms.idToken(tenantNew, nonce, nil, nil), ErrProofAdmin},
		"another nonce":                               {e.ms.idToken(tenantNew, "other-nonce", []string{adminRole}, nil), ErrProofState},
		"another audience":                            {e.ms.idToken(tenantNew, nonce, []string{adminRole}, func(c map[string]any) { c["aud"] = "someone-else" }), ErrAudience},
		"expired":                                     {e.ms.idToken(tenantNew, nonce, []string{adminRole}, func(c map[string]any) { c["exp"] = time.Now().Add(-time.Hour).Unix() }), ErrExpired},
		"unsigned (alg none)":                         {"eyJhbGciOiJub25lIiwia2lkIjoiazEifQ.e30.", ErrToken},
	}
	for name, c := range cases {
		if _, _, err := e.svc.ProofFinish(ctx, state, c.tok, proofApp); err != c.want {
			t.Errorf("%s: got %v want %v", name, err, c.want)
		}
	}
	if _, ok, _ := e.st.ByTenant(ctx, tenantNew); ok {
		t.Fatal("a refused proof bound the tenant")
	}
	// a forged / edited / expired state never reaches the token
	for name, st := range map[string]string{
		"signed with another key": EncodeState([]byte("another-key-0123456789"), ProofState{Org: "orgC", User: "u", Tenant: tenantA, Nonce: nonce, Exp: time.Now().Add(time.Hour).Unix()}),
		"expired":                 EncodeState(e.svc.CardKey, ProofState{Org: "orgC", User: "u", Tenant: tenantNew, Nonce: nonce, Exp: time.Now().Add(-time.Hour).Unix()}),
		"garbage":                 "abc.def",
		"signature absent":        strings.Split(state, ".")[0],
	} {
		if _, _, err := e.svc.ProofFinish(ctx, st, e.ms.idToken(tenantNew, nonce, []string{adminRole}, nil), proofApp); err != ErrProofState {
			t.Errorf("state %s: %v", name, err)
		}
	}
}

func TestDoubleClaimOfATenantIsRefused(t *testing.T) {
	e := newEnv(t)
	ctx := context.Background()
	// tenantA is proven for orgA: another organization cannot even claim it
	if err := e.st.Put(ctx, Record{OrgID: "orgC", TenantID: tenantA, Enabled: true}); err != ErrTenantTaken {
		t.Fatalf("claim of a proven tenant: %v", err)
	}
	// two organizations may hold a PENDING claim on a new tenant; the first one proven wins, the other can never prove it
	_ = e.st.Put(ctx, Record{OrgID: "orgC", TenantID: tenantNew, Enabled: true})
	_ = e.st.Put(ctx, Record{OrgID: "orgD", TenantID: tenantNew, Enabled: true})
	if err := e.st.Verify(ctx, "orgC", tenantNew, "admin"); err != nil {
		t.Fatal(err)
	}
	if err := e.st.Verify(ctx, "orgD", tenantNew, "admin"); err != ErrTenantTaken {
		t.Fatalf("second proof of the same tenant: %v", err)
	}
	if rec, ok, _ := e.st.ByTenant(ctx, tenantNew); !ok || rec.OrgID != "orgC" {
		t.Fatalf("%+v", rec)
	}
	// an organization cannot prove a tenant it does not claim
	if err := e.st.Verify(ctx, "orgD", tenantA, "admin"); err != ErrNotFound {
		t.Fatalf("proof of a tenant the organization does not claim: %v", err)
	}
}
