package mcpserver

import (
	"context"
	"errors"
	"sort"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"
)

// Rules say which tools of the catalog a company lets its people reach through MCP. Two levels, the strictest wins:
//
//	company     default: every tool is on except the destructive ones, which are off until the company turns them on.
//	department  a department (and, through the tree, its subdepartments) can only turn tools OFF for the people who work
//	            in it; a department can never turn on what the company turned off.
const (
	ScopeCompany = "company"
	ScopeOffice  = "office"
)

// Rule is one switch.
type Rule struct {
	Scope     string    `json:"scope"`    // company | office
	ScopeID   string    `json:"scope_id"` // "" for company, the department id otherwise
	Tool      string    `json:"tool"`
	Enabled   bool      `json:"enabled"`
	UpdatedBy string    `json:"updated_by"`
	UpdatedAt time.Time `json:"updated_at"`
}

// ErrUnknownTool: the tool is not in the catalog.
var ErrUnknownTool = errors.New("mcpserver: unknown tool")

// RuleStore keeps the switches (memory, or Postgres: migration 1630).
type RuleStore interface {
	List(ctx context.Context, org string) ([]Rule, error)
	Put(ctx context.Context, org string, r Rule) error
	Delete(ctx context.Context, org, scope, scopeID, tool string) error
}

// Ruleset is the rules of one organization, read once per call.
type Ruleset struct {
	company map[string]bool
	office  map[string]map[string]bool // office -> tool -> enabled
}

// NewRuleset indexes rules.
func NewRuleset(rules []Rule) Ruleset {
	rs := Ruleset{company: map[string]bool{}, office: map[string]map[string]bool{}}
	for _, r := range rules {
		if r.Scope == ScopeCompany {
			rs.company[r.Tool] = r.Enabled
			continue
		}
		if rs.office[r.ScopeID] == nil {
			rs.office[r.ScopeID] = map[string]bool{}
		}
		rs.office[r.ScopeID][r.Tool] = r.Enabled
	}
	return rs
}

// CompanyOn: the company default for a tool (destructive tools are off unless the company turned them on).
func (rs Ruleset) CompanyOn(tool string) bool {
	if v, ok := rs.company[tool]; ok {
		return v
	}
	t, ok := Lookup(tool)
	return ok && !t.Destructive()
}

// OfficeOff: a department of the chain turned the tool off.
func (rs Ruleset) OfficeOff(tool string, chain []string) bool {
	for _, o := range chain {
		if v, ok := rs.office[o][tool]; ok && !v {
			return true
		}
	}
	return false
}

// Allowed applies both levels for the given departments (each one is a chain: the department and its ancestors). The
// tool is off if the company turned it off or ANY of the chains turned it off.
func (rs Ruleset) Allowed(tool string, chains ...[]string) bool {
	if !rs.CompanyOn(tool) {
		return false
	}
	for _, c := range chains {
		if rs.OfficeOff(tool, c) {
			return false
		}
	}
	return true
}

// Rules lists the office switches that turn a tool off, by department.
func (rs Ruleset) OfficesOff(tool string) []string {
	out := []string{}
	for o, tt := range rs.office {
		if v, ok := tt[tool]; ok && !v {
			out = append(out, o)
		}
	}
	sort.Strings(out)
	return out
}

// MemRules is the in-memory store (tests and the demo without Postgres).
type MemRules struct {
	mu   sync.Mutex
	rows map[string]map[string]Rule // org -> key -> rule
}

// NewMemRules makes an empty store.
func NewMemRules() *MemRules { return &MemRules{rows: map[string]map[string]Rule{}} }

func key(scope, id, tool string) string { return scope + "|" + id + "|" + tool }

func (s *MemRules) List(_ context.Context, org string) ([]Rule, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := []Rule{}
	for _, r := range s.rows[org] {
		out = append(out, r)
	}
	sort.Slice(out, func(i, j int) bool {
		return key(out[i].Scope, out[i].ScopeID, out[i].Tool) < key(out[j].Scope, out[j].ScopeID, out[j].Tool)
	})
	return out, nil
}

func (s *MemRules) Put(_ context.Context, org string, r Rule) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.rows[org] == nil {
		s.rows[org] = map[string]Rule{}
	}
	s.rows[org][key(r.Scope, r.ScopeID, r.Tool)] = r
	return nil
}

func (s *MemRules) Delete(_ context.Context, org, scope, scopeID, tool string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.rows[org], key(scope, scopeID, tool))
	return nil
}

// DB is what the Postgres store needs (the same shape as publicapi.DB).
type DB interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PG implements RuleStore on Postgres (migration 1630).
type PG struct{ DB DB }

func (p *PG) List(ctx context.Context, org string) ([]Rule, error) {
	out := []Rule{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT scope, scope_id, tool, enabled, updated_by, updated_at FROM mcp_tool_rules WHERE org_id = $1 ORDER BY scope, scope_id, tool`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var r Rule
			if err := rows.Scan(&r.Scope, &r.ScopeID, &r.Tool, &r.Enabled, &r.UpdatedBy, &r.UpdatedAt); err != nil {
				return err
			}
			out = append(out, r)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PG) Put(ctx context.Context, org string, r Rule) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO mcp_tool_rules (org_id, scope, scope_id, tool, enabled, updated_by, updated_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7)
			ON CONFLICT (org_id, scope, scope_id, tool) DO UPDATE SET enabled = EXCLUDED.enabled, updated_by = EXCLUDED.updated_by, updated_at = EXCLUDED.updated_at`,
			org, r.Scope, r.ScopeID, r.Tool, r.Enabled, r.UpdatedBy, r.UpdatedAt)
		return err
	})
}

func (p *PG) Delete(ctx context.Context, org, scope, scopeID, tool string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM mcp_tool_rules WHERE org_id = $1 AND scope = $2 AND scope_id = $3 AND tool = $4`, org, scope, scopeID, tool)
		return err
	})
}
