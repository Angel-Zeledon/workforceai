package application

import (
	"context"
	"fmt"
	"slices"
	"strings"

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
