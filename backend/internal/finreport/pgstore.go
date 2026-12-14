package finreport

import (
	"context"
	"encoding/json"
	"sort"
	"sync"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/bankstmt"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// SavedMapping is one remembered mapping of a department.
type SavedMapping struct {
	Account string           `json:"account"`
	Role    string           `json:"role"`
	Mapping bankstmt.Mapping `json:"mapping"`
}

// Mappings remembers the column mapping per department and bank account. It implements drive.FinMappings.
type Mappings interface {
	Get(ctx context.Context, org, office, account, role string) (bankstmt.Mapping, bool)
	Put(ctx context.Context, org, office, account, role, by string, m bankstmt.Mapping) error
	Delete(ctx context.Context, org, office, account, role string) error
	List(ctx context.Context, org, office string) ([]SavedMapping, error)
}

// PgMappings is Mappings on Postgres (migration 1470).
type PgMappings struct{ DB OrgTx }

var _ Mappings = (*PgMappings)(nil)

func (p *PgMappings) Get(ctx context.Context, org, office, account, role string) (bankstmt.Mapping, bool) {
	var raw []byte
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT mapping FROM bank_statement_mappings WHERE org_id=$1 AND office_id=$2 AND account_key=$3 AND role=$4`, org, office, account, role).Scan(&raw)
	})
	var m bankstmt.Mapping
	if err != nil || json.Unmarshal(raw, &m) != nil || len(m.Cols) == 0 {
		return bankstmt.Mapping{}, false
	}
	return m, true
}

func (p *PgMappings) Put(ctx context.Context, org, office, account, role, by string, m bankstmt.Mapping) error {
	b, err := json.Marshal(m)
	if err != nil {
		return err
	}
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO bank_statement_mappings (org_id, office_id, account_key, role, mapping, updated_by) VALUES ($1,$2,$3,$4,$5,$6)
			ON CONFLICT (org_id, office_id, account_key, role) DO UPDATE SET mapping=EXCLUDED.mapping, updated_by=EXCLUDED.updated_by, updated_at=now()`, org, office, account, role, b, by)
		return err
	})
}

func (p *PgMappings) Delete(ctx context.Context, org, office, account, role string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM bank_statement_mappings WHERE org_id=$1 AND office_id=$2 AND account_key=$3 AND role=$4`, org, office, account, role)
		return err
	})
}

func (p *PgMappings) List(ctx context.Context, org, office string) ([]SavedMapping, error) {
	var out []SavedMapping
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT account_key, role, mapping FROM bank_statement_mappings WHERE org_id=$1 AND office_id=$2 ORDER BY account_key, role`, org, office)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var s SavedMapping
			var raw []byte
			if err := rows.Scan(&s.Account, &s.Role, &raw); err != nil {
				return err
			}
			if json.Unmarshal(raw, &s.Mapping) == nil {
				out = append(out, s)
			}
		}
		return rows.Err()
	})
	return out, err
}

// MemMappings is Mappings in memory (tests and the demo).
type MemMappings struct {
	mu sync.Mutex
	m  map[string]bankstmt.Mapping
}

var _ Mappings = (*MemMappings)(nil)

func mkey(org, office, account, role string) string {
	return org + "\x00" + office + "\x00" + account + "\x00" + role
}

func (s *MemMappings) Get(_ context.Context, org, office, account, role string) (bankstmt.Mapping, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	m, ok := s.m[mkey(org, office, account, role)]
	return m, ok
}

func (s *MemMappings) Put(_ context.Context, org, office, account, role, _ string, m bankstmt.Mapping) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.m == nil {
		s.m = map[string]bankstmt.Mapping{}
	}
	s.m[mkey(org, office, account, role)] = m
	return nil
}

func (s *MemMappings) Delete(_ context.Context, org, office, account, role string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.m, mkey(org, office, account, role))
	return nil
}

func (s *MemMappings) List(_ context.Context, org, office string) ([]SavedMapping, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	var out []SavedMapping
	prefix := org + "\x00" + office + "\x00"
	for k, m := range s.m {
		if len(k) > len(prefix) && k[:len(prefix)] == prefix {
			rest := k[len(prefix):]
			for i := len(rest) - 1; i >= 0; i-- {
				if rest[i] == 0 {
					out = append(out, SavedMapping{Account: rest[:i], Role: rest[i+1:], Mapping: m})
					break
				}
			}
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Account+out[i].Role < out[j].Account+out[j].Role })
	return out, nil
}
