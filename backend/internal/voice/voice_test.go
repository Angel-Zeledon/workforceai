package voice

import (
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestDecideRespectsZeroRetentionAndRegion(t *testing.T) {
	open := Policy{}
	if d := Decide("gemini", open, false); !d.Server || !d.Device {
		t.Fatalf("%+v", d)
	}
	zr := Policy{ZeroRetentionRequired: true}
	if d := Decide("gemini", zr, false); d.Server || d.Reason != ReasonZeroRetention || !d.Device {
		t.Fatalf("zero retention mandatory, provider not attested: %+v", d)
	}
	zr.ZDRAttested = []string{"gemini"}
	if d := Decide("gemini", zr, false); !d.Server {
		t.Fatalf("attested provider refused: %+v", d)
	}
	reg := Policy{DataRegions: []string{"mx"}, ProviderRegions: map[string]string{"gemini": "us"}}
	if d := Decide("gemini", reg, false); d.Server || d.Reason != ReasonRegion {
		t.Fatalf("%+v", d)
	}
	reg.ProviderRegions["gemini"] = "mx"
	if d := Decide("gemini", reg, false); !d.Server {
		t.Fatalf("%+v", d)
	}
	reg.ProviderRegions = nil // region not declared = unknown = blocked
	if d := Decide("gemini", reg, false); d.Server {
		t.Fatal("undeclared region accepted")
	}
	if d := Decide("gemini", Policy{Unreadable: true}, false); d.Server || d.Reason != ReasonPolicyUnknown {
		t.Fatalf("%+v", d)
	}
	if d := Decide("", open, false); d.Server || d.Reason != ReasonNoProvider {
		t.Fatalf("%+v", d)
	}
	if d := Decide("gemini", open, true); d.Server || d.Reason != ReasonKillSwitch {
		t.Fatalf("%+v", d)
	}
}

func TestGeminiTranscribe(t *testing.T) {
	var gotKeyHeader, gotBody string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		gotKeyHeader = r.Header.Get("x-goog-api-key")
		b, _ := io.ReadAll(r.Body)
		gotBody = string(b)
		_, _ = w.Write([]byte(`{"candidates":[{"content":{"parts":[{"text":" cada lunes a las 9\u0007 mándame ventas "}]}}]}`))
	}))
	defer srv.Close()
	g := Gemini{Key: "k", BaseURL: srv.URL}
	txt, err := g.Transcribe(context.Background(), []byte("abc"), "audio/webm;codecs=opus", "es")
	if err != nil || txt != "cada lunes a las 9 mándame ventas" {
		t.Fatalf("%q %v", txt, err)
	}
	if gotKeyHeader != "k" || !strings.Contains(gotBody, `"mime_type":"audio/webm"`) {
		t.Fatal("request not as expected")
	}
	if _, err := g.Transcribe(context.Background(), make([]byte, MaxAudioBytes+1), "audio/webm", "es"); err != ErrTooBig {
		t.Fatal("big audio accepted")
	}
	if _, err := g.Transcribe(context.Background(), []byte("x"), "text/html", "es"); err == nil {
		t.Fatal("non audio accepted")
	}
	bad := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { http.Error(w, "secret key sk-123 invalid", 401) }))
	defer bad.Close()
	_, err = Gemini{Key: "k", BaseURL: bad.URL}.Transcribe(context.Background(), []byte("x"), "audio/webm", "es")
	if err == nil || strings.Contains(err.Error(), "sk-123") {
		t.Fatalf("provider text leaked: %v", err)
	}
}
