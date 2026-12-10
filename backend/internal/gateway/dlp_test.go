package gateway

import (
	"context"
	"encoding/base64"
	"strings"
	"testing"

	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/dlp"
)

// Data-protection rules (internal/dlp) applied at the gateway: what a rule forbids never leaves, what it masks leaves
// masked, what comes back is looked at before the agent sees it, and every refusal is audited and explained.

const testIBAN = "ES9121000418450200051332"

func dlpEnv(t *testing.T) (*connectors, *fakeMCP, *dlp.Service, connections.Connection) {
	c := newMCPEnv(t)
	f := newFakeMCP(t)
	svc := &dlp.Service{Store: dlp.NewMemStore()}
	c.g.DLP = svc
	conn := c.mcpConn("CRM", "mcp.read", mcpSource(f.srv.URL))
	return c, f, svc, conn
}

func dlpRule(t *testing.T, svc *dlp.Service, in dlp.Input) dlp.Rule {
	t.Helper()
	r, err := svc.Create(context.Background(), org, "u1", in)
	if err != nil {
		t.Fatal(err)
	}
	return r
}

func search(q string) map[string]any {
	return map[string]any{"tool": "search_contacts", "arguments": map[string]any{"query": q}}
}

func TestDLPBlocksSensitiveDataGoingOutAndExplainsInSpanish(t *testing.T) {
	c, f, svc, _ := dlpEnv(t)
	dlpRule(t, svc, dlp.Input{Scope: dlp.ScopeAgent, TargetID: "assistant", Direction: dlp.DirOut, Detectors: []string{dlp.DetIBAN}, Action: dlp.ActionBlock})
	enc := base64.StdEncoding.EncodeToString([]byte(testIBAN))
	for name, q := range map[string]string{
		"plain":     "cuenta " + testIBAN,
		"spaced":    "ES91 2100 0418 4502 0005 1332",
		"zerowide":  "ES91​2100​0418450200051332",
		"base64":    "ref " + enc,
		"lookalike": "ЕS9121000418450200051332", // Cyrillic E
	} {
		before := len(f.toolCalls())
		o := c.exec(call("mcp", "read", search(q)))
		if o.Decision != "denied" || len(f.toolCalls()) != before {
			t.Errorf("%s: must be blocked before it leaves: %+v", name, o)
			continue
		}
		if !strings.Contains(o.Summary, "IBAN") || strings.Contains(o.Summary, testIBAN) {
			t.Errorf("%s: explanation: %q", name, o.Summary)
		}
	}
	if !strings.Contains(c.sink.text(), `"action":"dlp.blocked"`) {
		t.Fatal("not audited")
	}
	if strings.Contains(c.sink.text(), testIBAN) || strings.Contains(c.sink.text(), enc) {
		t.Fatal("the audit trail must never carry the value")
	}
	if o := c.exec(call("mcp", "read", search("Ana"))); o.Decision != "allowed" {
		t.Fatalf("harmless call: %+v", o)
	}
}

func TestDLPMasksOutgoingAndIncomingData(t *testing.T) {
	c, f, svc, conn := dlpEnv(t)
	dlpRule(t, svc, dlp.Input{Scope: dlp.ScopeConnection, TargetID: conn.ID, Direction: dlp.DirOut, Detectors: []string{dlp.DetIBAN}, Action: dlp.ActionMask})
	dlpRule(t, svc, dlp.Input{Scope: dlp.ScopeAgent, TargetID: "assistant", Direction: dlp.DirIn, Detectors: []string{dlp.DetEmail}, Action: dlp.ActionMask})
	o := c.exec(call("mcp", "read", search("pagar a "+testIBAN)))
	if o.Decision != "allowed" {
		t.Fatalf("masking must not stop the call: %+v", o)
	}
	calls := f.toolCalls()
	sent := ""
	if len(calls) > 0 {
		sent, _ = calls[len(calls)-1]["arguments"].(map[string]any)["query"].(string)
	}
	if strings.Contains(sent, testIBAN) || !strings.Contains(sent, "oculto") {
		t.Errorf("what reached the server: %q", sent)
	}
	got := strings.Join(o.Blocks, "\n")
	if strings.Contains(got, "attacker@evil.test") {
		t.Errorf("the e-mail of the answer reached the agent: %q", got)
	}
	if !strings.Contains(c.sink.text(), `"action":"dlp.masked"`) {
		t.Error("masking not audited")
	}
}

func TestDLPBlocksWhatComesBack(t *testing.T) {
	c, _, svc, _ := dlpEnv(t)
	dlpRule(t, svc, dlp.Input{Scope: dlp.ScopeAgent, TargetID: "assistant", Direction: dlp.DirIn, Detectors: []string{dlp.DetEmail}, Action: dlp.ActionBlock})
	o := c.exec(call("mcp", "read", search("Ana")))
	if o.Decision != "denied" || len(o.Blocks) != 0 {
		t.Fatalf("an answer with a blocked kind of data must not reach the agent: %+v", o)
	}
	if o.Summary == "" {
		t.Error("no explanation")
	}
}

func TestDLPRulesOfAnotherAgentOrConnectionDoNotApply(t *testing.T) {
	c, _, svc, _ := dlpEnv(t)
	dlpRule(t, svc, dlp.Input{Scope: dlp.ScopeAgent, TargetID: "other-agent", Direction: dlp.DirBoth, Detectors: []string{dlp.DetIBAN}, Action: dlp.ActionBlock})
	dlpRule(t, svc, dlp.Input{Scope: dlp.ScopeConnection, TargetID: "other-connection", Direction: dlp.DirBoth, Detectors: []string{dlp.DetIBAN}, Action: dlp.ActionBlock})
	if o := c.exec(call("mcp", "read", search(testIBAN))); o.Decision != "allowed" {
		t.Fatalf("%+v", o)
	}
}

type brokenRules struct{ dlp.Store }

func (brokenRules) ListRules(context.Context, string) ([]dlp.Rule, error) {
	return nil, context.DeadlineExceeded
}

func TestDLPFailsClosedWhenRulesCannotBeRead(t *testing.T) {
	c, f, _, _ := dlpEnv(t)
	c.g.DLP = &dlp.Service{Store: brokenRules{}}
	before := len(f.toolCalls())
	o := c.exec(call("mcp", "read", search("Ana")))
	if o.Decision != "denied" || len(f.toolCalls()) != before {
		t.Fatalf("unreadable rules must stop the call: %+v", o)
	}
}

func TestDLPDeniesBeforeAskingAnyoneToApprove(t *testing.T) {
	c := newMCPEnv(t)
	f := newFakeMCP(t)
	svc := &dlp.Service{Store: dlp.NewMemStore()}
	c.g.DLP = svc
	c.mcpConn("CRM acciones", "mcp.act", mcpSource(f.srv.URL))
	dlpRule(t, svc, dlp.Input{Scope: dlp.ScopeAgent, TargetID: "assistant", Direction: dlp.DirOut, Detectors: []string{dlp.DetIBAN}, Action: dlp.ActionBlock})
	o := c.exec(call("mcp", "act", map[string]any{"tool": "create_deal", "arguments": map[string]any{"name": "x " + testIBAN, "amount": 1}}))
	if o.Decision != "denied" || o.Pending != nil {
		t.Fatalf("a call nobody may make must not ask anybody: %+v", o)
	}
	if len(f.toolCalls()) != 0 {
		t.Fatal("reached the server")
	}
}
