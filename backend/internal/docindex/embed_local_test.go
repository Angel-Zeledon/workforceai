package docindex

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestLocalEmbeddingsConfigNeedsAnAddressNotAKey(t *testing.T) {
	t.Setenv("EMBEDDINGS_PROVIDER", "ollama")
	t.Setenv("EMBEDDINGS_API_KEY", "")
	t.Setenv("EMBEDDINGS_BASE_URL", "")
	if c := EmbedConfigFromEnv(); c.Provider != "" {
		t.Fatalf("no address: off, got %+v", c)
	}
	t.Setenv("EMBEDDINGS_BASE_URL", "http://ollama:11434/v1")
	c := EmbedConfigFromEnv()
	if c.Provider != "ollama" || c.Model != "nomic-embed-text" || c.APIKey == "" {
		t.Fatalf("%+v", c)
	}
	t.Setenv("EMBEDDINGS_MODEL", "bge-m3")
	if EmbedConfigFromEnv().Model != "bge-m3" {
		t.Fatal("the model must be configurable")
	}
	if PricePerM("ollama") != 0 || PricePerM("openai") == 0 {
		t.Fatal("local embeddings cost nothing")
	}
}

func TestLocalEmbedderTalksOpenAIProtocolToTheCustomersServer(t *testing.T) {
	var gotPath string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		gotPath = r.URL.Path
		var in struct{ Input []string }
		_ = json.NewDecoder(r.Body).Decode(&in)
		data := make([]map[string]any, len(in.Input))
		for i := range in.Input {
			data[i] = map[string]any{"index": i, "embedding": []float32{0.1, 0.2, 0.3}}
		}
		_ = json.NewEncoder(w).Encode(map[string]any{"data": data, "usage": map[string]int{"total_tokens": 7}})
	}))
	defer srv.Close()
	t.Setenv("EMBEDDINGS_PROVIDER", "vllm")
	t.Setenv("EMBEDDINGS_BASE_URL", srv.URL+"/v1")
	t.Setenv("EMBEDDINGS_API_KEY", "")
	choice := NewResolver(ResolverConfig{Platform: EmbedConfigFromEnv()})(context.Background(), "org1")
	if choice.Embedder == nil {
		t.Fatalf("no embedder: %+v", choice)
	}
	v, _, err := choice.Embedder.Embed(context.Background(), []string{"hola", "mundo"})
	if err != nil || len(v) != 2 || gotPath != "/v1/embeddings" {
		t.Fatalf("%v %v %q", err, v, gotPath)
	}
	if choice.Embedder.Provider() != "vllm" {
		t.Fatalf("the provider id is what the data policy sees: %q", choice.Embedder.Provider())
	}
}
