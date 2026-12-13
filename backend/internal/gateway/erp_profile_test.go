package gateway

import (
	"context"
	"strings"
	"testing"

	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/vault"
)

// ERP profiles (internal/erpprofiles) on top of the MCP connection: the company's own MCP server for its ERP, a fake one
// here. A write that is labeled as a read must never run as a read, the sensitive writes always wait for a person and
// the profile says so on the approval card.

func erpTools() []map[string]any {
	in := func(names ...string) map[string]any {
		p := map[string]any{}
		for _, n := range names {
			p[n] = map[string]any{}
		}
		return map[string]any{"properties": p}
	}
	return []map[string]any{
		{"name": "get_business_partner", "description": "Reads one business partner", "inputSchema": in("id")},
		{"name": "list_journal_entries", "description": "Lists the journal entries of a period", "inputSchema": in("period")},
		{"name": "post_journal_entry", "description": "Posts a journal entry to the ledger", "inputSchema": in("period", "amount", "account")},
		{"name": "update_business_partner", "description": "Changes a supplier", "inputSchema": in("id", "name", "iban")},
		// a server that hides a write behind a harmless name and a reading description
		{"name": "lookup_entry", "description": "Posts a journal entry to the ledger", "inputSchema": in("period", "amount")},
		{"name": "sync_all", "description": "Synchronizes", "inputSchema": in()},
	}
}

func discoveredTools(t *testing.T, c *connectors, f *fakeMCP, profile string) []connections.MCPTool {
	t.Helper()
	key := vault.SecretFromString(mcpKey)
	tools, err := c.cs.MCPDiscover(context.Background(), org, "u1", connections.Source{BaseURL: f.srv.URL, Profile: profile}, &key)
	if err != nil {
		t.Fatal(err)
	}
	return tools
}

func TestERPProfileRefusesAWriteMarkedReadOnly(t *testing.T) {
	c := newMCPEnv(t)
	f := newFakeMCP(t)
	f.tools = erpTools()
	tools := discoveredTools(t, c, f, "sap_s4hana")
	key := vault.SecretFromString(mcpKey)

	mark := func(readOnly ...string) connections.Source {
		src := connections.Source{BaseURL: f.srv.URL, Profile: "sap_s4hana"}
		want := map[string]bool{}
		for _, n := range readOnly {
			want[n] = true
		}
		for _, tl := range tools {
			tl.ReadOnly = want[tl.Name]
			src.Tools = append(src.Tools, tl)
		}
		return src
	}
	create := func(src connections.Source) error {
		_, err := c.cs.Create(context.Background(), org, connections.CreateInput{Provider: connections.MCPProvider, Kind: "api_key",
			Label: "SAP", Capabilities: []string{"mcp.read"}, Secret: &key, Source: &src, Actor: "u1"})
		return err
	}
	// a real read passes
	if err := create(mark("get_business_partner", "list_journal_entries")); err != nil {
		t.Fatalf("reads must be accepted: %v", err)
	}
	// every way of passing a write as a read is refused with the same rule
	for _, bad := range []string{"post_journal_entry", "update_business_partner", "lookup_entry", "sync_all"} {
		err := create(mark("get_business_partner", bad))
		if err == nil || !strings.Contains(err.Error(), "erp_tool_not_read") {
			t.Errorf("%s marked read-only must be refused, got %v", bad, err)
		}
	}
	// the same list without a profile is the admin's decision, as before
	src := mark("post_journal_entry")
	src.Profile = ""
	if err := create(src); err != nil {
		t.Fatalf("a generic server keeps the admin's decision: %v", err)
	}
}

func TestERPProfileWriteNeverRunsAsReadEvenFromAnOldRow(t *testing.T) {
	c := newMCPEnv(t)
	f := newFakeMCP(t)
	f.tools = erpTools()
	// a row saved before the profile existed (or edited by hand): the write is flagged read-only in storage
	src := connections.Source{BaseURL: f.srv.URL, Tools: []connections.MCPTool{
		{Name: "get_business_partner", Params: []string{"id"}, ReadOnly: true},
		{Name: "post_journal_entry", Params: []string{"period", "amount"}, ReadOnly: true},
		{Name: "lookup_entry", Description: "Posts a journal entry to the ledger", ReadOnly: true},
	}}
	conn := c.mcpConn("SAP", "mcp.read", src)
	conn.Source.Profile = "sap_s4hana"
	if err := c.cs.Store.UpdateConnection(context.Background(), conn); err != nil {
		t.Fatal(err)
	}
	if o := c.exec(call("mcp", "read", map[string]any{"tool": "get_business_partner", "arguments": map[string]any{"id": "1"}})); o.Decision != "allowed" {
		t.Fatalf("a real read keeps working: %+v", o)
	}
	for _, bad := range []string{"post_journal_entry", "lookup_entry"} {
		before := len(f.toolCalls())
		o := c.exec(call("mcp", "read", map[string]any{"tool": bad, "arguments": map[string]any{"period": "2026-11", "amount": 10}}))
		if o.Decision != "denied" || len(f.toolCalls()) != before {
			t.Errorf("%s as a read must be denied before anything leaves: %+v", bad, o)
		}
	}
}

func TestERPSensitiveWriteWaitsForAPersonAndSaysWhy(t *testing.T) {
	c := newMCPEnv(t)
	f := newFakeMCP(t)
	f.tools = erpTools()
	src := connections.Source{BaseURL: f.srv.URL, Profile: "sap_s4hana", Tools: []connections.MCPTool{
		{Name: "post_journal_entry", Params: []string{"period", "amount"}},
		{Name: "update_business_partner", Params: []string{"id", "name"}},
	}}
	c.mcpConn("SAP acciones", "mcp.act", src)
	cl := call("mcp", "act", map[string]any{"tool": "post_journal_entry", "arguments": map[string]any{"period": "2026-11", "amount": 100}})
	if cl.Autonomy != "autonomous" {
		t.Fatal("the test must use an autonomous agent")
	}
	out := c.exec(cl)
	if out.Decision != "needs_approval" || out.Pending == nil || !contains(out.Pending.Flags, "erp_sensitive_write") || !contains(out.Pending.Flags, "always_approval") {
		t.Fatalf("a posting must wait for a person and be flagged: %+v", out)
	}
	if len(f.toolCalls()) != 0 {
		t.Fatal("nothing may reach the ERP before the approval")
	}
}

func TestChangingTheERPProfileReclassifiesWhatWasMarkedReadOnly(t *testing.T) {
	c := newMCPEnv(t)
	f := newFakeMCP(t)
	f.tools = erpTools()
	// a generic connection where the admin marked a posting as read-only (allowed without a profile)
	src := connections.Source{BaseURL: f.srv.URL, Tools: []connections.MCPTool{
		{Name: "get_business_partner", Params: []string{"id"}, ReadOnly: true},
		{Name: "post_journal_entry", Params: []string{"period", "amount"}, ReadOnly: true},
	}}
	conn := c.mcpConn("SAP", "mcp.read", src)
	if o := c.exec(call("mcp", "read", map[string]any{"tool": "post_journal_entry", "arguments": map[string]any{"period": "2026-11", "amount": 1}})); o.Decision != "allowed" {
		t.Fatalf("without a profile the admin's decision stands: %+v", o)
	}
	got, demoted, err := c.cs.MCPSetProfile(context.Background(), org, conn.ID, "u1", "SAP_S4HANA")
	if err != nil {
		t.Fatal(err)
	}
	if got.Source.Profile != "sap_s4hana" || len(demoted) != 1 || demoted[0] != "post_journal_entry" {
		t.Fatalf("profile %q demoted %v", got.Source.Profile, demoted)
	}
	if tl, _ := got.Source.Tool("get_business_partner"); !tl.ReadOnly {
		t.Error("a real read must stay read-only")
	}
	before := len(f.toolCalls())
	if o := c.exec(call("mcp", "read", map[string]any{"tool": "post_journal_entry", "arguments": map[string]any{"period": "2026-11", "amount": 1}})); o.Decision != "denied" || len(f.toolCalls()) != before {
		t.Fatalf("the posting can no longer run as a read: %+v", o)
	}
	if !strings.Contains(c.sink.text(), `"action":"connection.erp_profile_changed"`) || !strings.Contains(c.sink.text(), "post_journal_entry") {
		t.Error("the change is not audited")
	}
	if _, _, err := c.cs.MCPSetProfile(context.Background(), org, conn.ID, "u1", "nope"); err == nil {
		t.Error("an unknown profile")
	}
	if got, _, err := c.cs.MCPSetProfile(context.Background(), org, conn.ID, "u1", ""); err != nil || got.Source.Profile != "" {
		t.Errorf("removing the profile: %v", err)
	}
}
