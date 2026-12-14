package application

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"path"
	"slices"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/catalog"
	"aiworkforce/backend/internal/counters"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

// PolicyService connects the policy engine (internal/policy) to the
// orchestrator. It answers one question for every tool request that is not a
// read: allow, require approval (and from whom) or deny.
//
// Two layers decide, and the strictest wins:
//
//  1. The baseline, which is exactly the rule the orchestrator always had: high
//     runtime risk, the APPROVAL_ACTIONS list and the suggest/approve_each
//     autonomy levels. It never goes away, so an organization with no rules
//     behaves as before (the demo and the smoke scenario do not change).
//  2. The engine, fed with the rules of the organization (stored as data in
//     org_settings.rules: the amount threshold and always-approve actions
//     seeded by the onboarding pack plus the governance an owner configured):
//     amount thresholds, forbidden actions, windowed limits, new recipients,
//     sensitive categories, approver role and double approval.
//
// Nothing the runtime sends can lower a decision: risk and args only add
// restrictions, and an unreadable configuration fails towards a human.
type PolicyService struct {
	Store ConfigStore
	Cfg   Config
	// Counters (optional) persists the usage of the windowed limits so a
	// restart does not reset them (internal/counters). Nil keeps them in memory.
	Counters counters.Store
	// Log (optional) reports counter persistence failures.
	Log *slog.Logger
	// NothingLeaves (optional) says whether the department of an agent requires a person's approval for everything
	// that is not internal work, whatever the agent's level (internal/deptdefaults). An error means "unknown": the
	// action goes to a human.
	NothingLeaves func(ctx context.Context, org, agentID string) (bool, error)
	// SalesGuard (optional) refuses the lines of a quote whose price the price list does not back: expired, unknown or
	// below the floor (internal/pricelist, ventas-y-servicio.md C2). It only denies; it never allows.
	SalesGuard func(ctx context.Context, org, office string, in PolicyInput) (deny bool, rule, reason string)

	mu   sync.Mutex
	orgs map[string]*orgPolicy
	// scopeOf (optional) tells the project and batch of a request, for the "in this project / batch do not ask"
	// permissions. Installed with SetScopeResolver.
	scopeOf func(ctx context.Context, org, requestID string) (projectID, batchID string, active bool)
	// access: the requester resolver, the resource labeler and the rules cache of the RBAC + ABAC access rules
	// (access_flow.go). It has its own lock because Decide holds mu while it builds the subject.
	access accessCache
	// memCommits is the ledger of commitments of the authority matrix when there is no Counters store.
	memCommits map[string][]commitRecord
}

// SetScopeResolver installs how to find the project and batch of a request (nil disables project/batch scopes).
func (p *PolicyService) SetScopeResolver(f func(ctx context.Context, org, requestID string) (projectID, batchID string, active bool)) {
	p.mu.Lock()
	p.scopeOf = f
	p.mu.Unlock()
}

type orgPolicy struct {
	eng      *policy.Engine
	contacts *contactSwitch
}

// contactSwitch lets the engine keep one ContactBook while the data behind it
// is rebuilt from the organization rules on every decision.
type contactSwitch struct {
	mu   sync.RWMutex
	book policy.ContactBook
}

func (c *contactSwitch) set(b policy.ContactBook) { c.mu.Lock(); c.book = b; c.mu.Unlock() }

func (c *contactSwitch) IsKnown(org, addr string) bool {
	c.mu.RLock()
	defer c.mu.RUnlock()
	return c.book != nil && c.book.IsKnown(org, addr)
}

// PolicyInput describes a tool request to decide.
type PolicyInput struct {
	Agent       domain.Agent
	Tool        string
	Action      string
	Args        map[string]any
	Risk        string
	RequestedBy string // the human on whose behalf the agent acts ("" in demo mode)
	// TaskID is the task the request belongs to (the ledger of commitments of the authority matrix).
	TaskID string

	// project and batch of the request (filled by prepare from the run's context; scope permissions only).
	projectID, batchID string
}

// PolicyVerdict is the decision of the policy layer for one tool request.
type PolicyVerdict struct {
	Effect string // allow | require_approval | deny
	Reason string
	RuleID string
	Trace  []string
	// Source is "baseline" (no organization rules) or "engine".
	Source string

	RequiredRole      string
	RequiredApprovals int // 1, or 2 for double approval
	NoSelfApproval    bool
	// ApproverKind/ApproverRef are who the matching rule names as approver ("" = the default of the agent's
	// department); DeadlineHours is the business time each level has before the approval goes up.
	ApproverKind string
	ApproverRef  string
	// Chain: one approver per level, in order (the authority matrix); empty for a plain approval.
	Chain         []domain.ApprovalLevel
	DeadlineHours int
	Autonomy      string
	ArgsHash      string
	Amount        *float64
}

// Allowed, NeedsApproval and Denied are convenience predicates.
func (v PolicyVerdict) Allowed() bool       { return v.Effect == string(policy.EffectAllow) }
func (v PolicyVerdict) NeedsApproval() bool { return v.Effect == string(policy.EffectRequireApproval) }
func (v PolicyVerdict) Denied() bool        { return v.Effect == string(policy.EffectDeny) }

func rank(e string) int { return policy.Effect(e).Rank() }

// configured reports whether the organization has rules the engine must apply.
func configured(r catalog.PackRules) bool {
	return r.ApprovalAmountUSD > 0 || len(r.AlwaysApprove) > 0 || (r.Governance != nil && !r.Governance.IsZero())
}

// applies reports whether the engine must decide for this agent: the organization has rules, or the agent has
// approval permissions (permissions.go). Without either, only the baseline decides, as always.
func applies(r catalog.PackRules, agentID string) bool {
	_, has := r.Permissions.For(agentID)
	return configured(r) || has
}

// baseline is the invariant floor (the original needsApproval). lifted is true only when the account owner lifted
// the safety floor of this action's category for this agent: then the always-approve list no longer asks for it
// (invariant 1 of section 3); high risk and the agent's autonomy still do.
func (p *PolicyService) baseline(a domain.Agent, tool, action, risk string, lifted bool) (bool, string, string) {
	switch {
	case strings.EqualFold(risk, "high"):
		return true, "baseline.risk_high", "the runtime flagged this action as high risk"
	case p.Cfg.ApprovalActions[action] && !lifted:
		return true, "baseline.approval_action:" + action, fmt.Sprintf("action %s is on the always-approve list", action)
	case a.Autonomy == "suggest" || a.Autonomy == "approve_each":
		return true, "baseline.autonomy:" + a.Autonomy, fmt.Sprintf("agent autonomy %s requires approval", a.Autonomy)
	}
	return false, "", ""
}

// RuleDeptNothingLeaves is the rule id of a department that requires approval for everything that leaves.
const RuleDeptNothingLeaves = "dept.nothing_leaves"

// deptStrict applies the switch "Nada sale sin aprobación" of the department of the agent: every action that is not
// internal work (messages, publications, payments, contracts, purchases, anything unknown) needs a person, at any level
// of autonomy. Reading and internal work are not touched. Caller holds p.mu.
func (p *PolicyService) deptStrict(ctx context.Context, org string, in PolicyInput) (bool, string) {
	if p.NothingLeaves == nil || policy.ActionKind(in.Tool, in.Action, in.Args) == policy.KindInternal {
		return false, ""
	}
	strict, err := p.NothingLeaves(ctx, org, in.Agent.ID)
	switch {
	case err != nil:
		return true, "the rules of the department could not be read; approval required"
	case strict:
		return true, "the department requires approval for everything that leaves"
	}
	return false, ""
}

func mapAutonomy(a string) policy.Autonomy {
	switch a {
	case "suggest", "approve_each":
		// The engine treats suggest as "deny"; here suggest has always meant
		// "a human decides", so both ask for approval.
		return policy.AutonomyApproveEach
	case "autonomous":
		return policy.AutonomyAutonomous
	}
	return policy.AutonomyRules
}

// floorLifted reports whether the call's category is a safety-floor category the owner lifted for this agent.
func floorLifted(r catalog.PackRules, in PolicyInput) bool {
	ap, ok := r.Permissions.For(in.Agent.ID)
	if !ok {
		return false
	}
	k := policy.ActionKind(in.Tool, in.Action, in.Args)
	return policy.IsFloor(k) && ap.Lifted(k)
}

func (p *PolicyService) engineConfig(r catalog.PackRules, in PolicyInput) policy.Config {
	agent := in.Agent
	var g policy.Governance
	if r.Governance != nil {
		g = *r.Governance
	}
	always := make([]string, 0, len(p.Cfg.ApprovalActions)+len(r.AlwaysApprove))
	for a := range p.Cfg.ApprovalActions {
		always = append(always, a)
	}
	slices.Sort(always)
	always = append(always, r.AlwaysApprove...)
	lifted := floorLifted(r, in)
	if lifted {
		// The owner lifted the floor of this category for this agent: the always-approve lists stop asking for
		// this action (and only for it). Amount threshold, deny, limits and double approval still apply.
		tool, action := policy.NormalizeName(in.Tool), policy.NormalizeName(in.Action)
		keep := always[:0:0]
		for _, a := range always {
			n := policy.NormalizeName(a)
			if m, _ := path.Match(n, action); m {
				continue
			}
			if m, _ := path.Match(n, tool+"."+action); m {
				continue
			}
			keep = append(keep, a)
		}
		always = keep
	}
	cfg := policy.Config{
		Org:      policy.OrgRules{AlwaysApprove: always, DenyActions: g.DenyActions, ApprovalAmount: r.ApprovalAmountUSD},
		Autonomy: map[string]policy.Autonomy{agent.ID: mapAutonomy(agent.Autonomy)},
		// Without a grant the engine denies. Which agent may use which tool is
		// the job of the tool grants and the gateway; here every agent starts
		// allowed and the rules below only restrict.
		Grants: []policy.Grant{{ID: "org.default", Agent: "*", Tool: "*", Action: "*", Effect: policy.EffectAllow}},
		Limits: g.EngineLimits(),
	}
	if g.NewRecipient {
		cfg.Grants = append(cfg.Grants, policy.Grant{ID: "org.new_recipient", Agent: "*", Tool: "*", Action: "*", Effect: policy.EffectRequireApproval,
			When: policy.Conditions{Recipient: policy.RecipientNew}, Description: "the recipient is not a known contact"})
	}
	if len(g.ApprovalCategories) > 0 {
		cfg.Grants = append(cfg.Grants, policy.Grant{ID: "org.categories", Agent: "*", Tool: "*", Action: "*", Effect: policy.EffectRequireApproval,
			When: policy.Conditions{Categories: g.ApprovalCategories}, Description: "the action touches a category that needs approval"})
	}
	if ap, ok := r.Permissions.For(agent.ID); ok {
		// The agent's approval permissions, as grants and limits of this same engine (no second engine).
		kind := policy.ActionKind(in.Tool, in.Action, in.Args)
		if _, ok := r.Permissions.ScopeAllows(agent.ID, in.projectID, in.batchID, kind, time.Now()); ok {
			ap = ap.WithNever(kind) // "in this project / batch do not ask for <kind>"; the floor still asks
		}
		gs, ls := policy.PermissionRules(agent.ID, permissionLevel(agent.Autonomy), ap, kind)
		cfg.Grants = append(cfg.Grants, gs...)
		cfg.Limits = append(cfg.Limits, ls...)
	}
	return cfg
}

// permissionLevel is the level the permission rules read: suggest and approve_each ask for everything anyway.
func permissionLevel(a string) policy.Autonomy {
	switch a {
	case "autonomous":
		return policy.AutonomyAutonomous
	case "rules":
		return policy.AutonomyRules
	}
	return policy.AutonomyApproveEach
}

func (p *PolicyService) forOrg(org string) *orgPolicy {
	if p.orgs == nil {
		p.orgs = map[string]*orgPolicy{}
	}
	op := p.orgs[org]
	if op == nil {
		op = &orgPolicy{contacts: &contactSwitch{}}
		p.orgs[org] = op
	}
	return op
}

// prepare loads the organization rules into the org's engine (counters of the
// windowed limits are kept across reloads). Caller holds p.mu.
func (p *PolicyService) prepare(ctx context.Context, org string, in PolicyInput) (*policy.Engine, catalog.PackRules, error) {
	st, err := p.Store.GetOrgSettings(ctx, org)
	if err != nil {
		return nil, catalog.PackRules{}, err
	}
	rules := st.Rules
	op := p.forOrg(org)
	var g policy.Governance
	if rules.Governance != nil {
		g = *rules.Governance
	}
	op.contacts.set(policy.NewStaticContacts(g))
	if p.scopeOf != nil && rules.Permissions != nil && len(rules.Permissions.Scopes) > 0 {
		if rid := RequestIDFrom(ctx); rid != "" {
			if pid, bid, active := p.scopeOf(ctx, org, rid); active {
				in.projectID, in.batchID = pid, bid
			}
		}
	}
	cfg := p.engineConfig(rules, in)
	if op.eng == nil {
		eng, err := policy.NewEngine(cfg, op.contacts)
		if err != nil {
			return nil, rules, err
		}
		// The persisted usage must be loaded before the first decision: an
		// unreadable snapshot fails like unreadable rules (towards a human)
		// instead of silently starting the windows from zero.
		if err := p.loadUsage(ctx, org, eng); err != nil {
			return nil, rules, err
		}
		op.eng = eng
		return eng, rules, nil
	}
	if err := op.eng.SetConfig(cfg); err != nil {
		return nil, rules, err
	}
	return op.eng, rules, nil
}

func identityOf(org string, in PolicyInput) policy.AgentIdentity {
	return policy.AgentIdentity{OrgID: org, AgentID: in.Agent.ID, OnBehalfOf: in.RequestedBy}
}

func callOf(in PolicyInput) policy.ToolCall {
	return policy.ToolCall{Tool: in.Tool, Action: in.Action, Args: in.Args, Risk: in.Risk}
}

// Decide returns the verdict for one tool request. A price that the company's price list refuses (expired, unknown,
// below the floor) is denied whatever else the rules said (salesguard.go).
func (p *PolicyService) Decide(ctx context.Context, in PolicyInput) PolicyVerdict {
	v := p.decide(ctx, in)
	if p.SalesGuard != nil && !v.Denied() && !policy.IsReadOnly(in.Action) {
		org := OrgFrom(ctx, p.Cfg.OrgID)
		if deny, rule, why := p.SalesGuard(ctx, org, RequestOfficeFrom(ctx), in); deny {
			v.Effect, v.RuleID, v.Reason = string(policy.EffectDeny), rule, why
			v.Trace = append(v.Trace, rule)
		}
	}
	return v
}

func (p *PolicyService) decide(ctx context.Context, in PolicyInput) PolicyVerdict {
	org := OrgFrom(ctx, p.Cfg.OrgID)
	v := PolicyVerdict{Effect: string(policy.EffectAllow), RequiredApprovals: 1, Source: "baseline", Autonomy: in.Agent.Autonomy}
	id, call := identityOf(org, in), callOf(in)
	v.ArgsHash = policy.Fingerprint(id, call)
	if a, ok := policy.MaxAmount(in.Args); ok {
		v.Amount = &a
	}

	p.mu.Lock()
	defer p.mu.Unlock()
	eng, rules, err := p.prepare(ctx, org, in)
	if need, rule, why := p.baseline(in.Agent, in.Tool, in.Action, in.Risk, err == nil && floorLifted(rules, in)); need {
		v.Effect, v.RuleID, v.Reason = string(policy.EffectRequireApproval), rule, why
	}
	if err != nil {
		// Fail towards a human: rules that cannot be read must not become "allow".
		v.Source = "engine"
		if v.Effect == string(policy.EffectAllow) {
			v.Effect, v.RuleID, v.Reason = string(policy.EffectRequireApproval), "policy.unavailable", "organization rules could not be loaded; approval required"
		}
		v.NoSelfApproval = v.NeedsApproval() // the one who asks does not approve, by default
		return v
	}
	if v.Allowed() {
		if need, why := p.deptStrict(ctx, org, in); need {
			v.Effect, v.RuleID, v.Reason = string(policy.EffectRequireApproval), RuleDeptNothingLeaves, why
		}
	}
	if !applies(rules, in.Agent.ID) {
		applyPricing(&v, rules.Governance, in) // discount and margin rules apply to every company, with their defaults
		p.applyAuthority(ctx, org, &v, rules.Governance, in)
		v.NoSelfApproval = v.NeedsApproval() && rules.Governance.SelfApprovalForbidden()
		return v
	}
	v.Source = "engine"
	d := eng.Evaluate(ctx, id, call)
	v.Trace = d.Trace
	eff := d.Verdict()
	if d.Deny && d.RuleID == "call.invalid" {
		eff = string(policy.EffectRequireApproval) // odd tool names go to a human, they are not blocked
	}
	if rank(eff) > rank(v.Effect) {
		v.Effect, v.RuleID, v.Reason = eff, d.RuleID, d.Reason
	}
	if rules.Governance != nil && rules.Governance.HasAccessRules() {
		// RBAC + ABAC: deny overrides, whatever the rules above allowed (access_flow.go)
		mergeAccess(&v, rules.Governance.EvalAccess(p.accessSubject(ctx, org, in), false))
	}
	var req policy.Requirements
	req.RequiredApprovals = 1
	req.NoSelfApproval = true // the one who asks does not approve, unless the direction turned it off
	if rules.Governance != nil {
		req = rules.Governance.RequirementsFor(in.Tool, in.Action, in.Args, in.Risk)
	}
	if req.TierRule != "" && v.Allowed() {
		v.Effect, v.RuleID, v.Reason = string(policy.EffectRequireApproval), req.TierRule, "the amount is above an approval tier"
	}
	if req.RequiredApprovals > 1 && !v.Denied() {
		// Double approval is a hard requirement: no autonomy level skips it.
		if v.Allowed() || (req.TierRule != "" && v.RuleID == req.TierRule) || strings.HasPrefix(v.RuleID, "baseline.") {
			v.Effect, v.RuleID, v.Reason = string(policy.EffectRequireApproval), req.DualRule, "double approval is required for this action"
		}
		v.Trace = append(v.Trace, req.DualRule)
	}
	if v.NeedsApproval() {
		v.RequiredRole, v.RequiredApprovals, v.NoSelfApproval = req.RequiredRole, max(req.RequiredApprovals, 1), req.NoSelfApproval
		v.ApproverKind, v.ApproverRef, v.DeadlineHours = string(req.Approver.Kind), req.Approver.Ref, req.DeadlineHours
	}
	applyPricing(&v, rules.Governance, in)
	p.applyAuthority(ctx, org, &v, rules.Governance, in)
	return v
}

// applyPricing adds what the discount and margin rules ask (policy/pricing.go): approval when the call states a
// discount above a tier or a margin under the minimum, by the approver of that tier when it is more senior than the
// one already named. It never lowers a decision.
func applyPricing(v *PolicyVerdict, g *policy.Governance, in PolicyInput) {
	if v.Denied() {
		return
	}
	pc := g.PriceRequirement(in.Tool, in.Action, in.Args)
	if !pc.Triggered {
		return
	}
	if v.Allowed() {
		v.Effect, v.RuleID, v.Reason = string(policy.EffectRequireApproval), pc.Rule, pc.Reason
		if pc.Card != "" {
			v.Reason += "\n" + pc.Card
		}
		v.RequiredApprovals, v.NoSelfApproval = max(v.RequiredApprovals, 1), g.SelfApprovalForbidden()
	}
	v.Trace = append(v.Trace, pc.Rule)
	have := policy.Approver{Kind: policy.ApproverKind(v.ApproverKind), Ref: v.ApproverRef}
	if pc.Approver.Rank() > have.Rank() {
		v.ApproverKind, v.ApproverRef = string(pc.Approver.Kind), pc.Approver.Ref
		if pc.DeadlineHours > 0 {
			v.DeadlineHours = pc.DeadlineHours
		}
	}
}

// Reserve records the usage of an action that is about to run without approval
// against the windowed limits. The decision to run was already taken by
// Decide; this only fails when a concurrent call used the last slot meanwhile.
func (p *PolicyService) Reserve(ctx context.Context, in PolicyInput) PolicyVerdict {
	org := OrgFrom(ctx, p.Cfg.OrgID)
	v := PolicyVerdict{Effect: string(policy.EffectAllow), RequiredApprovals: 1, Source: "baseline", Autonomy: in.Agent.Autonomy}
	p.mu.Lock()
	defer p.mu.Unlock()
	eng, rules, err := p.prepare(ctx, org, in)
	if err != nil || !applies(rules, in.Agent.ID) {
		return v
	}
	v.Source = "engine"
	if d := eng.EvaluateAndReserve(ctx, identityOf(org, in), callOf(in)); !d.Allow {
		v.Effect, v.RuleID, v.Reason = d.Verdict(), d.RuleID, d.Reason
		if d.RequireApproval {
			v.Effect = string(policy.EffectDeny) // it was decided as allowed a moment ago: do not run it
		}
	} else {
		p.saveUsage(ctx, org, eng)
	}
	return v
}

// Recheck re-validates an approved request at execution time (rules or limits
// may have changed while it waited). Approval satisfies "require approval"
// only: a deny rule or an exhausted limit still stops it. Each approval can be
// used once.
func (p *PolicyService) Recheck(ctx context.Context, in PolicyInput, approvalID string, approvers []string) PolicyVerdict {
	org := OrgFrom(ctx, p.Cfg.OrgID)
	v := PolicyVerdict{Effect: string(policy.EffectAllow), RequiredApprovals: 1, Source: "baseline", Autonomy: in.Agent.Autonomy}
	p.mu.Lock()
	defer p.mu.Unlock()
	eng, rules, err := p.prepare(ctx, org, in)
	if err != nil {
		v.Effect, v.RuleID, v.Reason, v.Source = string(policy.EffectDeny), "policy.unavailable", "organization rules could not be loaded; the approved action was not run", "engine"
		return v
	}
	if !applies(rules, in.Agent.ID) {
		return v
	}
	v.Source = "engine"
	if rules.Governance != nil && rules.Governance.HasAccessRules() {
		// the rules may have changed while the approval waited: a deny still stops it
		if ar := rules.Governance.EvalAccess(p.accessSubject(ctx, org, in), false); ar.Denied() {
			v.Effect, v.RuleID, v.Reason = string(policy.EffectDeny), ar.RuleID, ar.Reason
			return v
		}
	}
	id, call := identityOf(org, in), callOf(in)
	tok := policy.ApprovalToken{ApprovalID: approvalID, ApprovedBy: strings.Join(approvers, "+"), Fingerprint: policy.Fingerprint(id, call)}
	if d := eng.EvaluateApproved(ctx, id, call, tok); !d.Allow {
		v.Effect, v.RuleID, v.Reason = d.Verdict(), d.RuleID, d.Reason
		if d.RequireApproval {
			v.Effect = string(policy.EffectDeny)
		}
	} else {
		p.saveUsage(ctx, org, eng)
	}
	return v
}

// loadUsage restores the persisted usage of the windowed limits into a new engine.
func (p *PolicyService) loadUsage(ctx context.Context, org string, eng *policy.Engine) error {
	if p.Counters == nil {
		return nil
	}
	b, err := p.Counters.LoadCounters(ctx, org, counters.ScopePolicyLimits)
	if err != nil {
		return fmt.Errorf("load windowed limit counters: %w", err)
	}
	if len(b) == 0 {
		return nil
	}
	var u map[string][]policy.UsageEvent
	if err := json.Unmarshal(b, &u); err != nil {
		return fmt.Errorf("decode windowed limit counters: %w", err)
	}
	eng.RestoreUsage(u)
	return nil
}

// saveUsage persists the usage after it changed. A failure keeps the counters
// correct in this process (only a restart would forget them) and is logged.
// Caller holds p.mu, so snapshots of one process are written in order.
func (p *PolicyService) saveUsage(ctx context.Context, org string, eng *policy.Engine) {
	if p.Counters == nil {
		return
	}
	b, err := json.Marshal(eng.UsageSnapshot())
	if err == nil {
		err = p.Counters.SaveCounters(context.WithoutCancel(ctx), org, counters.ScopePolicyLimits, b)
	}
	if err != nil {
		log := p.Log
		if log == nil {
			log = slog.Default()
		}
		log.Warn("persist windowed limit counters", "org", org, "err", err)
	}
}

// argKeys returns the sorted argument names of a tool call: the audit trail
// records which fields were sent, never their values.
func argKeys(args map[string]any) []string {
	keys := make([]string, 0, len(args))
	for k := range args {
		keys = append(keys, k)
	}
	slices.Sort(keys)
	return keys
}
