package application

import (
	"context"
	"strings"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

// FinGuard is what the controls of collections, onboarding, expenses and hiring say about one tool request. It
// looks at what the request DOES (its words, its fields, the invoices and clients it names), never at which tool
// carries it, so a reminder through the mail tool, a chat tool, a call or a generic connector is judged the same.
func (s *SoD) FinGuard(ctx context.Context, agent domain.Agent, tr ToolRequest) FinDecision {
	if s == nil {
		return FinDecision{}
	}
	d := s.guardOne(ctx, agent, tr)
	// a generic connector names the real operation in its arguments («mcp.call» with name=create_invoice): the
	// operation is judged too, whatever tool carries it
	for _, alias := range aliasRequests(tr) {
		d = d.merge(s.guardOne(ctx, agent, alias))
	}
	return d
}

func (s *SoD) guardOne(ctx context.Context, agent domain.Agent, tr ToolRequest) FinDecision {
	d := s.collectionGuard(ctx, agent, tr)
	d = d.merge(s.invoiceGuard(ctx, agent, tr))
	d = d.merge(s.hiringGuard(ctx, agent, tr))
	if !d.denied() {
		// setting the credit limit of a client by a tool is approving credit: a person decides, not the agent
		if c := policy.Classify(tr.Tool, tr.Action, tr.Args); c.Approves == policy.DutyCreditApprove {
			d = d.merge(finAsk("onboarding.credit_limit", "El límite de crédito de un cliente lo aprueba una persona de finanzas, distinta de quien dio de alta al cliente."))
		}
	}
	return d
}

// verdictFor turns a control's decision into the verdict of the tool request, on top of the one the rules gave: a
// control can refuse, or ask a person; it never lets through what the rules refused.
func (d FinDecision) apply(v PolicyVerdict) PolicyVerdict {
	switch {
	case d.denied():
		return PolicyVerdict{Effect: string(policy.EffectDeny), RuleID: d.RuleID, Reason: d.Reason, Source: finSource, RequiredApprovals: 1}
	case d.needsApproval() && v.Effect != string(policy.EffectDeny):
		v.Effect, v.RuleID, v.Reason, v.NoSelfApproval, v.Source = string(policy.EffectRequireApproval), d.RuleID, d.Reason, true, finSource
		v.RequiredApprovals = max(v.RequiredApprovals, 1)
	}
	return v
}

// finSource marks a verdict that comes from these controls (its reason is already plain words).
const finSource = "controls"

// aliasKeys are the arguments in which a generic connector names the operation it performs.
var aliasKeys = map[string]bool{"name": true, "tool": true, "method": true, "operation": true, "function": true, "action": true, "command": true, "endpoint": true, "op": true, "tool_name": true}

// aliasRequests are the requests that a generic call stands for.
func aliasRequests(tr ToolRequest) []ToolRequest {
	var out []ToolRequest
	for _, v := range strArgs(tr.Args, aliasKeys) {
		if len(v) <= 80 && !strings.ContainsAny(v, " \n") {
			out = append(out, ToolRequest{Tool: tr.Tool, Action: v, Risk: tr.Risk, Args: tr.Args})
		}
	}
	return out
}
