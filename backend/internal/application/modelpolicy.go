package application

import (
	"context"
	"fmt"
	"log/slog"
	"regexp"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// KnownProviders are the model providers the runtime can route to.
var KnownProviders = []string{"deepseek", "anthropic", "openai", "kimi", "gemini", "custom", "vllm", "ollama", "lmstudio", "tgi", "azure_openai"}

// noneProvider is sent as allowed_providers when nothing is allowed: it matches
// no configured provider, so the runtime refuses the call (no_allowed_provider)
// instead of treating an empty list as "unrestricted".
const noneProvider = "none"

// ModelPolicy is the organization's choice of model providers and models.
// The zero value means "no organization restriction" (the server ceiling and
// the runtime's own configuration still apply).
type ModelPolicy struct {
	// AllowedProviders limits where this organization's data may be sent.
	// Empty = any provider allowed by the server (ALLOWED_PROVIDERS).
	AllowedProviders []string `json:"allowed_providers"`
	// PreferredProviders are tried first, in order; the rest stay as fallbacks.
	PreferredProviders []string `json:"preferred_providers"`
	// RoleProviders is the provider order per agent role (e.g. "legal").
	RoleProviders map[string][]string `json:"role_providers"`
	// RoleModels is the model per agent role, "provider/model".
	RoleModels map[string]string `json:"role_models"`
	// ModelTiers is the model per tier and provider ("small" for routing, classification and summaries, "large" for planning
	// and complex reasoning): {"small": {"openai": "gpt-4.1-mini"}}. The providers' order, fallbacks, regions and zero
	// retention stay as they are: a tier only swaps the model of a provider that already passed them. nil = keep what is
	// stored; an empty map clears it.
	ModelTiers map[string]map[string]string `json:"model_tiers,omitempty"`
	// Gateway is the AI gateway's switches (agent-runtime/app/gateway.py): tier_by_kind, adaptive, prompt_cache and
	// semantic_cache (off by default). nil = keep what is stored.
	Gateway   *GatewaySettings `json:"gateway,omitempty"`
	UpdatedAt *time.Time       `json:"updated_at,omitempty"`
	UpdatedBy string           `json:"updated_by,omitempty"`
}

// RuntimePolicy is the part of the policy sent on every runtime call.
type RuntimePolicy struct {
	AllowedProviders   []string            `json:"allowed_providers,omitempty"`
	PreferredProviders []string            `json:"preferred_providers,omitempty"`
	RoleProviders      map[string][]string `json:"role_providers,omitempty"`
	RoleModels         map[string]string   `json:"role_models,omitempty"`
	// ProviderCredentials carries the organization's own model key (bring-your-own-model) on the internal
	// backend -> runtime hop only. ByoOnly forbids falling back to the platform's keys.
	ProviderCredentials []RuntimeCredential `json:"provider_credentials,omitempty"`
	ByoOnly             bool                `json:"byo_only,omitempty"`
	// AI gateway: model tiers and switches of the organization. CacheScope is NOT stored: the runtime client builds it per
	// call (organization + department + agent + person) and only when the semantic cache is on.
	ModelTiers map[string]map[string]string `json:"model_tiers,omitempty"`
	Gateway    map[string]any               `json:"gateway,omitempty"`
}

// GatewaySettings are the switches of the AI gateway of one organization.
type GatewaySettings struct {
	TierByKind map[string]string `json:"tier_by_kind,omitempty"` // kind of call -> small | standard | large
	Adaptive   bool              `json:"adaptive,omitempty"`     // short chat/consult/review calls may use the small tier (older stored form: true = on)
	// AdaptiveEnabled is the organization's explicit choice: true / false replace the installation's ADAPTIVE_ROUTING;
	// nil = the installation decides.
	AdaptiveEnabled *bool             `json:"adaptive_enabled,omitempty"`
	AdaptiveSmall   int               `json:"adaptive_small,omitempty"` // prompt tokens up to which a call counts as short
	NoPromptCache   bool              `json:"no_prompt_cache,omitempty"`
	SemanticCache   *SemanticSettings `json:"semantic_cache,omitempty"`
}

// SemanticSettings: the optional semantic cache of idempotent read-only calls (off unless enabled).
type SemanticSettings struct {
	Enabled   bool     `json:"enabled"`
	Threshold float64  `json:"threshold,omitempty"` // 0.90..1.00, default 0.95
	TTLSecs   int      `json:"ttl_s,omitempty"`     // 10..86400, default 3600
	Kinds     []string `json:"kinds,omitempty"`     // subset of summarize, route, review, split
}

// runtimeMap is the gateway as the runtime reads it.
func (g *GatewaySettings) runtimeMap() map[string]any {
	if g == nil {
		return nil
	}
	m := map[string]any{}
	if len(g.TierByKind) > 0 {
		m["tier_by_kind"] = g.TierByKind
	}
	switch {
	case g.AdaptiveEnabled != nil:
		ad := map[string]any{"enabled": *g.AdaptiveEnabled}
		if g.AdaptiveSmall > 0 {
			ad["small_max_tokens"] = g.AdaptiveSmall
		}
		m["adaptive"] = ad
	case g.Adaptive:
		m["adaptive"] = map[string]any{"enabled": true, "small_max_tokens": g.AdaptiveSmall}
	}
	if g.NoPromptCache {
		m["prompt_cache"] = false
	}
	if s := g.SemanticCache; s != nil && s.Enabled {
		sc := map[string]any{"enabled": true}
		if s.Threshold > 0 {
			sc["threshold"] = s.Threshold
		}
		if s.TTLSecs > 0 {
			sc["ttl_s"] = s.TTLSecs
		}
		if len(s.Kinds) > 0 {
			sc["kinds"] = s.Kinds
		}
		m["semantic_cache"] = sc
	}
	if len(m) == 0 {
		return nil
	}
	return m
}

// Empty reports whether there is nothing to send.
func (p RuntimePolicy) Empty() bool {
	return len(p.AllowedProviders) == 0 && len(p.PreferredProviders) == 0 && len(p.RoleProviders) == 0 && len(p.RoleModels) == 0 &&
		len(p.ProviderCredentials) == 0 && !p.ByoOnly && len(p.ModelTiers) == 0 && len(p.Gateway) == 0
}

// ModelPolicyStore persists the policy (memory and Postgres stores implement it).
type ModelPolicyStore interface {
	GetModelPolicy(ctx context.Context, orgID string) (ModelPolicy, error)
	PutModelPolicy(ctx context.Context, orgID string, p ModelPolicy) error
}

// ModelPolicyView is the admin response: the policy plus what the server allows.
type ModelPolicyView struct {
	Policy        ModelPolicy `json:"policy"`
	ServerAllowed []string    `json:"server_allowed_providers"`
	// KnownProviders is the display order: DeepSeek and Anthropic first.
	KnownProviders []string `json:"known_providers"`
	// ConfiguredProviders and DefaultProvider come from the runtime (it holds the keys):
	// the default is DeepSeek when its key is present, otherwise Anthropic.
	ConfiguredProviders []string `json:"configured_providers"`
	DefaultProvider     string   `json:"default_provider"`
	PricedModels        []string `json:"priced_models"`
	Warnings            []string `json:"warnings"`
}

// ModelPolicyService validates, stores, audits and serves the policy. Ceiling
// is the operator's ALLOWED_PROVIDERS (empty = every known provider).
type ModelPolicyService struct {
	Store   ModelPolicyStore
	Ceiling []string
	Rec     *Recorder
	Cfg     Config
	TTL     time.Duration // cache of the runtime payload per org (default 10s)
	// Providers (optional) asks the runtime which providers have keys and which is the default.
	Providers func(ctx context.Context) (configured []string, def string, err error)
	// OwnProviders (optional) are the providers the organization has its own key for.
	OwnProviders func(ctx context.Context) []string
	// InstallRouting (optional) asks the runtime for the installation's tiers, order and adaptive default.
	InstallRouting func(ctx context.Context) (InstallRouting, error)
	// Caps (optional) keeps the tier ceilings per department; OfficeTree gives the departments and who is above whom.
	Caps       DeptTierCapStore
	OfficeTree func(ctx context.Context, org string) []OfficeNode
	// RuntimeModels (optional) are the models configured in the installation; OwnModels the ones of the organization's own keys.
	RuntimeModels func(ctx context.Context) ([]ModelChoice, error)
	OwnModels     func(ctx context.Context) ([]ModelChoice, error)
	// Access (optional) keeps which models each department may use. PersonOffices is the department of an account (its place in
	// the org chart, else the offices it belongs to); AgentOffice the base office of an assistant. An error denies (AccessFor).
	Access        DeptModelAccessStore
	PersonOffices func(ctx context.Context, org, user string) ([]string, error)
	AgentOffice   func(ctx context.Context, org, agentID string) (string, error)

	mu          sync.Mutex
	cache       map[string]cachedPolicy
	capCache    map[string]cachedCaps
	accessCache map[string]cachedAccess
}

type cachedPolicy struct {
	p  RuntimePolicy
	at time.Time
}

var (
	roleKeyRe   = regexp.MustCompile(`^[a-z0-9_]{1,40}$`)
	modelNameRe = regexp.MustCompile(`^[A-Za-z0-9._:/-]{1,120}$`)
)

// ParseProviderList parses a comma-separated provider list (ALLOWED_PROVIDERS).
func ParseProviderList(raw string) []string { return normList(strings.Split(raw, ",")) }

func (s *ModelPolicyService) org(ctx context.Context) string { return OrgFrom(ctx, s.Cfg.OrgID) }

func (s *ModelPolicyService) serverAllowed() []string {
	if len(s.Ceiling) == 0 {
		return append([]string{}, KnownProviders...)
	}
	out := []string{}
	for _, p := range s.Ceiling {
		if slices.Contains(KnownProviders, p) && !slices.Contains(out, p) {
			out = append(out, p)
		}
	}
	return out
}

// Get returns the organization's policy and the server limits.
func (s *ModelPolicyService) Get(ctx context.Context) (ModelPolicyView, error) {
	p, err := s.Store.GetModelPolicy(ctx, s.org(ctx))
	if err != nil {
		return ModelPolicyView{}, err
	}
	v := s.view(normalizePolicy(p))
	if s.Providers != nil {
		pctx, cancel := context.WithTimeout(ctx, 2*time.Second)
		defer cancel()
		if conf, def, err := s.Providers(pctx); err == nil {
			v.ConfiguredProviders, v.DefaultProvider = conf, def
		}
	}
	return v, nil
}

func (s *ModelPolicyService) view(p ModelPolicy) ModelPolicyView {
	priced := make([]string, 0, len(priceTable))
	for k := range priceTable {
		priced = append(priced, k)
	}
	sort.Strings(priced)
	v := ModelPolicyView{Policy: p, ServerAllowed: s.serverAllowed(), KnownProviders: KnownProviders, PricedModels: priced, Warnings: []string{}, ConfiguredProviders: []string{}}
	roles := make([]string, 0, len(p.RoleModels))
	for r := range p.RoleModels {
		roles = append(roles, r)
	}
	sort.Strings(roles)
	for _, r := range roles {
		m := p.RoleModels[r]
		if _, ok := priceTable[strings.ToLower(m[strings.Index(m, "/")+1:])]; !ok {
			v.Warnings = append(v.Warnings, fmt.Sprintf("role %s: model %s is not in the price table and is billed at the default rate", r, m))
		}
	}
	return v
}

// Put validates and stores a new policy, audits the change and refreshes the cache.
func (s *ModelPolicyService) Put(ctx context.Context, in ModelPolicy) (ModelPolicyView, error) {
	p := normalizePolicy(in)
	if err := s.validate(p); err != nil {
		return ModelPolicyView{}, err
	}
	org := s.org(ctx)
	before, err := s.Store.GetModelPolicy(ctx, org)
	if err != nil {
		return ModelPolicyView{}, err
	}
	if in.ModelTiers == nil { // a screen that does not know the gateway must not wipe it
		p.ModelTiers = before.ModelTiers
	}
	if in.Gateway == nil {
		p.Gateway = before.Gateway
	}
	now := time.Now().UTC()
	p.UpdatedAt, p.UpdatedBy = &now, ActorFrom(ctx, "user")
	if err := s.Store.PutModelPolicy(ctx, org, p); err != nil {
		return ModelPolicyView{}, err
	}
	s.mu.Lock()
	delete(s.cache, org)
	s.mu.Unlock()
	if s.Rec != nil {
		s.Rec.Audit(ctx, domain.AuditLog{Actor: p.UpdatedBy, Action: "settings.model_policy_updated", Entity: "org", EntityID: org,
			Details: map[string]any{"before": policyDetails(normalizePolicy(before)), "after": policyDetails(p)}})
	}
	return s.view(p), nil
}

func policyDetails(p ModelPolicy) map[string]any {
	return map[string]any{"allowed_providers": p.AllowedProviders, "preferred_providers": p.PreferredProviders,
		"role_providers": p.RoleProviders, "role_models": p.RoleModels}
}

// normalizePolicy lowercases and dedupes provider lists and role keys.
func normalizePolicy(p ModelPolicy) ModelPolicy {
	out := ModelPolicy{AllowedProviders: normList(p.AllowedProviders), PreferredProviders: normList(p.PreferredProviders),
		RoleProviders: map[string][]string{}, RoleModels: map[string]string{}, UpdatedAt: p.UpdatedAt, UpdatedBy: p.UpdatedBy,
		Gateway: p.Gateway}
	if p.ModelTiers != nil {
		out.ModelTiers = map[string]map[string]string{}
		for t, models := range p.ModelTiers {
			m := map[string]string{}
			for prov, name := range models {
				if name = strings.TrimSpace(name); name != "" {
					m[strings.ToLower(strings.TrimSpace(prov))] = name
				}
			}
			if len(m) > 0 {
				out.ModelTiers[strings.ToLower(strings.TrimSpace(t))] = m
			}
		}
	}
	for k, v := range p.RoleProviders {
		if l := normList(v); len(l) > 0 {
			out.RoleProviders[strings.ToLower(strings.TrimSpace(k))] = l
		}
	}
	for k, v := range p.RoleModels {
		if v = strings.TrimSpace(v); v != "" {
			out.RoleModels[strings.ToLower(strings.TrimSpace(k))] = v
		}
	}
	return out
}

func normList(in []string) []string {
	out := []string{}
	for _, v := range in {
		v = strings.ToLower(strings.TrimSpace(v))
		if v != "" && !slices.Contains(out, v) {
			out = append(out, v)
		}
	}
	return out
}

func (s *ModelPolicyService) validate(p ModelPolicy) error {
	server := s.serverAllowed()
	for _, v := range p.AllowedProviders {
		if !slices.Contains(KnownProviders, v) {
			return fmt.Errorf("%w: unknown provider %q (known: %s)", domain.ErrInvalid, v, strings.Join(KnownProviders, ", "))
		}
		if !slices.Contains(server, v) {
			return fmt.Errorf("%w: provider %q is not allowed by this server (ALLOWED_PROVIDERS: %s)", domain.ErrInvalid, v, strings.Join(server, ", "))
		}
	}
	effective := server
	if len(p.AllowedProviders) > 0 {
		effective = p.AllowedProviders
	}
	inEffective := func(field string, l []string) error {
		for _, v := range l {
			if !slices.Contains(effective, v) {
				return fmt.Errorf("%w: %s: provider %q is not among the allowed providers (%s)", domain.ErrInvalid, field, v, strings.Join(effective, ", "))
			}
		}
		return nil
	}
	if err := inEffective("preferred_providers", p.PreferredProviders); err != nil {
		return err
	}
	if err := validateGateway(p); err != nil {
		return err
	}
	if len(p.RoleProviders) > 50 || len(p.RoleModels) > 50 {
		return fmt.Errorf("%w: at most 50 roles", domain.ErrInvalid)
	}
	for role, l := range p.RoleProviders {
		if !roleKeyRe.MatchString(role) {
			return fmt.Errorf("%w: invalid role %q (lowercase letters, digits and _)", domain.ErrInvalid, role)
		}
		if err := inEffective("role_providers."+role, l); err != nil {
			return err
		}
	}
	for role, m := range p.RoleModels {
		if !roleKeyRe.MatchString(role) {
			return fmt.Errorf("%w: invalid role %q (lowercase letters, digits and _)", domain.ErrInvalid, role)
		}
		prov, name, ok := strings.Cut(m, "/")
		prov = strings.ToLower(prov)
		if !ok || name == "" || !modelNameRe.MatchString(name) {
			return fmt.Errorf("%w: role_models.%s must be \"provider/model\"", domain.ErrInvalid, role)
		}
		if err := inEffective("role_models."+role, []string{prov}); err != nil {
			return err
		}
		if known := providerOfModel(name); known != "" && known != prov {
			return fmt.Errorf("%w: role_models.%s: %s is a %s model, not %s", domain.ErrInvalid, role, name, known, prov)
		}
	}
	return nil
}

// semanticKinds are the only calls the semantic cache can ever serve (read-only, no tools: the runtime enforces it too).
var semanticKinds = []string{"summarize", "route", "review", "split"}

func validateGateway(p ModelPolicy) error {
	for tier, models := range p.ModelTiers {
		if !ValidTier(tier) {
			return fmt.Errorf("%w: model_tiers: the tier %q does not exist (small, standard or large)", domain.ErrInvalid, tier)
		}
		for prov, name := range models {
			if !slices.Contains(KnownProviders, prov) {
				return fmt.Errorf("%w: model_tiers.%s: unknown provider %q", domain.ErrInvalid, tier, prov)
			}
			if !modelNameRe.MatchString(name) {
				return fmt.Errorf("%w: model_tiers.%s.%s: invalid model name", domain.ErrInvalid, tier, prov)
			}
			if known := providerOfModel(name); known != "" && known != prov {
				return fmt.Errorf("%w: model_tiers.%s.%s: %s is a %s model, not %s", domain.ErrInvalid, tier, prov, name, known, prov)
			}
		}
	}
	g := p.Gateway
	if g == nil {
		return nil
	}
	for kind, tier := range g.TierByKind {
		if !roleKeyRe.MatchString(kind) || (tier != "small" && tier != "standard" && tier != "large") {
			return fmt.Errorf("%w: gateway.tier_by_kind.%s: use small, standard or large", domain.ErrInvalid, kind)
		}
	}
	if g.AdaptiveSmall < 0 || g.AdaptiveSmall > 8000 {
		return fmt.Errorf("%w: gateway.adaptive_small: between 0 and 8000", domain.ErrInvalid)
	}
	if s := g.SemanticCache; s != nil {
		if s.Threshold != 0 && (s.Threshold < 0.90 || s.Threshold > 1.0) {
			return fmt.Errorf("%w: gateway.semantic_cache.threshold: between 0.90 and 1.00", domain.ErrInvalid)
		}
		if s.TTLSecs != 0 && (s.TTLSecs < 10 || s.TTLSecs > 86400) {
			return fmt.Errorf("%w: gateway.semantic_cache.ttl_s: between 10 and 86400", domain.ErrInvalid)
		}
		for _, k := range s.Kinds {
			if !slices.Contains(semanticKinds, k) {
				return fmt.Errorf("%w: gateway.semantic_cache.kinds: only %s", domain.ErrInvalid, strings.Join(semanticKinds, ", "))
			}
		}
	}
	return nil
}

// Runtime returns the payload merged into every runtime call of the tenant in
// ctx. Errors fall back to the server ceiling only (never wider), with a warning.
func (s *ModelPolicyService) Runtime(ctx context.Context) RuntimePolicy {
	org := s.org(ctx)
	ttl := s.TTL
	if ttl <= 0 {
		ttl = 10 * time.Second
	}
	s.mu.Lock()
	if c, ok := s.cache[org]; ok && time.Since(c.at) < ttl {
		s.mu.Unlock()
		return s.withDeptCap(ctx, org, c.p)
	}
	s.mu.Unlock()
	p, err := s.Store.GetModelPolicy(ctx, org)
	if err != nil {
		slog.Warn("model policy unavailable: applying the server ceiling only", "org", org, "err", err)
		return s.withDeptCap(ctx, org, s.runtimeOf(ModelPolicy{}))
	}
	rp := s.runtimeOf(normalizePolicy(p))
	s.mu.Lock()
	if s.cache == nil {
		s.cache = map[string]cachedPolicy{}
	}
	s.cache[org] = cachedPolicy{p: rp, at: time.Now()}
	s.mu.Unlock()
	return s.withDeptCap(ctx, org, rp)
}

func (s *ModelPolicyService) runtimeOf(p ModelPolicy) RuntimePolicy {
	rp := RuntimePolicy{PreferredProviders: p.PreferredProviders, RoleProviders: p.RoleProviders, RoleModels: p.RoleModels,
		ModelTiers: p.ModelTiers, Gateway: p.Gateway.runtimeMap()}
	// Allowed = organization list within the server ceiling. It is only sent
	// when something restricts it; an empty intersection becomes "none".
	switch {
	case len(p.AllowedProviders) > 0 && len(s.Ceiling) > 0:
		server := s.serverAllowed()
		for _, v := range p.AllowedProviders {
			if slices.Contains(server, v) {
				rp.AllowedProviders = append(rp.AllowedProviders, v)
			}
		}
		if len(rp.AllowedProviders) == 0 {
			rp.AllowedProviders = []string{noneProvider}
		}
	case len(p.AllowedProviders) > 0:
		rp.AllowedProviders = p.AllowedProviders
	case len(s.Ceiling) > 0:
		rp.AllowedProviders = s.serverAllowed()
		if len(rp.AllowedProviders) == 0 {
			rp.AllowedProviders = []string{noneProvider}
		}
	}
	if len(rp.RoleProviders) == 0 {
		rp.RoleProviders = nil
	}
	if len(rp.RoleModels) == 0 {
		rp.RoleModels = nil
	}
	return rp
}
