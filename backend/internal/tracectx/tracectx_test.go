package tracectx

import (
	"context"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestDerivedTraceIsStableValidAndW3CShaped(t *testing.T) {
	a, b := ForRequest("req-1", "task-1"), ForRequest("req-1", "task-2")
	if !a.Valid() || a.TraceID != b.TraceID || a.SpanID == b.SpanID || a.TraceID == ForRequest("req-2", "task-1").TraceID {
		t.Fatalf("a=%v b=%v", a, b)
	}
	p, ok := Parse(a.String())
	if !ok || p != a {
		t.Fatalf("parse(%q) = %v %v", a.String(), p, ok)
	}
	for _, bad := range []string{"", "00-" + string(make([]byte, 32)) + "-0000000000000000-01", "01-abc", "00-ZZ-ZZ-01"} {
		if _, ok := Parse(bad); ok {
			t.Errorf("%q accepted", bad)
		}
	}
}

func TestTransportInjectsTheTraceOfTheContext(t *testing.T) {
	var got string
	srv := httptest.NewServer(http.HandlerFunc(func(_ http.ResponseWriter, r *http.Request) { got = r.Header.Get(Header) }))
	defer srv.Close()
	c := &http.Client{Transport: Transport(nil)}
	tc := ForRequest("req-1", "task-1")
	req, _ := http.NewRequestWithContext(With(context.Background(), tc), "GET", srv.URL, nil)
	if _, err := c.Do(req); err != nil || got != tc.String() {
		t.Fatalf("header = %q %v", got, err)
	}
	got = "unchanged"
	req, _ = http.NewRequest("GET", srv.URL, nil) // no trace in the context: nothing is invented
	if _, err := c.Do(req); err != nil || got != "" {
		t.Fatalf("without a trace the header must be absent: %q", got)
	}
	req, _ = http.NewRequestWithContext(With(context.Background(), tc), "GET", srv.URL, nil)
	req.Header.Set(Header, "00-"+ForRequest("x", "y").TraceID+"-"+ForRequest("x", "y").SpanID+"-01")
	want := req.Header.Get(Header)
	if _, err := c.Do(req); err != nil || got != want {
		t.Fatalf("an existing header must be kept: %q", got)
	}
}
