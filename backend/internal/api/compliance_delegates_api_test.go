package api_test

import (
	"context"
	"strings"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/compliance"
)

// memDelegates is an in-memory list of the people the owner allowed to use the compliance search.
type memDelegates struct{ ids []string }

func (m *memDelegates) Delegates(context.Context, string) ([]string, error) { return m.ids, nil }
func (m *memDelegates) SetDelegates(_ context.Context, _ string, ids []string, _ string) error {
	m.ids = ids
	return nil
}

// The old way of allowing an administrator to use the compliance search (PUT /governance/compliance/delegates, owner
// only) maps to the function Cumplimiento: adding a person gives it, removing them takes it away, the other
// functions stay, and nobody but the owner does it.
func TestComplianceDelegatesMapToFunction(t *testing.T) {
	e, owner, _, _, _, _, _, org := officesWorldSealedOpts(t, func(o *opts) {
		base := o.deps
		o.deps = func(x *api.Deps) {
			base(x)
			x.Governance = &api.GovernanceDeps{Compliance: &compliance.Service{Source: fakeComplianceSource{}}, Delegates: &memDelegates{}}
		}
	})
	ownerP := auth.Principal{UserID: e.userID(owner), OrgID: org, Role: auth.RoleOwner}
	email := "deleg-admin@example.com"
	e.register(email, "Xdeleg")
	if _, err := e.svc.AddMember(context.Background(), ownerP, email, auth.RoleAdmin); err != nil {
		t.Fatal(err)
	}
	s, err := e.svc.Login(context.Background(), auth.LoginInput{Email: email, Password: goodPW, OrgID: org}, auth.ClientMeta{})
	if err != nil {
		t.Fatal(err)
	}
	admin, adminID := s.AccessToken, e.userID(s.AccessToken)
	e.json("PUT", api1+"/members/"+adminID+"/functions", owner, map[string]any{"functions": []string{"platform"}}, 200)
	held := func() string {
		_, raw := e.do("GET", api1+"/me/functions", admin, nil, nil)
		out := string(raw)
		return out[:strings.Index(out, `"catalog"`)]
	}
	search := func() int {
		return e.status("POST", api1+"/governance/compliance/search", admin, map[string]any{})
	}

	if c := e.status("PUT", api1+"/governance/compliance/delegates", admin, map[string]any{"user_ids": []string{adminID}}); c != 403 {
		t.Fatalf("an administrator delegates compliance = %d, want 403", c)
	}
	if strings.Contains(held(), "compliance") {
		t.Fatalf("a refused change must not grant anything: %s", held())
	}
	if c := search(); c != 403 {
		t.Fatalf("without Cumplimiento the search = %d, want 403", c)
	}
	e.json("PUT", api1+"/governance/compliance/delegates", owner, map[string]any{"user_ids": []string{adminID}}, 200)
	if h := held(); !strings.Contains(h, `"compliance"`) || !strings.Contains(h, `"platform"`) {
		t.Fatalf("delegating gives Cumplimiento and keeps the rest: %s", h)
	}
	if c := search(); c == 403 || c == 401 {
		t.Fatalf("a delegate must pass the compliance guard, got %d", c)
	}
	e.json("PUT", api1+"/governance/compliance/delegates", owner, map[string]any{"user_ids": []string{}}, 200)
	if h := held(); strings.Contains(h, "compliance") || !strings.Contains(h, `"platform"`) {
		t.Fatalf("removing the delegate takes Cumplimiento away and keeps the rest: %s", h)
	}
	if c := search(); c != 403 {
		t.Fatalf("after removing the delegate the search = %d, want 403", c)
	}
}
