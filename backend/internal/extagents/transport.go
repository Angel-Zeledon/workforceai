package extagents

import (
	"bytes"
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"strings"
	"time"

	"aiworkforce/backend/internal/agentid"
	"aiworkforce/backend/internal/webtool"
)

// ErrBadAnswer: the external agent answered, but not with something we can read (an error of its own, or no text).
var ErrBadAnswer = errors.New("extagents: the external agent gave no usable answer")

// Invocation is what reaches an external agent.
type Invocation struct {
	Type, URL, Tool, Skill, Input string
	AuthKind, AuthHeader, Secret  string
	Caller                        string
	// Identity is the short-lived credential of the agent that calls (internal/agentid): the external platform can
	// verify which of our agents calls and for which person. "" when a person called directly.
	Identity string
}

// Transport reaches an external agent and returns its answer as text.
type Transport interface {
	Invoke(ctx context.Context, in Invocation) (string, error)
}

// Fetcher reads a public document (an agent card).
type Fetcher interface {
	Get(ctx context.Context, rawURL string) ([]byte, error)
}

// DefaultURLCheck is the policy for the address of an external agent: a public http(s) address, never an internal one.
func DefaultURLCheck(raw string) error {
	_, _, err := webtool.NetGuard{}.CheckURL(raw)
	return err
}

// HTTPTransport reaches the three kinds of endpoint over HTTP. It never follows redirects and never uses the proxy of the
// environment, and the address of every request is checked and pinned (no second name resolution to rebind).
type HTTPTransport struct {
	Guard webtool.NetGuard
	// URLCheck replaces the guard of the address (tests only).
	URLCheck func(raw string) error
	// Internal gives the private network the organization of the call allowed (nil, or a nil answer: public addresses only).
	// The organization travels in the context (OrgContext).
	Internal func(ctx context.Context, org string) *webtool.Internal
	// Client replaces the network (tests only).
	Client   *http.Client
	Timeout  time.Duration
	MaxBytes int64
}

var _ Transport = (*HTTPTransport)(nil)
var _ Fetcher = (*HTTPTransport)(nil)

// guard is the guard of this call: the default one, plus what the organization of the call allowed.
func (t *HTTPTransport) guard(ctx context.Context) webtool.NetGuard {
	g := t.Guard
	g.Internal = nil
	if t.Internal != nil {
		if org := orgOf(ctx); org != "" {
			g.Internal = t.Internal(ctx, org)
		}
	}
	return g
}

func (t *HTTPTransport) check(ctx context.Context, raw string) error {
	if t.URLCheck != nil {
		return t.URLCheck(raw)
	}
	_, _, err := t.guard(ctx).CheckURL(raw)
	return err
}

func (t *HTTPTransport) client(ctx context.Context) *http.Client {
	if t.Client != nil {
		return t.Client
	}
	guard := t.guard(ctx)
	return &http.Client{
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		Transport: &http.Transport{
			Proxy:                  nil,
			DisableKeepAlives:      true,
			TLSClientConfig:        &tls.Config{MinVersion: tls.VersionTLS12},
			TLSHandshakeTimeout:    8 * time.Second,
			ResponseHeaderTimeout:  60 * time.Second,
			MaxResponseHeaderBytes: 64 << 10,
			DialContext: func(ctx context.Context, network, addr string) (net.Conn, error) {
				host, port, err := net.SplitHostPort(addr)
				if err != nil {
					return nil, webtool.ErrBadURL
				}
				// Resolved once, every answer judged, and the socket is judged again by the kernel call (no second lookup to rebind).
				addrs, err := guard.Resolve(ctx, host)
				if err != nil {
					return nil, err
				}
				d := &net.Dialer{Timeout: 5 * time.Second, Control: guard.ControlFuncFor(host)}
				var last error = webtool.ErrResolve
				for _, a := range addrs {
					c, err := d.DialContext(ctx, network, net.JoinHostPort(a.String(), port))
					if err == nil {
						return c, nil
					}
					last = err
				}
				return nil, last
			},
		},
	}
}

func (t *HTTPTransport) timeout() time.Duration {
	if t.Timeout > 0 {
		return t.Timeout
	}
	return 90 * time.Second
}

func (t *HTTPTransport) maxBytes() int64 {
	if t.MaxBytes > 0 {
		return t.MaxBytes
	}
	return 256 << 10
}

// do sends one request and returns the (bounded) body, the content type and the headers.
func (t *HTTPTransport) do(ctx context.Context, method, rawURL string, body []byte, headers map[string]string) ([]byte, http.Header, int, error) {
	if err := t.check(ctx, rawURL); err != nil {
		return nil, nil, 0, err
	}
	ctx, cancel := context.WithTimeout(ctx, t.timeout())
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, method, rawURL, bytes.NewReader(body))
	if err != nil {
		return nil, nil, 0, err
	}
	for k, v := range headers {
		req.Header.Set(k, v)
	}
	req.Header.Set("User-Agent", "workforce-external-agents/1")
	resp, err := t.client(ctx).Do(req)
	if err != nil {
		return nil, nil, 0, err
	}
	defer resp.Body.Close()
	b, err := io.ReadAll(io.LimitReader(resp.Body, t.maxBytes()+1))
	if err != nil {
		return nil, nil, resp.StatusCode, err
	}
	if int64(len(b)) > t.maxBytes() {
		return nil, nil, resp.StatusCode, fmt.Errorf("%w: the answer is too long", ErrBadAnswer)
	}
	return b, resp.Header, resp.StatusCode, nil
}

// Get reads a public document (an agent card).
func (t *HTTPTransport) Get(ctx context.Context, rawURL string) ([]byte, error) {
	b, _, code, err := t.do(ctx, http.MethodGet, rawURL, nil, map[string]string{"Accept": "application/json"})
	if err != nil {
		return nil, err
	}
	if code != http.StatusOK {
		return nil, fmt.Errorf("%w: status %d", ErrBadAnswer, code)
	}
	return b, nil
}

func authHeaders(in Invocation) map[string]string {
	h := map[string]string{"Content-Type": "application/json"}
	if in.Identity != "" {
		h[agentid.HeaderName] = in.Identity
	}
	switch in.AuthKind {
	case AuthBearer:
		h["Authorization"] = "Bearer " + in.Secret
	case AuthHeader:
		h[in.AuthHeader] = in.Secret
	}
	return h
}

// Invoke calls the external agent.
func (t *HTTPTransport) Invoke(ctx context.Context, in Invocation) (string, error) {
	switch in.Type {
	case EndpointA2A:
		return t.a2a(ctx, in)
	case EndpointMCP:
		return t.mcp(ctx, in)
	case EndpointWebhook:
		return t.webhook(ctx, in)
	}
	return "", fmt.Errorf("%w: unknown endpoint type", ErrBadAnswer)
}

func newID() string { return fmt.Sprintf("%d", time.Now().UnixNano()) }

func (t *HTTPTransport) a2a(ctx context.Context, in Invocation) (string, error) {
	msg := map[string]any{"role": "user", "kind": "message", "messageId": "m-" + newID(),
		"parts": []map[string]any{{"kind": "text", "text": in.Input}}}
	if in.Skill != "" {
		msg["metadata"] = map[string]any{"skill": in.Skill}
	}
	body, _ := json.Marshal(map[string]any{"jsonrpc": "2.0", "id": 1, "method": "message/send", "params": map[string]any{"message": msg}})
	h := authHeaders(in)
	h["Accept"] = "application/json"
	raw, hdr, code, err := t.do(ctx, http.MethodPost, in.URL, body, h)
	if err != nil {
		return "", err
	}
	if code/100 != 2 {
		return "", fmt.Errorf("%w: status %d", ErrBadAnswer, code)
	}
	res, err := rpcResult(raw, hdr.Get("Content-Type"))
	if err != nil {
		return "", err
	}
	text := strings.TrimSpace(strings.Join(a2aTexts(res), "\n"))
	if text == "" {
		return "", fmt.Errorf("%w: no text", ErrBadAnswer)
	}
	return text, nil
}

func (t *HTTPTransport) mcp(ctx context.Context, in Invocation) (string, error) {
	h := authHeaders(in)
	h["Accept"] = "application/json, text/event-stream"
	init, _ := json.Marshal(map[string]any{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": map[string]any{
		"protocolVersion": "2025-03-26", "capabilities": map[string]any{}, "clientInfo": map[string]any{"name": "workforce", "version": "1"}}})
	raw, hdr, code, err := t.do(ctx, http.MethodPost, in.URL, init, h)
	if err != nil {
		return "", err
	}
	if code/100 != 2 {
		return "", fmt.Errorf("%w: status %d", ErrBadAnswer, code)
	}
	if _, err := rpcResult(raw, hdr.Get("Content-Type")); err != nil {
		return "", err
	}
	if sid := hdr.Get("Mcp-Session-Id"); sid != "" {
		h["Mcp-Session-Id"] = sid
		note, _ := json.Marshal(map[string]any{"jsonrpc": "2.0", "method": "notifications/initialized"})
		_, _, _, _ = t.do(ctx, http.MethodPost, in.URL, note, h)
	}
	call, _ := json.Marshal(map[string]any{"jsonrpc": "2.0", "id": 2, "method": "tools/call",
		"params": map[string]any{"name": in.Tool, "arguments": map[string]any{"input": in.Input}}})
	raw, hdr, code, err = t.do(ctx, http.MethodPost, in.URL, call, h)
	if err != nil {
		return "", err
	}
	if code/100 != 2 {
		return "", fmt.Errorf("%w: status %d", ErrBadAnswer, code)
	}
	res, err := rpcResult(raw, hdr.Get("Content-Type"))
	if err != nil {
		return "", err
	}
	var r struct {
		IsError bool `json:"isError"`
		Content []struct {
			Type string `json:"type"`
			Text string `json:"text"`
		} `json:"content"`
	}
	if err := json.Unmarshal(res, &r); err != nil || r.IsError {
		return "", fmt.Errorf("%w: the tool failed", ErrBadAnswer)
	}
	var parts []string
	for _, c := range r.Content {
		if c.Type == "text" && strings.TrimSpace(c.Text) != "" {
			parts = append(parts, c.Text)
		}
	}
	if len(parts) == 0 {
		return "", fmt.Errorf("%w: no text", ErrBadAnswer)
	}
	return strings.TrimSpace(strings.Join(parts, "\n")), nil
}

func (t *HTTPTransport) webhook(ctx context.Context, in Invocation) (string, error) {
	body, _ := json.Marshal(map[string]any{"input": in.Input, "skill": in.Skill, "caller": in.Caller, "source": "workforce"})
	h := authHeaders(in)
	h["Accept"] = "application/json, text/plain"
	raw, hdr, code, err := t.do(ctx, http.MethodPost, in.URL, body, h)
	if err != nil {
		return "", err
	}
	if code/100 != 2 {
		return "", fmt.Errorf("%w: status %d", ErrBadAnswer, code)
	}
	text := strings.TrimSpace(string(raw))
	if strings.Contains(strings.ToLower(hdr.Get("Content-Type")), "json") || strings.HasPrefix(text, "{") {
		var m map[string]any
		if json.Unmarshal(raw, &m) == nil {
			for _, k := range []string{"output", "text", "message", "answer", "result", "response"} {
				if s, ok := m[k].(string); ok && strings.TrimSpace(s) != "" {
					return strings.TrimSpace(s), nil
				}
			}
			return "", fmt.Errorf("%w: no text", ErrBadAnswer)
		}
	}
	if text == "" {
		return "", fmt.Errorf("%w: no text", ErrBadAnswer)
	}
	return text, nil
}

// rpcResult reads a JSON-RPC answer (plain JSON or an event stream) and returns its result.
func rpcResult(raw []byte, contentType string) (json.RawMessage, error) {
	body := raw
	if strings.Contains(strings.ToLower(contentType), "text/event-stream") {
		var last []byte
		for _, line := range strings.Split(string(raw), "\n") {
			line = strings.TrimSpace(line)
			if strings.HasPrefix(line, "data:") {
				if d := strings.TrimSpace(strings.TrimPrefix(line, "data:")); strings.Contains(d, `"jsonrpc"`) {
					last = []byte(d)
				}
			}
		}
		body = last
	}
	var r struct {
		Result json.RawMessage `json:"result"`
		Error  *struct {
			Message string `json:"message"`
		} `json:"error"`
	}
	if err := json.Unmarshal(body, &r); err != nil {
		return nil, fmt.Errorf("%w: not JSON", ErrBadAnswer)
	}
	if r.Error != nil || len(r.Result) == 0 {
		return nil, fmt.Errorf("%w: the agent answered with an error", ErrBadAnswer)
	}
	return r.Result, nil
}

// a2aTexts collects the text of an A2A result: a message, or a task with a status message and artifacts.
func a2aTexts(res json.RawMessage) []string {
	type part struct {
		Kind string `json:"kind"`
		Text string `json:"text"`
	}
	type msg struct {
		Parts []part `json:"parts"`
	}
	var r struct {
		Parts   []part `json:"parts"`
		Message *msg   `json:"message"`
		Status  *struct {
			Message *msg `json:"message"`
		} `json:"status"`
		Artifacts []msg `json:"artifacts"`
	}
	if json.Unmarshal(res, &r) != nil {
		return nil
	}
	var out []string
	add := func(ps []part) {
		for _, p := range ps {
			if (p.Kind == "text" || p.Kind == "") && strings.TrimSpace(p.Text) != "" {
				out = append(out, p.Text)
			}
		}
	}
	add(r.Parts)
	if r.Message != nil {
		add(r.Message.Parts)
	}
	if r.Status != nil && r.Status.Message != nil {
		add(r.Status.Message.Parts)
	}
	for _, a := range r.Artifacts {
		add(a.Parts)
	}
	return out
}
