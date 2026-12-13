package application

import (
	"context"
	"fmt"
	"slices"
	"strings"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/sanitize"
)

// The tool external_agent.call (internal/extagents): one of our agents asks an agent registered from another platform. It
// runs between runtime turns like the web tool, but EVERY control lives in the runner (kill switch, pause, department
// rules, budget, the approval of an effect outside, audit): this file only checks the agent holds the tool, the
// organization-wide guard, and hands back the answer delimited as untrusted data (the task becomes tainted).

// ExtAgentToolName is the tool grant and the tool name in tool requests.
const ExtAgentToolName = "external_agent"

const maxExtPerRound = 3

// ExtCall is a request on its way to the runner.
type ExtCall struct {
	Org, AgentID, TaskID, OnBehalfOf string
	Target                           string // id or name of the external agent
	Skill, Input                     string
}

// ExtResult is the answer of the runner.
type ExtResult struct {
	// Status: ok | pending | denied | failed | unknown
	Status string
	Name   string
	Output string
	// Notice is a trusted line for the agent (never external text).
	Notice string
}

// ExtAgentRunner calls external agents under the rules of the organization.
type ExtAgentRunner interface {
	Run(ctx context.Context, c ExtCall) ExtResult
}

// SetExtAgentRunner installs the tool. Without it the requests are dropped with a notice.
func (o *Orchestrator) SetExtAgentRunner(r ExtAgentRunner) { o.ext = r }

func isExtTool(tr ToolRequest) bool {
	return strings.EqualFold(strings.TrimSpace(tr.Tool), ExtAgentToolName)
}

func extArg(m map[string]any, k string) string {
	s, _ := m[k].(string)
	return strings.TrimSpace(s)
}

// extReads serves the external_agent requests of a task between runtime turns.
func (o *Orchestrator) extReads(ctx context.Context, rs *run, t *domain.Task, agent domain.Agent, in RunTaskRequest, resp RunTaskResponse) RunTaskResponse {
	var reads, rest []ToolRequest
	for _, tr := range resp.ToolRequests {
		if isExtTool(tr) {
			reads = append(reads, tr)
		} else {
			rest = append(rest, tr)
		}
	}
	if len(reads) == 0 {
		return resp
	}
	org := o.org(ctx)
	var blocks, notes []string
	deny := func(reason, notice string) {
		o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "tool.denied", Entity: "task", EntityID: t.ID,
			Details: map[string]any{"tool": ExtAgentToolName, "action": "call", "reason": reason}})
		notes = append(notes, "external_agent.call no disponible ("+reason+")")
		blocks = append(blocks, sanitize.Wrap("notice", "external_agent.call", "backend", notice))
	}
	for i, tr := range reads {
		if i >= maxExtPerRound {
			notes = append(notes, fmt.Sprintf("external_agent: %d solicitudes de más se descartaron", len(reads)-maxExtPerRound))
			break
		}
		switch {
		case o.ext == nil:
			deny("unavailable", "external_agent.call was not executed: the tool is not available")
			continue
		case !slices.Contains(agent.Tools, ExtAgentToolName):
			deny("tool_not_granted", "external_agent.call was not executed: this agent does not hold the tool")
			continue
		}
		if g := o.conn.guard; g != nil {
			if v := g.Admit(ctx, org, agent.ID); !v.Allowed {
				deny(v.Code, "external_agent.call was not executed: "+v.Code)
				continue
			}
			if g.ToolBlocked(ctx, org, ExtAgentToolName, "call") {
				deny("tool_disabled", "external_agent.call was not executed: the tool is disabled")
				continue
			}
		}
		if fd := o.sod.FinGuard(ctx, agent, ToolRequest{Tool: ExtAgentToolName, Action: "call", Args: map[string]any{"input": extArg(tr.Args, "input"), "skill": extArg(tr.Args, "skill")}}); fd.denied() {
			deny("control:"+fd.RuleID, "external_agent.call was not executed: "+fd.Reason) // an outside agent is not a way around the controls
			continue
		}
		out := o.ext.Run(ctx, ExtCall{Org: org, AgentID: agent.ID, TaskID: t.ID, OnBehalfOf: PersonID(rs.requestedBy), Target: extArg(tr.Args, "agent"),
			Skill: extArg(tr.Args, "skill"), Input: extArg(tr.Args, "input")})
		o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "tool.executed", Entity: "task", EntityID: t.ID,
			Details: map[string]any{"tool": ExtAgentToolName, "action": "call", "status": out.Status, "agent": out.Name}})
		if out.Status == "ok" {
			blocks = append(blocks, sanitize.Wrap("external_agent", out.Name, "external", out.Output))
			rs.ext.mu.Lock()
			rs.taintOf(t.ID).tainted = true
			rs.ext.mu.Unlock()
			continue
		}
		notice := out.Notice
		if notice == "" {
			notice = "external_agent.call was not executed: " + out.Status
		}
		notes = append(notes, "external_agent: "+out.Status)
		blocks = append(blocks, sanitize.Wrap("notice", "external_agent.call", "backend", notice))
	}
	resp.ToolRequests = rest
	resp.Output.Evidence = append(resp.Output.Evidence, notes...)
	if len(blocks) == 0 {
		return resp
	}
	in2 := in
	in2.ExternalContent = append(append([]string{}, in.ExternalContent...), blocks...)
	in2.LoadedSkills = append([]TrustedBlock{}, in.LoadedSkills...)
	res, err := o.reserveOrPause(ctx, rs, agent.ID, t.ID, domain.UsageRunTask)
	if err != nil {
		return resp
	}
	var next RunTaskResponse
	if err := o.call(ctx, "run-task", func(c context.Context) (err error) {
		next, err = o.rtRunTask(c, rs, "ext-followup", in2)
		return err
	}); err != nil {
		res.Release()
		return resp
	}
	o.recordUsage(ctx, rs, t.ID, agent.ID, domain.UsageRunTask, next.Usage, next.ToolRequests, res)
	next.Output.Normalize()
	var keep []ToolRequest // a second round is not served: the agent got the answer
	for _, tr := range next.ToolRequests {
		if !isExtTool(tr) {
			keep = append(keep, tr)
		}
	}
	next.ToolRequests = keep
	next.Output.Evidence = append(next.Output.Evidence, notes...)
	return next
}
