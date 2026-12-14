// Package dataguard keeps what a company decides about where its data may go when an agent calls a model provider:
//
//   - Zero retention (docs/seguridad-datos-y-retencion.md §2). The provider is asked not to keep what we send. Only OpenAI's
//     own endpoint has a per-request control (`store: false`); for every other provider the platform cannot force it from
//     the request, so the company ATTESTS that its contract with that provider includes zero data retention. When zero
//     retention is mandatory (for the whole company, or for a department and every department under it) only a provider
//     with a request control or an attestation may answer; otherwise the call is refused with a plain explanation and
//     nothing is sent. The most strict rule wins down the department tree: a department cannot relax what a parent or the
//     company demands.
//   - Residency. The company records the region where its data lives (home region) and the regions where it may be
//     processed; it declares where each model provider/endpoint runs. A provider whose region is not declared, or is
//     outside the allowed regions, never answers. The runtime applies it to every candidate, fallbacks included
//     (agent-runtime/app/providers.py candidates()), and the backend applies it to the embeddings provider.
//
// The server decides; the runtime obeys and the screens only show.
package dataguard

import (
	"context"
	"fmt"
	"regexp"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

// Regions a company can pick. A closed list keeps typos from turning into a rule that blocks everything or nothing.
var Regions = []string{"us", "ca", "mx", "br", "latam", "eu", "uk", "ch", "ae", "in", "apac", "jp", "au"}

// Providers are the model providers the runtime knows (application.KnownProviders; copied here to avoid the import).
var Providers = []string{"deepseek", "anthropic", "openai", "kimi", "gemini", "custom", "vllm", "ollama", "lmstudio", "tgi", "azure_openai"}

// OrgSettings are the company-wide choices (one row per company; no row = nothing mandatory, no region rule).
type OrgSettings struct {
	// ZeroRetention: zero retention is mandatory for every department.
	ZeroRetention bool `json:"zero_retention_required"`
	// ZDRAttested are the providers whose contract the company attests includes zero data retention.
	ZDRAttested   []string   `json:"zdr_attested"`
	ZDRAttestedBy string     `json:"zdr_attested_by,omitempty"`
	ZDRAttestedAt *time.Time `json:"zdr_attested_at,omitempty"`
	// HomeRegion is where the company's data lives (recorded; the processing rule defaults to it).
	HomeRegion string `json:"home_region"`
	// AllowedRegions are the regions where data may be processed; empty = HomeRegion (and no rule while that is empty).
	AllowedRegions []string `json:"allowed_regions"`
	// ProviderRegions say where each provider/endpoint processes data ("anthropic": "eu"). Undeclared = unknown = blocked
	// while a region rule is on.
	ProviderRegions map[string]string `json:"provider_regions"`
	UpdatedBy       string            `json:"updated_by,omitempty"`
	UpdatedAt       *time.Time        `json:"updated_at,omitempty"`
}

// OfficeRule is the zero-retention rule of one department (it also binds the departments under it).
type OfficeRule struct {
	OfficeID      string    `json:"office_id"`
	ZeroRetention bool      `json:"zero_retention_required"`
	UpdatedBy     string    `json:"updated_by,omitempty"`
	UpdatedAt     time.Time `json:"updated_at"`
}

// Store keeps the settings (memory, or Postgres: migration 1280).
type Store interface {
	Org(ctx context.Context, org string) (OrgSettings, bool, error)
	PutOrg(ctx context.Context, org string, s OrgSettings) error
	Office(ctx context.Context, org, office string) (OfficeRule, bool, error)
	PutOffice(ctx context.Context, org string, r OfficeRule) error
	Offices(ctx context.Context, org string) ([]OfficeRule, error)
}

// Offices is what the service needs of the offices model.
type Offices interface {
	Model(ctx context.Context, org string) (*offices.Model, error)
}

// Effective is what applies to one department; its JSON names are the fields the runtime reads on every request.
type Effective struct {
	ZeroRetentionRequired bool              `json:"zero_retention_required"`
	ZDRAttested           []string          `json:"zdr_attested,omitempty"`
	DataRegions           []string          `json:"data_regions,omitempty"`
	ProviderRegions       map[string]string `json:"provider_regions,omitempty"`
	// InheritedFrom is the department (or "org") that makes zero retention mandatory here ("" = not mandatory).
	InheritedFrom string `json:"-"`
}

// Service reads, changes and evaluates the settings.
type Service struct {
	Store   Store
	Offices Offices
	TTL     time.Duration // cache of Effective per (org, office); default 3s, dropped on every change
	// Floor (optional) is the minimum the holding of the company imposes: zero retention and the regions it may process in. The
	// company can be stricter, never looser. An error fails closed, like any unreadable setting.
	Floor func(ctx context.Context, org string) (zeroRetention bool, regions []string, err error)
	Now   func() time.Time

	mu    sync.Mutex
	cache map[string]cachedEffective
}

type cachedEffective struct {
	e  Effective
	at time.Time
}

var regionRe = regexp.MustCompile(`^[a-z]{2,6}$`)

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

// ValidRegion says whether r is one of the regions a company can pick.
func ValidRegion(r string) bool {
	return slices.Contains(Regions, strings.ToLower(strings.TrimSpace(r)))
}

func normList(in []string) []string {
	out := []string{}
	for _, v := range in {
		v = strings.ToLower(strings.TrimSpace(v))
		if v != "" && !slices.Contains(out, v) {
			out = append(out, v)
		}
	}
	sort.Strings(out)
	return out
}

// Normalize lowercases, dedupes and validates settings before they are stored.
func Normalize(in OrgSettings) (OrgSettings, error) {
	out := in
	out.HomeRegion = strings.ToLower(strings.TrimSpace(in.HomeRegion))
	if out.HomeRegion != "" && !ValidRegion(out.HomeRegion) {
		return OrgSettings{}, fmt.Errorf("%w: unknown region %q", domain.ErrInvalid, in.HomeRegion)
	}
	out.AllowedRegions = normList(in.AllowedRegions)
	for _, r := range out.AllowedRegions {
		if !regionRe.MatchString(r) || !ValidRegion(r) {
			return OrgSettings{}, fmt.Errorf("%w: unknown region %q", domain.ErrInvalid, r)
		}
	}
	out.ZDRAttested = normList(in.ZDRAttested)
	for _, p := range out.ZDRAttested {
		if !slices.Contains(Providers, p) {
			return OrgSettings{}, fmt.Errorf("%w: unknown provider %q", domain.ErrInvalid, p)
		}
	}
	out.ProviderRegions = map[string]string{}
	for p, r := range in.ProviderRegions {
		p, r = strings.ToLower(strings.TrimSpace(p)), strings.ToLower(strings.TrimSpace(r))
		if r == "" {
			continue
		}
		if !slices.Contains(Providers, p) {
			return OrgSettings{}, fmt.Errorf("%w: unknown provider %q", domain.ErrInvalid, p)
		}
		if !ValidRegion(r) {
			return OrgSettings{}, fmt.Errorf("%w: unknown region %q", domain.ErrInvalid, r)
		}
		out.ProviderRegions[p] = r
	}
	return out, nil
}

// ProcessingRegions are the regions where data may be processed: the allowed list, or the home region when none was
// listed. Empty = no residency rule.
func (o OrgSettings) ProcessingRegions() []string {
	if len(o.AllowedRegions) > 0 {
		return o.AllowedRegions
	}
	if o.HomeRegion != "" {
		return []string{o.HomeRegion}
	}
	return nil
}

// GetOrg is the company's settings (the zero value when nothing was set).
func (s *Service) GetOrg(ctx context.Context, org string) (OrgSettings, error) {
	v, ok, err := s.Store.Org(ctx, org)
	if err != nil {
		return OrgSettings{}, err
	}
	if !ok {
		return OrgSettings{ZDRAttested: []string{}, AllowedRegions: []string{}, ProviderRegions: map[string]string{}}, nil
	}
	return v, nil
}

// PutOrg stores the company's settings and returns the old and the new ones so the caller can audit the change. Who attests
// a provider is recorded: a provider added to the attested list takes the actor and the time of this change.
func (s *Service) PutOrg(ctx context.Context, org, actor string, in OrgSettings) (old, now OrgSettings, err error) {
	n, err := Normalize(in)
	if err != nil {
		return OrgSettings{}, OrgSettings{}, err
	}
	old, err = s.GetOrg(ctx, org)
	if err != nil {
		return OrgSettings{}, OrgSettings{}, err
	}
	t := s.now()
	n.UpdatedBy, n.UpdatedAt = actor, &t
	n.ZDRAttestedBy, n.ZDRAttestedAt = old.ZDRAttestedBy, old.ZDRAttestedAt
	for _, p := range n.ZDRAttested {
		if !slices.Contains(old.ZDRAttested, p) { // a new attestation: who says so, and when
			n.ZDRAttestedBy, n.ZDRAttestedAt = actor, &t
		}
	}
	if len(n.ZDRAttested) == 0 {
		n.ZDRAttestedBy, n.ZDRAttestedAt = "", nil
	}
	if err := s.Store.PutOrg(ctx, org, n); err != nil {
		return OrgSettings{}, OrgSettings{}, err
	}
	s.drop()
	return old, n, nil
}

// OfficeView is what a viewer of one department sees.
type OfficeView struct {
	OfficeID string `json:"office_id"`
	// Own is the rule set on this very department; Required is what applies after inheritance (strictest wins).
	Own          bool   `json:"own"`
	Required     bool   `json:"required"`
	Inherits     string `json:"inherited_from,omitempty"` // "org" or the id of the department above that demands it
	InheritsName string `json:"inherited_from_name,omitempty"`
	UpdatedBy    string `json:"updated_by,omitempty"`
}

func (s *Service) office(ctx context.Context, org, office string) (*offices.Model, offices.Office, error) {
	m, err := s.Offices.Model(ctx, org)
	if err != nil {
		return nil, offices.Office{}, err
	}
	o, ok := m.Office(strings.TrimSpace(office))
	if !ok {
		return nil, offices.Office{}, fmt.Errorf("%w: office", domain.ErrNotFound)
	}
	return m, o, nil
}

// chain is the departments whose rule binds office: itself, those above it and General (which speaks for the company).
func chain(m *offices.Model, office string) []string {
	out := []string{office}
	out = append(out, m.Ancestors(office)...)
	if !slices.Contains(out, offices.GeneralID) {
		out = append(out, offices.GeneralID)
	}
	return out
}

// ViewOffice is the rule of a department and what it inherits. The caller checks that the viewer may enter it.
func (s *Service) ViewOffice(ctx context.Context, org, office string) (OfficeView, error) {
	m, o, err := s.office(ctx, org, office)
	if err != nil {
		return OfficeView{}, err
	}
	out := OfficeView{OfficeID: o.ID}
	if r, ok, err := s.Store.Office(ctx, org, o.ID); err != nil {
		return OfficeView{}, err
	} else if ok {
		out.Own, out.UpdatedBy = r.ZeroRetention, r.UpdatedBy
	}
	e, err := s.compute(ctx, org, m, o.ID)
	if err != nil {
		return OfficeView{}, err
	}
	out.Required, out.Inherits = e.ZeroRetentionRequired, e.InheritedFrom
	if out.Inherits == o.ID {
		out.Inherits = ""
	}
	if out.Inherits != "" && out.Inherits != "org" {
		if a, ok := m.Office(out.Inherits); ok {
			out.InheritsName = a.Name
		}
	}
	return out, nil
}

// SetOffice makes zero retention mandatory (or not) for a department and everything under it. It returns the old and the new
// own value. Turning it off here never relaxes what a parent or the company demands (ViewOffice says so).
func (s *Service) SetOffice(ctx context.Context, org, actor, office string, required bool) (old bool, err error) {
	_, o, err := s.office(ctx, org, office)
	if err != nil {
		return false, err
	}
	if cur, ok, err := s.Store.Office(ctx, org, o.ID); err != nil {
		return false, err
	} else if ok {
		old = cur.ZeroRetention
	}
	if err := s.Store.PutOffice(ctx, org, OfficeRule{OfficeID: o.ID, ZeroRetention: required, UpdatedBy: actor, UpdatedAt: s.now()}); err != nil {
		return false, err
	}
	s.drop()
	return old, nil
}

func (s *Service) compute(ctx context.Context, org string, m *offices.Model, office string) (Effective, error) {
	o, err := s.GetOrg(ctx, org)
	if err != nil {
		return Effective{}, err
	}
	e := Effective{ZDRAttested: o.ZDRAttested, DataRegions: o.ProcessingRegions(), ProviderRegions: o.ProviderRegions}
	if len(e.ZDRAttested) == 0 {
		e.ZDRAttested = nil
	}
	if len(e.ProviderRegions) == 0 {
		e.ProviderRegions = nil
	}
	if s.Floor != nil {
		fz, fr, err := s.Floor(ctx, org)
		if err != nil {
			return Effective{}, err
		}
		if len(fr) > 0 {
			if len(e.DataRegions) == 0 {
				e.DataRegions = normList(fr)
			} else {
				e.DataRegions = slices.DeleteFunc(slices.Clone(e.DataRegions), func(r string) bool { return !slices.Contains(normList(fr), r) })
				if len(e.DataRegions) == 0 {
					e.DataRegions = []string{"none"} // the company's regions and the holding's share none: nothing is acceptable
				}
			}
		}
		if fz {
			e.ZeroRetentionRequired, e.InheritedFrom = true, "holding"
			return e, nil
		}
	}
	if o.ZeroRetention {
		e.ZeroRetentionRequired, e.InheritedFrom = true, "org"
		return e, nil
	}
	rules, err := s.Store.Offices(ctx, org)
	if err != nil {
		return Effective{}, err
	}
	on := map[string]bool{}
	for _, r := range rules {
		if r.ZeroRetention {
			on[r.OfficeID] = true
		}
	}
	if office == "" {
		office = offices.GeneralID
	}
	chn := []string{office, offices.GeneralID}
	if m != nil {
		chn = chain(m, office)
	}
	for _, id := range chn {
		if on[id] {
			e.ZeroRetentionRequired, e.InheritedFrom = true, id
			break
		}
	}
	return e, nil
}

// Effective is what applies to a call made for an office ("" = the company level). It FAILS CLOSED: when the settings
// cannot be read, zero retention is mandatory and no region is acceptable, so nothing leaves on a guess.
func (s *Service) Effective(ctx context.Context, org, office string) Effective {
	key := org + "|" + office
	ttl := s.TTL
	if ttl <= 0 {
		ttl = 3 * time.Second
	}
	s.mu.Lock()
	if c, ok := s.cache[key]; ok && time.Since(c.at) < ttl {
		s.mu.Unlock()
		return c.e
	}
	s.mu.Unlock()
	var m *offices.Model
	if s.Offices != nil && office != "" {
		var err error
		if m, err = s.Offices.Model(ctx, org); err != nil {
			return closed()
		}
	}
	e, err := s.compute(ctx, org, m, office)
	if err != nil {
		return closed()
	}
	s.mu.Lock()
	if s.cache == nil {
		s.cache = map[string]cachedEffective{}
	}
	s.cache[key] = cachedEffective{e: e, at: time.Now()}
	s.mu.Unlock()
	return e
}

func closed() Effective {
	return Effective{ZeroRetentionRequired: true, DataRegions: []string{"unavailable"}, InheritedFrom: "org"}
}

// Refresh forgets what was cached: called when something outside the service changes what applies (a holding's floor, a company
// joining or leaving a holding) so the change is not delayed by the cache.
func (s *Service) Refresh() { s.drop() }

func (s *Service) drop() {
	s.mu.Lock()
	s.cache = nil
	s.mu.Unlock()
}

// AnyRequired says whether zero retention is mandatory for the company or for any department: what company-wide
// processing (the drive's search index) must respect, because its text can come from any department.
func (s *Service) AnyRequired(ctx context.Context, org string) bool {
	o, err := s.GetOrg(ctx, org)
	if err != nil || o.ZeroRetention {
		return true
	}
	if s.Floor != nil {
		if fz, _, err := s.Floor(ctx, org); err != nil || fz {
			return true
		}
	}
	rules, err := s.Store.Offices(ctx, org)
	if err != nil {
		return true
	}
	for _, r := range rules {
		if r.ZeroRetention {
			return true
		}
	}
	return false
}

// RuntimeFields are the fields merged into every runtime call of the office (the runtime's request mixin).
func (s *Service) RuntimeFields(ctx context.Context, org, office string) map[string]any {
	e := s.Effective(ctx, org, office)
	out := map[string]any{}
	if e.ZeroRetentionRequired {
		out["zero_retention_required"] = true
	}
	if len(e.ZDRAttested) > 0 {
		out["zdr_attested"] = e.ZDRAttested
	}
	if len(e.DataRegions) > 0 {
		out["data_regions"] = e.DataRegions
	}
	if len(e.ProviderRegions) > 0 {
		out["provider_regions"] = e.ProviderRegions
	}
	return out
}

// Block says why a company-wide provider (the embeddings of the drive search) may not receive the company's text:
// "" when it may, "zero_retention_unavailable" or "region_blocked" otherwise. Embeddings have no per-request retention
// control at all, so while zero retention is mandatory anywhere only an attested provider may embed.
func (s *Service) Block(ctx context.Context, org, provider string) string {
	o, err := s.GetOrg(ctx, org)
	if err != nil {
		return "region_blocked"
	}
	local := localEmbedEndpoint(provider)
	if regions := o.ProcessingRegions(); len(regions) > 0 {
		r := o.ProviderRegions[provider]
		if r == "" && local {
			r = localRegion(provider) // the customer says where its own data center is (ON_PREM_REGION); never inherited by a public endpoint
		}
		if r == "" || !slices.Contains(regions, r) {
			return "region_blocked"
		}
	}
	if s.AnyRequired(ctx, org) && !local && !slices.Contains(o.ZDRAttested, provider) {
		return "zero_retention_unavailable"
	}
	return ""
}

// MemStore is the in-memory Store (tests and the demo without a database).
type MemStore struct {
	mu   sync.Mutex
	orgs map[string]OrgSettings
	offs map[string]OfficeRule
}

func NewMemStore() *MemStore {
	return &MemStore{orgs: map[string]OrgSettings{}, offs: map[string]OfficeRule{}}
}

func (m *MemStore) Org(_ context.Context, org string) (OrgSettings, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	s, ok := m.orgs[org]
	return s, ok, nil
}

func (m *MemStore) PutOrg(_ context.Context, org string, s OrgSettings) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.orgs[org] = s
	return nil
}

func (m *MemStore) Office(_ context.Context, org, office string) (OfficeRule, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.offs[org+"|"+office]
	return r, ok, nil
}

func (m *MemStore) PutOffice(_ context.Context, org string, r OfficeRule) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.offs[org+"|"+r.OfficeID] = r
	return nil
}

func (m *MemStore) Offices(_ context.Context, org string) ([]OfficeRule, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []OfficeRule
	for k, r := range m.offs {
		if strings.HasPrefix(k, org+"|") {
			out = append(out, r)
		}
	}
	return out, nil
}
