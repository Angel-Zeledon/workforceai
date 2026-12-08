package connectors

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strconv"
	"strings"

	"aiworkforce/backend/internal/connections"
)

// Transport returns the http.RoundTripper of connections that go through connector id: the MCP client uses it like any
// other transport and does not know the request travelled through the company's network. org is the organization of
// the connection; the hub refuses a connector that is not that organization's.
func (s *Service) Transport(org, id string) http.RoundTripper {
	return &relayTransport{svc: s, org: org, id: id}
}

type relayTransport struct {
	svc     *Service
	org, id string
}

// headerAllow is what a relayed request may carry. Everything the MCP client sets is here, plus the key's own header
// when the admin chose a custom one (any name other than hop-by-hop ones goes).
var hopByHop = map[string]bool{"host": true, "content-length": true, "connection": true, "transfer-encoding": true,
	"upgrade": true, "keep-alive": true, "te": true, "trailer": true, "proxy-authorization": true, "proxy-connection": true}

func (t *relayTransport) RoundTrip(r *http.Request) (*http.Response, error) {
	var body []byte
	if r.Body != nil {
		var err error
		body, err = io.ReadAll(io.LimitReader(r.Body, MaxRequestBytes+1))
		r.Body.Close()
		if err != nil {
			return nil, &connections.ProviderError{Code: connections.CodeProviderError}
		}
		if len(body) > MaxRequestBytes {
			return nil, &connections.ProviderError{Code: connections.CodeInvalidArgs}
		}
	}
	hdr := make(map[string]string, len(r.Header))
	for k, v := range r.Header {
		if len(v) == 0 || hopByHop[strings.ToLower(k)] {
			continue
		}
		hdr[k] = v[0]
	}
	method, tool := peekRPC(body)
	res, err := t.svc.Hub.Relay(r.Context(), t.org, t.id, Request{Method: r.Method, URL: r.URL.String(), Header: hdr, Body: body})
	t.audit(r.Context(), method, tool, res.Status, err)
	if err != nil {
		return nil, mapErr(err)
	}
	h := http.Header{}
	for k, v := range res.Header {
		h.Set(k, v)
	}
	return &http.Response{Status: strconv.Itoa(res.Status) + " " + http.StatusText(res.Status), StatusCode: res.Status, Proto: "HTTP/1.1", ProtoMajor: 1, ProtoMinor: 1,
		Header: h, Body: io.NopCloser(bytes.NewReader(res.Body)), ContentLength: int64(len(res.Body)), Request: r}, nil
}

// audit keeps one entry per tool call (and per tool listing): who asked is the connection's caller, what is kept is the
// connector, the MCP method and the tool NAME. Arguments and answers are never recorded. The other protocol messages
// (initialize, notifications, closing the session) are not audited one by one.
func (t *relayTransport) audit(ctx context.Context, method, tool string, status int, err error) {
	if method != "tools/call" && method != "tools/list" {
		return
	}
	d := map[string]any{"connector": t.id, "method": method}
	if tool != "" {
		d["tool"] = tool
	}
	if err != nil {
		d["outcome"] = outcomeOf(err)
	} else {
		d["outcome"] = "relayed"
		d["status"] = status
	}
	t.svc.Audit(ctx, t.org, "", "connector.call", t.id, d)
}

// peekRPC reads the JSON-RPC method and, for tools/call, the tool name. It looks at nothing else.
func peekRPC(body []byte) (method, tool string) {
	if len(body) == 0 || body[0] != '{' {
		return "", ""
	}
	var m struct {
		Method string `json:"method"`
		Params struct {
			Name string `json:"name"`
		} `json:"params"`
	}
	if json.Unmarshal(body, &m) != nil {
		return "", ""
	}
	if m.Method == "tools/call" && connections.ValidMCPToolName(m.Params.Name) {
		tool = m.Params.Name
	}
	return m.Method, tool
}

func outcomeOf(err error) string {
	switch {
	case errors.Is(err, ErrOffline):
		return "offline"
	case errors.Is(err, ErrNotAllowed):
		return "not_allowed"
	case errors.Is(err, ErrTimeout), errors.Is(err, context.DeadlineExceeded):
		return "timeout"
	case errors.Is(err, ErrRateLimited), errors.Is(err, ErrBusy):
		return "limited"
	case errors.Is(err, ErrTooLarge):
		return "too_large"
	case errors.Is(err, context.Canceled):
		return "canceled"
	}
	return "unreachable"
}

// mapErr turns a relay failure into the stable code the screens and agents understand.
func mapErr(err error) error {
	switch {
	case errors.Is(err, context.Canceled), errors.Is(err, context.DeadlineExceeded):
		return err
	case errors.Is(err, ErrOffline):
		return &connections.ProviderError{Code: connections.CodeConnectorOffline}
	case errors.Is(err, ErrNotAllowed):
		return &connections.ProviderError{Code: connections.CodeConnectorNotAllowed}
	case errors.Is(err, ErrTimeout):
		return &connections.ProviderError{Code: connections.CodeConnectorTimeout}
	case errors.Is(err, ErrRateLimited), errors.Is(err, ErrBusy):
		return &connections.ProviderError{Code: connections.CodeRateLimit}
	case errors.Is(err, ErrTooLarge):
		return &connections.ProviderError{Code: "response_too_large"} // mcp.CodeTooLarge
	}
	return &connections.ProviderError{Code: connections.CodeConnectorUnreachable}
}
