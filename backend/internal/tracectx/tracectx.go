// Package tracectx carries the W3C trace context (traceparent) of one request through the platform: the orchestrator derives it
// from the request and the task, the runtime client and the connector transports put it on every outgoing call, and the audit
// record of the execution stores the same trace id, so a company's APM / SIEM can join all of it. It is a leaf package.
package tracectx

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"net/http"
	"regexp"
	"strings"
)

// Header is the W3C header name.
const Header = "traceparent"

type key struct{}

var re = regexp.MustCompile(`^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$`)

// Context is a parsed traceparent.
type Context struct{ TraceID, SpanID string }

func hexOf(label, s string, n int) string {
	sum := sha256.Sum256([]byte(label + "\x00" + s))
	return hex.EncodeToString(sum[:n])
}

// ForRequest derives the trace of a request: the same request always has the same trace id (stable across restarts and retries),
// and each task a stable span id.
func ForRequest(requestID, taskID string) Context {
	return Context{TraceID: hexOf("trace", requestID, 16), SpanID: hexOf("span", requestID+"/"+taskID, 8)}
}

// Valid says whether both ids are well-formed and not all zero.
func (c Context) Valid() bool {
	return strings.Trim(c.TraceID, "0") != "" && strings.Trim(c.SpanID, "0") != "" && re.MatchString("00-"+c.TraceID+"-"+c.SpanID+"-01")
}

// String is the traceparent value (sampled).
func (c Context) String() string { return "00-" + c.TraceID + "-" + c.SpanID + "-01" }

// Parse reads a traceparent value.
func Parse(v string) (Context, bool) {
	m := re.FindStringSubmatch(strings.TrimSpace(strings.ToLower(v)))
	if m == nil {
		return Context{}, false
	}
	c := Context{TraceID: m[1], SpanID: m[2]}
	return c, c.Valid()
}

// With stores c under ctx.
func With(ctx context.Context, c Context) context.Context { return context.WithValue(ctx, key{}, c) }

// From returns the trace under ctx.
func From(ctx context.Context) (Context, bool) {
	c, ok := ctx.Value(key{}).(Context)
	return c, ok && c.Valid()
}

// Inject sets the traceparent header of r from its context (no-op without one; never overwrites a header already set).
func Inject(r *http.Request) {
	if r.Header.Get(Header) != "" {
		return
	}
	if c, ok := From(r.Context()); ok {
		r.Header.Set(Header, c.String())
	}
}

// Transport wraps base so that every request carries the traceparent of its context.
func Transport(base http.RoundTripper) http.RoundTripper {
	if base == nil {
		base = http.DefaultTransport
	}
	return rt{base}
}

type rt struct{ base http.RoundTripper }

func (t rt) RoundTrip(r *http.Request) (*http.Response, error) {
	if _, ok := From(r.Context()); ok && r.Header.Get(Header) == "" {
		r = r.Clone(r.Context())
		Inject(r)
	}
	return t.base.RoundTrip(r)
}
