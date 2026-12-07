package api_test

import (
	"context"
	"slices"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/orgchart"
)

// testDepartmentExists is the DepartmentExists hook of the auth service in the test server.
func testDepartmentExists(d *api.Deps, ctx context.Context, org, id string) bool {
	if d.OrgChart == nil {
		return false
	}
	ds, _ := d.OrgChart.Store.ListDepartments(ctx, org)
	return slices.ContainsFunc(ds, func(x orgchart.Department) bool { return x.ID == id })
}

// The direction delegates (decision 2026-12-06): off by default, a responsible invites people to their own department
// (members only) and hires agents for it only when an owner or administrator turned it on. The server decides.
func TestLeadDelegationOverHTTP(t *testing.T) {
	p := newOfficeApprovals(t, func(o *opts) { o.skills = true })
	e, owner := p.e, p.owner.AccessToken
	legal, finanzas := officeIDByName(t, p, "Legal"), officeIDByName(t, p, "Finanzas")
	hire := func(token, office string) int {
		body := map[string]any{"template_id": "data_analyst"}
		if office != "" {
			body["office_id"] = office
		}
		return e.status("POST", api1+"/agents/from-template", token, body)
	}
	invite := func(token, email, role, dept string, lead bool) int {
		body := map[string]any{"email": email, "role": role, "department_id": dept}
		if lead {
			body["lead"] = true
		}
		return e.status("POST", api1+"/invitations", token, body)
	}

	// off by default: the same refusals as before
	if c := hire(p.ana, legal); c != 403 {
		t.Fatalf("hire with delegation off = %d", c)
	}
	if c := invite(p.ana, "nuevo1@example.com", "member", legal, false); c != 403 {
		t.Fatalf("invite with delegation off = %d", c)
	}
	d := e.json("GET", api1+"/org/delegation", p.ana, nil, 200)
	if d["leads_invite"] != false || d["leads_hire"] != false {
		t.Fatalf("default delegation = %v", d)
	}
	// who changes it: not a responsible, not a plain member; owners and administrators do
	if c := e.status("PUT", api1+"/org/delegation", p.ana, map[string]any{"leads_invite": true, "leads_hire": true}); c != 403 {
		t.Fatalf("a responsible changing the delegation = %d", c)
	}

	// invitations only
	e.json("PUT", api1+"/org/delegation", p.beto, map[string]any{"leads_invite": true, "leads_hire": false}, 200)
	if c := invite(p.ana, "nuevo2@example.com", "member", legal, false); c != 201 {
		t.Fatalf("delegated invite to her office = %d", c)
	}
	for name, c := range map[string]int{
		"another office":         invite(p.ana, "nuevo3@example.com", "member", finanzas, false),
		"no office":              invite(p.ana, "nuevo4@example.com", "member", "", false),
		"as admin":               invite(p.ana, "nuevo5@example.com", "admin", legal, false),
		"as owner":               invite(p.ana, "nuevo6@example.com", "owner", legal, false),
		"as responsible":         invite(p.ana, "nuevo7@example.com", "member", legal, true),
		"as viewer":              invite(p.ana, "nuevo8@example.com", "viewer", legal, false),
		"hiring still not given": hire(p.ana, legal),
	} {
		if c != 403 {
			t.Fatalf("%s = %d, want 403", name, c)
		}
	}
	// a person who is not a responsible still cannot (carla leads Privada, beto leads nothing: beto is an admin, fine)
	if c := invite(p.e.member(p.owner, "plain@example.com", "member"), "nuevo9@example.com", "member", legal, false); c != 403 {
		t.Fatalf("a member who does not lead = %d", c)
	}
	// the one she invited can be taken back by her
	list := e.json("GET", api1+"/invitations", p.ana, nil, 200)["invitations"].([]any)
	var id string
	for _, i := range list {
		if m := i.(map[string]any); m["email"] == "nuevo2@example.com" {
			id = m["id"].(string)
		}
	}
	if id == "" {
		t.Fatalf("invitation not listed: %v", list)
	}
	if c := e.status("DELETE", api1+"/invitations/"+id, p.ana, nil); c != 204 {
		t.Fatalf("revoking her own invitation = %d", c)
	}

	// hiring only
	e.json("PUT", api1+"/org/delegation", owner, map[string]any{"leads_invite": false, "leads_hire": true}, 200)
	if c := invite(p.ana, "nuevo10@example.com", "member", legal, false); c != 403 {
		t.Fatalf("invite after turning it off = %d", c)
	}
	for name, c := range map[string]int{"another office": hire(p.ana, finanzas), "General (no office)": hire(p.ana, ""), "General": hire(p.ana, "general")} {
		if c != 403 {
			t.Fatalf("hire in %s = %d, want 403", name, c)
		}
	}
	if c := hire(p.ana, legal); c != 201 {
		t.Fatalf("delegated hire in her office = %d", c)
	}
	if c := hire(p.e.member(p.owner, "plain2@example.com", "member"), legal); c != 403 {
		t.Fatalf("an employee hiring = %d", c)
	}
}

func officeIDByName(t *testing.T, p *officeApprovals, name string) string {
	t.Helper()
	for _, o := range p.e.json("GET", api1+"/offices", p.owner.AccessToken, nil, 200)["offices"].([]any) {
		if m := o.(map[string]any); m["name"] == name {
			return m["id"].(string)
		}
	}
	t.Fatalf("no office %s", name)
	return ""
}
