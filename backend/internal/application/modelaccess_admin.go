package application

import (
	"context"
	"errors"
	"log/slog"
	"slices"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
)

// What the administrator sees and changes of the models of each department (GET/PUT /settings/model-routing).

// ModelChoice is one model the company has, as the screen offers it. Local: it runs inside the company's network.
type ModelChoice struct {
	ID            string `json:"id"` // provider/model
	Label         string `json:"label"`
	Provider      string `json:"provider"`
	ProviderLabel string `json:"provider_label"`
	Model         string `json:"model"`
	Local         bool   `json:"local"`
}

// ErrDeptWithoutModel: the rule would leave a department without any model (HTTP 422, params.department says which one).
var ErrDeptWithoutModel = errors.New("the department would have no model")

// modelCatalog is every model the company can choose from: those configured in the installation and with its own keys, the
// other known models of the same providers and the ones named in the tiers. A provider with the company's own key replaces the
// installation's (its address decides whether it is local). An error = it could not be asked.
func (s *ModelPolicyService) modelCatalog(ctx context.Context) ([]ModelChoice, error) {
	var base []ModelChoice
	if s.RuntimeModels != nil {
		rctx, cancel := context.WithTimeout(ctx, 2*time.Second)
		defer cancel()
		ms, err := s.RuntimeModels(rctx)
		if err != nil {
			return nil, err
		}
		base = ms
	}
	if s.OwnModels != nil {
		own, err := s.OwnModels(ctx)
		if err != nil {
			return nil, err
		}
		for _, m := range own {
			base = slices.DeleteFunc(slices.Clone(base), func(x ModelChoice) bool { return x.Provider == m.Provider })
		}
		base = append(base, own...)
	}
	named := map[string][]string{}
	if p, err := s.Store.GetModelPolicy(ctx, s.org(ctx)); err == nil {
		for _, t := range normalizePolicy(p).ModelTiers {
			for prov, name := range t {
				named[prov] = append(named[prov], name)
			}
		}
	}
	out := []ModelChoice{}
	for _, m := range base {
		info, _ := llmInfo(m.Provider)
		names := append([]string{m.Model}, info.Models...)
		extra := named[m.Provider]
		slices.Sort(extra)
		for _, name := range append(names, extra...) {
			name = strings.TrimPrefix(name, m.Provider+"/")
			id := m.Provider + "/" + name
			if name == "" || slices.ContainsFunc(out, func(x ModelChoice) bool { return x.ID == id }) {
				continue
			}
			label := info.Label
			if label == "" {
				label = m.Provider
			}
			out = append(out, ModelChoice{ID: id, Label: name, Provider: m.Provider, ProviderLabel: label, Model: name, Local: m.Local})
		}
	}
	return out, nil
}

// meets reports whether a model meets every rule (the same test as app/model_access.py permits).
func meets(m ModelChoice, rules []ModelAccessRule) bool {
	for _, r := range rules {
		switch r.Mode {
		case AccessLocal:
			if !m.Local {
				return false
			}
		case AccessList:
			if !slices.Contains(r.Models, m.Provider+"/*") && !slices.Contains(r.Models, m.ID) {
				return false
			}
		default:
			return false
		}
	}
	return true
}

// modelsFor is the models of the catalog that meet the rules, plus the ones the rules name by hand of a configured provider.
func modelsFor(catalog []ModelChoice, rules []ModelAccessRule) []ModelChoice {
	all := slices.Clone(catalog)
	for _, r := range rules {
		for _, id := range r.Models {
			prov, name, _ := strings.Cut(id, "/")
			i := slices.IndexFunc(catalog, func(m ModelChoice) bool { return m.Provider == prov })
			if name == "*" || i < 0 || slices.ContainsFunc(all, func(m ModelChoice) bool { return m.ID == id }) {
				continue
			}
			m := catalog[i]
			m.ID, m.Model, m.Label = id, name, name
			all = append(all, m)
		}
	}
	return slices.DeleteFunc(all, func(m ModelChoice) bool { return !meets(m, rules) })
}

// fillAccess writes the access fields of a department's row.
func fillAccess(d *DeptTierCap, rules map[string]ModelAccessRule, chain []string, catalog []ModelChoice) {
	d.Access = ModelAccessRule{Mode: AccessAll}
	if r, ok := rules[d.OfficeID]; ok {
		d.Access = r
	}
	d.AccessEffective = append([]ModelAccessRule{}, BranchAccess(rules, chain)...)
	for _, o := range chain {
		if r, ok := rules[o]; ok && r.Mode != AccessAll {
			d.AccessFrom = o
			break
		}
	}
	d.AvailableModels = []string{}
	for _, m := range modelsFor(catalog, d.AccessEffective) {
		d.AvailableModels = append(d.AvailableModels, m.ID)
	}
}

// SetDeptAccess sets which models a department may use (mode all clears the rule). It goes down the tree. A rule that would
// leave the department, or one below it, without a model is refused and nothing is stored.
func (s *ModelPolicyService) SetDeptAccess(ctx context.Context, office string, r ModelAccessRule) (RoutingView, error) {
	if s.Access == nil {
		return RoutingView{}, domain.ErrNotFound
	}
	r, err := NormalizeAccess(r)
	if err != nil {
		return RoutingView{}, err
	}
	org := s.org(ctx)
	tree := s.officeTree(ctx, org)
	if !slices.ContainsFunc(tree, func(n OfficeNode) bool { return n.ID == office }) {
		return RoutingView{}, domain.ErrNotFound
	}
	rules, err := s.Access.ListDeptModelAccess(ctx, org)
	if err != nil {
		return RoutingView{}, err
	}
	before, ok := rules[office]
	if !ok {
		before = ModelAccessRule{Mode: AccessAll}
	}
	if r.Mode != AccessAll {
		catalog, err := s.modelCatalog(ctx)
		if err != nil {
			return RoutingView{}, err
		}
		if len(catalog) > 0 { // none: the installation answers in simulation, there is nothing to run out of
			after := map[string]ModelAccessRule{}
			for k, v := range rules {
				after[k] = v
			}
			after[office] = r
			for _, n := range tree {
				chain := chainOf(tree, n.ID)
				if slices.Contains(chain, office) && len(modelsFor(catalog, BranchAccess(after, chain))) == 0 {
					return RoutingView{}, domain.Coded(ErrDeptWithoutModel, "department_without_model", "department", n.Name)
				}
			}
		}
	}
	by := ActorFrom(ctx, "user")
	if r.Mode == AccessAll {
		err = s.Access.DeleteDeptModelAccess(ctx, org, office)
	} else {
		err = s.Access.PutDeptModelAccess(ctx, org, office, r, by)
	}
	if err != nil {
		return RoutingView{}, err
	}
	s.mu.Lock()
	delete(s.accessCache, org)
	s.mu.Unlock()
	if s.Rec != nil {
		s.Rec.Audit(ctx, domain.AuditLog{Actor: by, Action: "settings.model_access", Entity: "office", EntityID: office,
			Details: map[string]any{"before": before, "after": r}})
	}
	return s.RoutingGet(ctx, true)
}

// What the screen tells a person about their own messages.
const (
	ScopeLocalOnly   = "local_only"       // nothing they write reaches a model outside the company
	ScopeMayExternal = "may_use_external" // it may
)

// ModelScope is that for the person of ctx. When in doubt it says it may leave the company.
func (s *ModelPolicyService) ModelScope(ctx context.Context) string {
	rules := s.AccessFor(ctx, "")
	if len(rules) == 0 {
		return ScopeMayExternal
	}
	for _, r := range rules {
		if r.Mode != AccessList {
			return ScopeLocalOnly
		}
	}
	catalog, err := s.modelCatalog(ctx)
	if err != nil {
		slog.Warn("model catalog unavailable", "err", err)
		return ScopeMayExternal
	}
	ms := modelsFor(catalog, rules)
	if len(ms) == 0 || slices.ContainsFunc(ms, func(m ModelChoice) bool { return !m.Local }) {
		return ScopeMayExternal
	}
	return ScopeLocalOnly
}
