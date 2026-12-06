package api_test

import (
	"testing"

	"aiworkforce/backend/internal/auth"
)

// QA case 38: a project created from the Projects page belongs to the office on screen; nobody creates one in a
// private office they cannot enter.
func TestProjectDraftKeepsTheOfficeItIsCreatedFrom(t *testing.T) {
	p := newPrivateWork(t)
	id := str(p.e.json("POST", api1+"/projects/draft", p.ana, map[string]any{"goal": "Campaña de fin de año", "template_id": "tpl-generic", "office_id": p.dep}, 201), "project_id")
	found := false
	for _, x := range p.e.list(api1+"/projects", p.ana) {
		if x["id"] == id {
			found = true
			if x["office_id"] != p.dep {
				t.Fatalf("office_id = %v, want %s", x["office_id"], p.dep)
			}
		}
	}
	if !found {
		t.Fatal("the office's member does not see the project")
	}
	for _, x := range p.e.list(api1+"/projects", p.beto) {
		if x["id"] == id {
			t.Fatal("a project of a private office is listed for who is not in it")
		}
	}
	// like a request: a member outside the private office cannot create there (admins may enter any office)
	carla := p.e.member(p.owner, "carla-pw@example.com", auth.RoleMember)
	p.e.json("POST", api1+"/projects/draft", carla, map[string]any{"goal": "x", "template_id": "tpl-generic", "office_id": p.dep}, 404)
	// without an office it stays as before (no office)
	other := str(p.e.json("POST", api1+"/projects/draft", p.beto, map[string]any{"goal": "y", "template_id": "tpl-generic"}, 201), "project_id")
	for _, x := range p.e.list(api1+"/projects", p.beto) {
		if x["id"] == other && x["office_id"] != nil && x["office_id"] != "" {
			t.Fatalf("office-less project got %v", x["office_id"])
		}
	}
}
