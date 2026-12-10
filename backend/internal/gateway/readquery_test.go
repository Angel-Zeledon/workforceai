package gateway

import (
	"strings"
	"testing"
)

func TestReadQueryKeepsOnlySearchLikeArgumentsAndIsBounded(t *testing.T) {
	got := readQuery(map[string]any{"q": " factura banco ", "from": "pagos@x.test", "api_key": "sk-secret", "token": "t", "body": "texto largo", "limit": 5})
	if !strings.Contains(got, "q=factura banco") || !strings.Contains(got, "from=pagos@x.test") {
		t.Fatalf("query: %q", got)
	}
	for _, bad := range []string{"sk-secret", "token", "texto largo", "limit"} {
		if strings.Contains(got, bad) {
			t.Fatalf("%q must not be recorded: %q", bad, got)
		}
	}
	if long := readQuery(map[string]any{"q": strings.Repeat("a", 900)}); len([]rune(long)) > 200 {
		t.Fatalf("not bounded: %d", len(long))
	}
	if nl := readQuery(map[string]any{"q": "a\nb\tc"}); strings.ContainsAny(nl, "\n\t") {
		t.Fatalf("control characters kept: %q", nl)
	}
	if readQuery(nil) != "" {
		t.Fatal("no arguments, no query")
	}
}
