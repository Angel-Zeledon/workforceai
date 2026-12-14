package main

import (
	"context"
	"slices"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/gateway"
	"aiworkforce/backend/internal/opsit"
)

// itsmGateway creates the ticket of a hand-off in the company's ITSM through the Tool Gateway, as the action mcp.act of a grant
// the company already gave. The person confirmed the exact text on the screen: that is the approval of this call (the
// gateway receives it as an approved call whose arguments hash must match, and its ledger makes sure the same hand-off is
// never executed twice). The connection's controls (kill switch, read-only mode, limits), the grant and the data rules still
// apply. Whatever is missing -- no connection, not active, not allowed to write, the tool not in the grant -- is a reason the
// screen renders, and the person records the number by hand as before.
type itsmGateway struct {
	gw    *gateway.Gateway
	conns *connections.Service
}

var _ opsit.ITSMSender = itsmGateway{}

func manual(reason string) error { return &opsit.ErrITSMManual{Reason: reason} }

func (g itsmGateway) Send(ctx context.Context, org string, a opsit.Actor, h opsit.Handoff) (string, error) {
	if g.gw == nil || g.conns == nil || h.ConnectionID == "" || h.Call == nil {
		return "", manual("not_connected")
	}
	conn, err := g.conns.Store.GetConnection(ctx, org, h.ConnectionID)
	if err != nil || conn.Provider != connections.MCPProvider || conn.Status != connections.StatusActive || conn.Source == nil {
		return "", manual("not_connected")
	}
	if conn.ReadOnly || !slices.Contains(conn.GrantedCapabilities, "mcp.act") {
		return "", manual("no_write")
	}
	tool, ok := conn.Source.Tool(h.Call.Tool)
	if !ok || tool.ReadOnly {
		return "", manual("tool_not_allowed")
	}
	grants, err := g.conns.Store.ListGrantsByConnection(ctx, org, conn.ID)
	if err != nil {
		return "", manual("not_connected")
	}
	now := time.Now().UTC()
	var grant *connections.Grant
	for i, gr := range grants {
		if gr.Status != connections.GrantActive || now.Before(gr.ValidFrom) || (gr.ValidUntil != nil && now.After(*gr.ValidUntil)) || !slices.Contains(gr.Capabilities, "mcp.act") {
			continue
		}
		if sub := gr.ResourceScope.Tools; len(sub) > 0 && !slices.Contains(sub, h.Call.Tool) {
			continue
		}
		grant = &grants[i]
		break
	}
	if grant == nil {
		return "", manual("no_write")
	}
	args := map[string]any{"tool": h.Call.Tool, "arguments": h.Call.Arguments}
	if grant.Alias != "" {
		args["connection_alias"] = grant.Alias
	}
	out := g.gw.Execute(ctx, application.GatewayCall{Org: org, AgentID: grant.AgentID, OnBehalfOf: a.ID, Tool: "mcp", Action: "act", Args: args,
		ApprovalID: "itsm-handoff:" + h.ID, ApprovedArgsHash: gateway.ArgsHash("mcp", "act", args), Immediate: true})
	switch {
	case out.Decision != "allowed":
		if out.DenyReason == connections.CodeScopeNotGranted {
			return "", manual("no_write")
		}
		return "", manual("blocked")
	case out.Status == application.StatusAlreadyExecuted:
		return "", nil // it was created before: the number is typed in
	case out.Status != "succeeded":
		return "", manual("failed")
	}
	return out.Ref, nil
}
