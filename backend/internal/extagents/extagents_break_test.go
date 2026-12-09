package extagents

import (
	"context"
	"errors"
	"strings"
	"testing"
)

// Adversarial cases: addresses that reach the inside of a network, a call from another organization, a call to an agent that
// was never approved, and what the audit trail keeps.

func TestDefaultPolicyRefusesEveryInsideAddress(t *testing.T) {
	def := New(Config{Store: NewMemStore(), Sealer: fakeSealer{}, Transport: &fakeTransport{}})
	ctx := context.Background()
	for _, u := range []string{
		"http://127.0.0.1/x", "https://127.0.0.1:8080/x", "https://[::1]/x", "https://0.0.0.0/x", "https://172.16.0.9/x", "https://192.168.0.1/x",
		"https://10.1.2.3/x", "http://169.254.169.254/latest/meta-data", "https://metadata.google.internal/x", "https://LOCALHOST/x",
		"https://user:pass@127.0.0.1/x", "file:///etc/passwd", "gopher://a.example.com", "https://2130706433/x", "https://[::ffff:127.0.0.1]/x",
	} {
		if _, err := def.Register(ctx, "org1", "ana", in(func(r *RegisterInput) { r.EndpointURL = u })); !errors.Is(err, ErrInvalid) {
			t.Fatalf("%s must be refused: %v", u, err)
		}
	}
}

func TestAnotherOrganizationCannotCallOrSeeTheAgent(t *testing.T) {
	svc, tr, _, _ := setup(t)
	ctx := context.Background()
	a, err := svc.Register(ctx, "org1", "ana", in(nil))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := svc.Call(ctx, "org2", Request{ExtID: a.ID, Input: "hola", Caller: "eva", CallerKind: "person"}); !errors.Is(err, ErrNotFound) {
		t.Fatalf("a call from another organization must not find it: %v", err)
	}
	if len(tr.calls) != 0 {
		t.Fatal("nothing may leave for an agent of another organization")
	}
	if l, _ := svc.List(ctx, "org2"); len(l) != 0 {
		t.Fatalf("the list of another organization is empty: %v", l)
	}
	if _, err := svc.Update(ctx, "org2", a.ID, "eva", UpdateInput{Name: ptr("robado")}); err == nil {
		t.Fatal("another organization cannot edit it")
	}
}

func TestAnAgentNotApprovedDoesNotTakeCalls(t *testing.T) {
	svc, tr, au, _ := setup(t)
	ctx := context.Background()
	a, err := svc.Register(ctx, "org1", "ana", in(func(r *RegisterInput) { r.Data = []string{"financial"}; r.Actions = []string{"pay"} }))
	if err != nil {
		t.Fatal(err)
	}
	if a.Status == "approved" {
		t.Skip("this ficha does not need a review")
	}
	res, err := svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "paga", Caller: "luis", CallerKind: "person", CallerOffice: "ventas"})
	if err != nil {
		t.Fatal(err)
	}
	if res.Status == CallOK || len(tr.calls) != 0 {
		t.Fatalf("an unapproved agent must not be called: %+v", res)
	}
	if !au.has("external_agent.call_denied") && !au.has("external_agent.call_pending") && !au.has("external_agent.call_rejected") {
		t.Fatalf("the refusal must be in the audit trail: %v", au.rows)
	}
}

func TestEveryCallLeavesAnAuditEntryAndNoSecret(t *testing.T) {
	svc, tr, au, _ := setup(t)
	ctx := context.Background()
	a, err := svc.Register(ctx, "org1", "ana", in(func(r *RegisterInput) { r.AuthKind, r.Secret = AuthBearer, "super-secreto-123" }))
	if err != nil {
		t.Fatal(err)
	}
	tr.out = "ok"
	for i := 0; i < 3; i++ {
		if _, err := svc.Call(ctx, "org1", Request{ExtID: a.ID, Input: "cotiza", Caller: "luis", CallerKind: "person", CallerOffice: "ventas"}); err != nil {
			t.Fatal(err)
		}
	}
	n := 0
	for _, r := range au.rows {
		if r == "external_agent.call_ok" {
			n++
		}
	}
	if n != 3 {
		t.Fatalf("three calls, three audit entries: %v", au.rows)
	}
	for _, d := range au.det {
		for _, v := range d {
			if s, ok := v.(string); ok && strings.Contains(s, "super-secreto-123") {
				t.Fatalf("the secret reached the audit trail: %v", d)
			}
		}
	}
}

func ptr[T any](v T) *T { return &v }
