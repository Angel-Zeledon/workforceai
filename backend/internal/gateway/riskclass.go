package gateway

import (
	"context"
	"strings"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/riskallow"
)

// riskClassOf is the class of THIS call (connections/riskclass.go). A capability has the class its manifest declares;
// the calls of an MCP server are classified one by one from the tool itself (its name, its description and the ERP
// profile), never from the label the server or the admin gave it: the label can only keep a tool at READ when nothing
// in the tool says it writes (mcpPrecheck refuses the rest), and an action is never READ.
func (g *Gateway) riskClassOf(c application.GatewayCall, t target, cd candidate) string {
	cls := t.spec.RiskClass()
	if t.provider.ID != connections.MCPProvider || !t.spec.PerToolClass || cd.conn.Source == nil {
		return cls
	}
	name, _ := c.Args["tool"].(string)
	name = strings.TrimSpace(name)
	desc := ""
	if mt, ok := cd.conn.Source.Tool(name); ok {
		desc = mt.Description
	}
	tool := connections.ClassifyMCPTool(cd.conn.Source.Profile, name, desc, false) // an act is judged as the action it is
	if connections.ClassRank(tool) > connections.ClassRank(cls) {
		cls = tool
	}
	if cls == connections.ClassRead {
		cls = connections.ClassWrite
	}
	return cls
}

// writeAllowed asks the compliance allowances (nil hook = none).
func (g *Gateway) writeAllowed(ctx context.Context, c application.GatewayCall, t target) bool {
	if g.WriteAllowed == nil || c.AgentID == "" {
		return false
	}
	return g.WriteAllowed(ctx, c.Org, c.AgentID, riskallow.Key(t.provider.ID, t.cap))
}

// classLabel is the plain word of a class for the person who reads the approval card.
func classLabel(loc, class string) string {
	switch class {
	case connections.ClassDraft:
		return application.ApprovalWord(loc, "class_draft")
	case connections.ClassWrite:
		return application.ApprovalWord(loc, "class_write")
	case connections.ClassDestructive:
		return application.ApprovalWord(loc, "class_destr")
	}
	return application.ApprovalWord(loc, "class_read")
}

// draftNotice is what the person is told when an agent prepared a draft on their behalf.
const draftNotice = "El agente preparó un borrador. Nadie lo ha recibido: revísalo antes de enviarlo."
