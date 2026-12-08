package api_test

import (
	"strings"
	"testing"

	"aiworkforce/backend/internal/auth"
)

// Functions of direction: an existing administrator keeps every power; a narrowed one only has its own; only the owner
// (or an administrator inside their own functions) assigns them; the change is audited.
func TestFunctionsOfDirection(t *testing.T) {
	e := newPermEnv(t)
	owner := e.register("owner@example.com", "O")
	admin := e.member(owner, "admin@example.com", auth.RoleAdmin)
	other := e.member(owner, "other@example.com", auth.RoleAdmin)
	member := e.member(owner, "member@example.com", auth.RoleMember)
	tok := owner.AccessToken
	adminID, otherID, memberID := e.userID(admin), e.userID(other), e.userID(member)
	setting := func() int { return e.status("PUT", "/api/v1/permissions/default", admin, map[string]string{"level": "important"}) }
	e.register("newcomer@example.com", "N")
	invite := func() int {
		return e.status("POST", "/api/v1/auth/members", admin, map[string]any{"email": "newcomer@example.com", "role": "member"})
	}

	// nothing changed for an administrator that was never narrowed
	if c := setting(); c != 200 {
		t.Fatalf("admin not narrowed changes settings = %d", c)
	}
	_, raw := e.do("GET", "/api/v1/me/functions", admin, nil, nil)
	for _, f := range []string{"business", "platform", "compliance", "finance"} {
		if !strings.Contains(string(raw), `"`+f+`"`) {
			t.Fatalf("an existing administrator must hold %s: %s", f, raw)
		}
	}

	put := func(token, id string, fns ...string) int {
		return e.status("PUT", "/api/v1/members/"+id+"/functions", token, map[string]any{"functions": fns})
	}
	if c := put(tok, adminID, "compliance"); c != 200 {
		t.Fatalf("owner narrows the administrator = %d", c)
	}
	if c := setting(); c != 403 {
		t.Fatalf("compliance-only changes company settings = %d, want 403", c)
	}
	if c := invite(); c != 403 {
		t.Fatalf("compliance-only invites people = %d, want 403", c)
	}
	if c := put(tok, adminID, "platform"); c != 200 {
		t.Fatal(c)
	}
	if c := setting(); c != 200 {
		t.Fatalf("TI changes the settings = %d", c)
	}
	if c := invite(); c != 201 && c != 200 {
		t.Fatalf("TI invites people = %d", c)
	}
	_, raw = e.do("GET", "/api/v1/me/functions", admin, nil, nil)
	if !strings.Contains(string(raw), `"functions":["platform"]`) {
		t.Fatalf("what TI holds: %s", raw)
	}

	// who may assign
	if c := put(admin, adminID, "platform", "finance"); c != 403 {
		t.Fatalf("an administrator widened their own functions = %d, want 403", c)
	}
	if c := put(admin, otherID, "finance"); c != 403 {
		t.Fatalf("TI handed out Finanzas = %d, want 403", c)
	}
	if c := put(member, otherID, "finance"); c != 403 {
		t.Fatalf("a member assigns functions = %d, want 403", c)
	}
	if c := put(tok, memberID, "finance"); c != 400 {
		t.Fatalf("functions for a plain member = %d, want 400", c)
	}
	if c := put(tok, otherID, "everything"); c != 400 {
		t.Fatalf("an unknown function = %d, want 400", c)
	}
}
