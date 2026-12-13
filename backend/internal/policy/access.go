package policy

import (
	"fmt"
	"path"
	"slices"
	"sort"
	"strings"
)

// Access rules (RBAC + ABAC). A rule says "when THIS person asks THIS agent to do THIS to THAT resource, deny it or
// ask for approval". They live in Governance.AccessRules (data, next to the other approval rules) and obey the
// same principle as everything in Governance: they can only ADD supervision.
//
//   - Deny overrides: every enabled rule is evaluated; the strictest effect wins (deny > require_approval). The order
//     of the list never matters. Among rules of the same effect the one with the lowest id is reported first, so the
//     explanation is stable.
//   - There is no "allow" rule. An older broad rule (a known domain, an amount tier, an agent's permission) can
//     open a path for an employee, but it can never override an access rule that denies a contractor.
//   - An organization without access rules pays nothing: EvalAccess returns at once.

// CapClass is the class of capability of a call, from harmless to irreversible.
type CapClass string

const (
	ClassRead        CapClass = "READ"
	ClassDraft       CapClass = "DRAFT"
	ClassWrite       CapClass = "WRITE"
	ClassDestructive CapClass = "DESTRUCTIVE"
)

// Valid reports whether c is a known class.
func (c CapClass) Valid() bool {
	return c == ClassRead || c == ClassDraft || c == ClassWrite || c == ClassDestructive
}

var destructiveWords = []string{"delete", "remove", "purge", "drop", "erase", "wipe", "destroy", "revoke", "cancel", "terminate", "fire", "truncate", "archive"}

// ClassOf derives the class of an action from its name. Unknown actions are WRITE (fail-safe: never READ by default).
func ClassOf(action string) CapClass {
	a := NormalizeName(action)
	for _, p := range []string{"draft", "preview"} {
		if a == p || strings.HasPrefix(a, p+"_") {
			return ClassDraft
		}
	}
	for _, w := range destructiveWords {
		if a == w || strings.HasPrefix(a, w+"_") || strings.HasSuffix(a, "_"+w) {
			return ClassDestructive
		}
	}
	if IsReadOnly(a) {
		return ClassRead
	}
	return ClassWrite
}

// Requester is who asks, as the server knows them (never taken from the request).
type Requester struct {
	ID string
	// Anonymous: no person is behind the call (a schedule, a trigger, the demo). Conditions about the person do not
	// match: there is nobody to restrict.
	Anonymous bool
	// Unreadable: a person is behind the call but their data could not be read. Conditions about the person MATCH
	// (fail towards supervision).
	Unreadable bool
	Roles      []string // platform role and any office role ("owner", "admin", "member", "lead"...)
	Functions  []string // direction functions ("business", "platform", "compliance", "finance")
	Kind       string   // employee | contractor | external | auditor ("" = employee)
	// DeptPath is the requester's department from the root down to it (the last element is the department itself).
	DeptPath []string
	// AgentDeptPath is the same for the agent's department.
	AgentDeptPath []string
}

// AccessSubject is one call to judge.
type AccessSubject struct {
	Requester Requester
	Agent     string
	Tool      string
	Action    string
	Args      map[string]any
	// Connector defaults to the tool.
	Connector string
	// Class defaults to ClassOf(action).
	Class CapClass
	// Labels are the sensitivity labels of the resource, from a trusted source (plus the "sensitivity"/"labels"
	// the call declares, which can only add restrictions).
	Labels []string
}

// AccessWhen are the conditions of a rule. All the ones set must hold; a list matches when any of its items does.
type AccessWhen struct {
	// Requester (RBAC).
	Roles        []string `json:"roles,omitempty"`
	NotRoles     []string `json:"not_roles,omitempty"`
	Functions    []string `json:"functions,omitempty"`
	NotFunctions []string `json:"not_functions,omitempty"`
	Kinds        []string `json:"kinds,omitempty"`
	NotKinds     []string `json:"not_kinds,omitempty"`
	// Departments (ids). With Branch the rule covers each one AND every department below it ("this branch").
	// DeptOf says whose department: "requester" (default) or "agent".
	Departments []string `json:"departments,omitempty"`
	Branch      bool     `json:"branch,omitempty"`
	DeptOf      string   `json:"dept_of,omitempty"`
	// Resource (ABAC).
	Connectors []string   `json:"connectors,omitempty"` // globs over the connector (tool)
	Classes    []CapClass `json:"classes,omitempty"`
	Labels     []string   `json:"labels,omitempty"` // data sensitivity labels ("confidential", "pii"...)
	// AmountAbove / AmountAtMost have the meaning they have in Conditions.
	AmountAbove  *float64 `json:"amount_above,omitempty"`
	AmountAtMost *float64 `json:"amount_at_most,omitempty"`
	// RecipientDomains: some recipient is in one of these domains. RecipientNotIn: some recipient is OUTSIDE all of
	// these domains (an external recipient); a call with no recognizable recipient counts as outside.
	RecipientDomains []string `json:"recipient_domains,omitempty"`
	RecipientNotIn   []string `json:"recipient_not_in,omitempty"`
}

func (w AccessWhen) hasRequesterCond() bool {
	n := len(w.Roles) + len(w.NotRoles) + len(w.Functions) + len(w.NotFunctions) + len(w.Kinds) + len(w.NotKinds)
	if w.DeptOf != "agent" {
		n += len(w.Departments)
	}
	return n > 0
}

func (w AccessWhen) isZero() bool {
	return !w.hasRequesterCond() && len(w.Connectors) == 0 && len(w.Classes) == 0 && len(w.Labels) == 0 &&
		w.AmountAbove == nil && w.AmountAtMost == nil && len(w.RecipientDomains) == 0 && len(w.RecipientNotIn) == 0
}

// AccessRule is one RBAC/ABAC rule. Agent, Tool and Action are globs ("" = "*").
type AccessRule struct {
	ID          string     `json:"id"`
	Description string     `json:"description,omitempty"`
	Effect      Effect     `json:"effect"` // deny | require_approval
	Agent       string     `json:"agent,omitempty"`
	Tool        string     `json:"tool,omitempty"`
	Action      string     `json:"action,omitempty"`
	When        AccessWhen `json:"when,omitempty"`
	Disabled    bool       `json:"disabled,omitempty"`
}

// MaxAccessRules bounds the list (every call walks it).
const MaxAccessRules = 100

var validKinds = []string{"employee", "contractor", "external", "auditor"}

func validateAccessRules(rules []AccessRule) error {
	if len(rules) > MaxAccessRules {
		return fmt.Errorf("policy: at most %d access rules", MaxAccessRules)
	}
	seen := map[string]bool{}
	for _, r := range rules {
		if strings.TrimSpace(r.ID) == "" || seen[r.ID] {
			return fmt.Errorf("policy: access rule needs a unique id (%q)", r.ID)
		}
		seen[r.ID] = true
		if r.Effect != EffectDeny && r.Effect != EffectRequireApproval {
			return fmt.Errorf("policy: access rule %q: the effect is deny or require_approval (a rule can only add control)", r.ID)
		}
		for _, p := range []string{r.Agent, r.Tool, r.Action} {
			if _, err := path.Match(p, "x"); err != nil {
				return fmt.Errorf("policy: access rule %q has a bad pattern %q", r.ID, p)
			}
		}
		for _, p := range r.When.Connectors {
			if _, err := path.Match(p, "x"); err != nil {
				return fmt.Errorf("policy: access rule %q has a bad connector pattern %q", r.ID, p)
			}
		}
		for _, k := range append(slices.Clone(r.When.Kinds), r.When.NotKinds...) {
			if !slices.Contains(validKinds, strings.ToLower(k)) {
				return fmt.Errorf("policy: access rule %q: unknown kind of person %q", r.ID, k)
			}
		}
		for _, f := range append(slices.Clone(r.When.Functions), r.When.NotFunctions...) {
			if !slices.Contains([]string{"business", "platform", "compliance", "finance"}, strings.ToLower(f)) {
				return fmt.Errorf("policy: access rule %q: unknown function %q", r.ID, f)
			}
		}
		for _, c := range r.When.Classes {
			if !c.Valid() {
				return fmt.Errorf("policy: access rule %q: unknown class %q", r.ID, c)
			}
		}
		if r.When.DeptOf != "" && r.When.DeptOf != "requester" && r.When.DeptOf != "agent" {
			return fmt.Errorf("policy: access rule %q: dept_of is requester or agent", r.ID)
		}
		if r.When.Branch && len(r.When.Departments) == 0 {
			return fmt.Errorf("policy: access rule %q: branch needs departments", r.ID)
		}
		w := r.When
		if (w.AmountAbove != nil && *w.AmountAbove < 0) || (w.AmountAtMost != nil && *w.AmountAtMost < 0) {
			return fmt.Errorf("policy: access rule %q: negative amount", r.ID)
		}
		// A rule that matches every call of every person is almost certainly a mistake (it would stop the company).
		if w.isZero() && star(r.Agent) && star(r.Tool) && star(r.Action) {
			return fmt.Errorf("policy: access rule %q would apply to every call; narrow it down", r.ID)
		}
	}
	return nil
}

func star(p string) bool { return p == "" || p == "*" }

// HasAccessRules reports whether any enabled access rule exists (the fast path of every call).
func (g Governance) HasAccessRules() bool {
	for _, r := range g.AccessRules {
		if !r.Disabled {
			return true
		}
	}
	return false
}

// RuleEval is how one rule judged a call (the explanation).
type RuleEval struct {
	ID          string `json:"id"`
	Description string `json:"description,omitempty"`
	Effect      Effect `json:"effect"`
	Matched     bool   `json:"matched"`
	// Why lists the conditions that held (when matched) or the first that did not (when not).
	Why []string `json:"why,omitempty"`
}

// AccessResult is the verdict of the access rules for one call.
type AccessResult struct {
	Effect  Effect   `json:"effect"` // allow when no rule matched
	RuleID  string   `json:"rule_id,omitempty"`
	Reason  string   `json:"reason,omitempty"`
	Matched []string `json:"matched,omitempty"` // every rule that matched, strictest first
	// Evals is filled only when explaining.
	Evals []RuleEval `json:"evals,omitempty"`
}

// Denied / NeedsApproval are convenience predicates.
func (a AccessResult) Denied() bool        { return a.Effect == EffectDeny }
func (a AccessResult) NeedsApproval() bool { return a.Effect == EffectRequireApproval }

type accessCtx struct {
	s        AccessSubject
	class    CapClass
	conn     string
	f        facts
	factsSet bool
	labels   map[string]bool
}

func (c *accessCtx) facts() facts {
	if !c.factsSet {
		c.f, c.factsSet = analyze(c.s.Args), true
	}
	return c.f
}

// declaredLabels reads the labels the call itself declares ("sensitivity", "labels", "classification"): they can only
// add restrictions, since an access rule can only restrict.
func declaredLabels(args map[string]any) []string {
	var out []string
	for _, k := range []string{"sensitivity", "labels", "label", "classification", "data_classification"} {
		switch v := args[k].(type) {
		case string:
			for _, p := range strings.FieldsFunc(v, func(r rune) bool { return r == ',' || r == ';' || r == '|' }) {
				out = append(out, p)
			}
		case []any:
			for _, x := range v {
				if s, ok := x.(string); ok {
					out = append(out, s)
				}
			}
		case []string:
			out = append(out, v...)
		}
	}
	return out
}

// EvalAccess evaluates the access rules for a call. With explain it also returns how every rule judged it.
func (g Governance) EvalAccess(s AccessSubject, explain bool) AccessResult {
	res := AccessResult{Effect: EffectAllow}
	if !g.HasAccessRules() {
		return res
	}
	c := &accessCtx{s: s, class: s.Class, conn: strings.ToLower(strings.TrimSpace(s.Connector)), labels: map[string]bool{}}
	tool, action := NormalizeName(s.Tool), NormalizeName(s.Action)
	if c.class == "" {
		c.class = ClassOf(action)
	}
	if c.conn == "" {
		c.conn = tool
	}
	for _, l := range append(slices.Clone(s.Labels), declaredLabels(s.Args)...) {
		if l = strings.ToLower(strings.TrimSpace(l)); l != "" {
			c.labels[l] = true
		}
	}
	type hit struct {
		r      AccessRule
		reason string
	}
	var hits []hit
	for _, r := range g.AccessRules {
		if r.Disabled {
			continue
		}
		ok, why := c.match(r, tool, action)
		if explain {
			res.Evals = append(res.Evals, RuleEval{ID: r.ID, Description: r.Description, Effect: r.Effect, Matched: ok, Why: why})
		}
		if ok {
			hits = append(hits, hit{r: r})
		}
	}
	if len(hits) == 0 {
		return res
	}
	// strictest first, then by id: independent of the order of the list
	sort.SliceStable(hits, func(i, j int) bool {
		if ri, rj := hits[i].r.Effect.Rank(), hits[j].r.Effect.Rank(); ri != rj {
			return ri > rj
		}
		return hits[i].r.ID < hits[j].r.ID
	})
	first := hits[0].r
	res.Effect, res.RuleID = first.Effect, "access:"+first.ID
	d := first.Description
	if d == "" {
		d = "rule " + first.ID
	}
	if first.Effect == EffectDeny {
		res.Reason = fmt.Sprintf("denied by an access rule for %s.%s: %s", tool, action, d)
	} else {
		res.Reason = fmt.Sprintf("%s.%s requires approval by an access rule: %s", tool, action, d)
	}
	for _, h := range hits {
		res.Matched = append(res.Matched, "access:"+h.r.ID)
	}
	if explain {
		sort.SliceStable(res.Evals, func(i, j int) bool { return res.Evals[i].ID < res.Evals[j].ID })
	}
	return res
}

func lowerAll(in []string) []string {
	out := make([]string, 0, len(in))
	for _, s := range in {
		out = append(out, strings.ToLower(strings.TrimSpace(s)))
	}
	return out
}

func anyIn(have []string, want []string) bool {
	w := lowerAll(want)
	for _, h := range have {
		if slices.Contains(w, strings.ToLower(strings.TrimSpace(h))) {
			return true
		}
	}
	return false
}

// match judges one rule. The second result explains: the conditions that held, or the one that failed.
func (c *accessCtx) match(r AccessRule, tool, action string) (bool, []string) {
	if p := r.Agent; !star(p) && !glob(p, c.s.Agent) {
		return false, []string{"agent " + c.s.Agent + " is not " + p}
	}
	if p := NormalizeName(r.Tool); !star(p) && !glob(p, tool) {
		return false, []string{"tool " + tool + " is not " + p}
	}
	if p := NormalizeName(r.Action); !star(p) && !glob(p, action) {
		return false, []string{"action " + action + " is not " + p}
	}
	w := r.When
	var why []string
	fail := func(s string) (bool, []string) { return false, []string{s} }
	rq := c.s.Requester
	if w.hasRequesterCond() {
		switch {
		case rq.Anonymous:
			return fail("no person is behind the call, so the conditions about the person do not apply")
		case rq.Unreadable:
			why = append(why, "the person could not be read: the rule applies to be safe")
		default:
			if len(w.Roles) > 0 && !anyIn(rq.Roles, w.Roles) {
				return fail("the person's role is not one of " + strings.Join(w.Roles, ", "))
			}
			if len(w.NotRoles) > 0 && anyIn(rq.Roles, w.NotRoles) {
				return fail("the person's role is excluded")
			}
			if len(w.Functions) > 0 && !anyIn(rq.Functions, w.Functions) {
				return fail("the person holds none of the functions " + strings.Join(w.Functions, ", "))
			}
			if len(w.NotFunctions) > 0 && anyIn(rq.Functions, w.NotFunctions) {
				return fail("the person holds an excluded function")
			}
			kind := strings.ToLower(strings.TrimSpace(rq.Kind))
			if kind == "" {
				kind = "employee"
			}
			if len(w.Kinds) > 0 && !slices.Contains(lowerAll(w.Kinds), kind) {
				return fail("the person is " + kind + ", not " + strings.Join(w.Kinds, "/"))
			}
			if len(w.NotKinds) > 0 && slices.Contains(lowerAll(w.NotKinds), kind) {
				return fail("the kind of person (" + kind + ") is excluded")
			}
			if len(w.Departments) > 0 && w.DeptOf != "agent" && !deptMatch(rq.DeptPath, w.Departments, w.Branch) {
				return fail("the person's department is not in " + strings.Join(w.Departments, ", "))
			}
			why = append(why, "the person matches ("+kind+")")
		}
	}
	if len(w.Departments) > 0 && w.DeptOf == "agent" {
		if !deptMatch(rq.AgentDeptPath, w.Departments, w.Branch) {
			return fail("the agent's department is not in " + strings.Join(w.Departments, ", "))
		}
		why = append(why, "the agent's department")
	}
	if len(w.Connectors) > 0 {
		ok := false
		for _, p := range w.Connectors {
			if glob(strings.ToLower(strings.TrimSpace(p)), c.conn) {
				ok = true
				break
			}
		}
		if !ok {
			return fail("the connector " + c.conn + " is not one of " + strings.Join(w.Connectors, ", "))
		}
		why = append(why, "connector "+c.conn)
	}
	if len(w.Classes) > 0 {
		if !slices.Contains(w.Classes, c.class) {
			return fail("the call is " + string(c.class))
		}
		why = append(why, "class "+string(c.class))
	}
	if len(w.Labels) > 0 {
		ok := false
		for _, l := range lowerAll(w.Labels) {
			if c.labels[l] {
				ok = true
				break
			}
		}
		if !ok {
			return fail("the data carries none of the labels " + strings.Join(w.Labels, ", "))
		}
		why = append(why, "labelled data")
	}
	if w.AmountAbove != nil {
		f := c.facts()
		m, ok := f.maxAmount()
		if !f.amountInvalid && !(ok && m > *w.AmountAbove) {
			return fail(fmt.Sprintf("the amount is not above %g", *w.AmountAbove))
		}
		why = append(why, fmt.Sprintf("amount above %g", *w.AmountAbove))
	}
	if w.AmountAtMost != nil {
		f := c.facts()
		m, ok := f.maxAmount()
		if f.amountInvalid || !ok || m > *w.AmountAtMost {
			return fail(fmt.Sprintf("the amount is not at most %g", *w.AmountAtMost))
		}
		why = append(why, fmt.Sprintf("amount at most %g", *w.AmountAtMost))
	}
	if len(w.RecipientDomains)+len(w.RecipientNotIn) > 0 {
		doms := recipientDomains(c.facts().recipients)
		if len(w.RecipientDomains) > 0 {
			ok := false
			for _, d := range doms {
				if slices.Contains(lowerAll(w.RecipientDomains), d) {
					ok = true
				}
			}
			if !ok {
				return fail("no recipient is in " + strings.Join(w.RecipientDomains, ", "))
			}
			why = append(why, "recipient in a listed domain")
		}
		if len(w.RecipientNotIn) > 0 {
			own := lowerAll(w.RecipientNotIn)
			outside := len(doms) == 0 && isOutbound(NormalizeName(c.s.Action)) // outbound with no readable recipient: outside
			for _, d := range doms {
				if !slices.Contains(own, d) {
					outside = true
				}
			}
			if !outside {
				return fail("every recipient is inside " + strings.Join(w.RecipientNotIn, ", "))
			}
			why = append(why, "a recipient is outside "+strings.Join(w.RecipientNotIn, ", "))
		}
	}
	return true, why
}

// deptMatch: path is root..department. Without branch the department itself must be listed; with branch any
// department of the path (itself or an ancestor) may be listed. An unknown department (empty path) matches nothing.
func deptMatch(path []string, listed []string, branch bool) bool {
	if len(path) == 0 {
		return false
	}
	if !branch {
		return slices.Contains(listed, path[len(path)-1])
	}
	for _, p := range path {
		if slices.Contains(listed, p) {
			return true
		}
	}
	return false
}

func recipientDomains(rs []string) []string {
	var out []string
	for _, r := range rs {
		if i := strings.LastIndexByte(r, '@'); i >= 0 {
			if d := strings.ToLower(strings.TrimSpace(r[i+1:])); d != "" && !slices.Contains(out, d) {
				out = append(out, d)
			}
		}
	}
	return out
}
