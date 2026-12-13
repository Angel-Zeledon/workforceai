package sharedsvc

import (
	"context"

	"github.com/jackc/pgx/v5"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore is the Store on Postgres (migration 1313).
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

func (p *PgStore) Put(ctx context.Context, org string, s Service) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO shared_services (org_id, office_id, description, enabled_by, enabled_at) VALUES ($1,$2,$3,$4,$5)
			ON CONFLICT (org_id, office_id) DO UPDATE SET description=$3`, org, s.OfficeID, s.Description, s.EnabledBy, s.EnabledAt)
		return err
	})
}

func (p *PgStore) Delete(ctx context.Context, org, office string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM shared_services WHERE org_id=$1 AND office_id=$2`, org, office)
		return err
	})
}

func (p *PgStore) List(ctx context.Context, org string) ([]Service, error) {
	out := []Service{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT office_id, description, enabled_by, enabled_at FROM shared_services WHERE org_id=$1 ORDER BY office_id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var s Service
			if err := rows.Scan(&s.OfficeID, &s.Description, &s.EnabledBy, &s.EnabledAt); err != nil {
				return err
			}
			out = append(out, s)
		}
		return rows.Err()
	})
	return out, err
}
