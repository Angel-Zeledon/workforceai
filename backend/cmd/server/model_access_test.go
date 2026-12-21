package main

import (
	"context"
	"errors"
	"reflect"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/memory"
	"aiworkforce/backend/internal/offices"
)

// Whose rules an account follows, over the real departments: its place in the org chart, a department without an office of
// its own under the one above, a member of an office who is not in the chart, and nobody readable = nothing answers.
func TestDepartmentOfAnAccountForModels(t *testing.T) {
	ctx := application.WithOrg(context.Background(), "org1")
	var chartErr error
	svc := offices.New(offices.Config{Store: offices.NewMemStore(),
		Departments: func(context.Context, string) ([]offices.Dept, error) {
			return []offices.Dept{{ID: "d-legal", Name: "Legal"}, {ID: "d-contratos", Name: "Contratos", ParentID: "d-legal"}, {ID: "d-ventas", Name: "Ventas"}}, nil
		},
		Placements: func(context.Context, string) (map[string]string, error) {
			return map[string]string{"u-contratos": "d-contratos", "u-ventas": "d-ventas"}, chartErr
		},
		AgentDepts: func(context.Context, string) (map[string]string, error) {
			return map[string]string{"a-legal": "d-legal"}, nil
		},
		Agents: func(context.Context, string) ([]offices.AgentRef, error) {
			return []offices.AgentRef{{ID: "a-legal"}, {ID: "a-gen"}}, nil
		},
		People: func(context.Context, string) ([]offices.Person, error) {
			return []offices.Person{{UserID: "u-boss", Name: "Boss", Admin: true}, {UserID: "u-contratos", Name: "Con"}, {UserID: "u-ventas", Name: "Ven"},
				{UserID: "u-miembro", Name: "Mie"}, {UserID: "u-suelto", Name: "Sue"}}, nil
		}})
	boss := offices.Viewer{UserID: "u-boss", Admin: true}
	for _, d := range []string{"d-legal", "d-ventas"} { // Contratos has no office of its own
		if _, err := svc.Enable(ctx, "org1", boss, d, offices.Private); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := svc.AddMember(ctx, "org1", boss, "d-legal", "u-miembro", "member"); err != nil {
		t.Fatal(err)
	}
	st := memory.New()
	if err := st.PutDeptModelAccess(ctx, "org1", "d-legal", application.ModelAccessRule{Mode: "local"}, "u-boss"); err != nil {
		t.Fatal(err)
	}
	mp := &application.ModelPolicyService{Store: st, Access: st, Cfg: application.Config{OrgID: domain.DemoOrgID}}
	wireModelAccess(mp, svc)
	local := []application.ModelAccessRule{{Mode: "local"}}
	for user, want := range map[string][]application.ModelAccessRule{"u-contratos": local, "u-miembro": local, "u-ventas": nil, "u-suelto": nil} {
		if got := mp.AccessFor(application.WithActor(ctx, user), "a-legal"); !reflect.DeepEqual(got, want) {
			t.Errorf("%s: %+v, want %+v", user, got, want)
		}
	}
	if got := mp.AccessFor(ctx, "a-legal"); !reflect.DeepEqual(got, local) {
		t.Errorf("nobody behind the call: %+v", got)
	}
	if got := mp.AccessFor(ctx, "a-gen"); got != nil {
		t.Errorf("an assistant of General: %+v", got)
	}
	chartErr = errors.New("db down")
	if got := mp.AccessFor(application.WithActor(ctx, "u-ventas"), ""); len(got) != 1 || got[0].Mode != application.AccessDeny {
		t.Errorf("unreadable org chart: %+v", got)
	}
}

func TestOwnModelIsLocalOnlyInsideTheNetwork(t *testing.T) {
	for _, c := range []struct {
		provider, base string
		want           bool
	}{{"vllm", "http://10.0.0.5:8000/v1", true}, {"vllm", "https://vllm.example.com/v1", false}, {"ollama", "", true},
		{"openai", "http://10.0.0.5/v1", false}, {"custom", "http://10.0.0.5/v1", false}, {"azure_openai", "https://x.openai.azure.com", false}} {
		if got := ownModelLocal(application.LLMCredentialRecord{Provider: c.provider, BaseURL: c.base}); got != c.want {
			t.Errorf("%s %s = %v", c.provider, c.base, got)
		}
	}
}
