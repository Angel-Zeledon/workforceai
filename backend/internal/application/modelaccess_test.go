package application_test

import (
	"context"
	"errors"
	"reflect"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/memory"
)

func TestNormalizeAccess(t *testing.T) {
	for _, bad := range []application.ModelAccessRule{
		{Mode: "list"}, {Mode: "list", Models: []string{"sin-barra"}}, {Mode: "list", Models: []string{"openai/"}},
		{Mode: "list", Models: []string{"/gpt"}}, {Mode: "deny"}, {Mode: "otra"}, {},
	} {
		if _, err := application.NormalizeAccess(bad); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("%+v accepted: %v", bad, err)
		}
	}
	got, err := application.NormalizeAccess(application.ModelAccessRule{Mode: " List ", Models: []string{"OpenAI/gpt-4.1", " openai/gpt-4.1 ", "ollama/*"}})
	if err != nil || !reflect.DeepEqual(got, application.ModelAccessRule{Mode: "list", Models: []string{"openai/gpt-4.1", "ollama/*"}}) {
		t.Fatalf("list = %+v %v", got, err)
	}
	got, err = application.NormalizeAccess(application.ModelAccessRule{Mode: "local", Models: []string{"openai/x"}})
	if err != nil || !reflect.DeepEqual(got, application.ModelAccessRule{Mode: "local"}) {
		t.Fatalf("local = %+v %v", got, err)
	}
}

func TestBranchAccessKeepsEveryRuleOfTheBranch(t *testing.T) {
	rules := map[string]application.ModelAccessRule{
		"fin": {Mode: "local"}, "cxp": {Mode: "all"}, "prov": {Mode: "list", Models: []string{"ollama/*"}}, "ventas": {Mode: "list", Models: []string{"openai/*"}},
	}
	got := application.BranchAccess(rules, []string{"prov", "cxp", "fin"})
	want := []application.ModelAccessRule{{Mode: "list", Models: []string{"ollama/*"}}, {Mode: "local"}}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("got %+v want %+v", got, want)
	}
	rules["cxp"] = application.ModelAccessRule{Mode: "local"}
	if got := application.BranchAccess(rules, []string{"cxp", "fin"}); len(got) != 1 {
		t.Fatalf("a repeated rule was kept: %+v", got)
	}
	if got := application.BranchAccess(rules, []string{"rh"}); len(got) != 0 {
		t.Fatalf("no rule expected: %+v", got)
	}
}

var (
	onlyLocal  = []application.ModelAccessRule{{Mode: "local"}}
	onlyOpenAI = []application.ModelAccessRule{{Mode: "list", Models: []string{"openai/*"}}}
	denied     = []application.ModelAccessRule{{Mode: "deny"}}
)

// deptAccessSvc: Finanzas only local, Ventas only OpenAI; people: the department of each account; the assistant "a-fin" is of Finanzas.
func deptAccessSvc(t *testing.T, people map[string][]string) (*application.ModelPolicyService, *memory.Store) {
	t.Helper()
	s, st := routingSvc()
	s.Access = st
	s.PersonOffices = func(_ context.Context, _, user string) ([]string, error) { return people[user], nil }
	s.AgentOffice = func(_ context.Context, _, agent string) (string, error) {
		return map[string]string{"a-fin": "fin", "a-ventas": "ventas"}[agent], nil
	}
	for office, r := range map[string]application.ModelAccessRule{"fin": onlyLocal[0], "ventas": onlyOpenAI[0]} {
		if err := st.PutDeptModelAccess(context.Background(), domain.DemoOrgID, office, r, "admin"); err != nil {
			t.Fatal(err)
		}
	}
	return s, st
}

func wantAccess(t *testing.T, got, want []application.ModelAccessRule) {
	t.Helper()
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("got %+v want %+v", got, want)
	}
}

func actingAs(user string) context.Context { return application.WithActor(context.Background(), user) }

func TestAccessForFollowsTheAccountNotTheAssistant(t *testing.T) {
	s, _ := deptAccessSvc(t, map[string][]string{"u-ventas": {"ventas"}})
	wantAccess(t, s.AccessFor(application.WithRequestOffice(actingAs("u-ventas"), "fin"), "a-fin"), onlyOpenAI)
}

func TestAccessForMovedAccount(t *testing.T) {
	people := map[string][]string{"u": {"ventas"}}
	s, _ := deptAccessSvc(t, people)
	wantAccess(t, s.AccessFor(actingAs("u"), ""), onlyOpenAI)
	people["u"] = []string{"fin"}
	wantAccess(t, s.AccessFor(actingAs("u"), ""), onlyLocal)
}

func TestAccessForScheduledWorkUsesItsCreator(t *testing.T) {
	s, _ := deptAccessSvc(t, map[string][]string{"u-ventas": {"ventas"}})
	wantAccess(t, s.AccessFor(application.WithModelAccount(actingAs("scheduler"), "u-ventas"), "a-fin"), onlyOpenAI)
}

func TestAccessForNobodyUsesTheAssistantsOffice(t *testing.T) {
	s, _ := deptAccessSvc(t, nil)
	wantAccess(t, s.AccessFor(actingAs("scheduler"), "a-fin"), onlyLocal)
	// and the office the work is asked from counts too
	wantAccess(t, s.AccessFor(application.WithRequestOffice(actingAs("xreq:1"), "fin"), "a-ventas"), append(append([]application.ModelAccessRule{}, onlyOpenAI...), onlyLocal...))
}

func TestAccessForAccountWithoutDepartmentUsesGeneral(t *testing.T) {
	s, st := deptAccessSvc(t, nil)
	wantAccess(t, s.AccessFor(actingAs("u-nuevo"), "a-fin"), nil)
	if err := st.PutDeptModelAccess(context.Background(), domain.DemoOrgID, "general", onlyOpenAI[0], "admin"); err != nil {
		t.Fatal(err)
	}
	s2, _ := deptAccessSvc(t, map[string][]string{"u-borrado": {"departamento-borrado"}})
	s2.Access = st
	wantAccess(t, s2.AccessFor(actingAs("u-nuevo"), "a-fin"), onlyOpenAI)
	wantAccess(t, s2.AccessFor(actingAs("u-borrado"), "a-fin"), onlyOpenAI)
}

func TestAccessForSubdepartmentInherits(t *testing.T) {
	s, _ := deptAccessSvc(t, map[string][]string{"u": {"prov"}, "u2": {"ventas", "prov"}})
	wantAccess(t, s.AccessFor(actingAs("u"), ""), onlyLocal)
	if got := s.AccessFor(actingAs("u2"), ""); len(got) != 2 {
		t.Fatalf("member of two offices: both rules, got %+v", got)
	}
}

func TestTierCapFollowsTheAccount(t *testing.T) {
	s, _ := deptAccessSvc(t, map[string][]string{"u-ventas": {"ventas"}, "u-fin": {"prov"}})
	if _, err := s.SetDeptCap(context.Background(), "fin", "small"); err != nil {
		t.Fatal(err)
	}
	if g := s.Runtime(application.WithRequestOffice(actingAs("u-ventas"), "fin")).Gateway; g["max_tier"] != nil {
		t.Fatalf("an account of Ventas is not held to the ceiling of Finanzas: %+v", g)
	}
	if g := s.Runtime(application.WithRequestOffice(actingAs("u-fin"), "ventas")).Gateway; g["max_tier"] != "small" {
		t.Fatalf("an account of Finanzas keeps its ceiling elsewhere: %+v", g)
	}
}

func TestAccessForUnknownOffice(t *testing.T) {
	s, st := deptAccessSvc(t, nil)
	wantAccess(t, s.AccessFor(context.Background(), ""), onlyLocal)
	if err := st.DeleteDeptModelAccess(context.Background(), domain.DemoOrgID, "fin"); err != nil {
		t.Fatal(err)
	}
	s2, _ := deptAccessSvc(t, nil)
	s2.Access = st
	wantAccess(t, s2.AccessFor(context.Background(), ""), nil)
}

type brokenAccess struct {
	application.DeptModelAccessStore
}

func (brokenAccess) ListDeptModelAccess(context.Context, string) (map[string]application.ModelAccessRule, error) {
	return nil, errors.New("db down")
}

func TestAccessForStoreErrorDenies(t *testing.T) {
	s, _ := deptAccessSvc(t, map[string][]string{"u": {"ventas"}})
	fails := errors.New("db down")
	people, agent, tree := s.PersonOffices, s.AgentOffice, s.OfficeTree
	s.PersonOffices = func(context.Context, string, string) ([]string, error) { return nil, fails }
	wantAccess(t, s.AccessFor(actingAs("u"), ""), denied)
	s.PersonOffices = people
	s.AgentOffice = func(context.Context, string, string) (string, error) { return "", fails }
	wantAccess(t, s.AccessFor(actingAs("scheduler"), "a-fin"), denied)
	s.AgentOffice = agent
	s.OfficeTree = func(context.Context, string) []application.OfficeNode { return nil }
	wantAccess(t, s.AccessFor(actingAs("u"), ""), denied)
	s.OfficeTree = tree
	s2, _ := deptAccessSvc(t, nil)
	s2.Access = brokenAccess{}
	wantAccess(t, s2.AccessFor(actingAs("u"), ""), denied)
	if s2.EmbedAllowed(context.Background(), "openai", false) {
		t.Fatal("unreadable rules must keep the text inside")
	}
}

func TestEmbeddingsStayInsideWhenADepartmentIsLocalOnly(t *testing.T) {
	s, st := deptAccessSvc(t, nil)
	ctx := context.Background()
	if s.EmbedAllowed(ctx, "openai", false) || s.EmbedAllowed(ctx, "ollama", false) || !s.EmbedAllowed(ctx, "ollama", true) {
		t.Fatal("the company-wide index holds documents of a department that only uses local models")
	}
	if err := st.DeleteDeptModelAccess(ctx, domain.DemoOrgID, "fin"); err != nil {
		t.Fatal(err)
	}
	s2, _ := deptAccessSvc(t, nil)
	s2.Access = st
	if !s2.EmbedAllowed(ctx, "openai", false) {
		t.Fatal("no department is local only")
	}
}

func TestOwnCredentialsTravelOnlyWithDepartmentRules(t *testing.T) {
	ctx := context.Background()
	st := memory.New()
	for _, r := range []application.LLMCredentialRecord{{Provider: "openai", Model: "m", Sealed: []byte("k1")}, {Provider: "vllm", Model: "l", BaseURL: "http://10.0.0.5:8000/v1", Sealed: []byte("k2")}} {
		if err := st.PutLLMCredential(ctx, domain.DemoOrgID, r); err != nil {
			t.Fatal(err)
		}
	}
	if err := st.PutLLMActive(ctx, domain.DemoOrgID, "openai", "u"); err != nil {
		t.Fatal(err)
	}
	svc := &application.LLMService{Store: st, Sealer: plainSealer{}, Cfg: application.Config{OrgID: domain.DemoOrgID}}
	ids := func(ctx context.Context) (out []string) {
		for _, c := range svc.Apply(ctx, application.RuntimePolicy{}).ProviderCredentials {
			out = append(out, c.Provider)
		}
		return
	}
	if got := ids(ctx); !reflect.DeepEqual(got, []string{"openai"}) {
		t.Fatalf("without rules only the active key travels: %v", got)
	}
	if got := ids(application.WithModelAccess(ctx, onlyLocal)); !reflect.DeepEqual(got, []string{"openai", "vllm"}) {
		t.Fatalf("a department limited to local models needs the local one: %v", got)
	}
}

type plainSealer struct{}

func (plainSealer) Enabled() bool                                                   { return true }
func (plainSealer) Seal(_ context.Context, _, _ string, b []byte) ([]byte, error)   { return b, nil }
func (plainSealer) Unseal(_ context.Context, _, _ string, b []byte) ([]byte, error) { return b, nil }
