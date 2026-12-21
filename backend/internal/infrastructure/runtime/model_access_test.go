package runtime

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"reflect"
	"testing"

	"aiworkforce/backend/internal/application"
)

// The department's rules travel on every call, alone too, and always replace what the caller's body says.
func TestClientSendsModelAccess(t *testing.T) {
	var body map[string]any
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body = nil
		_ = json.NewDecoder(r.Body).Decode(&body)
		_, _ = w.Write([]byte(`{}`))
	}))
	defer srv.Close()
	rules := []application.ModelAccessRule{{Mode: "local"}}
	var agent string
	var seen []application.ModelAccessRule
	c := New(srv.URL).WithPolicy(func(ctx context.Context) application.RuntimePolicy {
		seen = application.ModelAccessFrom(ctx)
		return application.RuntimePolicy{}
	}).WithModelAccess(func(_ context.Context, id string) []application.ModelAccessRule { agent = id; return rules })
	send := func() any {
		in := map[string]any{"agent": map[string]any{"id": "a-fin"}, "model_access": []any{}}
		if err := c.do(context.Background(), http.MethodPost, "/v1/chat-reply", in, nil); err != nil {
			t.Fatal(err)
		}
		return body["model_access"]
	}
	if got := send(); !reflect.DeepEqual(got, []any{map[string]any{"mode": "local"}}) || agent != "a-fin" || len(seen) != 1 {
		t.Fatalf("model_access = %v agent=%q seen by the policy=%v", got, agent, seen)
	}
	rules = nil
	if _, ok := body["model_access"]; !ok {
		t.Fatal("sanity")
	}
	if got := send(); got != nil {
		t.Fatalf("a caller's own model_access must not travel: %v", got)
	}
}
