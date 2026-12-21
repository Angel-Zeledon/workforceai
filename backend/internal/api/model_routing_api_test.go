package api_test

import (
	"context"
	"io"
	"log/slog"
	"net/http/httptest"
	"strings"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/events"
	"aiworkforce/backend/internal/infrastructure/memory"
	"aiworkforce/backend/internal/roles"
)

func newRoutingEnv(t *testing.T) (*govEnv, *application.ModelPolicyService) {
	t.Helper()
	cfg := application.DefaultConfig()
	mem := memory.New()
	if err := mem.Seed(context.Background(), domain.SeedOrg(cfg.BudgetUSD), roles.SeedAgents()); err != nil {
		t.Fatal(err)
	}
	log := slog.New(slog.NewTextHandler(io.Discard, nil))
	hub := events.NewHub(log)
	rec := &application.Recorder{OrgID: cfg.OrgID, Store: mem, Pub: events.LocalBus{Hub: hub}, Log: log}
	svc, err := auth.NewService(auth.Config{Store: auth.NewMemoryStore(), Secret: []byte("0123456789abcdef0123456789abcdef-test"),
		PasswordParams: auth.PasswordParams{Memory: 8, Time: 1, Threads: 1, SaltLen: 16, KeyLen: 32}})
	if err != nil {
		t.Fatal(err)
	}
	mp := &application.ModelPolicyService{Store: mem, Rec: rec, Cfg: cfg, Caps: mem, Access: mem,
		Providers: func(context.Context) ([]string, string, error) {
			return []string{"openai", "anthropic", "ollama"}, "openai", nil
		},
		RuntimeModels: func(context.Context) ([]application.ModelChoice, error) {
			return []application.ModelChoice{{Provider: "openai", Model: "gpt-4.1"}, {Provider: "anthropic", Model: "claude-sonnet-5-5"},
				{Provider: "ollama", Model: "llama3.2:3b", Local: true}}, nil
		},
		OfficeTree: func(context.Context, string) []application.OfficeNode {
			return []application.OfficeNode{{ID: "general", Name: "General", General: true}, {ID: "fin", Name: "Finanzas", ParentID: "general"},
				{ID: "cxp", Name: "Cuentas por pagar", ParentID: "fin"}}
		}}
	d := api.Deps{Cfg: cfg, Queries: &application.Queries{Store: mem, Cfg: cfg}, Approvals: application.NewApprovals(cfg, mem, rec), Store: mem, Runtime: proposalRuntime{},
		Hub: hub, Log: log, ModelPolicy: mp, AuthEnabled: true, Auth: svc, AuthRoutes: auth.NewHandler(svc, auth.HandlerConfig{}).Routes()}
	ts := httptest.NewServer(api.NewRouter(d))
	t.Cleanup(ts.Close)
	return &govEnv{env: &env{t: t, srv: ts, svc: svc, store: mem, hub: hub}, mem: mem}, mp
}

// Only the platform administration (TI) writes the model routing: tiers, adaptive routing, fallback order and the
// ceilings of the departments. Direction of business and compliance read it; nobody else does. Every write is audited.
func TestModelRoutingOnlyTIWrites(t *testing.T) {
	e, mp := newRoutingEnv(t)
	owner := e.register("owner@example.com", "O")
	ti := e.member(owner, "ti@example.com", auth.RoleAdmin)
	biz := e.member(owner, "biz@example.com", auth.RoleAdmin)
	comp := e.member(owner, "comp@example.com", auth.RoleAdmin)
	member := e.member(owner, "member@example.com", auth.RoleMember)
	viewer := e.member(owner, "viewer@example.com", auth.RoleViewer)
	setFns := func(token string, fns ...string) {
		if c := e.status("PUT", "/api/v1/members/"+e.userID(token)+"/functions", owner.AccessToken, map[string]any{"functions": fns}); c != 200 {
			t.Fatalf("functions %v = %d", fns, c)
		}
	}
	setFns(ti, "platform")
	setFns(biz, "business")
	setFns(comp, "compliance")

	routing := map[string]any{
		"tiers":    map[string]any{"small": map[string]string{"openai": "gpt-4.1-mini"}, "large": map[string]string{"anthropic": "claude-opus-5-5"}},
		"adaptive": false, "order": []string{"anthropic", "openai"},
	}
	put := func(tok string) int { return e.status("PUT", "/api/v1/settings/model-routing", tok, routing) }
	capPut := func(tok string) int {
		return e.status("PUT", "/api/v1/settings/model-routing/departments/fin", tok, map[string]string{"max_tier": "small"})
	}
	capDel := func(tok string) int {
		return e.status("DELETE", "/api/v1/settings/model-routing/departments/fin", tok, nil)
	}

	// who may not write: business, compliance, a member, a viewer. The answer is 403 and nothing changes.
	for name, tok := range map[string]string{"business": biz, "compliance": comp, "member": member, "viewer": viewer} {
		if c := put(tok); c != 403 {
			t.Errorf("%s changes the routing = %d, want 403", name, c)
		}
		if c := capPut(tok); c != 403 {
			t.Errorf("%s sets a ceiling = %d, want 403", name, c)
		}
		if c := capDel(tok); c != 403 {
			t.Errorf("%s clears a ceiling = %d, want 403", name, c)
		}
	}
	// the old route of the policy cannot be used to get around it
	if c := e.status("PUT", "/api/v1/settings/model-policy", biz, map[string]any{"model_tiers": map[string]any{"small": map[string]string{"openai": "gpt-4.1-mini"}}}); c != 403 {
		t.Errorf("business writes the tiers through model-policy = %d, want 403", c)
	}
	if c := e.status("PUT", "/api/v1/settings/model-policy", biz, map[string]any{"gateway": map[string]any{"adaptive": true}}); c != 403 {
		t.Errorf("business writes the gateway through model-policy = %d, want 403", c)
	}
	_, raw := e.do("GET", "/api/v1/settings/model-routing", ti, nil, nil)
	if v := routingViewOf(t, raw); len(v.Org.Tiers) != 0 || len(v.Effective.Tiers) != 0 {
		t.Fatalf("a refused write left something behind: %s", raw)
	}

	// who reads: TI and business (they read the policy); a member or viewer does not
	for name, want := range map[string]int{"ti": 200, "biz": 200} {
		tok := map[string]string{"ti": ti, "biz": biz}[name]
		if c := e.status("GET", "/api/v1/settings/model-routing", tok, nil); c != want {
			t.Errorf("%s reads the routing = %d, want %d", name, c, want)
		}
	}
	if c := e.status("GET", "/api/v1/settings/model-routing", member, nil); c != 403 {
		t.Errorf("a member reads the routing = %d, want 403", c)
	}
	if _, raw := e.do("GET", "/api/v1/settings/model-routing", biz, nil, nil); !strings.Contains(string(raw), `"can_edit":false`) {
		t.Errorf("business must be told it cannot edit: %s", raw)
	}

	// TI writes
	if c := put(ti); c != 200 {
		t.Fatalf("TI changes the routing = %d", c)
	}
	if c := capPut(ti); c != 200 {
		t.Fatalf("TI sets a ceiling = %d", c)
	}
	_, raw = e.do("GET", "/api/v1/settings/model-routing", ti, nil, nil)
	for _, want := range []string{`"can_edit":true`, `"gpt-4.1-mini"`, `"claude-opus-5-5"`, `"effective":"small"`} {
		if !strings.Contains(string(raw), want) {
			t.Errorf("the view lacks %s: %s", want, raw)
		}
	}
	// the sub-department inherits the ceiling of its department
	if !strings.Contains(string(raw), `"office_id":"cxp","name":"Cuentas por pagar","parent_id":"fin","own":"","effective":"small","from":"fin"`) {
		t.Errorf("the department below does not inherit: %s", raw)
	}
	// what is not configured cannot be chosen, and nothing technical shows
	resp, raw := e.do("PUT", "/api/v1/settings/model-routing", ti, map[string]any{"tiers": map[string]any{"small": map[string]string{"gemini": "gemini-2.5-flash"}}}, nil)
	if resp.StatusCode != 400 {
		t.Errorf("a provider that is not configured = %d, want 400: %s", resp.StatusCode, raw)
	}
	if c := e.status("PUT", "/api/v1/settings/model-routing/departments/nope", ti, map[string]string{"max_tier": "small"}); c != 404 {
		t.Errorf("an unknown department = %d, want 404", c)
	}
	if c := e.status("PUT", "/api/v1/settings/model-routing/departments/fin", ti, map[string]string{"max_tier": "huge"}); c != 400 {
		t.Errorf("an invalid tier = %d, want 400", c)
	}
	if c := capDel(ti); c != 200 {
		t.Fatalf("TI clears the ceiling = %d", c)
	}

	// the runtime of this organization receives what TI chose
	ctx := application.WithOrg(context.Background(), owner.OrgID)
	rp := mp.Runtime(ctx)
	if rp.ModelTiers["small"]["openai"] != "gpt-4.1-mini" || len(rp.PreferredProviders) != 2 || rp.PreferredProviders[0] != "anthropic" {
		t.Fatalf("the runtime does not receive the organization's routing: %+v", rp)
	}

	// audited: who, before and after
	changes, caps := 0, 0
	for _, a := range e.mem.Audit() {
		switch a.Action {
		case "settings.model_routing_updated":
			changes++
		case "settings.model_tier_cap":
			caps++
		}
	}
	if changes != 1 || caps != 2 {
		t.Fatalf("audit: %d routing changes, %d ceiling changes", changes, caps)
	}
}

// A second organization never sees or gets the routing of the first.
func TestModelRoutingIsPerOrganization(t *testing.T) {
	e, mp := newRoutingEnv(t)
	a := e.register("a-owner@example.com", "A")
	b := e.register("b-owner@example.com", "B")
	if c := e.status("PUT", "/api/v1/settings/model-routing", a.AccessToken, map[string]any{"tiers": map[string]any{"small": map[string]string{"openai": "gpt-4.1-mini"}}}); c != 200 {
		t.Fatalf("owner A = %d", c)
	}
	_, raw := e.do("GET", "/api/v1/settings/model-routing", b.AccessToken, nil, nil)
	if v := routingViewOf(t, raw); len(v.Org.Tiers) != 0 || len(v.Effective.Tiers) != 0 {
		t.Fatalf("organization B sees the routing of A: %s", raw)
	}
	if p := mp.Runtime(application.WithOrg(context.Background(), b.OrgID)); len(p.ModelTiers) != 0 {
		t.Fatalf("the runtime of B received the tiers of A: %+v", p)
	}
}
