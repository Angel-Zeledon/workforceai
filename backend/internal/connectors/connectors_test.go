package connectors

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/gorilla/websocket"

	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/connections/mcp"
)

// ---- fakes ----

type auditRec struct {
	mu sync.Mutex
	l  []auditEntry
}
type auditEntry struct {
	Org, Actor, Action, ID string
	D                      map[string]any
}

func (a *auditRec) fn(_ context.Context, org, actor, action, id string, d map[string]any) {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.l = append(a.l, auditEntry{org, actor, action, id, d})
}
func (a *auditRec) actions() []string {
	a.mu.Lock()
	defer a.mu.Unlock()
	var out []string
	for _, e := range a.l {
		out = append(out, e.Action)
	}
	return out
}
func (a *auditRec) all() []auditEntry {
	a.mu.Lock()
	defer a.mu.Unlock()
	return append([]auditEntry(nil), a.l...)
}

type env struct {
	t     *testing.T
	svc   *Service
	audit *auditRec
	srv   *httptest.Server // the platform side the connector dials
	now   time.Time
	mu    sync.Mutex
}

func (e *env) clock() time.Time { e.mu.Lock(); defer e.mu.Unlock(); return e.now }
func (e *env) advance(d time.Duration) {
	e.mu.Lock()
	e.now = e.now.Add(d)
	e.mu.Unlock()
}

func newEnv(t *testing.T) *env {
	t.Helper()
	e := &env{t: t, audit: &auditRec{}, now: time.Date(2026, 12, 7, 10, 0, 0, 0, time.UTC)}
	svc, err := New(Config{Store: NewMemStore(), Audit: e.audit.fn, Now: e.clock, ServerURL: "https://example.test/api/v1"})
	if err != nil {
		t.Fatal(err)
	}
	e.svc = svc
	h := &Handler{Svc: svc}
	r := chi.NewRouter()
	r.Post("/connector/enrol", h.Enrol)
	r.Get("/connector/link", h.Link)
	e.srv = httptest.NewServer(r)
	t.Cleanup(e.srv.Close)
	return e
}

// enrolled creates and enrols a connector of org, returning its id and credential.
func (e *env) enrolled(org, name string) (id, cred string) {
	e.t.Helper()
	c, err := e.svc.Create(context.Background(), org, "admin@"+org, name)
	if err != nil {
		e.t.Fatal(err)
	}
	en, err := e.svc.Enrol(context.Background(), c.Token, "1.0.0", "linux/amd64")
	if err != nil {
		e.t.Fatal(err)
	}
	return en.ConnectorID, en.Credential
}

// fakeConnector speaks the connector side of the protocol: it relays to its own allow-list and nothing else.
type fakeConnector struct {
	ws       *websocket.Conn
	allow    map[string]bool
	ackRot   bool
	mu       sync.Mutex
	rotated  string
	bye      string
	done     chan struct{}
	seen     []string // the URLs actually contacted
	received int
}

func (e *env) dial(cred string, allow ...string) (*fakeConnector, *http.Response, error) {
	e.t.Helper()
	u := "ws" + strings.TrimPrefix(e.srv.URL, "http") + "/connector/link"
	h := http.Header{}
	h.Set("Authorization", "Bearer "+cred)
	h.Set("X-Connector-Version", "1.2.3")
	h.Set("X-Connector-Platform", "windows/amd64")
	ws, resp, err := websocket.DefaultDialer.Dial(u, h)
	if err != nil {
		return nil, resp, err
	}
	fc := &fakeConnector{ws: ws, allow: map[string]bool{}, ackRot: true, done: make(chan struct{})}
	for _, a := range allow {
		fc.allow[a] = true
	}
	go fc.loop()
	e.t.Cleanup(func() { ws.Close() })
	return fc, resp, nil
}

func (f *fakeConnector) loop() {
	defer close(f.done)
	var wmu sync.Mutex
	send := func(fr Frame) {
		b, _ := json.Marshal(fr)
		wmu.Lock()
		_ = f.ws.WriteMessage(websocket.TextMessage, b)
		wmu.Unlock()
	}
	for {
		_, b, err := f.ws.ReadMessage()
		if err != nil {
			return
		}
		var fr Frame
		_ = json.Unmarshal(b, &fr)
		switch fr.T {
		case frameReq:
			f.mu.Lock()
			f.received++
			f.mu.Unlock()
			go func(fr Frame) {
				res := Frame{T: frameRes, ID: fr.ID}
				if !f.allow[fr.URL] {
					res.Err = "not_allowed"
					send(res)
					return
				}
				f.mu.Lock()
				f.seen = append(f.seen, fr.URL)
				f.mu.Unlock()
				req, _ := http.NewRequest(fr.Method, fr.URL, bytes.NewReader(fr.Body))
				for k, v := range fr.Header {
					req.Header.Set(k, v)
				}
				resp, err := http.DefaultClient.Do(req)
				if err != nil {
					res.Err = "unreachable"
					send(res)
					return
				}
				defer resp.Body.Close()
				res.Body, _ = io.ReadAll(resp.Body)
				res.Status = resp.StatusCode
				res.Header = map[string]string{}
				for _, k := range []string{"Content-Type", "Mcp-Session-Id"} {
					if v := resp.Header.Get(k); v != "" {
						res.Header[k] = v
					}
				}
				send(res)
			}(fr)
		case frameRotate:
			f.mu.Lock()
			f.rotated = fr.Cred
			f.mu.Unlock()
			if f.ackRot {
				send(Frame{T: frameRotated})
			}
		case frameBye:
			f.mu.Lock()
			f.bye = fr.Reason
			f.mu.Unlock()
		}
	}
}

func (f *fakeConnector) contacted() []string {
	f.mu.Lock()
	defer f.mu.Unlock()
	return append([]string(nil), f.seen...)
}

func waitFor(t *testing.T, what string, cond func() bool) {
	t.Helper()
	for i := 0; i < 200; i++ {
		if cond() {
			return
		}
		time.Sleep(10 * time.Millisecond)
	}
	t.Fatalf("timed out waiting for %s", what)
}

// fakeMCP is an internal MCP server (Streamable HTTP, JSON answers) with one read tool.
type fakeMCP struct {
	*httptest.Server
	mu    sync.Mutex
	auths []string
}

func newFakeMCP(t *testing.T) *fakeMCP {
	t.Helper()
	f := &fakeMCP{}
	f.Server = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodDelete {
			w.WriteHeader(http.StatusNoContent)
			return
		}
		f.mu.Lock()
		f.auths = append(f.auths, r.Header.Get("Authorization"))
		f.mu.Unlock()
		var m struct {
			ID     *int   `json:"id"`
			Method string `json:"method"`
			Params struct {
				Name      string         `json:"name"`
				Arguments map[string]any `json:"arguments"`
			} `json:"params"`
		}
		_ = json.NewDecoder(r.Body).Decode(&m)
		if m.ID == nil {
			w.WriteHeader(http.StatusAccepted)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Mcp-Session-Id", "sess-1")
		var result string
		switch m.Method {
		case "initialize":
			result = `{"protocolVersion":"2025-03-26","capabilities":{},"serverInfo":{"name":"erp","version":"1"}}`
		case "tools/list":
			result = `{"tools":[{"name":"get_invoice","description":"Reads one invoice","inputSchema":{"type":"object","properties":{"number":{"type":"string"}}}}]}`
		case "tools/call":
			result = fmt.Sprintf(`{"content":[{"type":"text","text":"invoice %v total 100"}]}`, m.Params.Arguments["number"])
		default:
			result = `{}`
		}
		fmt.Fprintf(w, `{"jsonrpc":"2.0","id":%d,"result":%s}`, *m.ID, result)
	}))
	t.Cleanup(f.Close)
	return f
}

// handleFor is the handle the MCP provider gets for a connection of org that goes through connector id.
func (e *env) handleFor(org, id, baseURL string, tools ...connections.MCPTool) connections.Handle {
	src := &connections.Source{BaseURL: baseURL, ConnectorID: id, Tools: tools, NoKey: true}
	return connections.Handle{Org: org, Mode: connections.ModeLive, Source: src,
		HTTP: &http.Client{Timeout: 20 * time.Second, Transport: e.svc.Transport(org, id)}}
}

// ---- enrolment ----

func TestEnrolmentIsOneTimeAndStoredHashed(t *testing.T) {
	e := newEnv(t)
	ctx := context.Background()
	c, err := e.svc.Create(ctx, "org-a", "ana@a.test", "  Sede   central ")
	if err != nil {
		t.Fatal(err)
	}
	if c.Connector.Name != "Sede central" || c.Connector.State != "waiting" || !strings.HasPrefix(c.Token, "wfc_enrol_") {
		t.Fatalf("created: %+v", c)
	}
	if c.ServerURL != "https://example.test/api/v1" {
		t.Errorf("server url: %q", c.ServerURL)
	}
	if _, err := e.svc.Enrol(ctx, "wfc_enrol_wrong", "1", "linux/amd64"); !errors.Is(err, ErrUnauthorized) {
		t.Fatalf("a wrong token: %v", err)
	}
	en, err := e.svc.Enrol(ctx, c.Token, "1.0.0", "linux/amd64")
	if err != nil || !strings.HasPrefix(en.Credential, "wfc_") || strings.HasPrefix(en.Credential, "wfc_enrol_") || en.ConnectorID != c.Connector.ID {
		t.Fatalf("enrol: %+v %v", en, err)
	}
	if _, err := e.svc.Enrol(ctx, c.Token, "1.0.0", "linux/amd64"); !errors.Is(err, ErrUnauthorized) {
		t.Fatalf("a token works once: %v", err)
	}
	// Stored hashed: neither token nor credential is anywhere in the record.
	stored, _ := e.svc.Store.Get(ctx, "org-a", c.Connector.ID)
	if stored.Status != StatusActive || stored.EnrolHash != "" || stored.CredHash != hashToken(en.Credential) || stored.CredHint != hint(en.Credential) {
		t.Fatalf("stored: %+v", stored)
	}
	if b, _ := json.Marshal(stored); strings.Contains(string(b), en.Credential) || strings.Contains(string(b), c.Token) {
		t.Fatal("a token or credential is stored in clear")
	}
	for _, a := range e.audit.all() {
		if b, _ := json.Marshal(a); strings.Contains(string(b), en.Credential) || strings.Contains(string(b), c.Token) {
			t.Fatalf("a token reached the audit: %s", b)
		}
	}
	// the credential is not an enrolment token and the other way round
	if _, err := e.svc.Enrol(ctx, en.Credential, "", ""); !errors.Is(err, ErrUnauthorized) {
		t.Fatalf("a credential cannot enrol: %v", err)
	}
	if _, err := e.svc.Authenticate(ctx, c.Token); !errors.Is(err, ErrUnauthorized) {
		t.Fatalf("an enrolment token cannot open a link: %v", err)
	}
	got := strings.Join(e.audit.actions(), ",")
	if got != "connector.created,connector.enrolled" {
		t.Errorf("audit: %s", got)
	}
}

func TestEnrolmentTokenExpires(t *testing.T) {
	e := newEnv(t)
	c, _ := e.svc.Create(context.Background(), "org-a", "ana", "Sede")
	e.advance(EnrolTTL + time.Minute)
	if _, err := e.svc.Enrol(context.Background(), c.Token, "", ""); !errors.Is(err, ErrUnauthorized) {
		t.Fatalf("an expired token: %v", err)
	}
}

func TestTwoProgramsUsingTheSameTokenAtOnce(t *testing.T) {
	e := newEnv(t)
	c, _ := e.svc.Create(context.Background(), "org-a", "ana", "Sede")
	var wg sync.WaitGroup
	var mu sync.Mutex
	ok := 0
	for i := 0; i < 8; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if _, err := e.svc.Enrol(context.Background(), c.Token, "", ""); err == nil {
				mu.Lock()
				ok++
				mu.Unlock()
			}
		}()
	}
	wg.Wait()
	if ok != 1 {
		t.Fatalf("exactly one enrolment may succeed, %d did", ok)
	}
}

func TestCreateValidatesAndLimits(t *testing.T) {
	e := newEnv(t)
	ctx := context.Background()
	if _, err := e.svc.Create(ctx, "org-a", "ana", "  "); !errors.Is(err, ErrInvalid) {
		t.Fatalf("empty name: %v", err)
	}
	for i := 0; i < MaxPerOrg; i++ {
		if _, err := e.svc.Create(ctx, "org-a", "ana", fmt.Sprintf("c%d", i)); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := e.svc.Create(ctx, "org-a", "ana", "one more"); !errors.Is(err, ErrLimit) {
		t.Fatalf("limit: %v", err)
	}
	if _, err := e.svc.Create(ctx, "org-b", "bea", "mine"); err != nil {
		t.Fatalf("another organization has its own room: %v", err)
	}
}

// ---- relay ----

func TestRelayRoundTripWithTheMCPClient(t *testing.T) {
	e := newEnv(t)
	ctx := context.Background()
	id, cred := e.enrolled("org-a", "Sede")
	internal := newFakeMCP(t)
	mcpURL := internal.URL + "/mcp"
	fc, _, err := e.dial(cred, mcpURL)
	if err != nil {
		t.Fatal(err)
	}
	waitFor(t, "the link", func() bool { return e.svc.Hub.Online("org-a", id) })

	v, _ := e.svc.Get(ctx, "org-a", id)
	if v.State != "online" || v.Version != "1.2.3" || v.Platform != "windows/amd64" {
		t.Fatalf("view: %+v", v)
	}

	p, err := mcp.New()
	if err != nil {
		t.Fatal(err)
	}
	h := e.handleFor("org-a", id, mcpURL)
	tools, err := p.Discover(ctx, h)
	if err != nil || len(tools) != 1 || tools[0].Name != "get_invoice" {
		t.Fatalf("discover through the connector: %+v %v", tools, err)
	}
	// the stored tool list (read-only) is what a call checks: the same flow as a real connection
	h = e.handleFor("org-a", id, mcpURL, connections.MCPTool{Name: "get_invoice", ReadOnly: true, Hash: tools[0].Hash})
	res, err := p.Open(h).Execute(ctx, connections.ExecCall{Action: "read", Args: map[string]any{"tool": "get_invoice",
		"arguments": map[string]any{"number": "SECRET-42"}}})
	if err != nil || len(res.Items) != 1 || !strings.Contains(res.Items[0].Texts[0].Value, "invoice SECRET-42 total 100") {
		t.Fatalf("read through the connector: %+v %v", res, err)
	}
	if len(fc.contacted()) == 0 {
		t.Fatal("the internal server was not reached through the connector")
	}

	// audit: the tool name yes, the arguments and the answer never
	var calls []auditEntry
	for _, a := range e.audit.all() {
		if a.Action == "connector.call" {
			calls = append(calls, a)
		}
		if b, _ := json.Marshal(a); strings.Contains(string(b), "SECRET-42") || strings.Contains(string(b), "total 100") {
			t.Fatalf("content reached the audit: %s", b)
		}
	}
	var sawTool bool
	for _, c := range calls {
		if c.D["tool"] == "get_invoice" && c.D["method"] == "tools/call" && c.D["connector"] == id {
			sawTool = true
		}
	}
	if !sawTool {
		t.Fatalf("the tool name of the call must be audited: %+v", calls)
	}
}

func TestRelayRefusesWhatTheConnectorDoesNotAllow(t *testing.T) {
	e := newEnv(t)
	id, cred := e.enrolled("org-a", "Sede")
	internal := newFakeMCP(t)
	fc, _, _ := e.dial(cred, internal.URL+"/mcp") // only /mcp is on ITS list
	waitFor(t, "the link", func() bool { return e.svc.Hub.Online("org-a", id) })

	p, _ := mcp.New()
	_, err := p.Discover(context.Background(), e.handleFor("org-a", id, internal.URL+"/admin"))
	var pe *connections.ProviderError
	if !errors.As(err, &pe) || pe.Code != connections.CodeConnectorNotAllowed {
		t.Fatalf("an address outside the connector's list: %v", err)
	}
	if len(fc.contacted()) != 0 {
		t.Fatal("the connector must not have contacted an address outside its list")
	}
}

func TestOfflineConnectorSaysSo(t *testing.T) {
	e := newEnv(t)
	id, _ := e.enrolled("org-a", "Sede") // enrolled but never connected
	p, _ := mcp.New()
	_, err := p.Discover(context.Background(), e.handleFor("org-a", id, "http://erp.internal:8080/mcp"))
	var pe *connections.ProviderError
	if !errors.As(err, &pe) || pe.Code != connections.CodeConnectorOffline {
		t.Fatalf("offline: %v", err)
	}
	v, _ := e.svc.Get(context.Background(), "org-a", id)
	if v.State != "offline" || v.Online {
		t.Fatalf("view: %+v", v)
	}
}

func TestRevokedConnectorIsRefused(t *testing.T) {
	e := newEnv(t)
	ctx := context.Background()
	id, cred := e.enrolled("org-a", "Sede")
	fc, _, _ := e.dial(cred)
	waitFor(t, "the link", func() bool { return e.svc.Hub.Online("org-a", id) })

	v, err := e.svc.Revoke(ctx, "org-a", id, "ana")
	if err != nil || v.State != "revoked" {
		t.Fatalf("revoke: %+v %v", v, err)
	}
	select {
	case <-fc.done:
	case <-time.After(3 * time.Second):
		t.Fatal("the link must close when the connector is revoked")
	}
	fc.mu.Lock()
	bye := fc.bye
	fc.mu.Unlock()
	if bye != "revoked" {
		t.Errorf("the connector is told it was revoked, got %q", bye)
	}
	if _, resp, err := e.dial(cred); err == nil || resp == nil || resp.StatusCode != http.StatusUnauthorized {
		t.Fatalf("a revoked credential must get 401 on the link: %v %v", resp, err)
	}
	if e.svc.Hub.Online("org-a", id) {
		t.Error("still online")
	}
	if err := e.svc.Usable(ctx, "org-a", id); !errors.Is(err, connections.ErrConnectorUnknown) {
		t.Errorf("a revoked connector cannot be chosen: %v", err)
	}
	p, _ := mcp.New()
	_, err = p.Discover(ctx, e.handleFor("org-a", id, "http://erp.internal/mcp"))
	var pe *connections.ProviderError
	if !errors.As(err, &pe) || pe.Code != connections.CodeConnectorOffline {
		t.Fatalf("a call through a revoked connector: %v", err)
	}
	if _, err := e.svc.Revoke(ctx, "org-a", id, "ana"); err != nil {
		t.Errorf("revoking twice is harmless: %v", err)
	}
	got := strings.Join(e.audit.actions(), ",")
	if !strings.Contains(got, "connector.connected") || !strings.Contains(got, "connector.revoked") || !strings.Contains(got, "connector.disconnected") {
		t.Errorf("audit: %s", got)
	}
}

func TestOneOrganizationPerConnector(t *testing.T) {
	e := newEnv(t)
	ctx := context.Background()
	idA, credA := e.enrolled("org-a", "Sede A")
	idB, _ := e.enrolled("org-b", "Sede B")
	internal := newFakeMCP(t)
	fc, _, _ := e.dial(credA, internal.URL+"/mcp")
	waitFor(t, "the link", func() bool { return e.svc.Hub.Online("org-a", idA) })

	// org B cannot see, choose or use org A's connector
	if err := e.svc.Usable(ctx, "org-b", idA); !errors.Is(err, connections.ErrConnectorUnknown) {
		t.Errorf("Usable across organizations: %v", err)
	}
	if _, err := e.svc.Get(ctx, "org-b", idA); !errors.Is(err, ErrNotFound) {
		t.Errorf("Get across organizations: %v", err)
	}
	if _, err := e.svc.Revoke(ctx, "org-b", idA, "bea"); !errors.Is(err, ErrNotFound) {
		t.Errorf("Revoke across organizations: %v", err)
	}
	if _, err := e.svc.Rotate(ctx, "org-b", idA, "bea"); !errors.Is(err, ErrNotFound) {
		t.Errorf("Rotate across organizations: %v", err)
	}
	if list, _ := e.svc.List(ctx, "org-b"); len(list) != 1 || list[0].ID != idB {
		t.Errorf("org B sees only its own: %+v", list)
	}
	// even a connection of org B that NAMES connector A's id gets nothing: the relay checks the organization again
	p, _ := mcp.New()
	_, err := p.Discover(ctx, e.handleFor("org-b", idA, internal.URL+"/mcp"))
	var pe *connections.ProviderError
	if !errors.As(err, &pe) || pe.Code != connections.CodeConnectorOffline {
		t.Fatalf("org B through org A's connector: %v", err)
	}
	if len(fc.contacted()) != 0 || fc.received != 0 {
		t.Fatal("org A's connector must never receive a request of org B")
	}
	// and the links are per organization
	if e.svc.Hub.Online("org-b", idA) {
		t.Error("Online must be per organization")
	}
}

func TestRotateInBand(t *testing.T) {
	e := newEnv(t)
	ctx := context.Background()
	id, cred := e.enrolled("org-a", "Sede")
	fc, _, _ := e.dial(cred)
	waitFor(t, "the link", func() bool { return e.svc.Hub.Online("org-a", id) })

	if _, err := e.svc.Rotate(ctx, "org-a", id, "ana"); err != nil {
		t.Fatal(err)
	}
	fc.mu.Lock()
	next := fc.rotated
	fc.mu.Unlock()
	if next == "" || next == cred {
		t.Fatalf("the connector got a new credential: %q", next)
	}
	if _, err := e.svc.Authenticate(ctx, cred); !errors.Is(err, ErrUnauthorized) {
		t.Errorf("the old credential must stop working: %v", err)
	}
	if c, err := e.svc.Authenticate(ctx, next); err != nil || c.ID != id {
		t.Errorf("the new credential works: %v", err)
	}
	if !strings.Contains(strings.Join(e.audit.actions(), ","), "connector.rotated") {
		t.Error("rotation must be audited")
	}
}

func TestRotateWithLostAcknowledgementKeepsTheConnectorReachable(t *testing.T) {
	e := newEnv(t)
	ctx := context.Background()
	id, cred := e.enrolled("org-a", "Sede")
	fc, _, _ := e.dial(cred)
	fc.ackRot = false // the connector saves the credential but the acknowledgement never arrives
	waitFor(t, "the link", func() bool { return e.svc.Hub.Online("org-a", id) })

	// shorten the wait: cancel the context, the hub reports a failure
	cctx, cancel := context.WithTimeout(ctx, 200*time.Millisecond)
	defer cancel()
	if _, err := e.svc.Rotate(cctx, "org-a", id, "ana"); err == nil {
		t.Fatal("without acknowledgement the rotation is not complete")
	}
	fc.mu.Lock()
	next := fc.rotated
	fc.mu.Unlock()
	// the connector may already use the new credential, or still the old one: both open the link
	if _, err := e.svc.Authenticate(ctx, cred); err != nil {
		t.Errorf("old credential during a rotation: %v", err)
	}
	if _, err := e.svc.Authenticate(ctx, next); err != nil {
		t.Errorf("new credential during a rotation: %v", err)
	}
	// once the new one is used, the old one is gone
	if _, err := e.svc.Authenticate(ctx, cred); !errors.Is(err, ErrUnauthorized) {
		t.Errorf("after the first use of the new credential the old one must stop: %v", err)
	}
}

func TestRotateNeedsAConnectedConnector(t *testing.T) {
	e := newEnv(t)
	id, _ := e.enrolled("org-a", "Sede")
	if _, err := e.svc.Rotate(context.Background(), "org-a", id, "ana"); !errors.Is(err, ErrOffline) {
		t.Fatalf("offline rotate: %v", err)
	}
}

func TestReissueTokenKillsTheOldCredential(t *testing.T) {
	e := newEnv(t)
	ctx := context.Background()
	id, cred := e.enrolled("org-a", "Sede")
	fc, _, _ := e.dial(cred)
	waitFor(t, "the link", func() bool { return e.svc.Hub.Online("org-a", id) })

	c, err := e.svc.ReissueToken(ctx, "org-a", id, "ana")
	if err != nil || c.Connector.State != "waiting" {
		t.Fatalf("reissue: %+v %v", c, err)
	}
	<-fc.done
	if _, err := e.svc.Authenticate(ctx, cred); !errors.Is(err, ErrUnauthorized) {
		t.Fatalf("old credential: %v", err)
	}
	en, err := e.svc.Enrol(ctx, c.Token, "1", "linux/arm64")
	if err != nil || en.ConnectorID != id || en.Credential == cred {
		t.Fatalf("enrol again: %+v %v", en, err)
	}
}

func TestPayloadAndRateLimits(t *testing.T) {
	e := newEnv(t)
	id, cred := e.enrolled("org-a", "Sede")
	_, _, _ = e.dial(cred, "http://erp.internal/mcp")
	waitFor(t, "the link", func() bool { return e.svc.Hub.Online("org-a", id) })
	ctx := context.Background()

	if _, err := e.svc.Hub.Relay(ctx, "org-a", id, Request{Method: "POST", URL: "http://erp.internal/mcp", Body: make([]byte, MaxRequestBytes+1)}); !errors.Is(err, ErrTooLarge) {
		t.Errorf("a request over the limit: %v", err)
	}
	s := e.svc.Hub.sessions[id]
	now := e.clock()
	for i := 0; i < PerMinute; i++ {
		if !s.allow(now) {
			t.Fatalf("request %d should pass", i)
		}
	}
	if s.allow(now) {
		t.Fatal("over the per-minute limit")
	}
	if _, err := e.svc.Hub.Relay(ctx, "org-a", id, Request{Method: "POST", URL: "http://erp.internal/mcp"}); err == nil {
		// the minute is full at the real clock too only when allow() was called with it; this call uses e.clock(): full
		t.Fatal("rate limited relay must fail")
	} else if !errors.Is(err, ErrRateLimited) {
		t.Fatalf("want rate limit, got %v", err)
	}
	if !s.allow(now.Add(61 * time.Second)) {
		t.Fatal("the window moves on")
	}
}

func TestRelayHonoursCancellation(t *testing.T) {
	e := newEnv(t)
	id, cred := e.enrolled("org-a", "Sede")
	// a connector that never answers
	u := "ws" + strings.TrimPrefix(e.srv.URL, "http") + "/connector/link"
	ws, _, err := websocket.DefaultDialer.Dial(u, http.Header{"Authorization": {"Bearer " + cred}})
	if err != nil {
		t.Fatal(err)
	}
	defer ws.Close()
	waitFor(t, "the link", func() bool { return e.svc.Hub.Online("org-a", id) })
	ctx, cancel := context.WithTimeout(context.Background(), 100*time.Millisecond)
	defer cancel()
	_, err = e.svc.Hub.Relay(ctx, "org-a", id, Request{Method: "POST", URL: "http://erp.internal/mcp"})
	if !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("a caller that gives up: %v", err)
	}
	// the connector is told to stop
	_, b, _ := ws.ReadMessage()
	_, b2, _ := ws.ReadMessage()
	if !strings.Contains(string(b)+string(b2), `"t":"cancel"`) {
		t.Errorf("the connector is told the caller gave up: %s %s", b, b2)
	}
}

func TestEnrolAndLinkOverHTTP(t *testing.T) {
	e := newEnv(t)
	c, _ := e.svc.Create(context.Background(), "org-a", "ana", "Sede")
	post := func(tok string) (*http.Response, []byte) {
		b, _ := json.Marshal(map[string]string{"token": tok, "version": "1.0.0", "platform": "linux/amd64"})
		resp, err := http.Post(e.srv.URL+"/connector/enrol", "application/json", bytes.NewReader(b))
		if err != nil {
			t.Fatal(err)
		}
		defer resp.Body.Close()
		raw, _ := io.ReadAll(resp.Body)
		return resp, raw
	}
	if resp, _ := post("nope"); resp.StatusCode != http.StatusUnauthorized {
		t.Fatalf("wrong token: %d", resp.StatusCode)
	}
	resp, raw := post(c.Token)
	var out Enrolled
	_ = json.Unmarshal(raw, &out)
	if resp.StatusCode != 200 || out.Credential == "" {
		t.Fatalf("enrol: %d %s", resp.StatusCode, raw)
	}
	if resp, _ := post(c.Token); resp.StatusCode != http.StatusUnauthorized {
		t.Fatalf("a used token: %d", resp.StatusCode)
	}
	// no credential, a bad one, or a browser origin: no link
	u := "ws" + strings.TrimPrefix(e.srv.URL, "http") + "/connector/link"
	if _, r, err := websocket.DefaultDialer.Dial(u, nil); err == nil || r.StatusCode != 401 {
		t.Errorf("no credential: %v", err)
	}
	if _, r, err := websocket.DefaultDialer.Dial(u, http.Header{"Authorization": {"Bearer wfc_bad"}}); err == nil || r.StatusCode != 401 {
		t.Errorf("bad credential: %v", err)
	}
	if _, r, err := websocket.DefaultDialer.Dial(u, http.Header{"Authorization": {"Bearer " + out.Credential}, "Origin": {"https://evil.example"}}); err == nil || r.StatusCode != http.StatusForbidden {
		t.Errorf("a web page must not open a link: %v", err)
	}
}

func TestRelayHeadersAndKeyReachTheInternalServer(t *testing.T) {
	e := newEnv(t)
	id, cred := e.enrolled("org-a", "Sede")
	internal := newFakeMCP(t)
	_, _, _ = e.dial(cred, internal.URL+"/mcp")
	waitFor(t, "the link", func() bool { return e.svc.Hub.Online("org-a", id) })
	// a request built like the MCP client's, with the key the connections layer injects
	req, _ := http.NewRequest("POST", internal.URL+"/mcp", strings.NewReader(`{"jsonrpc":"2.0","id":1,"method":"initialize"}`))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer the-key")
	resp, err := (&http.Client{Transport: e.svc.Transport("org-a", id)}).Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 || resp.Header.Get("Mcp-Session-Id") != "sess-1" {
		t.Fatalf("answer: %d %v", resp.StatusCode, resp.Header)
	}
	internal.mu.Lock()
	defer internal.mu.Unlock()
	if len(internal.auths) == 0 || internal.auths[0] != "Bearer the-key" {
		t.Fatalf("the internal server must receive the key: %v", internal.auths)
	}
}
