package runtime

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"aiworkforce/backend/internal/application"
)

// POST /v1/transcribe speaks the Python contract and carries the company's data rules; a refusal is a typed error the
// orchestrator maps to a reason, and the audio never comes back in an error.
func TestClientTranscribeSpeaksTheContractAndCarriesThePolicy(t *testing.T) {
	var path string
	var body map[string]any
	code := ""
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		path, body = r.URL.Path, nil
		_ = json.NewDecoder(r.Body).Decode(&body)
		if code != "" {
			w.WriteHeader(http.StatusUnprocessableEntity)
			_, _ = w.Write([]byte(`{"detail":{"code":"` + code + `"}}`))
			return
		}
		_, _ = w.Write([]byte(`{"text":"hola","available":true,"usage":{"model":"m","input_tokens":120,"output_tokens":3,"cost_usd":0.001,"duration_ms":5}}`))
	}))
	defer srv.Close()
	c := New(srv.URL).WithDataGuard(func(context.Context) map[string]any {
		return map[string]any{"zero_retention_required": true, "zdr_attested": []string{"gemini"}}
	})
	var _ application.TranscribeRuntime = c
	out, err := c.Transcribe(context.Background(), application.TranscribeRequest{AudioB64: "QUJD", Mime: "audio/webm", Lang: "es"})
	if err != nil || out.Text != "hola" || out.Usage.InputTokens != 120 {
		t.Fatalf("%+v %v", out, err)
	}
	if path != "/v1/transcribe" || body["audio_b64"] != "QUJD" || body["zero_retention_required"] != true {
		t.Fatalf("%s %v", path, body)
	}
	for runtimeCode, reason := range map[string]string{"zero_retention_unavailable": "zero_retention", "region_blocked": "region",
		"no_audio_provider": "no_provider", "data_policy_blocked": "data_policy"} {
		code = runtimeCode
		_, err = c.Transcribe(context.Background(), application.TranscribeRequest{AudioB64: "QUJD", Mime: "audio/webm"})
		var re *application.RuntimeError
		if !errors.As(err, &re) || re.Code != runtimeCode || strings.Contains(err.Error(), "QUJD") {
			t.Fatalf("%s: %v", runtimeCode, err)
		}
		_ = reason
	}
}
