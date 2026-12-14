package warehouse

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"strings"

	"aiworkforce/backend/internal/connections"
)

const maxBody = 8 << 20

// call sends one request and returns the status and the (bounded) body. A transport failure is classified without
// ever carrying the text of the error: it can contain the address and nothing a person can act on.
func (p *Provider) call(ctx context.Context, method, url string, headers map[string]string, body any, form string) (int, []byte, error) {
	var rd io.Reader
	if form != "" {
		rd = strings.NewReader(form)
	} else if body != nil {
		raw, err := json.Marshal(body)
		if err != nil {
			return 0, nil, &connections.ProviderError{Code: connections.CodeInvalidArgs}
		}
		rd = bytes.NewReader(raw)
	}
	req, err := http.NewRequestWithContext(ctx, method, url, rd)
	if err != nil {
		return 0, nil, &connections.ProviderError{Code: CodeNotConfigured}
	}
	if form != "" {
		req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	} else if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	req.Header.Set("Accept", "application/json")
	req.Header.Set("User-Agent", "aiworkforce-readonly/1")
	for k, v := range headers {
		req.Header.Set(k, v)
	}
	resp, err := p.client.Do(req)
	if err != nil {
		if isTimeout(err) {
			return 0, nil, context.DeadlineExceeded
		}
		return 0, nil, &connections.ProviderError{Code: CodeUnreachable}
	}
	defer resp.Body.Close()
	raw, err := io.ReadAll(io.LimitReader(resp.Body, maxBody))
	if err != nil {
		if isTimeout(err) {
			return 0, nil, context.DeadlineExceeded
		}
		return 0, nil, &connections.ProviderError{Code: CodeUnreachable}
	}
	return resp.StatusCode, raw, nil
}

func isTimeout(err error) bool {
	if errors.Is(err, context.DeadlineExceeded) {
		return true
	}
	var ne net.Error
	return errors.As(err, &ne) && ne.Timeout()
}

// statusErr classifies the statuses every warehouse answers alike; nil means "look at the body".
func statusErr(status int) error {
	switch {
	case status == http.StatusUnauthorized || status == http.StatusForbidden:
		return &connections.ProviderError{Status: status, Code: connections.CodeReauthRequired}
	case status == http.StatusTooManyRequests:
		return &connections.ProviderError{Status: status, Code: "rate_limited"}
	case status >= 500:
		return &connections.ProviderError{Status: status, Code: CodeUnreachable}
	}
	return nil
}

// cellText renders one JSON value as a cell: strings as they are, null as NULL, anything else as compact JSON.
func cellText(v any) *string {
	switch x := v.(type) {
	case nil:
		return nil
	case string:
		return &x
	}
	b, err := json.Marshal(v)
	if err != nil {
		return nil
	}
	s := string(b)
	return &s
}

func rowsOf(data [][]any) [][]*string {
	out := make([][]*string, len(data))
	for i, r := range data {
		row := make([]*string, len(r))
		for j, v := range r {
			row[j] = cellText(v)
		}
		out[i] = row
	}
	return out
}

// quoteLit makes a SQL string literal for the metadata statements (only after identRe validated the value).
func quoteLit(s string) string { return "'" + strings.ReplaceAll(s, "'", "''") + "'" }
