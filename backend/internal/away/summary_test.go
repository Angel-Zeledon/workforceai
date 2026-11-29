package away

import (
	"strings"
	"testing"
)

func TestFailureDetailUsesTheCodePhraseAndHidesTechnicalText(t *testing.T) {
	if d := failureDetail(map[string]any{"code": "provider_auth", "key_source": "platform", "error": "x"}); !strings.Contains(d, "nuestra parte") {
		t.Errorf("code phrase: %q", d)
	}
	for _, raw := range []string{`runtime /v1/run-task: status 502: {"detail":{}}`, "Traceback (most recent call last)", "pq: SQLSTATE 23505", "agent-runtime no disponible (plan): x", "status 500 boom"} {
		if d := failureDetail(map[string]any{"error": raw}); strings.Contains(d, "runtime") || strings.Contains(d, "SQLSTATE") || strings.Contains(d, "Traceback") || strings.Contains(d, "status 5") {
			t.Errorf("%q leaked: %q", raw, d)
		}
	}
	if d := failureDetail(map[string]any{"error": "La tarea no se pudo completar."}); d != "La tarea no se pudo completar." {
		t.Errorf("plain text kept: %q", d)
	}
}
