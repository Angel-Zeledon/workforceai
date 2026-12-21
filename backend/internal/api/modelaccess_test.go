package api_test

import (
	"context"
	"encoding/json"
	"slices"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
)

const accessURL = "/api/v1/settings/model-routing/departments/"

func routingViewOf(t *testing.T, raw []byte) application.RoutingView {
	t.Helper()
	var v application.RoutingView
	if err := json.Unmarshal(raw, &v); err != nil {
		t.Fatalf("%v: %s", err, raw)
	}
	return v
}

func deptOf(t *testing.T, v application.RoutingView, id string) application.DeptTierCap {
	t.Helper()
	for _, d := range v.Departments {
		if d.OfficeID == id {
			return d
		}
	}
	t.Fatalf("no department %s in %+v", id, v.Departments)
	return application.DeptTierCap{}
}

// Only an admin account with the platform function sets which models a department uses; the rule goes down the tree, the
// screen says where it comes from and every change is audited.
func TestModelAccessOnlyTheAdminSetsIt(t *testing.T) {
	e, _ := newRoutingEnv(t)
	owner := e.register("owner@example.com", "O")
	biz := e.member(owner, "biz@example.com", auth.RoleAdmin)
	if c := e.status("PUT", "/api/v1/members/"+e.userID(biz)+"/functions", owner.AccessToken, map[string]any{"functions": []string{"business"}}); c != 200 {
		t.Fatalf("functions = %d", c)
	}
	member := e.member(owner, "member@example.com", auth.RoleMember)
	local := map[string]any{"mode": "local"}
	for name, tok := range map[string]string{"business": biz, "member": member} {
		if c := e.status("PUT", accessURL+"fin/access", tok, local); c != 403 {
			t.Errorf("%s sets the models of a department = %d, want 403", name, c)
		}
	}
	r, raw := e.do("PUT", accessURL+"fin/access", owner.AccessToken, local, nil)
	if r.StatusCode != 200 {
		t.Fatalf("owner = %d %s", r.StatusCode, raw)
	}
	v := routingViewOf(t, raw)
	fin, cxp := deptOf(t, v, "fin"), deptOf(t, v, "cxp")
	if fin.Access.Mode != "local" || fin.AccessFrom != "fin" || cxp.Access.Mode != "all" || cxp.AccessFrom != "fin" {
		t.Fatalf("fin=%+v cxp=%+v", fin, cxp)
	}
	if len(cxp.AccessEffective) != 1 || cxp.AccessEffective[0].Mode != "local" || !slices.Equal(cxp.AvailableModels, []string{"ollama/llama3.2:3b"}) {
		t.Fatalf("cxp = %+v", cxp)
	}
	if i := slices.IndexFunc(v.Models, func(m application.ModelChoice) bool { return m.ID == "ollama/llama3.2:3b" }); i < 0 || !v.Models[i].Local || v.Models[i].Label == "" || v.Models[i].ProviderLabel != "Ollama (local)" {
		t.Fatalf("models = %+v", v.Models)
	}
	if v.General == nil || v.General.OfficeID != "general" || v.General.Access.Mode != "all" {
		t.Fatalf("General (accounts without a department) = %+v", v.General)
	}
	var found bool
	for _, a := range e.mem.Audit() {
		if a.Action == "settings.model_access" && a.EntityID == "fin" {
			raw, _ := json.Marshal(a.Details)
			found = string(raw) == `{"after":{"mode":"local"},"before":{"mode":"all"}}`
		}
	}
	if !found {
		t.Fatal("the change was not audited with before and after")
	}
	// back to everything
	_, raw = e.do("PUT", accessURL+"fin/access", owner.AccessToken, map[string]any{"mode": "all"}, nil)
	if d := deptOf(t, routingViewOf(t, raw), "cxp"); d.AccessFrom != "" || len(d.AccessEffective) != 0 || len(d.AvailableModels) < 3 {
		t.Fatalf("after clearing: %+v", d)
	}
	if c := e.status("PUT", accessURL+"nope/access", owner.AccessToken, local); c != 404 {
		t.Errorf("unknown department = %d", c)
	}
	if c := e.status("PUT", accessURL+"fin/access", owner.AccessToken, map[string]any{"mode": "list"}); c != 400 {
		t.Errorf("an empty list = %d", c)
	}
	if c := e.status("PUT", accessURL+"general/access", owner.AccessToken, map[string]any{"mode": "list", "models": []string{"openai/*"}}); c != 200 {
		t.Errorf("General = %d", c)
	}
}

// A rule that would leave the department, or one below it, without any model is refused and nothing is stored.
func TestModelAccessRefusesToLeaveADepartmentWithoutAModel(t *testing.T) {
	e, _ := newRoutingEnv(t)
	owner := e.register("owner@example.com", "O")
	if c := e.status("PUT", accessURL+"cxp/access", owner.AccessToken, map[string]any{"mode": "list", "models": []string{"openai/gpt-4.1"}}); c != 200 {
		t.Fatalf("cxp = %d", c)
	}
	for _, body := range []map[string]any{
		{"mode": "local"}, // Cuentas por pagar only has OpenAI
		{"mode": "list", "models": []string{"gemini/*"}}, // not configured
	} {
		r, raw := e.do("PUT", accessURL+"fin/access", owner.AccessToken, body, nil)
		var out struct {
			Code   string            `json:"code"`
			Params map[string]string `json:"params"`
		}
		_ = json.Unmarshal(raw, &out)
		if r.StatusCode != 422 || out.Code != "department_without_model" || out.Params["department"] == "" {
			t.Errorf("%v = %d %s", body, r.StatusCode, raw)
		}
	}
	rules, err := e.mem.ListDeptModelAccess(context.Background(), owner.OrgID)
	if err != nil || len(rules) != 1 || rules["cxp"].Mode != "list" {
		t.Fatalf("stored = %+v %v", rules, err)
	}
	// a model of a configured provider that is not in the catalog may be typed by hand
	if c := e.status("PUT", accessURL+"cxp/access", owner.AccessToken, map[string]any{"mode": "list", "models": []string{"openai/gpt-nuevo"}}); c != 200 {
		t.Errorf("a model typed by hand = %d", c)
	}
}

// The person's home says whether what they write can reach a model outside the company.
func TestHomeModelScope(t *testing.T) {
	e, mp := newRoutingEnv(t)
	owner := e.register("owner@example.com", "O")
	member := e.member(owner, "member@example.com", auth.RoleMember)
	mp.PersonOffices = func(_ context.Context, _, user string) ([]string, error) { return []string{"cxp"}, nil }
	scope := func(tok string) string {
		_, raw := e.do("GET", "/api/v1/me/home", tok, nil, nil)
		var h struct {
			ModelScope string `json:"model_scope"`
		}
		_ = json.Unmarshal(raw, &h)
		return h.ModelScope
	}
	for i, c := range []struct {
		rule map[string]any
		want string
	}{
		{map[string]any{"mode": "all"}, "may_use_external"},
		{map[string]any{"mode": "local"}, "local_only"},
		{map[string]any{"mode": "list", "models": []string{"ollama/*", "openai/gpt-4.1"}}, "may_use_external"},
		{map[string]any{"mode": "list", "models": []string{"ollama/*"}}, "local_only"},
	} {
		if s := e.status("PUT", accessURL+"fin/access", owner.AccessToken, c.rule); s != 200 {
			t.Fatalf("%d: %d", i, s)
		}
		if m, o := scope(member), scope(owner.AccessToken); m != c.want || o != c.want {
			t.Errorf("%v: member %q owner %q, want %q", c.rule, m, o, c.want)
		}
	}
}
