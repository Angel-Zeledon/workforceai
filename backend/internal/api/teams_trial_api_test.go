package api_test

import (
	"context"
	"slices"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
)

// The free trial is a sample company: the central office plus HR, sales, accounting and legal, each agent in its own
// department (it goes through the same code that builds the departments of a company sign-up).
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
	if got := e.roles(s.AccessToken); !slices.Equal(got, []string{"accounting", "analyst", "assistant", "hr", "legal", "operations", "sales"}) {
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
	if !slices.Equal(names, []string{"Contabilidad", "Legal", "RR. HH.", "Ventas"}) {
		t.Fatalf("departments = %v", names)
	}
	var agents []struct {
		ID   string `json:"id"`
		Role string `json:"role"`
	}
	if c := e.call("GET", "/api/v1/agents", s.AccessToken, nil, &agents); c != 200 {
		t.Fatalf("agents = %d", c)
	}
	want := map[string]string{"hr": byName["RR. HH."], "sales": byName["Ventas"], "accounting": byName["Contabilidad"], "legal": byName["Legal"],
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
	if private != 4 {
		t.Fatalf("want 4 private offices besides General, got %+v", ol)
	}
	// Opening it again does not build it twice.
	e.roles(s.AccessToken)
	e.call("GET", "/api/v1/org/departments", s.AccessToken, nil, &deps)
	if len(deps.Items) != 4 {
		t.Fatalf("departments = %d", len(deps.Items))
	}
}
