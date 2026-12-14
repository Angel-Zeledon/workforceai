package runtime

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"aiworkforce/backend/internal/application"
)

// POST /v1/extract speaks the Python contract, carries the company's data rules (zero retention, regions) and the
// department's DLP rules like every other call, and a refusal comes back as a typed error the orchestrator can name.
func TestClientExtractSpeaksTheContractAndCarriesThePolicy(t *testing.T) {
	var path string
	var body map[string]any
	status := http.StatusOK
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		path, body = r.URL.Path, nil
		_ = json.NewDecoder(r.Body).Decode(&body)
		w.WriteHeader(status)
		if status != http.StatusOK {
			_, _ = w.Write([]byte(`{"detail":{"code":"zero_retention_unavailable"}}`))
			return
		}
		_, _ = w.Write([]byte(`{"values":[{"key":"total","value":"116.00","confidence":0.9,"page":1,"quote":"Total: 116.00"}],"usage":{"model":"m","input_tokens":10,"output_tokens":3,"cost_usd":0.001,"duration_ms":5}}`))
	}))
	defer srv.Close()
	c := New(srv.URL).
		WithDataGuard(func(context.Context) map[string]any {
			return map[string]any{"zero_retention_required": true, "data_regions": []string{"mx"}}
		}).
		WithDLPRules(func(context.Context) (map[string]any, bool) {
			return map[string]any{"detectors": map[string]string{"iban": "block"}}, true
		})
	var _ application.ExtractRuntime = c
	out, err := c.Extract(context.Background(), application.ExtractRequest{Pages: []string{"Total: 116.00"},
		Fields: []application.ExtractField{{Key: "total", Type: "money", Label: "Total"}}})
	if err != nil || len(out.Values) != 1 || out.Values[0].Quote != "Total: 116.00" || out.Usage.InputTokens != 10 {
		t.Fatalf("%+v %v", out, err)
	}
	if path != "/v1/extract" || body["zero_retention_required"] != true || body["dlp_rules"] == nil {
		t.Fatalf("the company's data rules must travel on the extraction: %s %v", path, body)
	}
	if f, _ := body["fields"].([]any); len(f) != 1 || f[0].(map[string]any)["key"] != "total" {
		t.Fatalf("fields: %v", body["fields"])
	}
	status = http.StatusUnprocessableEntity
	_, err = c.Extract(context.Background(), application.ExtractRequest{Pages: []string{"x"}})
	var re *application.RuntimeError
	if err == nil || !asRuntimeError(err, &re) || re.Code != "zero_retention_unavailable" {
		t.Fatalf("a refusal must be a typed error: %v", err)
	}
}

func asRuntimeError(err error, target **application.RuntimeError) bool {
	re, ok := err.(*application.RuntimeError)
	if ok {
		*target = re
	}
	return ok
}
