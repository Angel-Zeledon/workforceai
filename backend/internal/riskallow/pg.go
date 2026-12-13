package riskallow

import (
	"context"

	"github.com/jackc/pgx/v5"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PG is the Store on Postgres (migration 1340).
type PG struct{ DB OrgTx }

var _ Store = (*PG)(nil)
var _ Store = (*Mem)(nil)

func (p *PG) List(ctx context.Context, org string) ([]Allowance, error) {
	out := []Allowance{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT department_id, capability, allow, reason, set_by, set_at FROM write_allowances WHERE org_id=$1 ORDER BY department_id, capability`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var a Allowance
			if err := rows.Scan(&a.DeptID, &a.Capability, &a.Allow, &a.Reason, &a.SetBy, &a.SetAt); err != nil {
				return err
			}
			out = append(out, a)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PG) Put(ctx context.Context, org string, a Allowance) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO write_allowances (org_id, department_id, capability, allow, reason, set_by, set_at) VALUES ($1,$2,$3,$4,$5,$6,$7)
			ON CONFLICT (org_id, department_id, capability) DO UPDATE SET allow=EXCLUDED.allow, reason=EXCLUDED.reason, set_by=EXCLUDED.set_by, set_at=EXCLUDED.set_at`,
			org, a.DeptID, a.Capability, a.Allow, a.Reason, a.SetBy, a.SetAt)
		return err
	})
}

func (p *PG) Delete(ctx context.Context, org, dept, capability string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM write_allowances WHERE org_id=$1 AND department_id=$2 AND capability=$3`, org, dept, capability)
		return err
	})
}
