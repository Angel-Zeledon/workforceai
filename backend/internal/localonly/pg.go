package localonly

import (
	"context"
	"time"

	"github.com/jackc/pgx/v5"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore is the Store on Postgres (migration 1674).
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

// Any implements Store.
func (p *PgStore) Any(ctx context.Context, org string, keys ...Key) (yes bool, err error) {
	if len(keys) == 0 {
		return false, nil
	}
	kinds, ids := make([]string, len(keys)), make([]string, len(keys))
	for i, k := range keys {
		kinds[i], ids[i] = k.Kind, k.ID
	}
	err = p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT EXISTS (SELECT 1 FROM local_only_marks m JOIN unnest($2::text[], $3::text[]) AS k(kind, id)
			ON m.kind=k.kind AND m.ref_id=k.id WHERE m.org_id=$1)`, org, kinds, ids).Scan(&yes)
	})
	return yes, err
}

// IDs implements Store.
func (p *PgStore) IDs(ctx context.Context, org, kind string, limit int) (out []string, err error) {
	var lim any
	if limit > 0 {
		lim = limit
	}
	err = p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT ref_id FROM local_only_marks WHERE org_id=$1 AND kind=$2 LIMIT $3`, org, kind, lim)
		if err != nil {
			return err
		}
		out, err = pgx.CollectRows(rows, pgx.RowTo[string])
		return err
	})
	return out, err
}

// Put implements Store.
func (p *PgStore) Put(ctx context.Context, org string, k Key, by string, at time.Time) (added bool, err error) {
	err = p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		t, err := tx.Exec(ctx, `INSERT INTO local_only_marks (org_id, kind, ref_id, set_by, created_at) VALUES ($1,$2,$3,$4,$5) ON CONFLICT DO NOTHING`,
			org, k.Kind, k.ID, by, at)
		added = err == nil && t.RowsAffected() > 0
		return err
	})
	return added, err
}

// Delete implements Store.
func (p *PgStore) Delete(ctx context.Context, org string, k Key) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM local_only_marks WHERE org_id=$1 AND kind=$2 AND ref_id=$3`, org, k.Kind, k.ID)
		return err
	})
}
