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

func boolp(b bool) *bool { return &b }

// A corporate tree: Finanzas > Cuentas por pagar > Proveedores nacionales, and Ventas next to it.
var routingTree = []application.OfficeNode{
	{ID: "general", Name: "General", General: true},
	{ID: "fin", Name: "Finanzas", ParentID: "general"},
	{ID: "cxp", Name: "Cuentas por pagar", ParentID: "fin"},
	{ID: "prov", Name: "Proveedores nacionales", ParentID: "cxp"},
	{ID: "ventas", Name: "Ventas", ParentID: "general"},
}

func routingSvc() (*application.ModelPolicyService, *memory.Store) {
	s, st := policySvc("")
	s.Caps = st
	s.OfficeTree = func(context.Context, string) []application.OfficeNode { return routingTree }
	s.TTL = 0 // no cache between steps
	s.Providers = func(context.Context) ([]string, string, error) { return []string{"openai", "anthropic", "ollama"}, "openai", nil }
	s.OwnProviders = func(context.Context) []string { return []string{"vllm"} }
	s.InstallRouting = func(context.Context) (application.InstallRouting, error) {
		return application.InstallRouting{
			Tiers:         map[string]map[string]string{"small": {"openai": "gpt-4.1-nano", "ollama": "llama3.2:3b"}, "large": {"openai": "gpt-5"}},
			Adaptive:      true,
			AdaptiveSmall: 1200,
			Order:         []string{"ollama", "openai"},
		}, nil
	}
	return s, st
}

func auditActions(st *memory.Store) []string {
	var out []string
	for _, a := range st.Audit() {
		out = append(out, a.Action)
	}
	return out
}

// The organization's value replaces the installation's; with no value the installation's is used.
func TestRoutingPrecedenceOrganizationOverInstallation(t *testing.T) {
	in := application.InstallRouting{
		Tiers:    map[string]map[string]string{"small": {"openai": "gpt-4.1-nano", "ollama": "llama3.2:3b"}, "large": {"openai": "gpt-5"}},
		Adaptive: true, AdaptiveSmall: 1200, Order: []string{"ollama", "openai"},
	}
	// no value of the organization: the installation decides everything
	eff := application.MergeRouting(application.ModelRouting{}, in)
	if eff.Tiers["small"]["openai"] != "gpt-4.1-nano" || eff.Tiers["large"]["openai"] != "gpt-5" || eff.Adaptive == nil || !*eff.Adaptive ||
		eff.AdaptiveSmall != 1200 || !reflect.DeepEqual(eff.Order, []string{"ollama", "openai"}) {
		t.Fatalf("installation values lost: %+v", eff)
	}
	// the organization chooses: its model wins for that provider and tier; the rest still comes from the installation
	org := application.ModelRouting{
		Tiers:         map[string]map[string]string{"small": {"openai": "gpt-4.1-mini"}, "standard": {"anthropic": "claude-sonnet-4-5"}},
		Adaptive:      boolp(false), // an explicit "off" is a value too
		AdaptiveSmall: 500, Order: []string{"openai", "ollama"},
	}
	eff = application.MergeRouting(org, in)
	if eff.Tiers["small"]["openai"] != "gpt-4.1-mini" || eff.Tiers["small"]["ollama"] != "llama3.2:3b" || eff.Tiers["large"]["openai"] != "gpt-5" ||
		eff.Tiers["standard"]["anthropic"] != "claude-sonnet-4-5" {
		t.Fatalf("tiers: %+v", eff.Tiers)
	}
	if *eff.Adaptive || eff.AdaptiveSmall != 500 || !reflect.DeepEqual(eff.Order, []string{"openai", "ollama"}) {
		t.Fatalf("switches: %+v", eff)
	}
	// the organization's explicit "on" also wins over an installation that has it off
	if e := application.MergeRouting(application.ModelRouting{Adaptive: boolp(true)}, application.InstallRouting{}); !*e.Adaptive {
		t.Fatal("organization on lost to installation off")
	}
}

// What the runtime receives is the organization's effective policy; with nothing stored it receives nothing and keeps
// its own (the installation's) behaviour.
func TestRoutingRuntimeReceivesTheOrganizationsPolicy(t *testing.T) {
	s, _ := routingSvc()
	ctx := context.Background()
	if p := s.Runtime(ctx); !p.Empty() {
		t.Fatalf("with no organization value nothing is sent (the runtime uses the installation's): %+v", p)
	}
	_, err := s.RoutingPut(ctx, application.ModelRouting{
		Tiers:    map[string]map[string]string{"small": {"OpenAI": "gpt-4.1-mini"}, "standard": {"anthropic": "claude-sonnet-4-5"}, "large": {"anthropic": "claude-opus-5-5"}},
		Adaptive: boolp(false), AdaptiveSmall: 800, Order: []string{"anthropic", "openai"},
	})
	if err != nil {
		t.Fatal(err)
	}
	rp := s.Runtime(ctx)
	if rp.ModelTiers["small"]["openai"] != "gpt-4.1-mini" || rp.ModelTiers["standard"]["anthropic"] != "claude-sonnet-4-5" || rp.ModelTiers["large"]["anthropic"] != "claude-opus-5-5" {
		t.Fatalf("tiers not sent: %+v", rp.ModelTiers)
	}
	if !reflect.DeepEqual(rp.PreferredProviders, []string{"anthropic", "openai"}) {
		t.Fatalf("order not sent: %v", rp.PreferredProviders)
	}
	ad, _ := rp.Gateway["adaptive"].(map[string]any)
	if ad == nil || ad["enabled"] != false || ad["small_max_tokens"] != 800 {
		t.Fatalf("an explicit off must reach the runtime (it replaces the installation's on): %+v", rp.Gateway)
	}
	// the screen shows both values and what applies
	v, err := s.RoutingGet(ctx, true)
	if err != nil {
		t.Fatal(err)
	}
	if v.Org.Tiers["small"]["openai"] != "gpt-4.1-mini" || v.Install.Tiers["small"]["openai"] != "gpt-4.1-nano" ||
		v.Effective.Tiers["small"]["openai"] != "gpt-4.1-mini" || v.Effective.Tiers["small"]["ollama"] != "llama3.2:3b" || *v.Effective.Adaptive {
		t.Fatalf("view: %+v", v)
	}
	if !reflect.DeepEqual(v.ConfiguredProviders, []string{"openai", "anthropic", "ollama", "vllm"}) || !v.CanEdit {
		t.Fatalf("providers to choose from: %v", v.ConfiguredProviders)
	}
	// "use the installation's" again: clearing every value sends nothing
	if _, err := s.RoutingPut(ctx, application.ModelRouting{}); err != nil {
		t.Fatal(err)
	}
	if p := s.Runtime(ctx); !p.Empty() {
		t.Fatalf("cleared values must give back the installation's behaviour: %+v", p)
	}
	acts := auditActions(s.Store.(*memory.Store))
	if n := countOf(acts, "settings.model_routing_updated"); n != 2 {
		t.Fatalf("each change audited: %v", acts)
	}
}

func countOf(l []string, s string) int {
	n := 0
	for _, x := range l {
		if x == s {
			n++
		}
	}
	return n
}

// The organization picks among the providers it has configured (platform keys, its own key or a local model).
func TestRoutingOnlyConfiguredProvidersAreAccepted(t *testing.T) {
	s, _ := routingSvc()
	ctx := context.Background()
	bad := []application.ModelRouting{
		{Tiers: map[string]map[string]string{"small": {"gemini": "gemini-2.5-flash"}}}, // known, not configured here
		{Order: []string{"gemini", "openai"}},
		{Tiers: map[string]map[string]string{"huge": {"openai": "gpt-5"}}},
		{Tiers: map[string]map[string]string{"small": {"openai": "claude-haiku-4-5"}}}, // a Claude model on OpenAI
		{Tiers: map[string]map[string]string{"small": {"openai": "bad name; drop"}}},
		{Tiers: map[string]map[string]string{"small": {"nope": "x"}}},
		{AdaptiveSmall: 9000},
	}
	for i, in := range bad {
		if _, err := s.RoutingPut(ctx, in); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("case %d: want ErrInvalid, got %v", i, err)
		}
	}
	// own key and local model are fine
	if _, err := s.RoutingPut(ctx, application.ModelRouting{Tiers: map[string]map[string]string{"large": {"vllm": "llama-3.3-70b"}}, Order: []string{"vllm", "ollama"}}); err != nil {
		t.Fatalf("a configured local model was refused: %v", err)
	}
	if p := s.Runtime(ctx); p.ModelTiers["large"]["vllm"] != "llama-3.3-70b" {
		t.Fatalf("not sent: %+v", p)
	}
	// the operator's ceiling still holds: a provider outside ALLOWED_PROVIDERS cannot be put in the order
	s2, _ := routingSvc()
	s2.Ceiling = application.ParseProviderList("ollama,vllm")
	if _, err := s2.RoutingPut(ctx, application.ModelRouting{Order: []string{"openai"}}); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("the server ceiling was bypassed: %v", err)
	}
	// a change of routing never wipes the rest of the policy
	s3, _ := routingSvc()
	if _, err := s3.Put(ctx, application.ModelPolicy{AllowedProviders: []string{"openai", "anthropic", "ollama"}, RoleModels: map[string]string{"legal": "anthropic/claude-sonnet-5-5"}}); err != nil {
		t.Fatal(err)
	}
	if _, err := s3.RoutingPut(ctx, application.ModelRouting{Order: []string{"anthropic"}}); err != nil {
		t.Fatal(err)
	}
	rp := s3.Runtime(ctx)
	if rp.RoleModels["legal"] != "anthropic/claude-sonnet-5-5" || len(rp.AllowedProviders) != 3 {
		t.Fatalf("an unrelated part of the policy was lost: %+v", rp)
	}
}

// The ceiling of a department goes down the tree and the strictest of the branch wins.
func TestRoutingDepartmentCapInheritsDownTheTreeStrictestWins(t *testing.T) {
	s, st := routingSvc()
	base := context.Background()
	at := func(office string) map[string]any {
		return s.Runtime(application.WithRequestOffice(base, office)).Gateway
	}
	capOf := func(office string) string { g := at(office); c, _ := g["max_tier"].(string); return c }
	if c := capOf("prov"); c != "" {
		t.Fatalf("no ceiling configured, got %q", c)
	}
	if _, err := s.SetDeptCap(base, "fin", "standard"); err != nil {
		t.Fatal(err)
	}
	for _, o := range []string{"fin", "cxp", "prov"} {
		if c := capOf(o); c != "standard" {
			t.Fatalf("%s must inherit the ceiling of Finanzas, got %q", o, c)
		}
	}
	if c := capOf("ventas"); c != "" {
		t.Fatalf("a department of another branch is not affected: %q", c)
	}
	// a sub-department may be stricter...
	if _, err := s.SetDeptCap(base, "cxp", "small"); err != nil {
		t.Fatal(err)
	}
	if capOf("fin") != "standard" || capOf("cxp") != "small" || capOf("prov") != "small" {
		t.Fatalf("stricter below: fin=%q cxp=%q prov=%q", capOf("fin"), capOf("cxp"), capOf("prov"))
	}
	// ...but never looser than the ancestors: a "large" below a "small" changes nothing
	if _, err := s.SetDeptCap(base, "prov", "large"); err != nil {
		t.Fatal(err)
	}
	if c := capOf("prov"); c != "small" {
		t.Fatalf("the more permissive ceiling must not loosen the branch: %q", c)
	}
	v, err := s.RoutingGet(base, true)
	if err != nil {
		t.Fatal(err)
	}
	byID := map[string]application.DeptTierCap{}
	for _, d := range v.Departments {
		byID[d.OfficeID] = d
	}
	if _, ok := byID["general"]; ok {
		t.Fatal("General is the whole company: it has no ceiling of its own")
	}
	if p := byID["prov"]; p.Own != "large" || p.Effective != "small" || p.From != "cxp" {
		t.Fatalf("the screen must say where the effective ceiling comes from: %+v", p)
	}
	// clearing goes back to inherit
	if _, err := s.SetDeptCap(base, "cxp", ""); err != nil {
		t.Fatal(err)
	}
	if c := capOf("prov"); c != "standard" {
		t.Fatalf("after clearing Cuentas por pagar: %q", c)
	}
	// the other parts of the gateway payload are never changed by a ceiling, and a call with no department has none
	if p := s.Runtime(base); p.Gateway["max_tier"] != nil {
		t.Fatalf("a call outside any department got a ceiling: %+v", p.Gateway)
	}
	if _, err := s.RoutingPut(base, application.ModelRouting{Adaptive: boolp(true)}); err != nil {
		t.Fatal(err)
	}
	if g := at("prov"); g["max_tier"] != "standard" || g["adaptive"] == nil {
		t.Fatalf("ceiling and adaptive together: %+v", g)
	}
	if _, err := s.SetDeptCap(base, "nope", "small"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("unknown department: %v", err)
	}
	if _, err := s.SetDeptCap(base, "general", "small"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("General: %v", err)
	}
	if _, err := s.SetDeptCap(base, "fin", "huge"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("invalid tier: %v", err)
	}
	if n := countOf(auditActions(st), "settings.model_tier_cap"); n != 4 {
		t.Fatalf("each ceiling change audited (got %d): %v", n, auditActions(st))
	}
}

func TestStrictestTierPicksTheLowestOfTheBranch(t *testing.T) {
	caps := map[string]string{"a": "large", "b": "small", "c": "standard", "z": "bogus"}
	cases := []struct {
		chain []string
		want  string
	}{
		{[]string{"x", "y"}, ""}, {[]string{"a"}, "large"}, {[]string{"a", "b", "c"}, "small"}, {[]string{"c", "a"}, "standard"}, {[]string{"z"}, ""},
	}
	for _, c := range cases {
		if got := application.StrictestTier(caps, c.chain); got != c.want {
			t.Errorf("%v = %q, want %q", c.chain, got, c.want)
		}
	}
}
