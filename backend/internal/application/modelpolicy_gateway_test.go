package application_test

import (
	"context"
	"errors"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

func TestGatewaySettingsAreValidatedStoredAndSentToTheRuntime(t *testing.T) {
	s, _ := policySvc("")
	ctx := context.Background()
	bad := []application.ModelPolicy{
		{ModelTiers: map[string]map[string]string{"huge": {"openai": "gpt-5"}}},
		{ModelTiers: map[string]map[string]string{"small": {"nope": "x"}}},
		{ModelTiers: map[string]map[string]string{"small": {"openai": "bad name; drop"}}},
		{ModelTiers: map[string]map[string]string{"small": {"openai": "claude-haiku-4-5"}}}, // a Claude model on OpenAI
		{Gateway: &application.GatewaySettings{TierByKind: map[string]string{"route": "tiny"}}},
		{Gateway: &application.GatewaySettings{SemanticCache: &application.SemanticSettings{Enabled: true, Threshold: 0.5}}},
		{Gateway: &application.GatewaySettings{SemanticCache: &application.SemanticSettings{Enabled: true, Kinds: []string{"run_task"}}}},
		{Gateway: &application.GatewaySettings{SemanticCache: &application.SemanticSettings{Enabled: true, TTLSecs: 999999}}},
	}
	for i, p := range bad {
		if _, err := s.Put(ctx, p); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("case %d: want ErrInvalid, got %v", i, err)
		}
	}
	_, err := s.Put(ctx, application.ModelPolicy{
		ModelTiers: map[string]map[string]string{"small": {"OpenAI": "gpt-4.1-mini"}, "large": {"anthropic": "claude-opus-5-5"}},
		Gateway: &application.GatewaySettings{Adaptive: true, AdaptiveSmall: 800,
			SemanticCache: &application.SemanticSettings{Enabled: true, Threshold: 0.96, Kinds: []string{"summarize"}}},
	})
	if err != nil {
		t.Fatal(err)
	}
	s.TTL = 0
	rp := s.Runtime(ctx)
	if rp.ModelTiers["small"]["openai"] != "gpt-4.1-mini" || rp.ModelTiers["large"]["anthropic"] != "claude-opus-5-5" {
		t.Fatalf("tiers not sent: %+v", rp.ModelTiers)
	}
	sc, _ := rp.Gateway["semantic_cache"].(map[string]any)
	if sc["enabled"] != true || sc["threshold"] != 0.96 || rp.Gateway["adaptive"] == nil {
		t.Fatalf("gateway not sent: %+v", rp.Gateway)
	}
	// a screen that does not know the gateway saves the policy: nothing is wiped
	if _, err := s.Put(ctx, application.ModelPolicy{PreferredProviders: nil}); err != nil {
		t.Fatal(err)
	}
	if rp = s.Runtime(ctx); rp.ModelTiers["small"]["openai"] != "gpt-4.1-mini" || rp.Gateway["semantic_cache"] == nil {
		t.Fatalf("the gateway was wiped by an unrelated save: %+v", rp)
	}
	// an explicit empty value clears it, and the cache is off by default again
	if _, err := s.Put(ctx, application.ModelPolicy{ModelTiers: map[string]map[string]string{}, Gateway: &application.GatewaySettings{}}); err != nil {
		t.Fatal(err)
	}
	if rp = s.Runtime(ctx); len(rp.ModelTiers) != 0 || len(rp.Gateway) != 0 || !rp.Empty() {
		t.Fatalf("not cleared: %+v", rp)
	}
}
