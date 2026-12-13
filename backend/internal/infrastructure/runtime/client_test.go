package runtime

import (
	"errors"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"aiworkforce/backend/internal/application"
)

func TestClientSendsTokenAndMergesPolicy(t *testing.T) {
	var auth string
	var body map[string]any
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		auth = r.Header.Get("Authorization")
		_ = json.NewDecoder(r.Body).Decode(&body)
		_, _ = w.Write([]byte(`{"objectives":[],"tasks":[]}`))
	}))
	defer srv.Close()
	c := New(srv.URL).WithToken(" tok ").WithPolicy(func(context.Context) application.RuntimePolicy {
		return application.RuntimePolicy{AllowedProviders: []string{"anthropic"}, RoleModels: map[string]string{"legal": "anthropic/claude-opus-5-5"}}
	})
	if _, err := c.Plan(context.Background(), application.PlanRequest{RequestText: "hola"}); err != nil {
		t.Fatal(err)
	}
	if auth != "Bearer tok" {
		t.Fatalf("authorization = %q", auth)
	}
	if body["request_text"] != "hola" {
		t.Fatalf("original fields lost: %v", body)
	}
	if a, _ := body["allowed_providers"].([]any); len(a) != 1 || a[0] != "anthropic" {
		t.Fatalf("allowed_providers not merged: %v", body)
	}
	if m, _ := body["role_models"].(map[string]any); m["legal"] != "anthropic/claude-opus-5-5" {
		t.Fatalf("role_models not merged: %v", body)
	}
}

// Every runtime call (plan, review, split...) carries the personal-data mode of the request's office, alone or next to
// the model policy; the default (empty) adds nothing.
func TestClientSendsPIIMode(t *testing.T) {
	var body map[string]any
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body = nil
		_ = json.NewDecoder(r.Body).Decode(&body)
		_, _ = w.Write([]byte(`{"objectives":[],"tasks":[]}`))
	}))
	defer srv.Close()
	mode := "allow"
	c := New(srv.URL).WithPIIMode(func(context.Context) string { return mode })
	if _, err := c.Plan(context.Background(), application.PlanRequest{RequestText: "hola"}); err != nil {
		t.Fatal(err)
	}
	if body["pii_mode"] != "allow" || body["request_text"] != "hola" {
		t.Fatalf("pii_mode alone: %v", body)
	}
	c.WithPolicy(func(context.Context) application.RuntimePolicy {
		return application.RuntimePolicy{AllowedProviders: []string{"anthropic"}}
	})
	if _, err := c.Plan(context.Background(), application.PlanRequest{RequestText: "hola"}); err != nil {
		t.Fatal(err)
	}
	if body["pii_mode"] != "allow" || body["allowed_providers"] == nil {
		t.Fatalf("pii_mode with policy: %v", body)
	}
	mode = ""
	if _, err := c.Plan(context.Background(), application.PlanRequest{RequestText: "hola"}); err != nil {
		t.Fatal(err)
	}
	if _, has := body["pii_mode"]; has {
		t.Fatalf("the default must not be sent: %v", body)
	}
}

// The semantic cache's scope is built by the server per organization, department, agent and person, only when the
// organization turned the cache on, and never taken from a caller's body.
func TestClientBuildsTheCacheScopeOnlyWhenOnAndNeverFromTheCaller(t *testing.T) {
	var body map[string]any
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body = nil
		_ = json.NewDecoder(r.Body).Decode(&body)
		_, _ = w.Write([]byte(`{"objectives":[],"tasks":[]}`))
	}))
	defer srv.Close()
	on := true
	c := New(srv.URL).WithPolicy(func(context.Context) application.RuntimePolicy {
		g := map[string]any{"prompt_cache": false}
		if on {
			g["semantic_cache"] = map[string]any{"enabled": true}
		}
		return application.RuntimePolicy{Gateway: g, ModelTiers: map[string]map[string]string{"small": {"openai": "gpt-4.1-mini"}}}
	})
	scope := func(org, office, actor string) any {
		ctx := application.WithActor(application.WithRequestOffice(application.WithOrg(context.Background(), org), office), actor)
		if _, err := c.Plan(ctx, application.PlanRequest{RequestText: "hola"}); err != nil {
			t.Fatal(err)
		}
		return body["cache_scope"]
	}
	a := scope("o1", "fin", "ana")
	if a == nil || a == "" || body["model_tiers"] == nil || body["gateway"] == nil {
		t.Fatalf("scope or gateway missing: %v", body)
	}
	for _, other := range []any{scope("o2", "fin", "ana"), scope("o1", "rrhh", "ana"), scope("o1", "fin", "beto")} {
		if other == a || other == nil {
			t.Fatalf("scopes must differ across organization, department and person: %v vs %v", a, other)
		}
	}
	if scope("o1", "", "ana") != nil || scope("o1", "fin", "") != nil {
		t.Fatal("an unknown department or person must mean no scope (no cache)")
	}
	on = false
	if scope("o1", "fin", "ana") != nil {
		t.Fatal("the cache is off: no scope may be sent")
	}
}

// The department's data-protection rules travel as dlp_rules on every model call; unreadable rules stop the call.
func TestClientSendsDLPRulesAndFailsClosed(t *testing.T) {
	var body map[string]any
	calls := 0
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls++
		body = nil
		_ = json.NewDecoder(r.Body).Decode(&body)
		_, _ = w.Write([]byte(`{"objectives":[],"tasks":[]}`))
	}))
	defer srv.Close()
	ok := true
	c := New(srv.URL).WithDLPRules(func(context.Context) (map[string]any, bool) {
		return map[string]any{"keywords": []string{"fenix"}, "keyword_action": "mask"}, ok
	})
	if _, err := c.Plan(context.Background(), application.PlanRequest{RequestText: "hola"}); err != nil {
		t.Fatal(err)
	}
	if r, _ := body["dlp_rules"].(map[string]any); r["keyword_action"] != "mask" || body["request_text"] != "hola" {
		t.Fatalf("dlp_rules: %v", body)
	}
	ok = false
	before := calls
	if _, err := c.Plan(context.Background(), application.PlanRequest{RequestText: "hola"}); err == nil || calls != before {
		t.Fatalf("unreadable rules must not send the call: err=%v calls=%d", err, calls-before)
	}
}

// The company's data-protection rules (zero retention, regions) travel on every runtime call, next to the policy, and the
// caller's own body can never override them; an empty rule adds nothing.
func TestClientSendsDataGuard(t *testing.T) {
	var body map[string]any
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body = nil
		_ = json.NewDecoder(r.Body).Decode(&body)
		_, _ = w.Write([]byte(`{"objectives":[],"tasks":[]}`))
	}))
	defer srv.Close()
	fields := map[string]any{"zero_retention_required": true, "data_regions": []string{"mx"}, "zdr_attested": []string{"anthropic"}}
	c := New(srv.URL).WithDataGuard(func(context.Context) map[string]any { return fields })
	if _, err := c.Plan(context.Background(), application.PlanRequest{RequestText: "hola"}); err != nil {
		t.Fatal(err)
	}
	if body["zero_retention_required"] != true || body["request_text"] != "hola" {
		t.Fatalf("guard alone: %v", body)
	}
	if r, _ := body["data_regions"].([]any); len(r) != 1 || r[0] != "mx" {
		t.Fatalf("regions: %v", body)
	}
	c.WithPolicy(func(context.Context) application.RuntimePolicy {
		return application.RuntimePolicy{AllowedProviders: []string{"anthropic"}}
	})
	if _, err := c.Plan(context.Background(), application.PlanRequest{RequestText: "hola"}); err != nil {
		t.Fatal(err)
	}
	if body["zero_retention_required"] != true || body["allowed_providers"] == nil {
		t.Fatalf("guard with policy: %v", body)
	}
	fields = map[string]any{}
	if _, err := c.Plan(context.Background(), application.PlanRequest{RequestText: "hola"}); err != nil {
		t.Fatal(err)
	}
	if _, has := body["zero_retention_required"]; has {
		t.Fatalf("no rule must add nothing: %v", body)
	}
}

// K1: the slash commands' two runtime calls speak the Python contract (paths and field names).
func TestClientSummarizeAndContextSizes(t *testing.T) {
	var paths []string
	var bodies []map[string]any
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var b map[string]any
		_ = json.NewDecoder(r.Body).Decode(&b)
		paths, bodies = append(paths, r.URL.Path), append(bodies, b)
		if r.URL.Path == "/v1/summarize" {
			_, _ = w.Write([]byte(`{"text":"resumen","usage":{"model":"m","input_tokens":10,"output_tokens":3,"cost_usd":0.001,"duration_ms":5}}`))
			return
		}
		_, _ = w.Write([]byte(`{"segments":[{"key":"profile","label":"p","tokens":7}],"total_tokens":7}`))
	}))
	defer srv.Close()
	c := New(srv.URL)
	var _ application.SummaryRuntime = c
	var _ application.ContextSizeRuntime = c
	s, err := c.Summarize(context.Background(), application.SummarizeRequest{Mode: "compact", Locale: "en", PreviousSummary: "antes",
		Messages: []application.ChatHistoryItem{{From: "user", Text: "hola"}}})
	if err != nil || s.Text != "resumen" || s.Usage.InputTokens != 10 || s.Usage.CostUSD != 0.001 {
		t.Fatalf("summarize: %+v %v", s, err)
	}
	sizes, err := c.ContextSizes(context.Background(), application.RunTaskRequest{})
	if err != nil || sizes.TotalTokens != 7 || sizes.Segments[0].Key != "profile" {
		t.Fatalf("context sizes: %+v %v", sizes, err)
	}
	if paths[0] != "/v1/summarize" || paths[1] != "/v1/context-sizes" {
		t.Fatalf("paths: %v", paths)
	}
	m := bodies[0]
	msgs, _ := m["messages"].([]any)
	if m["mode"] != "compact" || m["locale"] != "en" || m["previous_summary"] != "antes" || len(msgs) != 1 || msgs[0].(map[string]any)["from"] != "user" {
		t.Fatalf("summarize body: %v", m)
	}
}

// B8: the devil's advocate call speaks the Python contract and carries no secret-looking field.
func TestClientCounterargumentSpeaksTheContract(t *testing.T) {
	var path string
	var body map[string]any
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		path = r.URL.Path
		_ = json.NewDecoder(r.Body).Decode(&body)
		_, _ = w.Write([]byte(`{"counterargument":"c","risks":["r"],"checks":["k"],"usage":{"model":"m","input_tokens":1,"output_tokens":1,"cost_usd":0.1,"duration_ms":1}}`))
	}))
	defer srv.Close()
	out, err := New(srv.URL).Counterargument(context.Background(), application.CounterargumentRequest{Locale: "en",
		Approval: application.CounterargumentBrief{Action: "email.send", Title: "t", Details: "d", Risk: "high", RequiredApprovals: 2}})
	if err != nil || out.Counterargument != "c" || len(out.Risks) != 1 || out.Usage == nil || out.Usage.CostUSD != 0.1 {
		t.Fatalf("response = %+v %v", out, err)
	}
	ap, _ := body["approval"].(map[string]any)
	if path != "/v1/counterargument" || body["locale"] != "en" || ap["risk"] != "high" || ap["required_approvals"] != float64(2) {
		t.Fatalf("request = %s %v", path, body)
	}
	for k := range ap {
		for _, bad := range []string{"token", "secret", "password", "credential", "key"} {
			if strings.Contains(k, bad) {
				t.Errorf("approval brief field %q looks like a credential", k)
			}
		}
	}
}

func TestClientWithoutTokenOrPolicySendsPlainBody(t *testing.T) {
	var auth string
	var body map[string]any
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		auth = r.Header.Get("Authorization")
		_ = json.NewDecoder(r.Body).Decode(&body)
		_, _ = w.Write([]byte(`{"objectives":[],"tasks":[]}`))
	}))
	defer srv.Close()
	c := New(srv.URL).WithPolicy(func(context.Context) application.RuntimePolicy { return application.RuntimePolicy{} })
	if _, err := c.Plan(context.Background(), application.PlanRequest{RequestText: "x"}); err != nil {
		t.Fatal(err)
	}
	if auth != "" {
		t.Fatalf("unexpected authorization %q", auth)
	}
	if _, ok := body["allowed_providers"]; ok {
		t.Fatalf("empty policy must add nothing: %v", body)
	}
}

func TestParseRuntimeErrorUsesTheMachineCode(t *testing.T) {
	e := parseRuntimeError("/x", 402, []byte(`{"detail":{"code":"call_budget_exceeded","estimated_usd":2.5,"allowance_usd":1}}`))
	if !errors.Is(e, application.ErrCallBudgetExceeded) || !errors.Is(e, application.ErrNonRetryable) {
		t.Fatalf("budget: %v", e)
	}
	var re *application.RuntimeError
	if !errors.As(e, &re) || re.EstimatedUSD != 2.5 || re.AllowanceUSD != 1 {
		t.Fatalf("numbers: %+v", re)
	}
	nb := parseRuntimeError("/x", 402, []byte(`{"detail":{"code":"provider_no_balance"}}`))
	if !errors.Is(nb, application.ErrProviderNoBalance) {
		t.Fatalf("no balance: %v", nb)
	}
	// Message text alone must not classify the error.
	if errors.Is(parseRuntimeError("/x", 500, []byte(`provider_no_balance call_budget_exceeded`)), application.ErrProviderNoBalance) {
		t.Fatal("text must not match")
	}
	if errors.Is(parseRuntimeError("/x", 429, []byte(`{}`)), application.ErrNonRetryable) {
		t.Fatal("429 is retryable")
	}
}

func TestParseRuntimeErrorCarriesKeySourceRefAndRetryAfter(t *testing.T) {
	e := parseRuntimeError("/v1/run-task", 424, []byte(`{"detail":{"code":"provider_auth","key_source":"platform","ref":"r1","retry_after_s":2.5,"message":"x"}}`))
	var re *application.RuntimeError
	if !errors.As(e, &re) || re.Code != "provider_auth" || re.KeySource != "platform" || re.Ref != "r1" || re.RetryAfterS != 2.5 {
		t.Fatalf("%+v", re)
	}
	if !errors.Is(e, application.ErrNonRetryable) {
		t.Fatal("a rejected key is never retried")
	}
	// a string detail (old runtime) must not break the parser
	if e := parseRuntimeError("/x", 500, []byte(`{"detail":"engine error: boom"}`)); e == nil {
		t.Fatal("still an error")
	}
}
