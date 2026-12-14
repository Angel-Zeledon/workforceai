package docassets

import (
	"context"
	"fmt"
	"slices"
	"strings"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/sanitize"
)

// ToolName is the agent tool that serves the playbook.
const ToolName = "playbook"

// Tool labels of an agent that may read the playbook ("fs" holds it too: whoever works on documents).
const LabelPlaybook = "playbook"

// Tool serves playbook.get through the Tool Gateway: the playbook that applies to the department of the agent, as
// delimited data with its version. It only reads, and only the agent's own branch.
type Tool struct {
	Svc        *Service
	AgentTools func(ctx context.Context, org, agentID string) ([]string, error)
}

var _ application.NativeTool = (*Tool)(nil)

func (t *Tool) Name() string { return ToolName }

func (t *Tool) SideEffect(action string) (bool, bool) { return false, action == "get" }

func (t *Tool) allowed(ctx context.Context, org, agentID string) bool {
	if t.AgentTools == nil {
		return true
	}
	tools, err := t.AgentTools(ctx, org, agentID)
	if err != nil {
		return false // fail closed
	}
	return slices.Contains(tools, LabelPlaybook) || slices.Contains(tools, "fs")
}

func (t *Tool) Assess(ctx context.Context, c application.GatewayCall) application.NativeAssessment {
	ctx = application.WithOrg(ctx, c.Org)
	if strings.ToLower(c.Action) != "get" {
		return application.NativeAssessment{DenyCode: "unknown_action"}
	}
	if !t.allowed(ctx, c.Org, c.AgentID) {
		return application.NativeAssessment{DenyCode: "tool_not_granted"}
	}
	return application.NativeAssessment{}
}

// Render writes a playbook as the text an agent reads.
func Render(p Playbook) string {
	var b strings.Builder
	name := p.Name
	if name == "" {
		name = "Playbook de cláusulas"
	}
	fmt.Fprintf(&b, "%s (versión %d, departamento %s", name, p.Version, p.DepartmentID)
	if p.FromDepartment != "" {
		fmt.Fprintf(&b, ", heredado de %s", p.FromDepartment)
	}
	b.WriteString(")\n")
	for i, c := range p.Clauses {
		fmt.Fprintf(&b, "\n[%d] Cláusula: %s\n", i+1, c.Type)
		if c.Standard != "" {
			b.WriteString("Posición estándar: " + c.Standard + "\n")
		}
		for _, f := range c.Fallbacks {
			b.WriteString("Alternativa aceptable: " + f + "\n")
		}
		for _, r := range c.RedLines {
			b.WriteString("LÍNEA ROJA (no se acepta): " + r + "\n")
		}
		if c.Notes != "" {
			b.WriteString("Notas: " + c.Notes + "\n")
		}
	}
	return b.String()
}

func (t *Tool) Run(ctx context.Context, c application.GatewayCall, _ bool) application.NativeResult {
	ctx = application.WithOrg(ctx, c.Org)
	if strings.ToLower(c.Action) != "get" {
		return application.NativeResult{Status: "failed", Code: "unknown_action", Summary: "unknown_action"}
	}
	if !t.allowed(ctx, c.Org, c.AgentID) {
		return application.NativeResult{Status: "failed", Code: "tool_not_granted", Summary: "tool_not_granted"}
	}
	p, ok, err := t.Svc.PlaybookForAgent(ctx, c.Org, c.AgentID)
	if err != nil {
		return application.NativeResult{Status: "failed", Code: "playbook_unavailable", Summary: "playbook_unavailable: try again later"}
	}
	if !ok {
		blk := sanitize.Wrap("playbook:get", "tool:playbook.get", "playbook", "Este departamento todavía no tiene un playbook de cláusulas. Dilo a la persona: un responsable del departamento puede crearlo; mientras tanto la revisión usa solo criterio general y debe decirlo.")
		return application.NativeResult{Status: "succeeded", Summary: "no playbook for this department", Blocks: []string{blk}}
	}
	text := sanitize.Neutralize(sanitize.RedactSecrets(Render(p), nil))
	blk := sanitize.Wrap("playbook:get", fmt.Sprintf("tool:playbook.get v%d", p.Version), "playbook", text)
	return application.NativeResult{Status: "succeeded", Summary: fmt.Sprintf("playbook %q version %d, %d clause(s)", p.Name, p.Version, len(p.Clauses)), Blocks: []string{blk}}
}
