package api_test

import (
	"context"
	"encoding/json"
	"strings"
	"testing"

	"aiworkforce/backend/internal/auth"
)

// Found in production on 2026-12-07: every department of a new company (sign-up and free trial) is a PRIVATE office
// and the owner who creates them is not a member, so the direction got 404 for everything about its own departments.
// The rule: the direction (and a department's leader) manages the STRUCTURE of every department, private or not;
// its CONTENT (conversations, memory, files, results) stays sealed from whoever is not in it (D3).
func TestTrialOwnerManagesTheStructureOfItsPrivateDepartments(t *testing.T) {
	e := newTeamsEnv(t, withOffices, withPositions)
	acct, err := e.svc.CreateTrial(context.Background(), "es")
	if err != nil {
		t.Fatal(err)
	}
	s, err := e.svc.Login(context.Background(), auth.LoginInput{Email: acct.Email, Password: acct.Password}, auth.ClientMeta{})
	if err != nil {
		t.Fatal(err)
	}
	tok := s.AccessToken
	var ol officesList
	if c := e.call("GET", "/api/v1/offices", tok, nil, &ol); c != 200 {
		t.Fatalf("offices = %d", c)
	}
	var depts, all4 []string
	for _, o := range ol.Offices {
		if o.ID == "general" {
			continue
		}
		all4 = append(all4, o.ID)
		if o.Visibility == "private" {
			depts = append(depts, o.ID)
		}
	}
	// only the sensitive departments (RR. HH., Legal) are born private; the rest are open inside the company
	if len(depts) != 2 || len(all4) != 6 {
		t.Fatalf("want 2 private of 6 departments, got %+v", ol)
	}

	// the owner hires into EACH department of the trial
	for _, d := range all4 {
		var res struct {
			Agent struct {
				ID string `json:"id"`
			} `json:"agent"`
		}
		if c := e.call("POST", "/api/v1/agents/from-template", tok, map[string]any{"template_id": "data_analyst", "office_id": d}, &res); c != 201 {
			t.Fatalf("hire into %s = %d", d, c)
		}
	}

	dept := depts[0]
	// positions of the department: create, list, edit, delete
	var pos struct {
		ID string `json:"id"`
	}
	if c := e.call("POST", "/api/v1/offices/"+dept+"/positions", tok, map[string]any{"name": "Gerente"}, &pos); c != 201 {
		t.Fatalf("create position = %d", c)
	}
	if c := e.call("GET", "/api/v1/offices/"+dept+"/positions", tok, nil, nil); c != 200 {
		t.Fatalf("list positions = %d", c)
	}
	if c := e.call("PUT", "/api/v1/offices/"+dept+"/positions/"+pos.ID, tok, map[string]any{"name": "Gerente general"}, nil); c != 200 {
		t.Fatalf("edit position = %d", c)
	}

	// one of its agents: configuration, position, retire and rehire
	var all []struct {
		ID string `json:"id"`
	}
	e.call("GET", "/api/v1/agents", tok, nil, &all)
	agent := ""
	for _, a := range all {
		if jobDept(t, e, tok, a.ID) == dept {
			agent = a.ID
			break
		}
	}
	if agent == "" {
		t.Fatal("no agent in the first department")
	}
	var cfg struct {
		ContentSealed bool   `json:"content_sealed"`
		OfficeID      string `json:"office_id"`
	}
	if c := e.call("GET", "/api/v1/agents/"+agent+"/config", tok, nil, &cfg); c != 200 || !cfg.ContentSealed || cfg.OfficeID != dept {
		t.Fatalf("config = %d %+v", c, cfg)
	}
	if c := e.call("PUT", "/api/v1/agents/"+agent+"/position", tok, map[string]any{"position_id": pos.ID}, nil); c != 200 {
		t.Fatalf("assign position = %d", c)
	}
	if c := e.call("GET", "/api/v1/agents/"+agent+"/position", tok, nil, nil); c != 200 {
		t.Fatalf("read position = %d", c)
	}
	if c := e.call("DELETE", "/api/v1/agents/"+agent+"/position", tok, nil, nil); c != 204 && c != 200 {
		t.Fatalf("clear position = %d", c)
	}
	if c := e.call("POST", "/api/v1/agents/"+agent+"/retire", tok, map[string]any{"memory": map[string]any{"choice": "archive"}, "tasks": map[string]any{"choice": "cancel"}}, nil); c != 200 {
		t.Fatalf("retire = %d", c)
	}
	if c := e.call("POST", "/api/v1/agents/"+agent+"/rehire", tok, nil, nil); c != 200 {
		t.Fatalf("rehire = %d", c)
	}
	if c := e.call("DELETE", "/api/v1/offices/"+dept+"/positions/"+pos.ID, tok, nil, nil); c != 204 && c != 200 {
		t.Fatalf("delete position = %d", c)
	}

	// ...but its CONTENT stays sealed: the memory of the agent is the department's
	if c := e.call("GET", "/api/v1/agents/"+agent+"/memory", tok, nil, nil); c != 404 {
		t.Fatalf("memory of a private department's agent = %d, want 404", c)
	}
	raw := mustJSONString(t, e, tok, "/api/v1/offices/"+dept)
	if strings.Contains(raw, "conversation") {
		t.Fatalf("the office view carries content: %s", raw)
	}
}

// A person who neither is in a private department nor administers it still gets 404 for its structure.
func TestOutsiderStillGets404ForAPrivateDepartment(t *testing.T) {
	e := newTeamsEnv(t, withOffices, withPositions)
	owner := e.signup(auth.RegisterInput{Email: "dueno@empresa.com", Name: "Dueño", OrgName: "Empresa", Audience: auth.AudienceTeam, Locale: "es"})
	dept := officeFor(t, e, owner, "Legal", "private")
	var hired struct {
		Agent struct {
			ID string `json:"id"`
		} `json:"agent"`
	}
	if c := e.call("POST", "/api/v1/agents/from-template", owner.AccessToken, map[string]any{"template_id": "data_analyst", "office_id": dept}, &hired); c != 201 {
		t.Fatalf("member hire = %d", c)
	}
	member := e.addMember(owner, "miembro@empresa.com", auth.RoleMember)
	for _, p := range []struct{ method, path string }{
		{"GET", "/api/v1/offices/" + dept + "/positions"},
		{"POST", "/api/v1/offices/" + dept + "/positions"},
		{"GET", "/api/v1/agents/" + hired.Agent.ID + "/position"},
		{"GET", "/api/v1/agents/" + hired.Agent.ID + "/config"},
		{"GET", "/api/v1/agents/" + hired.Agent.ID + "/memory"},
	} {
		c := e.call(p.method, p.path, member, map[string]any{"name": "x"}, nil)
		if c != 404 && c != 403 {
			t.Fatalf("%s %s by an outsider = %d, want 404/403", p.method, p.path, c)
		}
	}
}

func mustJSONString(t *testing.T, e *teamsEnv, token, path string) string {
	t.Helper()
	var v json.RawMessage
	e.call("GET", path, token, nil, &v)
	return string(v)
}
