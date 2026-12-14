package gateway

import (
	"testing"
)

// A call a person confirmed on the screen (Immediate) runs now instead of waiting in the hold window, and the reference the
// system gave back (an ITSM ticket number) comes with the outcome; the approval must still match the exact arguments, and the
// same approval never runs twice.
func TestAnApprovedActionOfAPersonRunsNowAndReturnsTheTicketNumber(t *testing.T) {
	c := newMCPEnv(t)
	f := newFakeMCP(t)
	f.structured = map[string]any{"number": "INC0012345", "sys_id": "ignored"}
	src := mcpSource(f.srv.URL)
	c.mcpConn("ITSM", "mcp.act", src)
	args := map[string]any{"tool": "create_deal", "arguments": map[string]any{"name": "VPN", "amount": 1}}
	cl := call("mcp", "act", args)
	cl.ApprovalID, cl.ApprovedArgsHash, cl.Immediate = "itsm-handoff:h1", ArgsHash("mcp", "act", args), true
	out := c.exec(cl)
	if out.Decision != "allowed" || out.Status != "succeeded" || out.Ref != "INC0012345" || len(f.toolCalls()) != 1 {
		t.Fatalf("outcome %+v calls=%d", out, len(f.toolCalls()))
	}
	// the same approval does not create a second ticket
	if again := c.exec(cl); len(f.toolCalls()) != 1 || again.Ref != "INC0012345" {
		t.Fatalf("second run: %+v calls=%d", again, len(f.toolCalls()))
	}
	// an approval of other arguments is refused: nothing reaches the server
	bad := call("mcp", "act", map[string]any{"tool": "create_deal", "arguments": map[string]any{"name": "OTRA COSA"}})
	bad.ApprovalID, bad.ApprovedArgsHash, bad.Immediate = "itsm-handoff:h2", ArgsHash("mcp", "act", args), true
	if o := c.exec(bad); o.Decision != "denied" || len(f.toolCalls()) != 1 {
		t.Fatalf("an approval for other arguments: %+v", o)
	}
	// without Immediate the action still waits in the hold window, as always
	held := call("mcp", "act", args)
	held.ApprovalID, held.ApprovedArgsHash = "ap-9", ArgsHash("mcp", "act", args)
	if o := c.exec(held); o.Status != "scheduled" || len(f.toolCalls()) != 1 {
		t.Fatalf("a normal approved action is held first: %+v", o)
	}
}
