package application

import (
	"context"
	"fmt"
	"log/slog"
	"slices"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Model routing by organization (migration 1660, docs/onprem/modelos.md): the platform administration (TI) chooses, from
// the screen, which model answers each tier (small, standard, large), whether adaptive routing is on, the order of the
// fallback providers and, optionally, a tier ceiling per department. The organization's value replaces the
// installation's (MODEL_TIER_*, MODEL_PROVIDER_ORDER, ADAPTIVE_ROUTING of the runtime); with no value the installation's
// is used. The tiers, adaptive switch and order live in the organization's model policy (org_model_policy); the
// ceilings of the departments in dept_model_tier_caps.

// RoutingTiers are the tiers an organization can choose a model for.
var RoutingTiers = []string{"small", "standard", "large"}

// tierRank orders the tiers from cheapest to most capable: a ceiling lowers a tier, never raises it.
var tierRank = map[string]int{"small": 0, "standard": 1, "large": 2}

// ValidTier reports whether t is small, standard or large.
func ValidTier(t string) bool { _, ok := tierRank[t]; return ok }

// DeptTierCapStore keeps the tier ceiling of each department (office id -> small | standard | large).
type DeptTierCapStore interface {
	ListDeptTierCaps(ctx context.Context, orgID string) (map[string]string, error)
	PutDeptTierCap(ctx context.Context, orgID, officeID, tier, by string) error
	DeleteDeptTierCap(ctx context.Context, orgID, officeID string) error
}

// OfficeNode is one department of the tree as the routing needs it.
type OfficeNode struct {
	ID       string `json:"id"`
	Name     string `json:"name"`
	ParentID string `json:"parent_id"`
	General  bool   `json:"general,omitempty"`
}

// StrictestTier is the lowest of the ceilings along a branch (the department and its ancestors): the strictest wins.
// "" = no ceiling.
func StrictestTier(caps map[string]string, chain []string) string {
	best := ""
	for _, o := range chain {
		if t, ok := caps[o]; ok && ValidTier(t) && (best == "" || tierRank[t] < tierRank[best]) {
			best = t
		}
	}
	return best
}

// chainOf is the department followed by its ancestors, nearest first, from the tree.
func chainOf(tree []OfficeNode, office string) []string {
	by := make(map[string]OfficeNode, len(tree))
	for _, n := range tree {
		by[n.ID] = n
	}
	out := []string{}
	for id, i := office, 0; id != "" && i < 64; i++ {
		n, ok := by[id]
		if !ok {
			if len(out) == 0 {
				out = append(out, id)
			}
			break
		}
		out = append(out, id)
		id = n.ParentID
	}
	return out
}

// ModelRouting is what the platform administration edits: the organization's own values (nil / empty = use the
// installation's).
type ModelRouting struct {
	// Tiers: tier -> provider -> model. Only providers that are configured (the platform's keys, the organization's own
	// key or a local model).
	Tiers map[string]map[string]string `json:"tiers"`
	// Adaptive: nil = the installation decides; true / false = the organization decides.
	Adaptive *bool `json:"adaptive"`
	// AdaptiveSmall: prompt tokens up to which a short call may use the small tier (0 = the installation's).
	AdaptiveSmall int `json:"adaptive_small"`
	// Order: the providers tried first, in this order (the others stay as fallbacks). Empty = the installation's order.
	Order []string `json:"order"`
}

// InstallRouting is what the installation (the runtime's environment) sets: the default when the organization has no value.
type InstallRouting struct {
	Tiers         map[string]map[string]string `json:"tiers"`
	Adaptive      bool                         `json:"adaptive"`
	AdaptiveSmall int                          `json:"adaptive_small"`
	Order         []string                     `json:"order"`
}

// DeptTierCap is the ceiling of one department and where it comes from.
type DeptTierCap struct {
	OfficeID string `json:"office_id"`
	Name     string `json:"name"`
	ParentID string `json:"parent_id"`
	// Own is the ceiling set on this department ("" = none); Effective is the strictest along its branch; From is the
	// department that sets the effective one (this one, or an ancestor).
	Own       string `json:"own"`
	Effective string `json:"effective"`
	From      string `json:"from,omitempty"`
	// Access is the rule of this department about models ("all" = none of its own); AccessEffective every rule of its branch
	// (a model must meet them all); AccessFrom the nearest department that sets one; AvailableModels what is left to use.
	Access          ModelAccessRule   `json:"access"`
	AccessEffective []ModelAccessRule `json:"access_effective"`
	AccessFrom      string            `json:"access_from,omitempty"`
	AvailableModels []string          `json:"available_models"`
}

// RoutingView is the answer of GET /settings/model-routing.
type RoutingView struct {
	Org     ModelRouting   `json:"org"`
	Install InstallRouting `json:"install"`
	// Effective is what applies today: the organization's value where it has one, the installation's otherwise.
	Effective   ModelRouting  `json:"effective"`
	Departments []DeptTierCap `json:"departments"`
	// General is the row of the accounts without a department (only its access fields).
	General *DeptTierCap `json:"general,omitempty"`
	// Models are the models the company can choose from.
	Models              []ModelChoice `json:"models"`
	ConfiguredProviders []string      `json:"configured_providers"`
	DefaultProvider     string        `json:"default_provider"`
	// CanEdit: the person holds the platform administration function (the server decides; the screen only shows it).
	CanEdit bool `json:"can_edit"`
}

// MergeRouting: the organization's value replaces the installation's tier by tier and provider by provider; with no value
// the installation's is used.
func MergeRouting(org ModelRouting, in InstallRouting) ModelRouting {
	eff := ModelRouting{Tiers: map[string]map[string]string{}, AdaptiveSmall: in.AdaptiveSmall}
	for t, m := range in.Tiers {
		eff.Tiers[t] = map[string]string{}
		for p, name := range m {
			eff.Tiers[t][p] = name
		}
	}
	for t, m := range org.Tiers {
		if len(m) == 0 {
			continue
		}
		if eff.Tiers[t] == nil {
			eff.Tiers[t] = map[string]string{}
		}
		for p, name := range m {
			eff.Tiers[t][p] = name
		}
	}
	ad := in.Adaptive
	if org.Adaptive != nil {
		ad = *org.Adaptive
	}
	eff.Adaptive = &ad
	if org.AdaptiveSmall > 0 {
		eff.AdaptiveSmall = org.AdaptiveSmall
	}
	eff.Order = in.Order
	if len(org.Order) > 0 {
		eff.Order = org.Order
	}
	return eff
}

func (s *ModelPolicyService) officeTree(ctx context.Context, org string) []OfficeNode {
	if s.OfficeTree == nil {
		return nil
	}
	return s.OfficeTree(ctx, org)
}

// routingOf extracts the routing fields of a stored policy.
func routingOf(p ModelPolicy) ModelRouting {
	r := ModelRouting{Tiers: map[string]map[string]string{}, Order: append([]string{}, p.PreferredProviders...)}
	for t, m := range p.ModelTiers {
		r.Tiers[t] = m
	}
	if g := p.Gateway; g != nil {
		switch {
		case g.AdaptiveEnabled != nil:
			v := *g.AdaptiveEnabled
			r.Adaptive = &v
		case g.Adaptive:
			v := true
			r.Adaptive = &v
		}
		r.AdaptiveSmall = g.AdaptiveSmall
	}
	return r
}

// RoutingGet is the screen's view: the organization's values, the installation's, what applies and the department ceilings.
func (s *ModelPolicyService) RoutingGet(ctx context.Context, canEdit bool) (RoutingView, error) {
	org := s.org(ctx)
	p, err := s.Store.GetModelPolicy(ctx, org)
	if err != nil {
		return RoutingView{}, err
	}
	v := RoutingView{Org: routingOf(normalizePolicy(p)), Departments: []DeptTierCap{}, ConfiguredProviders: []string{}, Models: []ModelChoice{}, CanEdit: canEdit,
		Install: InstallRouting{Tiers: map[string]map[string]string{}, Order: []string{}}}
	if s.InstallRouting != nil {
		ictx, cancel := context.WithTimeout(ctx, 2*time.Second)
		defer cancel()
		if in, err := s.InstallRouting(ictx); err == nil {
			v.Install = in
			if v.Install.Tiers == nil {
				v.Install.Tiers = map[string]map[string]string{}
			}
			if v.Install.Order == nil {
				v.Install.Order = []string{}
			}
		}
	}
	v.Effective = MergeRouting(v.Org, v.Install)
	v.ConfiguredProviders, v.DefaultProvider = s.configured(ctx)
	if v.Org.Tiers == nil {
		v.Org.Tiers = map[string]map[string]string{}
	}
	caps := map[string]string{}
	if s.Caps != nil {
		if caps, err = s.Caps.ListDeptTierCaps(ctx, org); err != nil {
			return RoutingView{}, err
		}
	}
	access := map[string]ModelAccessRule{}
	if s.Access != nil {
		if access, err = s.Access.ListDeptModelAccess(ctx, org); err != nil {
			return RoutingView{}, err
		}
		if ms, err := s.modelCatalog(ctx); err != nil {
			slog.Warn("model catalog unavailable", "org", org, "err", err)
		} else {
			v.Models = ms
		}
	}
	tree := s.officeTree(ctx, org)
	for _, n := range tree {
		if n.General {
			v.General = &DeptTierCap{OfficeID: n.ID, Name: n.Name}
			fillAccess(v.General, access, chainOf(tree, n.ID), v.Models)
			continue
		}
		d := DeptTierCap{OfficeID: n.ID, Name: n.Name, ParentID: n.ParentID, Own: caps[n.ID]}
		for _, o := range chainOf(tree, n.ID) {
			if t, ok := caps[o]; ok && ValidTier(t) && (d.Effective == "" || tierRank[t] < tierRank[d.Effective]) {
				d.Effective, d.From = t, o
			}
		}
		fillAccess(&d, access, chainOf(tree, n.ID), v.Models)
		v.Departments = append(v.Departments, d)
	}
	return v, nil
}

// configured is the providers the organization may pick: the platform's keys (the runtime says which), the
// organization's own keys, and the local models.
func (s *ModelPolicyService) configured(ctx context.Context) (list []string, def string) {
	list = []string{}
	if s.Providers != nil {
		pctx, cancel := context.WithTimeout(ctx, 2*time.Second)
		defer cancel()
		if conf, d, err := s.Providers(pctx); err == nil {
			list, def = append(list, conf...), d
		}
	}
	if s.OwnProviders != nil {
		for _, p := range s.OwnProviders(ctx) {
			if !slices.Contains(list, p) {
				list = append(list, p)
			}
		}
	}
	return list, def
}

// RoutingPut stores the organization's routing (tiers, adaptive switch, order). Everything else of the policy stays.
// Providers must be among the configured ones. The change is audited with what it was and what it is.
func (s *ModelPolicyService) RoutingPut(ctx context.Context, in ModelRouting) (RoutingView, error) {
	org := s.org(ctx)
	before, err := s.Store.GetModelPolicy(ctx, org)
	if err != nil {
		return RoutingView{}, err
	}
	p := normalizePolicy(before)
	p.ModelTiers = map[string]map[string]string{}
	for t, m := range in.Tiers {
		t = strings.ToLower(strings.TrimSpace(t))
		if !ValidTier(t) {
			return RoutingView{}, fmt.Errorf("%w: model_tiers: the tier %q does not exist (small, standard or large)", domain.ErrInvalid, t)
		}
		for prov, name := range m {
			if name = strings.TrimSpace(name); name != "" {
				if p.ModelTiers[t] == nil {
					p.ModelTiers[t] = map[string]string{}
				}
				p.ModelTiers[t][strings.ToLower(strings.TrimSpace(prov))] = name
			}
		}
	}
	p.PreferredProviders = normList(in.Order)
	g := GatewaySettings{}
	if p.Gateway != nil {
		g = *p.Gateway
	}
	g.AdaptiveEnabled, g.Adaptive = in.Adaptive, false
	if in.AdaptiveSmall < 0 || in.AdaptiveSmall > 8000 {
		return RoutingView{}, fmt.Errorf("%w: adaptive_small: between 0 and 8000", domain.ErrInvalid)
	}
	g.AdaptiveSmall = in.AdaptiveSmall
	p.Gateway = &g
	if err := s.validate(p); err != nil {
		return RoutingView{}, err
	}
	// the providers must be ones the organization really has (not a name that only passes the format check)
	if conf, _ := s.configured(ctx); s.Providers != nil || s.OwnProviders != nil {
		if len(conf) > 0 {
			bad := []string{}
			check := func(l ...string) {
				for _, v := range l {
					if !slices.Contains(conf, v) && !slices.Contains(bad, v) {
						bad = append(bad, v)
					}
				}
			}
			check(p.PreferredProviders...)
			for _, m := range p.ModelTiers {
				for prov := range m {
					check(prov)
				}
			}
			if len(bad) > 0 {
				slices.Sort(bad)
				return RoutingView{}, fmt.Errorf("%w: %s is not configured: choose among the providers already set up (own keys or a local model)", domain.ErrInvalid, strings.Join(bad, ", "))
			}
		}
	}
	now := time.Now().UTC()
	p.UpdatedAt, p.UpdatedBy = &now, ActorFrom(ctx, "user")
	if err := s.Store.PutModelPolicy(ctx, org, p); err != nil {
		return RoutingView{}, err
	}
	s.mu.Lock()
	delete(s.cache, org)
	s.mu.Unlock()
	if s.Rec != nil {
		s.Rec.Audit(ctx, domain.AuditLog{Actor: p.UpdatedBy, Action: "settings.model_routing_updated", Entity: "org", EntityID: org,
			Details: map[string]any{"before": routingOf(normalizePolicy(before)), "after": routingOf(p)}})
	}
	return s.RoutingGet(ctx, true)
}

// SetDeptCap sets (tier small | standard | large) or clears (tier "") the ceiling of a department. It goes down the
// tree: a department under it is held to the strictest of the branch.
func (s *ModelPolicyService) SetDeptCap(ctx context.Context, office, tier string) (RoutingView, error) {
	if s.Caps == nil {
		return RoutingView{}, fmt.Errorf("%w: the ceilings by department are not available here", domain.ErrInvalid)
	}
	org := s.org(ctx)
	tier = strings.ToLower(strings.TrimSpace(tier))
	if tier != "" && !ValidTier(tier) {
		return RoutingView{}, fmt.Errorf("%w: max_tier: small, standard or large", domain.ErrInvalid)
	}
	known := false
	for _, n := range s.officeTree(ctx, org) {
		if n.ID == office && !n.General {
			known = true
		}
	}
	if !known {
		return RoutingView{}, domain.ErrNotFound
	}
	caps, err := s.Caps.ListDeptTierCaps(ctx, org)
	if err != nil {
		return RoutingView{}, err
	}
	by := ActorFrom(ctx, "user")
	if tier == "" {
		err = s.Caps.DeleteDeptTierCap(ctx, org, office)
	} else {
		err = s.Caps.PutDeptTierCap(ctx, org, office, tier, by)
	}
	if err != nil {
		return RoutingView{}, err
	}
	s.mu.Lock()
	delete(s.capCache, org)
	s.mu.Unlock()
	if s.Rec != nil {
		s.Rec.Audit(ctx, domain.AuditLog{Actor: by, Action: "settings.model_tier_cap", Entity: "office", EntityID: office,
			Details: map[string]any{"before": caps[office], "after": tier}})
	}
	return s.RoutingGet(ctx, true)
}

// withDeptCap adds the tier ceiling of the account's department (ruleOffices; the strictest of its branch) to the gateway payload.
// It is a cost limiter, not a data rule: when the ceilings cannot be read the call goes on without one.
func (s *ModelPolicyService) withDeptCap(ctx context.Context, org string, rp RuntimePolicy) RuntimePolicy {
	if s.Caps == nil {
		return rp
	}
	caps, ok := s.capsOf(ctx, org)
	if !ok || len(caps) == 0 {
		return rp
	}
	chain, err := s.ruleOffices(ctx, org, "")
	if err != nil {
		slog.Warn("department of a call unknown: it goes on without a tier ceiling", "org", org, "err", err)
		return rp
	}
	cap := StrictestTier(caps, chain)
	if cap == "" {
		return rp
	}
	g := map[string]any{}
	for k, v := range rp.Gateway { // never write into the cached map
		g[k] = v
	}
	g["max_tier"] = cap
	rp.Gateway = g
	return rp
}

func (s *ModelPolicyService) capsOf(ctx context.Context, org string) (map[string]string, bool) {
	ttl := s.TTL
	if ttl <= 0 {
		ttl = 10 * time.Second
	}
	s.mu.Lock()
	if c, ok := s.capCache[org]; ok && time.Since(c.at) < ttl {
		s.mu.Unlock()
		return c.caps, true
	}
	s.mu.Unlock()
	caps, err := s.Caps.ListDeptTierCaps(ctx, org)
	if err != nil {
		slog.Warn("department tier ceilings unavailable: the call goes on without one", "org", org, "err", err)
		return nil, false
	}
	s.mu.Lock()
	if s.capCache == nil {
		s.capCache = map[string]cachedCaps{}
	}
	s.capCache[org] = cachedCaps{caps: caps, at: time.Now()}
	s.mu.Unlock()
	return caps, true
}

type cachedCaps struct {
	caps map[string]string
	at   time.Time
}
