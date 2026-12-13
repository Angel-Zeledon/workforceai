package extagents

import (
	"context"
	"fmt"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/webtool"
)

// NetPolicy is the permission of an organization to let its external agents reach the PRIVATE network («permitir red
// interna», 2026-12-09). Off by default. Only the platform administration sets it. When on, an address inside a private
// range is reachable only if it falls in Allow (CIDRs) or the request started from a host name listed in Allow; loopback,
// link-local, metadata endpoints (169.254.169.254, fd00:ec2::254, 100.100.100.200...) and every other non-private range stay
// refused whatever is typed (internal/webtool.ParseInternal).
type NetPolicy struct {
	Enabled   bool      `json:"enabled"`
	Allow     []string  `json:"allow"`
	Ports     []int     `json:"ports"`
	UpdatedBy string    `json:"updated_by"`
	UpdatedAt time.Time `json:"updated_at"`
}

// NetPolicyStore keeps the policy of each organization. The Store of the service may implement it (MemStore and the
// Postgres store do); without it the policy is always off.
type NetPolicyStore interface {
	GetNetPolicy(ctx context.Context, org string) (NetPolicy, error) // zero policy when none was set
	PutNetPolicy(ctx context.Context, org string, p NetPolicy) error
}

func (s *Service) policies() NetPolicyStore {
	if p, ok := s.c.Store.(NetPolicyStore); ok {
		return p
	}
	return nil
}

// NetPolicy reads the policy of an organization.
func (s *Service) NetPolicy(ctx context.Context, org string) (NetPolicy, error) {
	st := s.policies()
	if st == nil {
		return NetPolicy{Allow: []string{}, Ports: []int{}}, nil
	}
	p, err := st.GetNetPolicy(ctx, org)
	if err != nil {
		return NetPolicy{}, err
	}
	if p.Allow == nil {
		p.Allow = []string{}
	}
	if p.Ports == nil {
		p.Ports = []int{}
	}
	return p, nil
}

// SetNetPolicy validates and saves the policy (the caller already checked that the actor is platform administration), and
// audits it. Turning it on needs at least one allowed entry: «internal network» is never «everything».
func (s *Service) SetNetPolicy(ctx context.Context, org, actor string, p NetPolicy) (NetPolicy, error) {
	st := s.policies()
	if st == nil {
		return NetPolicy{}, ErrUnavailable
	}
	in, err := webtool.ParseInternal(p.Allow, p.Ports)
	if err != nil {
		return NetPolicy{}, invalid("that address range or server cannot be allowed; use private ranges (10.x, 172.16-31.x, 192.168.x) or the name of an internal server")
	}
	if p.Enabled && len(in.CIDRs)+len(in.Hosts) == 0 {
		return NetPolicy{}, invalid("list at least one internal range or server before turning this on")
	}
	clean := NetPolicy{Enabled: p.Enabled, Allow: []string{}, Ports: append([]int{}, in.Ports...), UpdatedBy: actor, UpdatedAt: s.now()}
	for _, c := range in.CIDRs {
		clean.Allow = append(clean.Allow, c.String())
	}
	clean.Allow = append(clean.Allow, in.Hosts...)
	sort.Ints(clean.Ports)
	prev, _ := s.NetPolicy(ctx, org)
	if err := st.PutNetPolicy(ctx, org, clean); err != nil {
		return NetPolicy{}, err
	}
	s.audit(ctx, org, actor, "external_agent.net_policy", "net_policy", map[string]any{
		"was_enabled": prev.Enabled, "enabled": clean.Enabled, "allow": strings.Join(clean.Allow, ","), "ports": fmt.Sprint(clean.Ports)})
	return clean, nil
}

// Internal is what the transport and the checks of address use: nil when the organization did not turn it on (or when
// anything is wrong: fail closed).
func (s *Service) Internal(ctx context.Context, org string) *webtool.Internal {
	if org == "" {
		return nil
	}
	p, err := s.NetPolicy(ctx, org)
	if err != nil || !p.Enabled {
		return nil
	}
	in, err := webtool.ParseInternal(p.Allow, p.Ports)
	if err != nil || len(in.CIDRs)+len(in.Hosts) == 0 {
		return nil
	}
	return &in
}

type ctxKey struct{}

// OrgContext carries the organization to the transport, which asks for its network policy.
func OrgContext(ctx context.Context, org string) context.Context {
	return context.WithValue(ctx, ctxKey{}, org)
}

func orgOf(ctx context.Context) string {
	o, _ := ctx.Value(ctxKey{}).(string)
	return o
}

// checkURL validates the address of an endpoint for an organization: the default policy (public addresses) plus whatever
// the organization allowed. A custom URLCheck (tests) replaces it.
func (s *Service) checkURL(ctx context.Context, org, raw string) error {
	if s.c.URLCheck != nil {
		return s.c.URLCheck(raw)
	}
	_, _, err := webtool.NetGuard{Internal: s.Internal(ctx, org)}.CheckURL(raw)
	return err
}

// DeptCost is what the external agents of one department cost in a period.
type DeptCost struct {
	OfficeID string      `json:"office_id"`
	Calls    int         `json:"calls"`
	Answered int         `json:"answered"`
	CostUSD  float64     `json:"cost_usd"`
	Agents   []AgentCost `json:"agents"`
}

// AgentCost is one external agent's share of a DeptCost.
type AgentCost struct {
	ExtID    string  `json:"ext_id"`
	Name     string  `json:"name"`
	Calls    int     `json:"calls"`
	Answered int     `json:"answered"`
	CostUSD  float64 `json:"cost_usd"`
}

// CostByDepartment adds the calls since a moment per department (the one that owns the agent: the department the cost is
// charged to) and per agent. Highest cost first.
func (s *Service) CostByDepartment(ctx context.Context, org string, since, until time.Time) ([]DeptCost, error) {
	agents, err := s.c.Store.ListAgents(ctx, org)
	if err != nil {
		return nil, err
	}
	names := map[string]string{}
	for _, a := range agents {
		names[a.ID] = a.Name
	}
	calls, err := s.c.Store.ListCalls(ctx, org, "", 50000)
	if err != nil {
		return nil, err
	}
	byOffice := map[string]*DeptCost{}
	byAgent := map[string]map[string]*AgentCost{}
	for _, c := range calls {
		if c.CreatedAt.Before(since) || (!until.IsZero() && !c.CreatedAt.Before(until)) {
			continue
		}
		d := byOffice[c.OfficeID]
		if d == nil {
			d = &DeptCost{OfficeID: c.OfficeID, Agents: []AgentCost{}}
			byOffice[c.OfficeID] = d
			byAgent[c.OfficeID] = map[string]*AgentCost{}
		}
		ac := byAgent[c.OfficeID][c.ExtID]
		if ac == nil {
			ac = &AgentCost{ExtID: c.ExtID, Name: names[c.ExtID]}
			byAgent[c.OfficeID][c.ExtID] = ac
		}
		d.Calls++
		ac.Calls++
		if c.Status == CallOK {
			d.Answered++
			ac.Answered++
			d.CostUSD += c.CostUSD
			ac.CostUSD += c.CostUSD
		}
	}
	out := make([]DeptCost, 0, len(byOffice))
	for id, d := range byOffice {
		for _, ac := range byAgent[id] {
			d.Agents = append(d.Agents, *ac)
		}
		sort.Slice(d.Agents, func(i, j int) bool { return d.Agents[i].CostUSD > d.Agents[j].CostUSD })
		out = append(out, *d)
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].CostUSD != out[j].CostUSD {
			return out[i].CostUSD > out[j].CostUSD
		}
		return out[i].OfficeID < out[j].OfficeID
	})
	return out, nil
}

// MonthStart is the first moment of the month of now (the period of the cost view).
func (s *Service) MonthStart() time.Time { return monthStart(s.now()) }
