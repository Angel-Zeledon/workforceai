package api_test

import (
	"context"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/mcpserver"
	"aiworkforce/backend/internal/offices"
)

// The confirmation on screen of a destructive MCP tool, over HTTP with the real router: the person sees «Tu herramienta X
// quiere detener el departamento Y» in «Te necesitan» and confirms or rejects there. What these tests try to break:
// confirming someone else's, confirming twice, confirming after the company turned the tool off, and the old flow by code.

func (w *mcpWorld) stopCalls() (calls, okCalls int) {
	for _, a := range w.e.store.Audit() {
		if a.Action != "mcp.tool_call" {
			continue
		}
		d, _ := a.Details.(map[string]any)
		if d["tool"] == "stop_department" {
			calls++
			if st, _ := d["status"].(float64); st == 200 {
				okCalls++
			} else if st, _ := d["status"].(int); st == 200 {
				okCalls++
			}
		}
	}
	return calls, okCalls
}

func (w *mcpWorld) auditCount(action string) int {
	n := 0
	for _, a := range w.e.store.Audit() {
		if a.Action == action {
			n++
		}
	}
	return n
}

// askToStop makes the first call as the owner and returns the code and the confirmation the owner sees in «Te necesitan».
func (w *mcpWorld) askToStop(t *testing.T, key string) (code, id string) {
	t.Helper()
	w.e.json("PUT", api1+"/mcp-settings/tools/stop_department", w.owner, map[string]any{"enabled": true}, 200)
	args := map[string]any{"office_id": w.ventas, "reason": "Prueba de parada"}
	isErr, txt, _ := w.call(t, key, "owner-ao@example.com", "stop_department", args)
	if isErr || !strings.Contains(txt, "confirmation_token") || !strings.Contains(txt, "Te necesitan") {
		t.Fatalf("first call = %v %s", isErr, txt)
	}
	code = strings.Fields(txt[strings.Index(txt, "confirmation_token = ")+len("confirmation_token = "):])[0]
	list := w.e.json("GET", api1+"/needs-you", w.owner, nil, 200)
	for _, x := range list["items"].([]any) {
		it := x.(map[string]any)
		if it["kind"] != "mcp_confirm" {
			continue
		}
		p, _ := it["params"].(map[string]any)
		if p["app"] != "Claude Desktop" || p["tool"] != "stop_department" || p["tool_title"] == "" || it["office_id"] != w.ventas || it["office_name"] == "" {
			t.Fatalf("what «Te necesitan» says: %v", it)
		}
		return code, it["id"].(string)
	}
	t.Fatalf("the owner does not see the confirmation in «Te necesitan»: %v", list)
	return "", ""
}

func TestMCPConfirmOnScreenRunsTheToolWithoutRepeatingTheCall(t *testing.T) {
	w := newMCPWorld(t)
	key, _ := w.app(t, []string{"mcp:write"}, nil)
	code, id := w.askToStop(t, key)
	if calls, _ := w.stopCalls(); calls != 0 {
		t.Fatal("the first call already stopped the department")
	}
	if c := w.e.json("GET", api1+"/needs-you/count", w.owner, nil, 200); c["counts"].(map[string]any)["mcp_confirm"] != float64(1) {
		t.Fatalf("the count: %v", c)
	}
	out := w.e.json("POST", api1+"/mcp-confirmations/"+id+"/confirm", w.owner, nil, 200)
	if out["status"] != "done" || out["message"] == "" {
		t.Fatalf("confirm = %v", out)
	}
	if calls, ok := w.stopCalls(); calls != 1 || ok != 1 {
		t.Fatalf("the department must be stopped once, through the same router: %d %d", calls, ok)
	}
	if w.auditCount("mcp.confirmation_confirmed") != 1 {
		t.Fatal("the decision on screen was not audited")
	}
	// the list is empty now, the code is dead and a second confirmation is refused
	if c := w.e.json("GET", api1+"/needs-you/count", w.owner, nil, 200); c["counts"].(map[string]any)["mcp_confirm"] != nil && c["counts"].(map[string]any)["mcp_confirm"] != float64(0) {
		t.Fatalf("still waiting: %v", c)
	}
	args := map[string]any{"office_id": w.ventas, "reason": "Prueba de parada", "confirmation_token": code}
	if isErr, _, _ := w.call(t, key, "owner-ao@example.com", "stop_department", args); !isErr {
		t.Fatal("the code still worked after the screen")
	}
	w.e.json("POST", api1+"/mcp-confirmations/"+id+"/confirm", w.owner, nil, 409)
	if calls, _ := w.stopCalls(); calls != 1 {
		t.Fatalf("it ran %d times", calls)
	}
}

func TestMCPRejectOnScreenRunsNothing(t *testing.T) {
	w := newMCPWorld(t)
	key, _ := w.app(t, []string{"mcp:write"}, nil)
	code, id := w.askToStop(t, key)
	out := w.e.json("POST", api1+"/mcp-confirmations/"+id+"/reject", w.owner, nil, 200)
	if out["status"] != "rejected" {
		t.Fatalf("reject = %v", out)
	}
	args := map[string]any{"office_id": w.ventas, "reason": "Prueba de parada", "confirmation_token": code}
	if isErr, _, _ := w.call(t, key, "owner-ao@example.com", "stop_department", args); !isErr {
		t.Fatal("the code worked after the person rejected")
	}
	if calls, _ := w.stopCalls(); calls != 0 {
		t.Fatal("a rejected confirmation stopped the department")
	}
	if w.auditCount("mcp.confirmation_rejected") != 1 {
		t.Fatal("the rejection was not audited")
	}
	w.e.json("POST", api1+"/mcp-confirmations/"+id+"/confirm", w.owner, nil, 409)
}

func TestMCPOnlyThePersonWhoMadeTheCallCanConfirm(t *testing.T) {
	w := newMCPWorld(t)
	key, _ := w.app(t, []string{"mcp:write"}, nil)
	_, id := w.askToStop(t, key)
	// Ana leads Ventas and Marta is a member: neither sees it, neither can decide it (same answer as for a made-up id)
	for _, tok := range []string{w.ana, w.marta, w.luis} {
		for _, verb := range []string{"confirm", "reject"} {
			w.e.json("POST", api1+"/mcp-confirmations/"+id+"/"+verb, tok, nil, 404)
		}
		list := w.e.json("GET", api1+"/needs-you", tok, nil, 200)
		for _, x := range list["items"].([]any) {
			if x.(map[string]any)["kind"] == "mcp_confirm" {
				t.Fatalf("someone else sees the confirmation: %v", x)
			}
		}
		if mine := w.e.json("GET", api1+"/mcp-confirmations", tok, nil, 200); len(mine["items"].([]any)) != 0 {
			t.Fatalf("someone else lists it: %v", mine)
		}
	}
	w.e.json("POST", api1+"/mcp-confirmations/not-a-real-id/confirm", w.owner, nil, 404)
	if calls, _ := w.stopCalls(); calls != 0 {
		t.Fatal("someone else's decision ran the tool")
	}
	if w.auditCount("mcp.confirmation_denied") != 6 {
		t.Fatalf("the attempts must be audited: %d", w.auditCount("mcp.confirmation_denied"))
	}
	// the owner still can
	w.e.json("POST", api1+"/mcp-confirmations/"+id+"/confirm", w.owner, nil, 200)
}

func TestMCPConfirmOnScreenRechecksWhatTheCompanyAllows(t *testing.T) {
	w := newMCPWorld(t)
	key, _ := w.app(t, []string{"mcp:write"}, nil)
	_, id := w.askToStop(t, key)
	// the company turns the tool off while the confirmation waits
	w.e.json("PUT", api1+"/mcp-settings/tools/stop_department", w.owner, map[string]any{"enabled": false}, 200)
	out := w.e.json("POST", api1+"/mcp-confirmations/"+id+"/confirm", w.owner, nil, 200)
	if out["status"] != "failed" {
		t.Fatalf("confirm after the switch was turned off = %v", out)
	}
	if calls, _ := w.stopCalls(); calls != 0 {
		t.Fatal("a tool that is off ran")
	}
	if msg, _ := out["message"].(string); strings.Contains(msg, "{") || strings.Contains(msg, "stop_department") {
		t.Fatalf("technical text on screen: %q", msg)
	}
}

func TestMCPCodeFlowKeepsWorkingAndTheScreenThenCannotRepeatIt(t *testing.T) {
	w := newMCPWorld(t)
	key, _ := w.app(t, []string{"mcp:write"}, nil)
	code, id := w.askToStop(t, key)
	args := map[string]any{"office_id": w.ventas, "reason": "Prueba de parada", "confirmation_token": code}
	if isErr, txt, _ := w.call(t, key, "owner-ao@example.com", "stop_department", args); isErr {
		t.Fatalf("the flow by code: %s", txt)
	}
	if calls, ok := w.stopCalls(); calls != 1 || ok != 1 {
		t.Fatalf("the flow by code must still stop the department: %d %d", calls, ok)
	}
	w.e.json("POST", api1+"/mcp-confirmations/"+id+"/confirm", w.owner, nil, 409)
	if calls, _ := w.stopCalls(); calls != 1 {
		t.Fatalf("it ran %d times", calls)
	}
}

func TestMCPPendingConfirmationExpires(t *testing.T) {
	w := newMCPWorld(t)
	key, _ := w.app(t, []string{"mcp:write"}, nil)
	_, id := w.askToStop(t, key)
	// the server's clock is the test's: move it past the life of the confirmation
	w.clock.delta = 11 * time.Minute
	w.e.json("POST", api1+"/mcp-confirmations/"+id+"/confirm", w.owner, nil, 410)
	if calls, _ := w.stopCalls(); calls != 0 || w.auditCount("mcp.confirmation_expired") != 1 {
		t.Fatalf("an expired confirmation ran or was not audited (%d calls)", calls)
	}
}

// clockPending is the in-memory store of confirmations seen through a clock the test can move forward: with delta set,
// every confirmation looks that much older (it expires sooner), as if the minutes had passed.
type clockPending struct {
	*mcpserver.MemPending
	delta time.Duration
}

func (c *clockPending) ListMine(ctx context.Context, org, user string, now time.Time) ([]mcpserver.Pending, error) {
	return c.MemPending.ListMine(ctx, org, user, now.Add(c.delta))
}

func (c *clockPending) Get(ctx context.Context, org, id string) (mcpserver.Pending, bool, error) {
	p, ok, err := c.MemPending.Get(ctx, org, id)
	p.ExpiresAt = p.ExpiresAt.Add(-c.delta)
	return p, ok, err
}

func (c *clockPending) Decide(ctx context.Context, org, id, user, status string, now time.Time) (mcpserver.Pending, bool, error) {
	return c.MemPending.Decide(ctx, org, id, user, status, now.Add(c.delta))
}

// mcpTestTree is the department tree the stop of a department needs, over the real offices model.
type mcpTestTree struct{ s *offices.Service }

func (t mcpTestTree) AgentOffice(ctx context.Context, org, agentID string) string {
	m, err := t.s.Model(ctx, org)
	if err != nil {
		return ""
	}
	return m.Agent(agentID).OfficeID
}

func (t mcpTestTree) Chain(ctx context.Context, org, office string) []string {
	m, err := t.s.Model(ctx, org)
	if err != nil {
		return []string{office}
	}
	return append(append([]string{office}, m.Ancestors(office)...), offices.GeneralID)
}

func (t mcpTestTree) Exists(ctx context.Context, org, office string) bool {
	m, err := t.s.Model(ctx, org)
	if err != nil {
		return false
	}
	_, ok := m.Office(office)
	return ok
}
