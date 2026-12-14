package mcp

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"regexp"
	"strings"

	"aiworkforce/backend/internal/agentid"
	"aiworkforce/backend/internal/connections"
)

// The minimal MCP client: JSON-RPC 2.0 over the "Streamable HTTP" transport. Every call opens its own short session
// (initialize, notifications/initialized, the request, then a best-effort DELETE) so nothing is shared between agents
// or organizations. The HTTP client comes from the connection handle: its transport injects the key, applies the
// network guard and never follows a redirect.

// Protocol limits.
const (
	// MaxResponseBytes caps one HTTP response from the server.
	MaxResponseBytes = 1 << 20
	protocolVersion  = "2025-03-26"
	maxListPages     = 5
	maxListedTools   = 200
)

// Error codes of this provider.
const (
	CodeTooLarge = "response_too_large"
	CodeProtocol = "mcp_protocol_error"
)

var (
	sessionIDRe = regexp.MustCompile(`^[\x21-\x7e]{1,200}$`)
	versionRe   = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)
)

type rpcRequest struct {
	JSONRPC string `json:"jsonrpc"`
	ID      *int   `json:"id,omitempty"`
	Method  string `json:"method"`
	Params  any    `json:"params,omitempty"`
}

type rpcResponse struct {
	ID     json.RawMessage `json:"id"`
	Result json.RawMessage `json:"result"`
	Error  *struct {
		Code int `json:"code"`
	} `json:"error"`
}

// session is one initialized conversation with a server.
type session struct {
	h       connections.Handle
	url     string
	id      string // Mcp-Session-Id, when the server uses sessions
	version string // negotiated protocol version
	next    int
	bytesIn int64
}

// open performs initialize + notifications/initialized.
func open(ctx context.Context, h connections.Handle) (*session, error) {
	if h.HTTP == nil || h.Source == nil {
		return nil, &connections.ProviderError{Code: connections.CodeConnectionUnavailable}
	}
	s := &session{h: h, url: h.Source.BaseURL}
	raw, err := s.call(ctx, "initialize", map[string]any{
		"protocolVersion": protocolVersion,
		"capabilities":    map[string]any{},
		"clientInfo":      map[string]any{"name": "mymlflow-office", "version": "1"},
	})
	if err != nil {
		return nil, err
	}
	var init struct {
		ProtocolVersion string `json:"protocolVersion"`
	}
	if json.Unmarshal(raw, &init) != nil {
		return nil, &connections.ProviderError{Code: CodeProtocol}
	}
	if versionRe.MatchString(init.ProtocolVersion) {
		s.version = init.ProtocolVersion
	}
	// The server may refuse the notification (some answer 400/405); the session still works for the calls we make.
	_ = s.notify(ctx, "notifications/initialized")
	return s, nil
}

// close ends the session at the server (best effort: a server that does not support it answers 405).
func (s *session) close(ctx context.Context) {
	if s.id == "" {
		return
	}
	req, err := http.NewRequestWithContext(context.WithoutCancel(ctx), http.MethodDelete, s.url, nil)
	if err != nil {
		return
	}
	s.headers(req)
	if resp, err := s.h.HTTP.Do(req); err == nil {
		_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 4096))
		resp.Body.Close()
	}
}

func (s *session) headers(req *http.Request) {
	if s.id != "" {
		req.Header.Set("Mcp-Session-Id", s.id)
	}
	if s.version != "" {
		req.Header.Set("MCP-Protocol-Version", s.version)
	}
}

// post sends one JSON-RPC message and returns the response (nil body for a 202).
func (s *session) post(ctx context.Context, msg rpcRequest) (*http.Response, []byte, error) {
	b, err := json.Marshal(msg)
	if err != nil {
		return nil, nil, connections.InvalidArgs()
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, s.url, bytes.NewReader(b))
	if err != nil {
		return nil, nil, connections.InvalidArgs()
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Accept", "application/json, text/event-stream")
	s.headers(req)
	agentid.Attach(ctx, req) // the company's own MCP learns which agent calls, for whom
	resp, err := s.h.HTTP.Do(req)
	if err != nil {
		if ctx.Err() != nil {
			return nil, nil, ctx.Err()
		}
		return nil, nil, connections.Classify(err)
	}
	defer resp.Body.Close()
	raw, err := io.ReadAll(io.LimitReader(resp.Body, MaxResponseBytes+1))
	if err != nil {
		if ctx.Err() != nil {
			return nil, nil, ctx.Err()
		}
		return nil, nil, &connections.ProviderError{Code: connections.CodeProviderError}
	}
	if len(raw) > MaxResponseBytes {
		return nil, nil, &connections.ProviderError{Code: CodeTooLarge}
	}
	s.bytesIn += int64(len(raw))
	if resp.StatusCode/100 != 2 { // a 3xx lands here too: redirects are never followed
		return resp, nil, &connections.ProviderError{Status: resp.StatusCode,
			Code: connections.ClassifyResponse(resp.StatusCode, resp.Header, raw), RetryAfter: connections.RetryAfter(resp.Header)}
	}
	if sid := resp.Header.Get("Mcp-Session-Id"); s.id == "" && sid != "" && sessionIDRe.MatchString(sid) {
		s.id = sid
	}
	return resp, raw, nil
}

func (s *session) notify(ctx context.Context, method string) error {
	_, _, err := s.post(ctx, rpcRequest{JSONRPC: "2.0", Method: method})
	return err
}

// call sends a request and returns its result.
func (s *session) call(ctx context.Context, method string, params any) (json.RawMessage, error) {
	s.next++
	id := s.next
	resp, raw, err := s.post(ctx, rpcRequest{JSONRPC: "2.0", ID: &id, Method: method, Params: params})
	if err != nil {
		return nil, err
	}
	var msg *rpcResponse
	mt := strings.ToLower(strings.TrimSpace(strings.SplitN(resp.Header.Get("Content-Type"), ";", 2)[0]))
	if mt == "text/event-stream" {
		msg = fromEventStream(raw, id)
	} else {
		var one rpcResponse
		if json.Unmarshal(raw, &one) == nil && idIs(one.ID, id) {
			msg = &one
		} else {
			// a batch answer: [ {...} ]
			var many []rpcResponse
			if json.Unmarshal(raw, &many) == nil {
				for i := range many {
					if idIs(many[i].ID, id) {
						msg = &many[i]
					}
				}
			}
		}
	}
	if msg == nil {
		return nil, &connections.ProviderError{Code: CodeProtocol}
	}
	if msg.Error != nil {
		if msg.Error.Code == -32602 { // invalid params: the agent can fix its arguments
			return nil, connections.InvalidArgs()
		}
		return nil, &connections.ProviderError{Code: connections.CodeProviderError}
	}
	return msg.Result, nil
}

func idIs(raw json.RawMessage, id int) bool {
	var n int
	return json.Unmarshal(raw, &n) == nil && n == id
}

// fromEventStream finds the response to request id in a Server-Sent Events body. Other events (notifications,
// requests from the server) are ignored: this client offers no capability a server could ask for.
func fromEventStream(raw []byte, id int) *rpcResponse {
	sc := bufio.NewScanner(bytes.NewReader(raw))
	sc.Buffer(make([]byte, 0, 64<<10), MaxResponseBytes+1)
	var data []string
	flush := func() *rpcResponse {
		if len(data) == 0 {
			return nil
		}
		payload := strings.Join(data, "\n")
		data = nil
		var r rpcResponse
		if json.Unmarshal([]byte(payload), &r) == nil && idIs(r.ID, id) {
			return &r
		}
		return nil
	}
	for sc.Scan() {
		line := strings.TrimRight(sc.Text(), "\r")
		switch {
		case line == "":
			if r := flush(); r != nil {
				return r
			}
		case strings.HasPrefix(line, "data:"):
			data = append(data, strings.TrimPrefix(strings.TrimPrefix(line, "data:"), " "))
		}
	}
	return flush()
}

// toolInfo is one entry of tools/list.
type toolInfo struct {
	Name        string          `json:"name"`
	Description string          `json:"description"`
	InputSchema json.RawMessage `json:"inputSchema"`
	// OutputSchema is the optional schema of the structured result (MCP 2025-06).
	OutputSchema json.RawMessage `json:"outputSchema"`
}

// listTools pages through tools/list.
func (s *session) listTools(ctx context.Context) ([]toolInfo, error) {
	var out []toolInfo
	cursor := ""
	for page := 0; page < maxListPages; page++ {
		var params any
		if cursor != "" {
			params = map[string]any{"cursor": cursor}
		}
		raw, err := s.call(ctx, "tools/list", params)
		if err != nil {
			return nil, err
		}
		var res struct {
			Tools      []toolInfo `json:"tools"`
			NextCursor string     `json:"nextCursor"`
		}
		if json.Unmarshal(raw, &res) != nil {
			return nil, &connections.ProviderError{Code: CodeProtocol}
		}
		out = append(out, res.Tools...)
		if res.NextCursor == "" || len(out) >= maxListedTools {
			break
		}
		cursor = res.NextCursor
	}
	if len(out) > maxListedTools {
		out = out[:maxListedTools]
	}
	return out, nil
}

// callResult is the result of tools/call.
type callResult struct {
	Content []struct {
		Type string `json:"type"`
		Text string `json:"text"`
	} `json:"content"`
	StructuredContent json.RawMessage `json:"structuredContent"`
	IsError           bool            `json:"isError"`
}

func (s *session) callTool(ctx context.Context, name string, args map[string]any) (callResult, error) {
	raw, err := s.call(ctx, "tools/call", map[string]any{"name": name, "arguments": args})
	if err != nil {
		return callResult{}, err
	}
	var res callResult
	if json.Unmarshal(raw, &res) != nil {
		return callResult{}, &connections.ProviderError{Code: CodeProtocol}
	}
	return res, nil
}
