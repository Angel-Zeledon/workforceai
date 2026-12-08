package api_test

import (
	"context"
	"slices"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
)

// The free trial is a sample company: the central office plus HR, sales, accounting, legal, procurement and customer
// support, each agent in its own department (it goes through the same code that builds the departments of a company sign-up).
func TestTrialIsASampleCompanyWithItsDepartments(t *testing.T) {
	e := newTeamsEnv(t, withOffices)
	acct, err := e.svc.CreateTrial(context.Background(), "es")
	if err != nil {
		t.Fatal(err)
	}
	s, err := e.svc.Login(context.Background(), auth.LoginInput{Email: acct.Email, Password: acct.Password}, auth.ClientMeta{})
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
	names := []string{}
	byName := map[string]string{}
	for _, d := range deps.Items {
		names = append(names, d.Name)
		byName[d.Name] = d.ID
	}
	slices.Sort(names)
	if !slices.Equal(names, []string{"Atención al cliente", "Compras", "Contabilidad", "Legal", "RR. HH.", "Ventas"}) {
		t.Fatalf("departments = %v", names)
	}
	var agents []struct {
		ID   string `json:"id"`
		Role string `json:"role"`
	}
	if c := e.call("GET", "/api/v1/agents", s.AccessToken, nil, &agents); c != 200 {
		t.Fatalf("agents = %d", c)
	}
	want := map[string]string{"hr": byName["RR. HH."], "sales": byName["Ventas"], "accounting": byName["Contabilidad"], "legal": byName["Legal"], "procurement": byName["Compras"], "support": byName["Atención al cliente"],
		"analyst": "", "operations": "", "assistant": ""}
	for _, a := range agents {
		j, _ := e.chart.Job(application.WithOrg(context.Background(), s.OrgID), a.ID)
		if w, ok := want[a.Role]; !ok || j.DepartmentID != w {
			t.Fatalf("agent %s is in %q, want %q", a.Role, j.DepartmentID, w)
		}
	}
	var ol officesList
	if c := e.call("GET", "/api/v1/offices", s.AccessToken, nil, &ol); c != 200 {
		t.Fatalf("offices = %d", c)
	}
	private := 0
	for _, o := range ol.Offices {
		if o.Visibility == "private" {
			private++
		}
	}
	if private != 2 {
		t.Fatalf("want 2 private offices (RR. HH., Legal); the other four are born open, got %+v", ol)
	}
	// Opening it again does not build it twice.
	e.roles(s.AccessToken)
	e.call("GET", "/api/v1/org/departments", s.AccessToken, nil, &deps)
	if len(deps.Items) != 6 {
		t.Fatalf("departments = %d", len(deps.Items))
	}
}

// A person invited into a department of the sample company is a member of its office, and its responsible leads it:
// the responsible lands on their department, the employee on their chat (found in production on 2026-12-07: both
// landed on the chat because the invitation placed them in the org chart but not in the office).
func TestInvitedIntoADepartmentJoinsItsOffice(t *testing.T) {
	e := newTeamsEnv(t, withOffices)
	ctx := context.Background()
	acct, err := e.svc.CreateTrial(ctx, "es")
	if err != nil {
		t.Fatal(err)
	}
	owner, err := e.svc.Login(ctx, auth.LoginInput{Email: acct.Email, Password: acct.Password}, auth.ClientMeta{})
	if err != nil {
		t.Fatal(err)
	}
	e.roles(owner.AccessToken) // builds the sample company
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
	join := func(email, dept string, lead bool) string {
		var inv struct {
			Token string `json:"token"`
		}
		if c := e.call("POST", "/api/v1/invitations", owner.AccessToken, map[string]any{"email": email, "role": "member",
			"department_id": dept, "lead": lead}, &inv); c != 201 {
			t.Fatalf("invite %s = %d", email, c)
		}
		s, err := e.svc.AcceptInvitation(ctx, auth.AcceptInput{Token: inv.Token, Name: email, Password: goodPW}, auth.ClientMeta{})
		if err != nil {
			t.Fatal(err)
		}
		e.roles(s.AccessToken) // the first request places the person
		return s.AccessToken
	}
	type home struct {
		Level     string   `json:"level"`
		OfficeIDs []string `json:"office_ids"`
	}
	lead := join("rita@example.com", byName["RR. HH."], true)
	var h home
	if c := e.call("GET", "/api/v1/me/home", lead, nil, &h); c != 200 || h.Level != "department" || !slices.Equal(h.OfficeIDs, []string{byName["RR. HH."]}) {
		t.Fatalf("lead home = %d %+v", c, h)
	}
	emp := join("victor@example.com", byName["Ventas"], false)
	h = home{}
	if c := e.call("GET", "/api/v1/me/home", emp, nil, &h); c != 200 || h.Level != "person" {
		t.Fatalf("employee home = %d %+v", c, h)
	}
	var me struct {
		Me struct {
			Offices []string `json:"offices"`
		} `json:"me"`
	}
	e.call("GET", "/api/v1/offices", emp, nil, &me)
	if !slices.Contains(me.Me.Offices, byName["Ventas"]) || slices.Contains(me.Me.Offices, byName["RR. HH."]) {
		t.Fatalf("the employee belongs to their office and not to another department's: %v", me.Me.Offices)
	}
}
