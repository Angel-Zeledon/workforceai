package docindex

import (
	"context"
	"testing"
)

// The resolver asks with the address the text would go to: a refusal there leaves the search on keywords.
func TestResolverAsksWithTheAddress(t *testing.T) {
	var asked string
	inside := func(_ context.Context, _, provider, base string) bool {
		asked = provider + " " + base
		return provider == "ollama"
	}
	own := func(context.Context, string) (string, string, string, string, string, bool) {
		return "openai", "k", "", "https://api.openai.com/v1", "", true
	}
	cloud := NewResolver(ResolverConfig{AllowedAt: inside, OrgCredential: own})(context.Background(), "o")
	if cloud.Embedder != nil || cloud.Reason != ReasonEmbedPolicy || asked != "openai https://api.openai.com/v1" {
		t.Fatalf("own cloud key: %+v asked=%q", cloud, asked)
	}
	local := NewResolver(ResolverConfig{AllowedAt: inside, Platform: EmbedConfig{Provider: "ollama", APIKey: "x", Model: "m", BaseURL: "http://ollama:11434/v1"}})(context.Background(), "o")
	if local.Embedder == nil || asked != "ollama http://ollama:11434/v1" {
		t.Fatalf("local server: %+v asked=%q", local, asked)
	}
}
