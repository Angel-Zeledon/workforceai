package application

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"slices"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Which models each department may use (migration 1670, docs/onprem/modelos.md). An administrator account sets one rule per
// department; the rules of the whole branch travel with every runtime call and a model answers only when it meets ALL of
// them, so a department can take models away from its branch and never add one.

// Modes of a ModelAccessRule.
const (
	AccessAll   = "all"   // every model of the company (stored as no rule)
	AccessLocal = "local" // only models that run inside the company's network
	AccessList  = "list"  // only the models of the list
	AccessDeny  = "deny"  // internal: the rules could not be read, so nothing may answer
)

// ModelAccessRule is what one department may use.
type ModelAccessRule struct {
	Mode string `json:"mode"`
	// Models: "provider/model" or "provider/*"; only with mode "list".
	Models []string `json:"models,omitempty"`
}

// DeptModelAccessStore keeps the rule of each department (office id -> rule). No row = no rule of its own.
type DeptModelAccessStore interface {
	ListDeptModelAccess(ctx context.Context, orgID string) (map[string]ModelAccessRule, error)
	PutDeptModelAccess(ctx context.Context, orgID, officeID string, r ModelAccessRule, by string) error
	DeleteDeptModelAccess(ctx context.Context, orgID, officeID string) error
}

// NormalizeAccess validates a rule an administrator sends and leaves it in its stored form.
func NormalizeAccess(r ModelAccessRule) (ModelAccessRule, error) {
	mode := strings.ToLower(strings.TrimSpace(r.Mode))
	switch mode {
	case AccessAll, AccessLocal:
		return ModelAccessRule{Mode: mode}, nil
	case AccessList:
	default:
		return ModelAccessRule{}, fmt.Errorf("%w: mode: all, local or list", domain.ErrInvalid)
	}
	out := ModelAccessRule{Mode: mode}
	for _, m := range r.Models {
		prov, name, ok := strings.Cut(strings.TrimSpace(m), "/")
		prov, name = strings.ToLower(strings.TrimSpace(prov)), strings.TrimSpace(name)
		if !ok || prov == "" || (name != "*" && !modelNameRe.MatchString(name)) {
			return ModelAccessRule{}, fmt.Errorf("%w: models: provider/model or provider/*", domain.ErrInvalid)
		}
		if id := prov + "/" + name; !slices.Contains(out.Models, id) {
			out.Models = append(out.Models, id)
		}
	}
	if len(out.Models) == 0 {
		return ModelAccessRule{}, fmt.Errorf("%w: models: at least one", domain.ErrInvalid)
	}
	return out, nil
}

// BranchAccess is every rule along a branch (the department first, then its ancestors), without repeats or "all".
func BranchAccess(rules map[string]ModelAccessRule, chain []string) []ModelAccessRule {
	var out []ModelAccessRule
	for _, o := range chain {
		r, ok := rules[o]
		if !ok || r.Mode == AccessAll {
			continue
		}
		if !slices.ContainsFunc(out, func(x ModelAccessRule) bool { return x.Mode == r.Mode && slices.Equal(x.Models, r.Models) }) {
			out = append(out, r)
		}
	}
	return out
}

// ---- which rules apply to a call ----

type modelAccountKey struct{}

// WithModelAccount carries the account whose department rules a piece of work follows: whoever asked for it, also when it
// runs in the background, under the scheduler or after a restart. "" leaves ctx as it is.
func WithModelAccount(ctx context.Context, user string) context.Context {
	if user = PersonID(user); user == "" {
		return ctx
	}
	return context.WithValue(ctx, modelAccountKey{}, user)
}

// ModelAccountFrom is that account: the one the work carries, else the person acting ("" = nobody is behind the call).
func ModelAccountFrom(ctx context.Context) string {
	if u, ok := ctx.Value(modelAccountKey{}).(string); ok {
		return u
	}
	return PersonFrom(ctx)
}

type modelAccessKey struct{}

// WithModelAccess carries the rules already worked out for one runtime call to whatever else shapes that call.
func WithModelAccess(ctx context.Context, rules []ModelAccessRule) context.Context {
	return context.WithValue(ctx, modelAccessKey{}, rules)
}

// ModelAccessFrom returns the rules of WithModelAccess.
func ModelAccessFrom(ctx context.Context) []ModelAccessRule {
	r, _ := ctx.Value(modelAccessKey{}).([]ModelAccessRule)
	return r
}

type cachedAccess struct {
	rules map[string]ModelAccessRule
	at    time.Time
}

func denyAll() []ModelAccessRule { return []ModelAccessRule{{Mode: AccessDeny}} }

// accessRules is the rule of every department, cached like the tier ceilings. An error is returned, never cached.
func (s *ModelPolicyService) accessRules(ctx context.Context, org string) (map[string]ModelAccessRule, error) {
	ttl := s.TTL
	if ttl <= 0 {
		ttl = 10 * time.Second
	}
	s.mu.Lock()
	c, ok := s.accessCache[org]
	s.mu.Unlock()
	if ok && time.Since(c.at) < ttl {
		return c.rules, nil
	}
	rules, err := s.Access.ListDeptModelAccess(ctx, org)
	if err != nil {
		return nil, err
	}
	s.mu.Lock()
	if s.accessCache == nil {
		s.accessCache = map[string]cachedAccess{}
	}
	s.accessCache[org] = cachedAccess{rules: rules, at: time.Now()}
	s.mu.Unlock()
	return rules, nil
}

// ruleOffices is every department whose rules a call follows, each one with the departments above it. The account decides:
// its department in the org chart (without one, the offices it is a member of; without any, General), whichever assistant it
// uses. With nobody behind the call: the assistant's base office and the office the work is asked from. Empty = unknown.
func (s *ModelPolicyService) ruleOffices(ctx context.Context, org, agentID string) ([]string, error) {
	var from []string
	if user := ModelAccountFrom(ctx); user != "" && s.PersonOffices != nil {
		offices, err := s.PersonOffices(ctx, org, user)
		if err != nil {
			return nil, err
		}
		if from = offices; len(from) == 0 {
			from = []string{generalOffice}
		}
	} else {
		if agentID != "" && s.AgentOffice != nil {
			o, err := s.AgentOffice(ctx, org, agentID)
			if err != nil {
				return nil, err
			}
			from = append(from, o)
		}
		from = append(from, RequestOfficeFrom(ctx))
	}
	tree := s.officeTree(ctx, org)
	if len(tree) == 0 {
		return nil, errors.New("the department tree could not be read")
	}
	var out []string
	add := func(o string) {
		if !slices.Contains(out, o) {
			out = append(out, o)
		}
	}
	for _, o := range from {
		if o == "" {
			continue
		}
		if !slices.ContainsFunc(tree, func(n OfficeNode) bool { return n.ID == o }) {
			add(generalOffice) // a department that no longer exists
		}
		for _, x := range chainOf(tree, o) {
			add(x)
		}
	}
	return out, nil
}

// generalOffice is the id of the company-wide office (offices.GeneralID).
const generalOffice = "general"

// AccessFor is what travels with a runtime call: every rule the model that answers must meet (nil = none). It fails closed:
// when the rules, the person's department or the tree cannot be read, no model may answer.
func (s *ModelPolicyService) AccessFor(ctx context.Context, agentID string) []ModelAccessRule {
	if s.Access == nil {
		return nil
	}
	org := s.org(ctx)
	rules, err := s.accessRules(ctx, org)
	if err != nil {
		slog.Error("department model rules unavailable: no model may answer", "org", org, "err", err)
		return denyAll()
	}
	if len(rules) == 0 {
		return nil
	}
	chain, err := s.ruleOffices(ctx, org, agentID)
	if err != nil {
		slog.Error("department of a call unknown: no model may answer", "org", org, "err", err)
		return denyAll()
	}
	if len(chain) == 0 { // nobody knows whose work this is: it may hold what a local-only department wrote
		if anyLocalOnly(rules) {
			return []ModelAccessRule{{Mode: AccessLocal}}
		}
		return nil
	}
	return BranchAccess(rules, chain)
}

// anyLocalOnly reports whether some department is limited to models inside the company.
func anyLocalOnly(rules map[string]ModelAccessRule) bool {
	for _, r := range rules {
		if r.Mode == AccessLocal || r.Mode == AccessDeny {
			return true
		}
	}
	return false
}

// EmbedAllowed reports whether the company-wide document index may send text to this provider. The index mixes departments, so
// it stays inside the company as soon as one of them only uses local models (the search then goes by keywords).
func (s *ModelPolicyService) EmbedAllowed(ctx context.Context, provider string, local bool) bool {
	if s.Access == nil || local {
		return true
	}
	rules, err := s.accessRules(ctx, s.org(ctx))
	return err == nil && !anyLocalOnly(rules)
}
