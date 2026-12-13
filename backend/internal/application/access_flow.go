package application

import (
	"context"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

// RBAC + ABAC access rules (policy/access.go) as the orchestrator uses them: the requester is resolved by the
// server (never from the request), the resource attributes come from the call, and the verdict is merged with the
// rest of the policy by strictness (deny overrides). READ calls go through the same rules (DecideRead) with a fast
// path: an organization without access rules costs one cached lookup.

// RequesterResolver tells who a person is for the access rules: role(s), direction functions, kind and department
// path (root first), plus the department path of the agent. With an empty user it returns only the agent's side.
// It must fail (not guess) when it cannot read.
type RequesterResolver func(ctx context.Context, org, user string, agent domain.Agent) (policy.Requester, error)

// ResourceLabeler returns the sensitivity labels of what a call touches from a trusted source (a classifier, the
// labels of a file). Optional.
type ResourceLabeler func(ctx context.Context, org string, in PolicyInput) []string

// accessTTL is how long the rules of an organization are cached for the READ fast path.
const accessTTL = 3 * time.Second

type accessEntry struct {
	g    *policy.Governance // nil when the organization has no access rules
	till time.Time
}

// accessCache has its own lock: Decide holds PolicyService.mu while it asks for the subject.
type accessCache struct {
	mu         sync.Mutex
	m          map[string]accessEntry
	requesters RequesterResolver
	labeler    ResourceLabeler
}

// SetRequesterResolver installs how to read the requester (nil: person conditions see an unreadable person).
func (p *PolicyService) SetRequesterResolver(f RequesterResolver) {
	p.access.mu.Lock()
	p.access.requesters = f
	p.access.mu.Unlock()
}

// SetResourceLabeler installs the trusted labels of resources.
func (p *PolicyService) SetResourceLabeler(f ResourceLabeler) {
	p.access.mu.Lock()
	p.access.labeler = f
	p.access.mu.Unlock()
}

// InvalidateAccessCache forgets the cached rules of an organization (call it after saving rules).
func (p *PolicyService) InvalidateAccessCache(org string) {
	p.access.mu.Lock()
	delete(p.access.m, org)
	p.access.mu.Unlock()
}

// accessGovernance returns the governance when it has access rules, through the cache.
func (p *PolicyService) accessGovernance(ctx context.Context, org string) (*policy.Governance, error) {
	now := time.Now()
	p.access.mu.Lock()
	if e, ok := p.access.m[org]; ok && now.Before(e.till) {
		p.access.mu.Unlock()
		return e.g, nil
	}
	p.access.mu.Unlock()
	st, err := p.Store.GetOrgSettings(ctx, org)
	if err != nil {
		return nil, err
	}
	var g *policy.Governance
	if st.Rules.Governance != nil && st.Rules.Governance.HasAccessRules() {
		g = st.Rules.Governance
	}
	p.access.mu.Lock()
	if p.access.m == nil {
		p.access.m = map[string]accessEntry{}
	}
	p.access.m[org] = accessEntry{g: g, till: now.Add(accessTTL)}
	p.access.mu.Unlock()
	return g, nil
}

// accessSubject builds the subject of a call. A failure to resolve the person is reported as an unreadable person.
func (p *PolicyService) accessSubject(ctx context.Context, org string, in PolicyInput) policy.AccessSubject {
	p.access.mu.Lock()
	resolve, labeler := p.access.requesters, p.access.labeler
	p.access.mu.Unlock()
	s := policy.AccessSubject{Agent: in.Agent.ID, Tool: in.Tool, Action: in.Action, Args: in.Args, Connector: in.Tool}
	switch {
	case strings.TrimSpace(in.RequestedBy) == "":
		s.Requester = policy.Requester{Anonymous: true}
		if resolve != nil { // the agent's department still counts
			if r, err := resolve(ctx, org, "", in.Agent); err == nil {
				r.Anonymous = true
				s.Requester = r
			}
		}
	case resolve == nil:
		s.Requester = policy.Requester{ID: in.RequestedBy, Unreadable: true}
	default:
		r, err := resolve(ctx, org, in.RequestedBy, in.Agent)
		if err != nil {
			r = policy.Requester{ID: in.RequestedBy, Unreadable: true}
		}
		s.Requester = r
	}
	if labeler != nil {
		s.Labels = labeler(ctx, org, in)
	}
	return s
}

// mergeAccess adds the verdict of the access rules to v: it can only make it stricter.
func mergeAccess(v *PolicyVerdict, ar policy.AccessResult) {
	if ar.Effect == policy.EffectAllow {
		return
	}
	v.Trace = append(v.Trace, ar.Matched...)
	if rank(string(ar.Effect)) > rank(v.Effect) {
		v.Effect, v.RuleID, v.Reason = string(ar.Effect), ar.RuleID, ar.Reason
	}
}

// DecideRead judges a READ call (a connection read between runtime turns). Reads have no baseline: only the access
// rules can stop them. A rule that asks for approval cannot pause a read in the middle of a turn, so it blocks the
// read and says so (the person can ask for the action instead).
func (p *PolicyService) DecideRead(ctx context.Context, in PolicyInput) PolicyVerdict {
	org := OrgFrom(ctx, p.Cfg.OrgID)
	v := PolicyVerdict{Effect: string(policy.EffectAllow), RequiredApprovals: 1, Source: "baseline", Autonomy: in.Agent.Autonomy}
	g, err := p.accessGovernance(ctx, org)
	if err != nil {
		// Fail towards a human, like Decide: rules that cannot be read must not become "allow".
		v.Effect, v.RuleID, v.Reason, v.Source = string(policy.EffectDeny), "policy.unavailable", "organization rules could not be loaded; the read was not run", "engine"
		return v
	}
	if g == nil {
		return v // fast path: no access rules
	}
	v.Source = "engine"
	subj := p.accessSubject(ctx, org, in)
	subj.Class = policy.ClassRead // the gateway routed it as a read
	mergeAccess(&v, g.EvalAccess(subj, false))
	if v.NeedsApproval() {
		v.Effect = string(policy.EffectDeny)
		v.Reason = "a read that an access rule sends to approval cannot wait inside a turn: " + v.Reason
	}
	return v
}

// Explanation is the answer to "why was this allowed or denied".
type Explanation struct {
	Verdict PolicyVerdict       `json:"verdict"`
	Access  policy.AccessResult `json:"access"`
	// Requester is what the server knows about the person (never the request's claim).
	Requester policy.Requester `json:"requester"`
	Class     policy.CapClass  `json:"class"`
}

// Explain runs the decision for a hypothetical or past call and reports every layer: the verdict, the access rules
// one by one (matched or not and why), and the requester as the server resolves them. It records nothing.
func (p *PolicyService) Explain(ctx context.Context, in PolicyInput, read bool) Explanation {
	org := OrgFrom(ctx, p.Cfg.OrgID)
	out := Explanation{Class: policy.ClassOf(in.Action)}
	if read {
		out.Class = policy.ClassRead
		out.Verdict = p.DecideRead(ctx, in)
	} else {
		out.Verdict = p.Decide(ctx, in)
	}
	out.Access = policy.AccessResult{Effect: policy.EffectAllow}
	st, err := p.Store.GetOrgSettings(ctx, org)
	if err != nil || st.Rules.Governance == nil {
		return out
	}
	subj := p.accessSubject(ctx, org, in)
	if read {
		subj.Class = policy.ClassRead
	}
	out.Requester = subj.Requester
	out.Access = st.Rules.Governance.EvalAccess(subj, true)
	return out
}
