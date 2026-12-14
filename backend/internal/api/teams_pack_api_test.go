package api_test

import (
	"context"
	"slices"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/approvalprofiles"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/deptpacks"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/objstore"
	"aiworkforce/backend/internal/requestlib"
	"aiworkforce/backend/internal/roles"
)

type packEnv struct {
	*teamsEnv
	dr *drive.Service
	rl *requestlib.MemStore
}

func newPackEnv(t *testing.T) *packEnv {
	t.Helper()
	pe := &packEnv{rl: requestlib.NewMemStore()}
	pe.teamsEnv = newTeamsEnv(t, func(d *api.Deps) {
		d.Drive = drive.New(drive.Config{Store: drive.NewMemStore(), Objects: objstore.NewMemory(), OrgID: d.Cfg.OrgID, Log: d.Log})
		d.RequestLibrary = pe.rl
		pe.dr = d.Drive
		withOffices(d)
	})
	return pe
}

// The sample company of the free trial comes with the six standard departments of a company, each as a department pack:
// its agents (specialties) working in it, its own folder tree, the example requests published in its library and the
// suggested recurring tasks in its folder. The skills come with each specialty.
func TestTrialCompanyComesWithTheDepartmentPacks(t *testing.T) {
	e := newPackEnv(t)
	ctx := context.Background()
	acct, err := e.svc.CreateTrial(ctx, "es")
	if err != nil {
		t.Fatal(err)
	}
	s, err := e.svc.Login(ctx, auth.LoginInput{Email: acct.Email, Password: acct.Password}, auth.ClientMeta{})
	if err != nil {
		t.Fatal(err)
	}
	if got := e.roles(s.AccessToken); !slices.Equal(got, []string{"accounting", "analyst", "assistant", "hr", "legal", "operations", "procurement", "sales", "support"}) {
		t.Fatalf("roles = %v", got)
	}
	var deps struct {
		Items []struct {
			ID   string `json:"id"`
			Name string `json:"name"`
		} `json:"items"`
	}
	if c := e.call("GET", "/api/v1/org/departments", s.AccessToken, nil, &deps); c != 200 {
		t.Fatalf("departments = %d", c)
	}
	byName := map[string]string{}
	for _, d := range deps.Items {
		byName[d.Name] = d.ID
	}
	department := map[string]string{"hr": "RR. HH.", "sales": "Ventas", "accounting": "Contabilidad", "legal": "Legal", "procurement": "Compras", "support": "Atención al cliente"}
	if len(byName) != len(department) {
		t.Fatalf("departments = %v", byName)
	}
	var agents []struct {
		ID   string `json:"id"`
		Role string `json:"role"`
	}
	e.call("GET", "/api/v1/agents", s.AccessToken, nil, &agents)
	items, err := e.rl.List(ctx, s.OrgID)
	if err != nil {
		t.Fatal(err)
	}
	for key, name := range department {
		id := byName[name]
		pack, ok := deptpacks.For(key)
		if !ok || id == "" {
			t.Fatalf("%s: no pack or no department %q", key, name)
		}
		// agents: the department's specialty works in it
		for _, role := range pack.Agents() {
			if role == "analyst" {
				continue // the analyst of sales and accounting is the company's one, in the central office
			}
			found := false
			for _, a := range agents {
				if a.Role != role {
					continue
				}
				found = true
				if j, _ := e.chart.Job(application.WithOrg(ctx, s.OrgID), a.ID); j.DepartmentID != id {
					t.Fatalf("%s works in %q, want %q", role, j.DepartmentID, id)
				}
			}
			if !found {
				t.Fatalf("no %s agent", role)
			}
		}
		// folders
		folder, err := e.dr.OfficeFolder(application.WithOrg(ctx, s.OrgID), id)
		if err != nil {
			t.Fatalf("%s: no folder: %v", key, err)
		}
		path := folder.Path
		if got := folderNames(t, e.dr, s.OrgID, path); !slices.Equal(slices.Sorted(slices.Values(got)), slices.Sorted(slices.Values(pack.Folders("es")))) {
			t.Fatalf("%s folders = %v, want %v", key, got, pack.Folders("es"))
		}
		noteName, _ := pack.TasksNote("es")
		if _, err := e.dr.FileByPath(application.WithOrg(ctx, s.OrgID), path+"/"+noteName); err != nil {
			t.Fatalf("%s: the suggested tasks are not in the folder: %v", key, err)
		}
		// the approval chain of the kind of department is left in its folder, for the leader to edit
		if ap, ok := approvalprofiles.For(key); !ok {
			t.Fatalf("%s: no approval profile", key)
		} else if apName, _ := ap.Note("es"); true {
			if _, err := e.dr.FileByPath(application.WithOrg(ctx, s.OrgID), path+"/"+apName); err != nil {
				t.Fatalf("%s: the approval chain is not in the folder: %v", key, err)
			}
		}
		// library: the example requests, published at department level and for the agent that does them
		got := map[string]requestlib.Item{}
		for _, it := range items {
			if it.OfficeID == id {
				got[it.Title] = it
			}
		}
		want := pack.Requests("es")
		if len(got) != len(want) {
			t.Fatalf("%s: %d requests in the library, want %d", key, len(got), len(want))
		}
		for _, r := range want {
			it, ok := got[r.Title]
			if !ok || it.Status != requestlib.Published || it.Text != r.Text {
				t.Fatalf("%s: request %q = %+v", key, r.Title, it)
			}
			// a guided form: one typed field per blank, with its words
			if len(it.Schema) != len(r.Fields) || len(it.Schema) == 0 || it.Schema[0].Label == "" || it.Schema[0].Help == "" {
				t.Fatalf("%s: request %q is not a guided form: %+v", key, r.Title, it.Schema)
			}
			ag := ""
			for _, a := range agents {
				if a.ID == it.AgentID {
					ag = a.Role
				}
			}
			if ag != r.AgentRole {
				t.Fatalf("%s: request %q is for agent role %q, want %q", key, r.Title, ag, r.AgentRole)
			}
		}
	}
	// nothing is published at the company level or in the central office by the packs
	for _, it := range items {
		if !slices.Contains(departmentIDs(byName), it.OfficeID) {
			t.Fatalf("request outside the departments: %+v", it)
		}
	}
	// opening it again does not build it twice
	e.roles(s.AccessToken)
	if again, _ := e.rl.List(ctx, s.OrgID); len(again) != len(items) {
		t.Fatalf("library grew from %d to %d", len(items), len(again))
	}
}

func departmentIDs(m map[string]string) []string {
	out := []string{}
	for _, id := range m {
		out = append(out, id)
	}
	return out
}

// The lead of a department sees the department's example requests in the library (and nobody else's: a private office
// answers only to its members), through the same route every screen uses.
func TestDepartmentLeadSeesItsPackRequests(t *testing.T) {
	e := newPackEnv(t)
	ctx := context.Background()
	acct, _ := e.svc.CreateTrial(ctx, "es")
	owner, err := e.svc.Login(ctx, auth.LoginInput{Email: acct.Email, Password: acct.Password}, auth.ClientMeta{})
	if err != nil {
		t.Fatal(err)
	}
	e.roles(owner.AccessToken)
	var deps struct {
		Items []struct {
			ID   string `json:"id"`
			Name string `json:"name"`
		} `json:"items"`
	}
	e.call("GET", "/api/v1/org/departments", owner.AccessToken, nil, &deps)
	byName := map[string]string{}
	for _, d := range deps.Items {
		byName[d.Name] = d.ID
	}
	var inv struct {
		Token string `json:"token"`
	}
	if c := e.call("POST", "/api/v1/invitations", owner.AccessToken, map[string]any{"email": "clara@example.com", "role": "member",
		"department_id": byName["Atención al cliente"], "lead": true}, &inv); c != 201 {
		t.Fatalf("invite = %d", c)
	}
	lead, err := e.svc.AcceptInvitation(ctx, auth.AcceptInput{Token: inv.Token, Name: "Clara", Password: goodPW}, auth.ClientMeta{})
	if err != nil {
		t.Fatal(err)
	}
	e.roles(lead.AccessToken)
	var list []requestlib.Item
	if c := e.call("GET", "/api/v1/request-library", lead.AccessToken, nil, &list); c != 200 {
		t.Fatalf("library = %d", c)
	}
	pack, _ := deptpacks.For("support")
	if len(list) != len(pack.Requests("es")) {
		t.Fatalf("the lead of Atención al cliente sees %d requests, want %d: %+v", len(list), len(pack.Requests("es")), list)
	}
	for _, it := range list {
		if it.OfficeID != byName["Atención al cliente"] {
			t.Fatalf("a request of another department leaked: %+v", it)
		}
	}
}

// A department created by hand through the same door as the sign-up gets its pack too, in the organization's language,
// and a profession without a pack (education) gets none.
func TestCreatedDepartmentGetsItsPackInTheOrgLanguage(t *testing.T) {
	e := newPackEnv(t)
	s := e.signup(auth.RegisterInput{Email: "ceo@empresa.com", Name: "Ceo", OrgName: "Empresa", Audience: auth.AudienceCompany, Locale: "en"})
	var out struct {
		Team struct {
			ID   string `json:"id"`
			Name string `json:"name"`
		} `json:"team"`
	}
	if c := e.call("POST", "/api/v1/teams", s.AccessToken, map[string]any{"profession": "procurement"}, &out); c != 201 {
		t.Fatalf("create team = %d", c)
	}
	if out.Team.Name != "Procurement" {
		t.Fatalf("name = %q", out.Team.Name)
	}
	pack, _ := deptpacks.For("procurement")
	items, _ := e.rl.List(context.Background(), s.OrgID)
	n := 0
	for _, it := range items {
		if it.OfficeID == out.Team.ID {
			n++
			if !slices.ContainsFunc(pack.Requests("en"), func(r deptpacks.Request) bool { return r.Title == it.Title }) {
				t.Fatalf("request not in English: %q", it.Title)
			}
		}
	}
	if n != len(pack.Requests("en")) {
		t.Fatalf("%d requests, want %d", n, len(pack.Requests("en")))
	}
	prof, _ := roles.ProfessionOf("procurement")
	if got := folderNames(t, e.dr, s.OrgID, "/Offices/Procurement"); !slices.Equal(slices.Sorted(slices.Values(got)), slices.Sorted(slices.Values(prof.Folders("en")))) {
		t.Fatalf("folders = %v", got)
	}
	if _, err := e.dr.FileByPath(application.WithOrg(context.Background(), s.OrgID), "/Offices/Procurement/Suggested tasks.md"); err != nil {
		t.Fatal(err)
	}
	if c := e.call("POST", "/api/v1/teams", s.AccessToken, map[string]any{"profession": "education"}, &out); c != 201 {
		t.Fatalf("create education = %d", c)
	}
	after, _ := e.rl.List(context.Background(), s.OrgID)
	for _, it := range after {
		if it.OfficeID == out.Team.ID {
			t.Fatalf("education has no pack: %+v", it)
		}
	}
}
