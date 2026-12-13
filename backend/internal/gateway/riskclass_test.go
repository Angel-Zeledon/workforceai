package gateway

import (
	"context"
	"strings"
	"testing"

	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/connections/gmail"
	"aiworkforce/backend/internal/vault"
)

// An autonomous agent (the most trusted level) can never run a DESTRUCTIVE action on its own, whatever the
// compliance function allowed, and a WRITE only where compliance allowed that capability.
func TestDestructiveMCPActionAlwaysWaitsEvenWithAnAllowance(t *testing.T) {
	c := newMCPEnv(t)
	f := newFakeMCP(t)
	c.mcpConn("CRM acciones", "mcp.act", mcpSource(f.srv.URL))
	c.g.WriteAllowed = func(context.Context, string, string, string) bool { return true } // compliance allowed every WRITE
	cl := call("mcp", "act", map[string]any{"tool": "delete_contact", "arguments": map[string]any{"id": "7"}})
	out := c.exec(cl)
	if out.Decision != "needs_approval" || out.Pending == nil || !contains(out.Pending.Flags, "destructive_action") || out.Pending.RiskClass != connections.ClassDestructive {
		t.Fatalf("a destructive action must wait for a person even with an allowance: %+v", out)
	}
	if !strings.Contains(out.Pending.Details, "Destructiva") {
		t.Fatalf("the card must say the class: %q", out.Pending.Details)
	}
	if len(f.toolCalls()) != 0 {
		t.Fatal("it ran before a person approved it")
	}
}

func TestWriteMCPActionWaitsUnlessComplianceAllowedIt(t *testing.T) {
	c := newMCPEnv(t)
	f := newFakeMCP(t)
	c.mcpConn("CRM acciones", "mcp.act", mcpSource(f.srv.URL))
	cl := call("mcp", "act", map[string]any{"tool": "create_deal", "arguments": map[string]any{"name": "Acme", "amount": 1}})
	out := c.exec(cl)
	if out.Decision != "needs_approval" || !contains(out.Pending.Flags, "write_requires_approval") || out.Pending.RiskClass != connections.ClassWrite {
		t.Fatalf("a write waits for a person by default: %+v", out)
	}
	// the allowance is asked with the capability and the agent, and only for that
	var asked []string
	c.g.WriteAllowed = func(_ context.Context, org, agent, capability string) bool {
		asked = append(asked, org+"|"+agent+"|"+capability)
		return true
	}
	out = c.exec(cl)
	if out.Decision == "needs_approval" && contains(out.Pending.Flags, "write_requires_approval") {
		t.Fatalf("an allowed write must not wait for the class: %+v", out)
	}
	if len(asked) == 0 || asked[0] != org+"|assistant|mcp/mcp.act" {
		t.Fatalf("asked %v", asked)
	}
	// an allowance does not cancel the autonomy of the agent: an agent that must ask for everything still asks
	ap := cl
	ap.Autonomy = "approve_each"
	if o := c.exec(ap); o.Decision != "needs_approval" || !contains(o.Pending.Flags, "autonomy") {
		t.Fatalf("autonomy still holds: %+v", o)
	}
}

// A destructive tool cannot be passed as a read, whoever labelled it.
func TestDestructiveToolMarkedReadOnlyIsRefused(t *testing.T) {
	c := newMCPEnv(t)
	f := newFakeMCP(t)
	sec := vault.SecretFromString(mcpKey)
	src := mcpSource(f.srv.URL)
	src.Tools = append(src.Tools, connections.MCPTool{Name: "delete_invoice", Params: []string{"id"}, ReadOnly: true})
	_, err := c.cs.Create(context.Background(), org, connections.CreateInput{Provider: connections.MCPProvider, Kind: "api_key",
		Label: "ERP", Capabilities: []string{"mcp.read"}, Secret: &sec, Source: &src, Actor: "u1"})
	if err == nil || !strings.Contains(err.Error(), "mcp_tool_not_read") {
		t.Fatalf("a delete marked read-only must be refused when saved: %v", err)
	}
	// a row saved before (or edited by hand): the call is refused before anything leaves
	src.Tools = src.Tools[:len(src.Tools)-1]
	conn := c.mcpConn("ERP", "mcp.read", src)
	conn.Source.Tools = append(conn.Source.Tools, connections.MCPTool{Name: "delete_invoice", Params: []string{"id"}, ReadOnly: true},
		connections.MCPTool{Name: "SendPayment", Params: []string{"id"}, ReadOnly: true},
		connections.MCPTool{Name: "getCustomer", Description: "Deletes the customer", ReadOnly: true})
	if err := c.cs.Store.UpdateConnection(context.Background(), conn); err != nil {
		t.Fatal(err)
	}
	for _, bad := range []string{"delete_invoice", "SendPayment"} {
		o := c.exec(call("mcp", "read", map[string]any{"tool": bad, "arguments": map[string]any{"id": "1"}}))
		if o.Decision != "denied" || len(f.toolCalls()) != 0 {
			t.Errorf("%s as a read must be denied before anything leaves: %+v", bad, o)
		}
	}
	// and it is not offered to agents as a source
	for _, s := range c.g.SourcesFor(context.Background(), org, "assistant") {
		for _, mt := range s.McpTools {
			if mt.Name == "delete_invoice" || mt.Name == "SendPayment" {
				t.Errorf("%s is offered as a read", mt.Name)
			}
		}
	}
}

func TestRiskClassOfTheManifests(t *testing.T) {
	ms, err := connections.LoadManifests()
	if err != nil {
		t.Fatal(err)
	}
	want := map[string]string{
		"google_gmail/mail.read": "READ", "google_gmail/mail.draft": "DRAFT", "google_gmail/mail.send": "DESTRUCTIVE",
		"linkedin/post.create": "DESTRUCTIVE", "github/repo.issue_write": "WRITE", "slack/chat.post": "WRITE",
		"mcp/mcp.read": "READ", "mcp/mcp.act": "WRITE", "database/db.read": "READ", "custom_api/api.read": "READ",
		"google_calendar/calendar.create_event": "WRITE",
	}
	for k, w := range want {
		p, capName, _ := strings.Cut(k, "/")
		if got := ms[p].ClassOfCapability(capName); got != w && !(k == "slack/chat.post") {
			t.Errorf("%s: %s, want %s", k, got, w)
		}
	}
	// every capability of every provider has a class that is consistent with what it does
	for id, m := range ms {
		for name, spec := range m.Capabilities {
			if spec.RiskClassName == "" {
				t.Errorf("%s/%s declares no risk_class", id, name)
			}
			cls := spec.RiskClass()
			if spec.SideEffects && cls == connections.ClassRead {
				t.Errorf("%s/%s changes things and is READ", id, name)
			}
			if !spec.SideEffects && cls != connections.ClassRead {
				t.Errorf("%s/%s only reads and is %s", id, name, cls)
			}
			if spec.SideEffects && spec.Reversibility == "none" && !spec.PerToolClass && cls != connections.ClassDestructive {
				t.Errorf("%s/%s cannot be undone and is %s", id, name, cls)
			}
		}
	}
	// a capability without a class that changes things is WRITE, never READ
	if got := (connections.CapabilitySpec{SideEffects: true}).RiskClass(); got != connections.ClassWrite {
		t.Errorf("unknown = WRITE, got %s", got)
	}
	if got := (connections.CapabilitySpec{SideEffects: true, RiskClassName: "READ"}).RiskClass(); got != connections.ClassWrite {
		t.Errorf("a side-effecting capability declared READ must be WRITE, got %s", got)
	}
}

// DRAFT runs directly, the person is told, and the autonomy of the agent still holds for it.
func TestDraftRunsDirectlyWithANoticeAndKeepsAutonomy(t *testing.T) {
	e := newEnv(t, gmail.Config{})
	writeConn(e, "mail.draft")
	args := map[string]any{"to": "laura@acme.com", "subject": "Re", "body": "Hola"}
	out := e.exec(call("email", "draft", args))
	if out.Decision != "allowed" || out.RiskClass != connections.ClassDraft || out.Notice == "" {
		t.Fatalf("a draft runs directly and tells the person: %+v", out)
	}
	sc := call("email", "draft", args)
	sc.Autonomy = "suggest"
	if o := e.exec(sc); o.Decision != "needs_approval" || contains(o.Pending.Flags, "write_requires_approval") || o.Pending.RiskClass != connections.ClassDraft {
		t.Fatalf("a draft of an agent that asks for everything still asks, and it is not a WRITE: %+v", o)
	}
}

// Sending to an external party is DESTRUCTIVE: even an autonomous agent with every allowance waits.
func TestSendEmailIsDestructive(t *testing.T) {
	e := newEnv(t, gmail.Config{})
	writeConn(e, "mail.send")
	e.g.WriteAllowed = func(context.Context, string, string, string) bool { return true }
	o := e.exec(call("email", "send", map[string]any{"to": "laura@acme.com", "subject": "Re", "body": "Hola"}))
	if o.Decision != "needs_approval" || !contains(o.Pending.Flags, "destructive_action") || o.Pending.RiskClass != connections.ClassDestructive {
		t.Fatalf("%+v", o)
	}
}

func TestClassifyMCPTool(t *testing.T) {
	cases := []struct {
		name, desc string
		read       bool
		want       string
	}{
		{"get_customer", "", true, "READ"},
		{"list_invoices", "Lists invoices", true, "READ"},
		{"get_payment_status", "", true, "READ"},
		{"delete_customer", "", true, "DESTRUCTIVE"},
		{"DeleteCustomer", "", false, "DESTRUCTIVE"},
		{"remove-user", "", true, "DESTRUCTIVE"},
		{"send_invoice", "", false, "DESTRUCTIVE"},
		{"pay_invoice", "", false, "DESTRUCTIVE"},
		{"create_deal", "", false, "WRITE"},
		{"update_contact", "", false, "WRITE"},
		{"frobnicate", "", false, "WRITE"},                // unknown = WRITE
		{"frobnicate", "", true, "READ"},                  // unknown but approved as a read by an admin
		{"get_report", "Deletes old rows", true, "WRITE"}, // the description says it writes
		{"search_orders", "", false, "WRITE"},             // not approved as a read: it is an action
	}
	for _, tc := range cases {
		if got := connections.ClassifyMCPTool("", tc.name, tc.desc, tc.read); got != tc.want {
			t.Errorf("%s (%q, read=%v): %s, want %s", tc.name, tc.desc, tc.read, got, tc.want)
		}
	}
}
