package approvalsla

import (
	"context"

	"github.com/jackc/pgx/v5"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PG is the Store on Postgres (migration 1322).
type PG struct{ DB OrgTx }

var _ Store = (*PG)(nil)
var _ Store = (*Mem)(nil)

func (p *PG) List(ctx context.Context, org string) ([]Config, error) {
	out := []Config{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT department_id, level_hours, remind_hours FROM approval_sla WHERE org_id=$1 ORDER BY department_id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var c Config
			if err := rows.Scan(&c.DeptID, &c.LevelHours, &c.RemindHours); err != nil {
				return err
			}
			out = append(out, c)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PG) Put(ctx context.Context, org string, c Config, by string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO approval_sla (org_id, department_id, level_hours, remind_hours, updated_by) VALUES ($1,$2,$3,$4,$5)
			ON CONFLICT (org_id, department_id) DO UPDATE SET level_hours=EXCLUDED.level_hours, remind_hours=EXCLUDED.remind_hours, updated_by=EXCLUDED.updated_by, updated_at=now()`,
			org, c.DeptID, c.LevelHours, c.RemindHours, by)
		return err
	})
}

func (p *PG) Delete(ctx context.Context, org, dept string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM approval_sla WHERE org_id=$1 AND department_id=$2`, org, dept)
		return err
	})
}
