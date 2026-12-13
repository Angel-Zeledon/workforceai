package slo

import (
	"context"
	"encoding/json"
	"errors"
	"slices"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

// MemStore keeps the targets and the alerts in memory (demo, tests).
type MemStore struct {
	mu      sync.Mutex
	targets map[string]map[string]Target // org -> scope|id -> target
	alerts  map[string][]Alert
}

// NewMemStore builds an empty store.
func NewMemStore() *MemStore {
	return &MemStore{targets: map[string]map[string]Target{}, alerts: map[string][]Alert{}}
}

var _ Store = (*MemStore)(nil)

func (m *MemStore) Targets(_ context.Context, org string) ([]Target, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Target
	for _, t := range m.targets[org] {
		out = append(out, t)
	}
	slices.SortFunc(out, func(a, b Target) int {
		if a.Scope != b.Scope {
			return compareStr(a.Scope, b.Scope)
		}
		return compareStr(a.ScopeID, b.ScopeID)
	})
	return out, nil
}

func compareStr(a, b string) int {
	switch {
	case a < b:
		return -1
	case a > b:
		return 1
	}
	return 0
}

func (m *MemStore) PutTarget(_ context.Context, org string, t Target) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.targets[org] == nil {
		m.targets[org] = map[string]Target{}
	}
	m.targets[org][t.Scope+"|"+t.ScopeID] = t
	return nil
}

func (m *MemStore) DeleteTarget(_ context.Context, org, scope, scopeID string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.targets[org], scope+"|"+scopeID)
	return nil
}

func (m *MemStore) Alerts(_ context.Context, org string, limit int) ([]Alert, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := slices.Clone(m.alerts[org])
	slices.SortFunc(out, func(a, b Alert) int { return b.OpenedAt.Compare(a.OpenedAt) })
	if len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}

func (m *MemStore) OpenAlert(_ context.Context, org string, a Alert) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for i, x := range m.alerts[org] {
		if x.State == "open" && x.Scope == a.Scope && x.ScopeID == a.ScopeID && x.Kind == a.Kind {
			m.alerts[org][i].Burn, m.alerts[org][i].Detail = a.Burn, a.Detail
			return false, nil
		}
	}
	m.alerts[org] = append(m.alerts[org], a)
	return true, nil
}

func (m *MemStore) CloseAlert(_ context.Context, org, scope, scopeID, kind string, at time.Time) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for i, x := range m.alerts[org] {
		if x.State == "open" && x.Scope == scope && x.ScopeID == scopeID && x.Kind == kind {
			t := at
			m.alerts[org][i].State, m.alerts[org][i].ClosedAt = "closed", &t
			return true, nil
		}
	}
	return false, nil
}

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PG is the Store on Postgres (migration 1271).
type PG struct{ DB OrgTx }

var _ Store = (*PG)(nil)

func (p *PG) Targets(ctx context.Context, org string) ([]Target, error) {
	var out []Target
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT scope, scope_id, success_target::float8, p95_ms, window_days, updated_by, updated_at FROM slo_targets
			WHERE org_id=$1 ORDER BY scope, scope_id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var t Target
			if err := rows.Scan(&t.Scope, &t.ScopeID, &t.SuccessPct, &t.P95MS, &t.WindowDays, &t.UpdatedBy, &t.UpdatedAt); err != nil {
				return err
			}
			out = append(out, t)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PG) PutTarget(ctx context.Context, org string, t Target) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO slo_targets (org_id, scope, scope_id, success_target, p95_ms, window_days, updated_by, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
			ON CONFLICT (org_id, scope, scope_id) DO UPDATE SET success_target=EXCLUDED.success_target, p95_ms=EXCLUDED.p95_ms, window_days=EXCLUDED.window_days,
				updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at`, org, t.Scope, t.ScopeID, t.SuccessPct, t.P95MS, t.WindowDays, t.UpdatedBy, t.UpdatedAt)
		return err
	})
}

func (p *PG) DeleteTarget(ctx context.Context, org, scope, scopeID string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM slo_targets WHERE org_id=$1 AND scope=$2 AND scope_id=$3`, org, scope, scopeID)
		return err
	})
}

func (p *PG) Alerts(ctx context.Context, org string, limit int) ([]Alert, error) {
	var out []Alert
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT id, scope, scope_id, kind, state, burn::float8, detail, opened_at, closed_at FROM slo_alerts
			WHERE org_id=$1 ORDER BY opened_at DESC, id LIMIT $2`, org, limit)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var a Alert
			var detail []byte
			if err := rows.Scan(&a.ID, &a.Scope, &a.ScopeID, &a.Kind, &a.State, &a.Burn, &detail, &a.OpenedAt, &a.ClosedAt); err != nil {
				return err
			}
			_ = json.Unmarshal(detail, &a.Detail)
			out = append(out, a)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PG) OpenAlert(ctx context.Context, org string, a Alert) (bool, error) {
	detail, _ := json.Marshal(a.Detail)
	created := false
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE slo_alerts SET burn=$5, detail=$6 WHERE org_id=$1 AND scope=$2 AND scope_id=$3 AND kind=$4 AND state='open'`,
			org, a.Scope, a.ScopeID, a.Kind, a.Burn, detail)
		if err != nil || tag.RowsAffected() > 0 {
			return err
		}
		_, err = tx.Exec(ctx, `INSERT INTO slo_alerts (org_id, id, scope, scope_id, kind, state, burn, detail, opened_at) VALUES ($1,$2,$3,$4,$5,'open',$6,$7,$8)`,
			org, a.ID, a.Scope, a.ScopeID, a.Kind, a.Burn, detail, a.OpenedAt)
		created = err == nil
		return err
	})
	var pe *pgconn.PgError
	if errors.As(err, &pe) && pe.Code == "23505" { // two servers opened it at the same moment: the other one did
		return false, nil
	}
	return created, err
}

func (p *PG) CloseAlert(ctx context.Context, org, scope, scopeID, kind string, at time.Time) (bool, error) {
	closed := false
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE slo_alerts SET state='closed', closed_at=$5 WHERE org_id=$1 AND scope=$2 AND scope_id=$3 AND kind=$4 AND state='open'`,
			org, scope, scopeID, kind, at)
		closed = err == nil && tag.RowsAffected() > 0
		return err
	})
	return closed, err
}
