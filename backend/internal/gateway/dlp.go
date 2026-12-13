package gateway

import (
	"context"
	"sort"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/controls"
	"aiworkforce/backend/internal/dlp"
)

// CodeDLPBlocked is the deny code of a call stopped by a data-protection rule (internal/dlp).
const CodeDLPBlocked = "dlp_blocked"

// dlpCompile resolves the rules that apply to this agent through this connection in one direction. An error means the rules
// could not be read: the caller refuses the call (a rule that cannot be read is not a rule that does not exist).
func (g *Gateway) dlpCompile(ctx context.Context, c application.GatewayCall, cd candidate, dir string) (dlp.Policy, []dlp.Rule, error) {
	if g.DLP == nil {
		return dlp.Policy{}, nil, nil
	}
	rules, err := g.DLP.For(ctx, c.Org, c.AgentID, cd.conn.ID, cd.conn.OfficeID)
	if err != nil {
		return dlp.Policy{}, nil, err
	}
	return dlp.Compile(rules, dir), rules, nil
}

// dlpBlocked turns a blocking result into the denied outcome: audited (rules and kinds of data, never the value) and
// explained in plain Spanish.
func (g *Gateway) dlpBlocked(ctx context.Context, c application.GatewayCall, t target, cd candidate, dir string, res dlp.Result, rules []dlp.Rule) application.GatewayOutcome {
	msg := dlp.Explain(res, dir, cd.conn.Label, rules)
	g.Audit(ctx, c.Org, c.AgentID, "dlp.blocked", "connection", cd.conn.ID, map[string]any{"direction": dir, "tool": c.Tool, "action": c.Action,
		"capability": t.cap, "detectors": res.BlockedDetectors(), "rule_ids": res.RuleIDs(), "task_id": c.TaskID, "agent_id": c.AgentID, "explanation": msg})
	g.Emit(ctx, c.Org, "security.alert", map[string]any{"kind": "dlp_blocked", "agent_id": c.AgentID, "tool": c.Tool, "action": c.Action, "direction": dir})
	out := g.deny(ctx, c, t, cd, CodeDLPBlocked)
	out.Summary = msg
	return out
}

func (g *Gateway) dlpMasked(ctx context.Context, c application.GatewayCall, t target, cd candidate, dir string, res dlp.Result) {
	var dets []string
	for _, f := range res.Findings {
		dets = append(dets, f.Detector)
	}
	sort.Strings(dets)
	g.Audit(ctx, c.Org, c.AgentID, "dlp.masked", "connection", cd.conn.ID, map[string]any{"direction": dir, "tool": c.Tool, "action": c.Action,
		"capability": t.cap, "detectors": dets, "rule_ids": res.RuleIDs(), "task_id": c.TaskID, "agent_id": c.AgentID})
}

// dlpCheckOut runs before anything is asked of a person or sent: a call that would take out data a rule forbids is denied
// at once (no approval card for a call nobody may make).
func (g *Gateway) dlpCheckOut(ctx context.Context, c application.GatewayCall, t target, cd candidate) *application.GatewayOutcome {
	pol, rules, err := g.dlpCompile(ctx, c, cd, dlp.DirOut)
	if err != nil {
		o := g.deny(ctx, c, t, cd, controls.CodeUnavailable)
		return &o
	}
	if pol.Empty() {
		return nil
	}
	if _, res := dlp.Apply(pol, c.Args); res.Blocked {
		o := g.dlpBlocked(ctx, c, t, cd, dlp.DirOut, res, rules)
		return &o
	}
	return nil
}

// dlpOut is the last look before the call leaves (also for an approved call and for a held send, whose rules may have
// changed since): it blocks again if needed and masks what the rules say to mask. The approved arguments are not touched:
// the person approved the call, the rule changes what travels.
func (g *Gateway) dlpOut(ctx context.Context, c application.GatewayCall, t target, cd candidate, args map[string]any) (map[string]any, *application.GatewayOutcome) {
	pol, rules, err := g.dlpCompile(ctx, c, cd, dlp.DirOut)
	if err != nil {
		o := g.deny(ctx, c, t, cd, controls.CodeUnavailable)
		return args, &o
	}
	if pol.Empty() {
		return args, nil
	}
	masked, res := dlp.Apply(pol, args)
	if res.Blocked {
		o := g.dlpBlocked(ctx, c, t, cd, dlp.DirOut, res, rules)
		return args, &o
	}
	if res.Masked {
		g.dlpMasked(ctx, c, t, cd, dlp.DirOut, res)
		if m, ok := masked.(map[string]any); ok {
			return m, nil
		}
	}
	return args, nil
}

// dlpIn looks at what the connector answered before the agent (or the sanitizer) sees any of it.
func (g *Gateway) dlpIn(ctx context.Context, c application.GatewayCall, t target, cd candidate, items []connections.Item) ([]connections.Item, *application.GatewayOutcome) {
	pol, rules, err := g.dlpCompile(ctx, c, cd, dlp.DirIn)
	if err != nil {
		o := g.deny(ctx, c, t, cd, controls.CodeUnavailable)
		return items, &o
	}
	if pol.Empty() || len(items) == 0 {
		return items, nil
	}
	// the items travel as plain data: text name -> value, and the metadata
	payload := make([]any, len(items))
	for i, it := range items {
		texts := make([]any, len(it.Texts))
		for j, tx := range it.Texts {
			texts[j] = tx.Value
		}
		payload[i] = map[string]any{"id": it.ID, "meta": it.Meta, "texts": texts}
	}
	out, res := dlp.Apply(pol, payload)
	if res.Blocked {
		o := g.dlpBlocked(ctx, c, t, cd, dlp.DirIn, res, rules)
		return items, &o
	}
	if !res.Masked {
		return items, nil
	}
	g.dlpMasked(ctx, c, t, cd, dlp.DirIn, res)
	list, _ := out.([]any)
	masked := make([]connections.Item, len(items))
	for i, it := range items {
		m, _ := list[i].(map[string]any)
		cp := it
		cp.Texts = append([]connections.Text(nil), it.Texts...)
		if texts, ok := m["texts"].([]any); ok {
			for j := range cp.Texts {
				if s, ok := texts[j].(string); ok {
					cp.Texts[j].Value = s
				}
			}
		}
		if meta, ok := m["meta"].(map[string]any); ok {
			cp.Meta = meta
		}
		if s, ok := m["id"].(string); ok {
			cp.ID = s
		}
		masked[i] = cp
	}
	return masked, nil
}
