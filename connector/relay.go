package main

import (
	"bytes"
	"context"
	"errors"
	"io"
	"net"
	"net/http"
	"strings"
	"time"
)

// Relayer performs the requests the platform sends, only toward the addresses of the allow-list.
type Relayer struct {
	Allowed func(rawURL string) bool
	HTTP    *http.Client
	Timeout time.Duration
}

// NewRelayer builds a relayer that never follows a redirect (a key must not follow a 3xx to another address) and
// never uses a proxy: the internal servers are reached directly.
func NewRelayer(allowed func(string) bool) *Relayer {
	tr := &http.Transport{
		Proxy:                 nil,
		DialContext:           (&net.Dialer{Timeout: 5 * time.Second}).DialContext,
		TLSHandshakeTimeout:   5 * time.Second,
		ResponseHeaderTimeout: 20 * time.Second,
		MaxIdleConnsPerHost:   4,
		IdleConnTimeout:       30 * time.Second,
	}
	return &Relayer{Allowed: allowed, Timeout: 25 * time.Second, HTTP: &http.Client{Transport: tr,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}}
}

// hopHeaders never travel: they describe the platform's own connection.
var hopHeaders = map[string]bool{"host": true, "content-length": true, "connection": true, "transfer-encoding": true,
	"upgrade": true, "keep-alive": true, "te": true, "trailer": true, "proxy-authorization": true, "proxy-authenticate": true}

// answerHeaders are the only headers of the server's answer that go back (the MCP client reads these).
var answerHeaders = []string{"Content-Type", "Mcp-Session-Id", "Retry-After", "Www-Authenticate"}

// Do answers one "req" frame. It never returns an error: a failure is an answer with an error code. Nothing about
// the request (address, headers, body) is written to the log by this function.
func (r *Relayer) Do(ctx context.Context, f Frame) Frame {
	res := Frame{T: FrameRes, ID: f.ID}
	method := strings.ToUpper(f.Method)
	if method != http.MethodPost && method != http.MethodDelete && method != http.MethodGet {
		res.Err = ErrBadRequest
		return res
	}
	if len(f.Body) > MaxRequestBytes {
		res.Err = ErrTooLarge
		return res
	}
	if r.Allowed == nil || !r.Allowed(f.URL) {
		res.Err = ErrNotAllowed
		return res
	}
	ctx, cancel := context.WithTimeout(ctx, r.Timeout)
	defer cancel()
	var body io.Reader
	if len(f.Body) > 0 {
		body = bytes.NewReader(f.Body)
	}
	req, err := http.NewRequestWithContext(ctx, method, f.URL, body)
	if err != nil {
		res.Err = ErrBadRequest
		return res
	}
	for k, v := range f.Header {
		if hopHeaders[strings.ToLower(k)] || strings.ContainsAny(k, "\r\n") || strings.ContainsAny(v, "\r\n") {
			continue
		}
		req.Header.Set(k, v)
	}
	resp, err := r.HTTP.Do(req)
	if err != nil {
		if errors.Is(err, context.DeadlineExceeded) || errors.Is(ctx.Err(), context.DeadlineExceeded) {
			res.Err = ErrTimeout
		} else {
			res.Err = ErrUnreachable
		}
		return res
	}
	defer resp.Body.Close()
	raw, err := io.ReadAll(io.LimitReader(resp.Body, MaxResponseBytes+1))
	switch {
	case err != nil && errors.Is(ctx.Err(), context.DeadlineExceeded):
		res.Err = ErrTimeout
		return res
	case err != nil:
		res.Err = ErrUnreachable
		return res
	case len(raw) > MaxResponseBytes:
		res.Err = ErrTooLarge
		return res
	}
	res.Status = resp.StatusCode
	res.Body = raw
	for _, h := range answerHeaders {
		if v := resp.Header.Get(h); v != "" {
			if res.Header == nil {
				res.Header = map[string]string{}
			}
			res.Header[h] = v
		}
	}
	return res
}
