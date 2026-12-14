package siem

import (
	"bytes"
	"context"
	"crypto/tls"
	"crypto/x509"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"strings"
	"time"

	"aiworkforce/backend/internal/webhooks"
	"aiworkforce/backend/internal/webtool"
)

// Sender delivers a batch to a receiver. It returns nil only when the receiver acknowledged the whole batch; the error is a
// SendError whose Code is a stable word (never an address or a message of the receiver).
type Sender interface {
	Send(ctx context.Context, s Sink, c Credentials, batch []Event) error
}

// SendError is a failed delivery.
type SendError struct{ Code string }

func (e SendError) Error() string { return "siem: delivery failed: " + e.Code }

func httpCode(status int) string { return fmt.Sprintf("http_%d", status) }

// Net builds the network clients of the senders. The zero value reaches public addresses only, over TLS.
type Net struct {
	// Guard validates destinations and pins the connection to validated public addresses (SSRF). Zero value: ports 443, 8443, 4318, 6514.
	Guard webtool.NetGuard
	// Client replaces the guarded HTTP client; Dial the guarded TLS dialer (tests only, together with AllowInsecure).
	Client        *http.Client
	Dial          func(ctx context.Context, addr string, cfg *tls.Config) (net.Conn, error)
	AllowInsecure bool // accept http:// and skip the destination check (tests only)
	Timeout       time.Duration
	Host          string // the syslog HOSTNAME of this deployment
	Now           func() time.Time
}

func (n *Net) guard() webtool.NetGuard {
	g := n.Guard
	if len(g.Ports) == 0 {
		g.Ports = []int{443, 8443, 4318, 6514}
	}
	return g
}

func (n *Net) timeout() time.Duration {
	if n.Timeout > 0 {
		return n.Timeout
	}
	return 15 * time.Second
}

func (n *Net) now() time.Time {
	if n.Now != nil {
		return n.Now()
	}
	return time.Now()
}

// CheckURL is the validation done when a sink is saved and again before every delivery (a name may later point somewhere private).
func (n *Net) CheckURL(kind, raw string) error {
	raw = strings.TrimSpace(raw)
	if raw == "" || len(raw) > 500 {
		return ErrInvalid
	}
	if kind == KindSyslog {
		raw = "https://" + raw // host:port
	}
	u, err := url.Parse(raw)
	if err != nil || (u.Scheme != "https" && !(n.AllowInsecure && u.Scheme == "http")) || u.User != nil {
		return ErrInvalid
	}
	if kind == KindSyslog && (u.Port() == "" || strings.Contains(u.Host, "/") || u.Path != "") {
		return ErrInvalid
	}
	if n.AllowInsecure {
		return nil
	}
	if _, _, err := n.guard().CheckURL(raw); err != nil {
		return ErrInvalid
	}
	return nil
}

func (n *Net) tlsConfig(c Credentials, host string) (*tls.Config, error) {
	cfg := &tls.Config{MinVersion: tls.VersionTLS12, ServerName: host}
	if c.CAPEM != "" {
		pool := x509.NewCertPool()
		if !pool.AppendCertsFromPEM([]byte(c.CAPEM)) {
			return nil, SendError{"bad_ca"}
		}
		cfg.RootCAs = pool
	}
	return cfg, nil
}

func (n *Net) client() *http.Client {
	if n.Client != nil {
		return n.Client
	}
	if n.AllowInsecure { // tests: loopback receivers
		return &http.Client{Timeout: n.timeout(), CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	}
	g := n.guard()
	d := &net.Dialer{Timeout: 5 * time.Second, Control: g.ControlFunc()}
	return &http.Client{
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		Transport: &http.Transport{Proxy: nil, DisableKeepAlives: true, TLSClientConfig: &tls.Config{MinVersion: tls.VersionTLS12},
			TLSHandshakeTimeout: 8 * time.Second, ResponseHeaderTimeout: 10 * time.Second,
			DialContext: func(ctx context.Context, network, addr string) (net.Conn, error) {
				return n.dialGuarded(ctx, d, network, addr)
			}},
	}
}

func (n *Net) dialGuarded(ctx context.Context, d *net.Dialer, network, addr string) (net.Conn, error) {
	host, port, err := net.SplitHostPort(addr)
	if err != nil {
		return nil, webtool.ErrBadURL
	}
	addrs, err := n.guard().Resolve(ctx, host)
	if err != nil {
		return nil, err
	}
	last := error(webtool.ErrBlockedAddr)
	for _, a := range addrs {
		c, err := d.DialContext(ctx, network, net.JoinHostPort(a.String(), port))
		if err == nil {
			return c, nil
		}
		last = err
	}
	return nil, last
}

func netCode(err error) string {
	switch {
	case err == nil:
		return ""
	case errors.Is(err, context.DeadlineExceeded) || strings.Contains(err.Error(), "timeout"):
		return "timeout"
	case strings.Contains(err.Error(), "address_not_allowed"), strings.Contains(err.Error(), "host_not_allowed"):
		return "address_not_allowed"
	case strings.Contains(err.Error(), "certificate"), strings.Contains(err.Error(), "tls:"):
		return "tls_error"
	}
	return "network_error"
}

// post sends body and requires a 2xx.
func (n *Net) post(ctx context.Context, s Sink, c Credentials, body []byte, extra map[string]string) error {
	if err := n.CheckURL(s.Kind, s.URL); err != nil {
		return SendError{"url_not_allowed"}
	}
	ctx, cancel := context.WithTimeout(ctx, n.timeout())
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, s.URL, bytes.NewReader(body))
	if err != nil {
		return SendError{"bad_request"}
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("User-Agent", "AIWorkforceOS-Audit/1")
	for k, v := range c.Headers {
		if !strings.EqualFold(k, "host") && !strings.EqualFold(k, "content-length") {
			req.Header.Set(k, v)
		}
	}
	for k, v := range extra {
		req.Header.Set(k, v)
	}
	resp, err := n.client().Do(req)
	if err != nil {
		return SendError{netCode(err)}
	}
	defer resp.Body.Close()
	_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 4096))
	if resp.StatusCode < 200 || resp.StatusCode > 299 {
		return SendError{httpCode(resp.StatusCode)}
	}
	return nil
}

// ---- the three senders ----

// OTLPSender posts OTLP/HTTP logs (JSON).
type OTLPSender struct{ Net *Net }

func (o OTLPSender) Send(ctx context.Context, s Sink, c Credentials, batch []Event) error {
	return o.Net.post(ctx, s, c, OTLPBody(s.OrgID, batch), nil)
}

// WebhookSender posts the batch signed like the platform's other webhooks (X-AIWOS-Signature: t=..,v1=..), with an idempotency key.
type WebhookSender struct{ Net *Net }

func (w WebhookSender) Send(ctx context.Context, s Sink, c Credentials, batch []Event) error {
	body := WebhookBody(s.OrgID, batch)
	h := map[string]string{"X-AIWOS-Idempotency-Key": BatchID(s.OrgID, batch), "X-AIWOS-Event": "audit.batch"}
	if c.SigningSecret != "" {
		h[webhooks.HeaderSignature] = webhooks.Sign(c.SigningSecret, w.Net.now(), body)
	}
	return w.Net.post(ctx, s, c, body, h)
}

// WebhookBody is the exact signed body of a batch.
func WebhookBody(org string, batch []Event) []byte {
	return mustJSON(map[string]any{"type": "audit.batch", "org_id": org, "batch_id": BatchID(org, batch), "first_seq": batch[0].Seq,
		"last_seq": batch[len(batch)-1].Seq, "entries": batch})
}

// SyslogSender writes RFC 5424 messages (CEF) over TLS with octet counting. TLS is mandatory: there is no plain TCP or UDP.
type SyslogSender struct{ Net *Net }

func (y SyslogSender) Send(ctx context.Context, s Sink, c Credentials, batch []Event) error {
	if err := y.Net.CheckURL(KindSyslog, s.URL); err != nil {
		return SendError{"url_not_allowed"}
	}
	host, _, _ := net.SplitHostPort(s.URL)
	cfg, err := y.Net.tlsConfig(c, host)
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(ctx, y.Net.timeout())
	defer cancel()
	var conn net.Conn
	if y.Net.Dial != nil {
		conn, err = y.Net.Dial(ctx, s.URL, cfg)
	} else {
		d := &net.Dialer{Timeout: 5 * time.Second, Control: y.Net.guard().ControlFunc()}
		var raw net.Conn
		if raw, err = y.Net.dialGuarded(ctx, d, "tcp", s.URL); err == nil {
			tc := tls.Client(raw, cfg)
			if err = tc.HandshakeContext(ctx); err != nil {
				_ = raw.Close()
			} else {
				conn = tc
			}
		}
	}
	if err != nil {
		return SendError{netCode(err)}
	}
	defer conn.Close()
	if dl, ok := ctx.Deadline(); ok {
		_ = conn.SetDeadline(dl)
	}
	var buf bytes.Buffer
	for _, e := range batch {
		buf.Write(Syslog5424(y.Net.Host, e))
	}
	if _, err := conn.Write(buf.Bytes()); err != nil {
		return SendError{netCode(err)}
	}
	// A syslog receiver does not acknowledge: closing cleanly after the TLS write is the strongest signal there is. A TLS
	// close_notify makes a receiver that dropped the stream visible as an error here.
	if tc, ok := conn.(*tls.Conn); ok {
		if err := tc.CloseWrite(); err != nil {
			return SendError{netCode(err)}
		}
	}
	return nil
}
