package gateway

import (
	"context"
	"errors"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/connections/gmail"
)

// Two read connections of the same connector granted to the agent: the one of production and the one of test.
type envRig struct {
	*env
	prod, test connections.Connection
	bind       map[string]map[string]string
	managed    bool
}

func newEnvRig(t *testing.T) *envRig {
	yes := true
	e := newEnv(t, gmail.Config{})
	r := &envRig{env: e, managed: true}
	r.prod = e.simConn("Gmail producción", "mail.read")
	r.test = e.simConn("Gmail prueba", "mail.read")
	e.grant(r.prod.ID, "assistant", connections.GrantInput{Capabilities: []string{"mail.read"}, IsDefault: &yes})
	e.grant(r.test.ID, "assistant", connections.GrantInput{Capabilities: []string{"mail.read"}})
	r.bind = map[string]map[string]string{"production": {"google_gmail": r.prod.ID}, "test": {"google_gmail": r.test.ID}}
	e.g.EnvBindings = func(context.Context, string, string) (map[string]map[string]string, bool, error) {
		return r.bind, r.managed, nil
	}
	return r
}

func (r *envRig) usedBy(ctx context.Context) (string, application.GatewayOutcome) {
	out := r.g.Execute(ctx, call("email", "search", map[string]any{"q": ""}))
	for _, c := range []connections.Connection{r.prod, r.test} {
		if rows, _ := r.cs.Usage(context.Background(), org, connections.UsageFilter{ConnectionID: c.ID}); len(rows) > 0 {
			return c.ID, out
		}
	}
	return "", out
}

func TestEnvironmentsReachTheirOwnConnections(t *testing.T) {
	r := newEnvRig(t)
	got, out := r.usedBy(application.WithEnv(context.Background(), application.EnvDraft))
	if out.Decision != "allowed" || got != r.test.ID {
		t.Fatalf("a draft run must use the test connection: %q %+v", got, out)
	}
	// the production connection was never touched by the test run
	if rows, _ := r.cs.Usage(context.Background(), org, connections.UsageFilter{ConnectionID: r.prod.ID}); len(rows) != 0 {
		t.Fatalf("a test run reached the production connection: %+v", rows)
	}
	r2 := newEnvRig(t)
	got, out = r2.usedBy(application.WithEnv(context.Background(), application.EnvProduction))
	if out.Decision != "allowed" || got != r2.prod.ID {
		t.Fatalf("live traffic must use the production connection: %q %+v", got, out)
	}
	if rows, _ := r2.cs.Usage(context.Background(), org, connections.UsageFilter{ConnectionID: r2.test.ID}); len(rows) != 0 {
		t.Fatalf("live traffic reached the test connection: %+v", rows)
	}
}

// A missing binding in test never falls back to production, even when production has the only default grant.
func TestMissingTestBindingNeverFallsBackToProduction(t *testing.T) {
	r := newEnvRig(t)
	delete(r.bind["test"], "google_gmail")
	for _, env := range []string{application.EnvDraft, application.EnvTest} {
		out := r.g.Execute(application.WithEnv(context.Background(), env), call("email", "search", map[string]any{"q": ""}))
		if out.Decision != "denied" || out.DenyReason != CodeEnvBindingMissing {
			t.Fatalf("%s without a binding: %+v", env, out)
		}
	}
	if rows, _ := r.cs.Usage(context.Background(), org, connections.UsageFilter{ConnectionID: r.prod.ID}); len(rows) != 0 {
		t.Fatalf("production connection was reached: %+v", rows)
	}
}

// Live traffic without a production binding keeps using the grants, but never the connection reserved for test.
func TestProductionWithoutBindingNeverUsesTheTestConnection(t *testing.T) {
	r := newEnvRig(t)
	delete(r.bind["production"], "google_gmail")
	got, out := r.usedBy(application.WithEnv(context.Background(), application.EnvProduction))
	if out.Decision != "allowed" || got != r.prod.ID {
		t.Fatalf("expected the production grant: %q %+v", got, out)
	}
}

// An agent with no environments works exactly as before: no binding, no refusal.
func TestAgentWithoutEnvironmentsIsUnchanged(t *testing.T) {
	r := newEnvRig(t)
	r.managed = false
	r.bind = map[string]map[string]string{"production": {}, "test": {}}
	out := r.g.Execute(application.WithEnv(context.Background(), application.EnvDraft), call("email", "search", map[string]any{"q": ""}))
	if out.Decision != "allowed" {
		t.Fatalf("unmanaged agent in a draft run: %+v", out)
	}
}

// A call that reaches the gateway without its environment (an approved action, a retry) gets it from its request, and a
// request whose environment cannot be read is refused.
func TestCallWithoutEnvironmentTakesItFromTheRequest(t *testing.T) {
	r := newEnvRig(t)
	r.g.RequestEnv = func(context.Context, string, string) (string, error) { return application.EnvDraft, nil }
	c := call("email", "search", map[string]any{"q": ""})
	c.RequestID = "req-1"
	if out := r.g.Execute(context.Background(), c); out.Decision != "allowed" {
		t.Fatalf("%+v", out)
	}
	if rows, _ := r.cs.Usage(context.Background(), org, connections.UsageFilter{ConnectionID: r.prod.ID}); len(rows) != 0 {
		t.Fatalf("a draft request reached production: %+v", rows)
	}
	r.g.RequestEnv = func(context.Context, string, string) (string, error) { return "", errors.New("down") }
	if out := r.g.Execute(context.Background(), c); out.Decision != "denied" {
		t.Fatalf("unknown environment must refuse: %+v", out)
	}
}
