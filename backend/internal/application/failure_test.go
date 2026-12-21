package application_test

import (
	"context"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

const rawMarker = `runtime /v1/run-task: status 502: {"detail":{"code":"x","message":"AuthenticationError: expired_secret_key sk-LEAK123"}}`

func rtErr(status int, code, keySource string) error {
	return fmt.Errorf("agent-runtime no disponible (run-task): %w",
		&application.RuntimeError{Path: "/v1/run-task", Status: status, Code: code, KeySource: keySource, Ref: "ref12345", Body: rawMarker})
}

func TestClassifyEveryCode(t *testing.T) {
	cases := []struct {
		name                   string
		err                    error
		code                   string
		retryable, stops, perm bool // perm: errors.Is ErrNonRetryable
	}{
		{"auth 424", rtErr(424, "provider_auth", "platform"), "provider_auth", false, true, true},
		{"auth 401", rtErr(401, "provider_auth", "own"), "provider_auth", false, true, true},
		{"auth 502 still permanent", rtErr(502, "provider_auth", "own"), "provider_auth", false, true, true},
		{"no balance", rtErr(402, "provider_no_balance", "own"), "provider_no_balance", false, true, true},
		{"model not found", rtErr(422, "provider_model_not_found", "own"), "provider_model_not_found", false, true, true},
		{"no allowed", rtErr(422, "no_allowed_provider", ""), "no_allowed_provider", false, true, true},
		{"rate limited", rtErr(429, "provider_rate_limited", ""), "provider_rate_limited", true, false, false},
		{"unavailable", rtErr(502, "provider_unavailable", ""), "provider_unavailable", true, false, false},
		{"legacy all_providers_failed", rtErr(502, "all_providers_failed", ""), "provider_unavailable", true, false, false},
		{"content blocked", rtErr(422, "provider_content_blocked", ""), "provider_content_blocked", false, false, true},
		{"timeout", rtErr(504, "model_timeout", ""), "model_timeout", true, false, false},
		{"bad output", rtErr(502, "model_bad_output", ""), "model_bad_output", true, false, false},
		{"call budget", rtErr(402, "call_budget_exceeded", ""), "call_budget_exceeded", false, true, true},
		{"no code 502", rtErr(502, "", ""), "runtime_unavailable", true, false, false},
		{"no code 504", rtErr(504, "", ""), "model_timeout", true, false, false},
		{"unknown code", rtErr(500, "weird_new_code", ""), "internal", true, false, false},
		{"unknown 4xx", rtErr(400, "", ""), "internal", false, false, true},
		{"deadline", context.DeadlineExceeded, "model_timeout", true, false, false},
		{"canceled", context.Canceled, "canceled", false, false, false},
		{"connection refused", errors.New(`Post "http://127.0.0.1:8000/v1/plan": dial tcp 127.0.0.1:8000: connectex: connection refused`), "runtime_unavailable", true, false, false},
		{"net error", &net.OpError{Op: "dial", Err: errors.New("boom")}, "runtime_unavailable", true, false, false},
		{"eof", io.ErrUnexpectedEOF, "runtime_unavailable", true, false, false},
		{"other", errors.New("sqlstate 23505 duplicate key"), "internal", true, false, false},
	}
	for _, c := range cases {
		f := application.Classify(c.err)
		if f.Code != c.code || f.Retryable != c.retryable || f.Stops != c.stops || errors.Is(c.err, application.ErrNonRetryable) != c.perm {
			t.Errorf("%s: got %+v nonretryable=%v, want code=%s retryable=%v stops=%v perm=%v", c.name, f,
				errors.Is(c.err, application.ErrNonRetryable), c.code, c.retryable, c.stops, c.perm)
		}
		if f.Ref == "" {
			t.Errorf("%s: no reference", c.name)
		}
	}
	if f := application.Classify(rtErr(429, "provider_rate_limited", "")); f.RetryAfter != 0 {
		t.Errorf("no retry_after_s given: %v", f.RetryAfter)
	}
	re := &application.RuntimeError{Status: 429, Code: "provider_rate_limited", RetryAfterS: 1.5}
	if f := application.Classify(re); f.RetryAfter != 1500*time.Millisecond {
		t.Errorf("retry after = %v", f.RetryAfter)
	}
	if a, b := application.Classify(errors.New("one")), application.Classify(errors.New("two")); a.Ref == b.Ref {
		t.Error("different internal errors must have different references")
	}
}

func TestPhraseNeverContainsTheRawTextAndCoversEveryCode(t *testing.T) {
	codes := []string{"provider_auth", "provider_no_balance", "provider_model_not_found", "no_allowed_provider", "provider_rate_limited",
		"provider_unavailable", "provider_content_blocked", "model_timeout", "model_bad_output", "call_budget_exceeded", "org_budget",
		"runtime_unavailable", "canceled", "internal", "unheard_of", "zero_retention_unavailable", "region_blocked", "department_model_unavailable", "data_key_revoked"}
	leaks := []string{"runtime /v1", "status 5", `{"detail"`, "AuthenticationError", "agent-runtime", "sk-LEAK123", "expired_secret_key", "Traceback"}
	for _, code := range codes {
		for _, ks := range []string{"", application.KeyOwn, application.KeyPlatform} {
			for _, lang := range []string{"es", "en", ""} {
				f := application.Failure{Code: code, KeySource: ks, Ref: "ref12345"}
				p := application.Phrase(f, lang)
				if strings.TrimSpace(p) == "" {
					t.Errorf("%s/%s/%s: empty phrase", code, ks, lang)
				}
				for _, l := range leaks {
					if strings.Contains(p, l) {
						t.Errorf("%s/%s/%s: phrase leaks %q: %s", code, ks, lang, l, p)
					}
				}
			}
		}
		if application.Phrase(application.Failure{Code: code, Ref: "r"}, "es") == application.Phrase(application.Failure{Code: code, Ref: "r"}, "en") {
			t.Errorf("%s: es and en phrases are the same", code)
		}
	}
	// whose key it was changes what the person is told
	for _, code := range []string{"provider_auth", "provider_no_balance", "provider_model_not_found"} {
		plat := application.Phrase(application.Failure{Code: code, KeySource: application.KeyPlatform}, "es")
		own := application.Phrase(application.Failure{Code: code, KeySource: application.KeyOwn}, "es")
		if plat == own || !strings.Contains(plat, "problema de nuestra parte") || !strings.Contains(plat, "ya estamos avisados") {
			t.Errorf("%s: platform phrase must be ours and differ from own: %q / %q", code, plat, own)
		}
		if strings.Contains(own, "nuestra parte") {
			t.Errorf("%s: own key is not our fault: %q", code, own)
		}
	}
	if p := application.Phrase(application.Failure{Code: "provider_auth", KeySource: application.KeyOwn}, "es"); !strings.Contains(p, "Ajustes → Modelo de IA") {
		t.Errorf("own key phrase must say what to do: %q", p)
	}
	if p := application.Phrase(application.Failure{Code: "internal", Ref: "abc12345"}, "es"); !strings.Contains(p, "Referencia abc12345") {
		t.Errorf("generic phrase carries the reference: %q", p)
	}
}

func TestDescribeLogsTheRawTextOnceAndPlatformFaultAtError(t *testing.T) {
	var sb strings.Builder
	log := slog.New(slog.NewTextHandler(&sb, nil))
	f, phrase := application.Describe(log, "test", rtErr(424, "provider_auth", "platform"), "es")
	if f.Code != "provider_auth" || strings.Contains(phrase, "runtime") {
		t.Fatalf("%+v %q", f, phrase)
	}
	out := sb.String()
	if strings.Count(out, "platform_llm_failed") != 1 || !strings.Contains(out, "level=ERROR") || !strings.Contains(out, "ref=ref12345") ||
		!strings.Contains(out, "provider_auth") {
		t.Fatalf("log = %s", out)
	}
	sb.Reset()
	application.Describe(log, "test", rtErr(424, "provider_auth", "own"), "es")
	if strings.Contains(sb.String(), "platform_llm_failed") || strings.Contains(sb.String(), "level=ERROR") {
		t.Fatalf("an own key is not a platform fault: %s", sb.String())
	}
}

func TestPhrasedErrorKeepsItsText(t *testing.T) {
	err := application.Phrased(application.Failure{Code: application.FailInternal}, "Una frase nuestra.")
	if application.FailureReason(err, "es") != "Una frase nuestra." || application.Classify(err).Code != "internal" {
		t.Fatal("phrased error must round-trip")
	}
}

// A rate limit waits what the provider asked for; permanent codes are never repeated.
func TestCallRespectsRetryAfterAndStopsOnPermanentCodes(t *testing.T) {
	var calls atomic.Int32
	rt := &fakeRuntime{plan: singleTaskPlan(), runTask: func(application.RunTaskRequest) (application.RunTaskResponse, error) {
		if calls.Add(1) == 1 {
			return application.RunTaskResponse{}, &application.RuntimeError{Path: "/v1/run-task", Status: 429, Code: "provider_rate_limited", RetryAfterS: 0.15}
		}
		return costly(), nil
	}}
	h := newHarness(t, rt, func(c *application.Config) { c.MaxRetries, c.TaskMaxAttempts = 3, 1 })
	start := time.Now()
	reqID, _ := h.orch.Submit(context.Background(), "analiza")
	h.orch.Wait()
	if calls.Load() != 2 || time.Since(start) < 140*time.Millisecond {
		t.Fatalf("calls=%d after %v: the retry must wait retry_after_s", calls.Load(), time.Since(start))
	}
	if h.request(reqID).Status == domain.RequestFailed {
		t.Fatal("the rate-limited task must recover")
	}

	for _, code := range []string{"provider_auth", "provider_model_not_found", "no_allowed_provider", "provider_content_blocked"} {
		var n atomic.Int32
		rt := &fakeRuntime{plan: singleTaskPlan(), runTask: func(application.RunTaskRequest) (application.RunTaskResponse, error) {
			n.Add(1)
			return application.RunTaskResponse{}, &application.RuntimeError{Path: "/v1/run-task", Status: 502, Code: code}
		}}
		h := newHarness(t, rt, func(c *application.Config) { c.MaxRetries, c.TaskMaxAttempts = 3, 3 })
		h.orch.Submit(context.Background(), "analiza")
		h.orch.Wait()
		if n.Load() != 1 {
			t.Errorf("%s: runtime calls = %d, want 1", code, n.Load())
		}
	}
}
