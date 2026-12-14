package postgres

import (
	"context"
	"time"

	"aiworkforce/backend/internal/capkits"
)

// CapabilityStore implements capkits.Store on Postgres (migration 1580). Every call runs through WithOrgTx, so Row-Level
// Security applies.
type CapabilityStore struct{ S *Store }

var _ capkits.Store = (*CapabilityStore)(nil)

// Capabilities adapts the Store to capkits.Store.
func (s *Store) Capabilities() *CapabilityStore { return &CapabilityStore{S: s} }

const capCols = `scope, kind, item, mode, reason, set_by, set_at`

func scanCap(r scanner) (capkits.Stored, error) {
	var st capkits.Stored
	var kind, item string
	if err := r.Scan(&st.Scope, &kind, &item, &st.Rule.Mode, &st.Rule.Reason, &st.By, &st.At); err != nil {
		return st, err
	}
	st.Rule.Ref = capkits.Ref{Kind: kind, ID: item}
	st.At = st.At.UTC()
	return st, nil
}

func (p *CapabilityStore) ListScope(ctx context.Context, org, scope string) ([]capkits.Stored, error) {
	return many(ctx, p.S, org, scanCap, `SELECT `+capCols+` FROM capability_rules WHERE org_id=$1 AND scope=$2 ORDER BY kind, item`, org, scope)
}

func (p *CapabilityStore) ListAll(ctx context.Context, org string) ([]capkits.Stored, error) {
	return many(ctx, p.S, org, scanCap, `SELECT `+capCols+` FROM capability_rules WHERE org_id=$1 ORDER BY scope, kind, item`, org)
}

func (p *CapabilityStore) Put(ctx context.Context, org string, s capkits.Stored) error {
	if s.At.IsZero() {
		s.At = time.Now().UTC()
	}
	return p.S.exec(ctx, org, `INSERT INTO capability_rules (org_id, `+capCols+`) VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
		ON CONFLICT (org_id, scope, kind, item) DO UPDATE SET mode=EXCLUDED.mode, reason=EXCLUDED.reason, set_by=EXCLUDED.set_by, set_at=EXCLUDED.set_at`,
		org, s.Scope, s.Rule.Ref.Kind, s.Rule.Ref.ID, s.Rule.Mode, s.Rule.Reason, s.By, s.At)
}

func (p *CapabilityStore) Delete(ctx context.Context, org, scope string, ref capkits.Ref) error {
	return p.S.exec(ctx, org, `DELETE FROM capability_rules WHERE org_id=$1 AND scope=$2 AND kind=$3 AND item=$4`, org, scope, ref.Kind, ref.ID)
}
