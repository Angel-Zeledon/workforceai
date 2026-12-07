package gateway

import (
	"context"
	"errors"
	"net/http"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/connections/customapi"
	"aiworkforce/backend/internal/vault"
)

// An MCP server inside the company's network, reached through a connector (internal/connectors): the whole gateway
// (grants, read-only marks, approvals, redaction) works exactly as for a direct server, the network guard still refuses
// private addresses for direct connections, and a connector of another organization cannot be chosen.

type rtFunc func(*http.Request) (*http.Response, error)

func (f rtFunc) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

// fakeRelay stands for the connectors service: it knows which connector belongs to which organization and carries the
// requests (here straight to the test server, as the connector program would inside the network).
type fakeRelay struct {
	mu    sync.Mutex
	owner map[string]string // connector id -> organization
	used  []string          // "org/connector" of every relayed request
}

func (f *fakeRelay) Usable(_ context.Context, o, id string) error {
	if f.owner[id] != o {
		return connections.ErrConnectorUnknown
	}
	return nil
}

func (f *fakeRelay) Transport(o, id string) http.RoundTripper {
	return rtFunc(func(r *http.Request) (*http.Response, error) {
		f.mu.Lock()
		f.used = append(f.used, o+"/"+id)
		f.mu.Unlock()
		if f.owner[id] != o {
			return nil, &connections.ProviderError{Code: connections.CodeConnectorOffline}
		}
		return http.DefaultTransport.RoundTrip(r)
	})
}

func TestMCPThroughAConnectorKeepsEveryGatewayRule(t *testing.T) {
	c := newMCPEnv(t)
	f := newFakeMCP(t)
	relay := &fakeRelay{owner: map[string]string{"cn_a": org, "cn_other": "another-org"}}
	c.cs.Connectors = relay
	// The production guard refuses loopback and private addresses for DIRECT connections.
	c.cs.SourceTransport = customapi.Transport(false)

	src := mcpSource(f.srv.URL)
	src.ConnectorID = "cn_a"
	c.mcpConn("ERP interno", "mcp.read", src)
	out := c.exec(call("mcp", "read", map[string]any{"tool": "search_contacts", "arguments": map[string]any{"query": "ana"}}))
	readsAreUntrustedData(t, out, true)
	joined := strings.Join(out.Blocks, "\n")
	if strings.Contains(joined, leakedKey) || !strings.Contains(joined, "[REDACTED") {
		t.Fatalf("a secret in a result must be redacted also through a connector: %s", joined)
	}
	if len(relay.used) == 0 || relay.used[0] != org+"/cn_a" {
		t.Fatalf("the call must go through the connector of the organization: %v", relay.used)
	}
	if f.auth[0] != "Bearer "+mcpKey {
		t.Fatalf("the key is injected by the transport: %q", f.auth[0])
	}
	if strings.Contains(joined, mcpKey) || strings.Contains(c.sink.text(), mcpKey) || strings.Contains(c.logs.String(), mcpKey) {
		t.Fatal("the connection key reached the agent, the audit or the logs")
	}
	// tools outside the admin's list are refused before anything leaves, as ever
	n := len(f.toolCalls())
	if o := c.exec(call("mcp", "read", map[string]any{"tool": "create_deal"})); o.Decision != "denied" {
		t.Fatalf("an action through the read door: %+v", o)
	}
	if len(f.toolCalls()) != n {
		t.Fatal("a refused tool reached the server")
	}

	// the SAME address as a direct connection is still refused by the guard
	direct := newMCPEnv(t)
	direct.cs.SourceTransport = customapi.Transport(false)
	direct.cs.Connectors = relay
	direct.mcpConn("Directo", "mcp.read", mcpSource(f.srv.URL))
	before := len(f.method)
	if o := direct.exec(call("mcp", "read", map[string]any{"tool": "search_contacts"})); o.Status == "succeeded" || len(f.method) != before {
		t.Fatalf("the network guard must still apply to direct connections: %+v", o)
	}
}

func TestMCPActionThroughAConnectorStillNeedsAHuman(t *testing.T) {
	c := newMCPEnv(t)
	f := newFakeMCP(t)
	c.cs.Connectors = &fakeRelay{owner: map[string]string{"cn_a": org}}
	src := mcpSource(f.srv.URL)
	src.ConnectorID = "cn_a"
	c.mcpConn("ERP acciones", "mcp.act", src)
	cl := call("mcp", "act", map[string]any{"tool": "create_deal", "arguments": map[string]any{"name": "Acme", "amount": 1}})
	out := c.exec(cl)
	if out.Decision != "needs_approval" || out.Pending == nil || len(f.toolCalls()) != 0 {
		t.Fatalf("an action must wait for a person: %+v", out)
	}
	cl.ApprovedArgsHash, cl.ApprovalID = out.Pending.ArgsHash, "ap-1"
	if sched := c.exec(cl); sched.Status != "scheduled" {
		t.Fatalf("approved action is held first: %+v", sched)
	}
	c.clk.Add(2 * time.Minute)
	if n := c.g.ProcessDue(context.Background()); n != 1 {
		t.Fatalf("hold processed %d", n)
	}
	if calls := f.toolCalls(); len(calls) != 1 || calls[0]["name"] != "create_deal" {
		t.Fatalf("server calls %+v", calls)
	}
}

func TestMCPCannotUseAnotherOrganizationsConnector(t *testing.T) {
	c := newMCPEnv(t)
	f := newFakeMCP(t)
	relay := &fakeRelay{owner: map[string]string{"cn_other": "another-org"}}
	c.cs.Connectors = relay
	src := mcpSource(f.srv.URL)
	src.ConnectorID = "cn_other"
	sec := vault.SecretFromString(mcpKey)
	_, err := c.cs.Create(context.Background(), org, connections.CreateInput{Provider: connections.MCPProvider, Kind: "api_key",
		Label: "robada", Capabilities: []string{"mcp.read"}, Secret: &sec, Source: &src, Actor: "u1"})
	if !errors.Is(err, connections.ErrInvalid) || !strings.Contains(err.Error(), "connector_unknown") {
		t.Fatalf("a connection cannot name another organization's connector: %v", err)
	}
	key := vault.SecretFromString(mcpKey)
	if _, err := c.cs.MCPDiscover(context.Background(), org, "u1", connections.Source{BaseURL: f.srv.URL, ConnectorID: "cn_other"}, &key); !errors.Is(err, connections.ErrInvalid) {
		t.Fatalf("discovery through another organization's connector: %v", err)
	}
	if len(relay.used) != 0 || len(f.method) != 0 {
		t.Fatal("nothing may travel")
	}
}

func TestMCPOAuthLoginIsNotOfferedThroughAConnector(t *testing.T) {
	c := newMCPEnv(t)
	f := newFakeMCP(t)
	c.cs.Connectors = &fakeRelay{owner: map[string]string{"cn_a": org}}
	src := mcpSource(f.srv.URL)
	src.ConnectorID = "cn_a"
	src.Auth = connections.SourceAuth{Style: connections.AuthOAuth}
	_, err := c.cs.Create(context.Background(), org, connections.CreateInput{Provider: connections.MCPProvider, Kind: "oauth2",
		Label: "login", Capabilities: []string{"mcp.read"}, Source: &src, Actor: "u1"})
	if !errors.Is(err, connections.ErrInvalid) || !strings.Contains(err.Error(), "connector_oauth_unsupported") {
		t.Fatalf("an OAuth login through a connector must be refused clearly: %v", err)
	}
}

func TestMCPWithoutConnectorsServiceAnswersOffline(t *testing.T) {
	c := newMCPEnv(t)
	f := newFakeMCP(t)
	relay := &fakeRelay{owner: map[string]string{"cn_a": org}}
	c.cs.Connectors = relay
	src := mcpSource(f.srv.URL)
	src.ConnectorID = "cn_a"
	c.mcpConn("ERP", "mcp.read", src)
	c.cs.Connectors = nil // the installation lost its connectors: fail closed, never fall back to a direct call
	out := c.exec(call("mcp", "read", map[string]any{"tool": "search_contacts"}))
	if out.Status == "succeeded" || len(f.method) != 0 {
		t.Fatalf("no connector service: the call must fail and nothing may be sent: %+v", out)
	}
}
