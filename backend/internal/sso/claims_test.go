package sso

import (
	"context"
	"testing"
)

// The department and the manager the organization maps travel from the signed token to the identity; a claim that is
// not mapped, or not in the token, is never invented.
func TestMappedClaimsReachTheIdentity(t *testing.T) {
	ctx := context.Background()
	f := newFixture(t, func(o *Options) {
		o.ClaimNames = func(_ context.Context, org string) (string, string) {
			if org != orgA {
				return "", ""
			}
			return "department", "manager_email"
		}
	})
	f.setup(t)
	f.idp.claims = func(nonce string) map[string]any {
		return map[string]any{"iss": f.idp.srv.URL, "sub": "sub-1", "aud": "client-1", "exp": f.clock().Add(3600e9).Unix(), "iat": f.clock().Unix(),
			"nonce": nonce, "email": "ana@acme.io", "email_verified": true, "name": "Ana",
			"department": []string{" Cuentas por pagar "}, "manager_email": "Jefe@Acme.io", "groups": []string{"x"}}
	}
	code, err := f.svc.Complete(ctx, f.start(t, "ana@acme.io"), "good-code")
	if err != nil {
		t.Fatal(err)
	}
	id, err := f.svc.Exchange(ctx, code)
	if err != nil {
		t.Fatal(err)
	}
	if id.Department == nil || *id.Department != "Cuentas por pagar" || id.Manager == nil || *id.Manager != "Jefe@Acme.io" {
		t.Fatalf("identity = %+v", id)
	}
}

func TestUnmappedOrMissingClaimsAreNil(t *testing.T) {
	ctx := context.Background()
	f := newFixture(t, func(o *Options) {
		o.ClaimNames = func(context.Context, string) (string, string) { return "department", "manager_email" }
	})
	f.setup(t)
	code, err := f.svc.Complete(ctx, f.start(t, "ana@acme.io"), "good-code") // the default token has neither claim
	if err != nil {
		t.Fatal(err)
	}
	id, _ := f.svc.Exchange(ctx, code)
	if id.Department != nil || id.Manager != nil {
		t.Fatalf("claims invented: %+v", id)
	}
	// without ClaimNames nothing is read at all
	g := newFixture(t)
	g.setup(t)
	g.idp.claims = func(nonce string) map[string]any {
		return map[string]any{"iss": g.idp.srv.URL, "sub": "s", "aud": "client-1", "exp": g.clock().Add(3600e9).Unix(), "iat": g.clock().Unix(),
			"nonce": nonce, "email": "ana@acme.io", "email_verified": true, "department": "Ventas"}
	}
	code, _ = g.svc.Complete(ctx, g.start(t, "ana@acme.io"), "good-code")
	if id, _ := g.svc.Exchange(ctx, code); id.Department != nil {
		t.Fatal("a claim was read although the organization maps none")
	}
}
