package dataguard

import (
	"context"
	"testing"
)

// Local embeddings (vLLM/Ollama/LM Studio/TGI inside the company network) satisfy zero retention without an attestation and
// take the install's own region; a self-hosted id pointed at a public address gets none of that.
func TestLocalEmbeddingsAreInsideThePerimeter(t *testing.T) {
	s, ids := newSvc(t)
	ctx := context.Background()
	t.Setenv("EMBEDDINGS_PROVIDER", "ollama")
	t.Setenv("EMBEDDINGS_BASE_URL", "http://ollama.ai.svc:11434/v1")
	s.SetOffice(ctx, org, "u", ids["d-sales"], true) // zero retention mandatory somewhere
	if got := s.Block(ctx, org, "ollama"); got != "" {
		t.Fatalf("a local embeddings server meets zero retention without attestation: %q", got)
	}
	if got := s.Block(ctx, org, "openai"); got != "zero_retention_unavailable" {
		t.Fatalf("a cloud provider still needs the attestation: %q", got)
	}
}

func TestLocalEmbeddingsNeverBreakARegionRule(t *testing.T) {
	s, _ := newSvc(t)
	ctx := context.Background()
	t.Setenv("EMBEDDINGS_PROVIDER", "vllm")
	t.Setenv("EMBEDDINGS_BASE_URL", "http://10.4.0.12:8000/v1")
	s.PutOrg(ctx, org, "u", OrgSettings{HomeRegion: "mx"})
	if got := s.Block(ctx, org, "vllm"); got != "region_blocked" {
		t.Fatalf("the install did not say where it is: must block, got %q", got)
	}
	t.Setenv("ON_PREM_REGION", "mx")
	if got := s.Block(ctx, org, "vllm"); got != "" {
		t.Fatalf("declared data center in mx: %q", got)
	}
	t.Setenv("ON_PREM_REGION", "eu")
	if got := s.Block(ctx, org, "vllm"); got != "region_blocked" {
		t.Fatalf("data center in the EU but the rule says Mexico: %q", got)
	}
}

func TestSelfHostedIdOnAPublicAddressIsNotLocal(t *testing.T) {
	s, ids := newSvc(t)
	ctx := context.Background()
	t.Setenv("EMBEDDINGS_PROVIDER", "vllm")
	t.Setenv("EMBEDDINGS_BASE_URL", "https://api.someone-elses-cloud.com/v1")
	t.Setenv("ON_PREM_REGION", "mx")
	s.SetOffice(ctx, org, "u", ids["d-sales"], true)
	if got := s.Block(ctx, org, "vllm"); got != "zero_retention_unavailable" {
		t.Fatalf("a public address must not count as local: %q", got)
	}
	s.PutOrg(ctx, org, "u", OrgSettings{ZDRAttested: []string{"vllm"}, HomeRegion: "mx"})
	if got := s.Block(ctx, org, "vllm"); got != "region_blocked" {
		t.Fatalf("a public address must not inherit ON_PREM_REGION: %q", got)
	}
}
