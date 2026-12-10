package postgres

import (
	"context"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/branch"
)

// BranchStore implements branch.Store on Postgres (migrations 1221 and 1222). Row-Level Security applies.
type BranchStore struct{ S *Store }

var _ branch.Store = (*BranchStore)(nil)

func (b *BranchStore) Ceilings(ctx context.Context, org string) (map[string]string, error) {
	out := map[string]string{}
	err := b.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT department_id, max_level FROM department_autonomy_ceilings WHERE org_id=$1`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var d, l string
			if err := rows.Scan(&d, &l); err != nil {
				return err
			}
			out[d] = l
		}
		return rows.Err()
	})
	return out, err
}

func (b *BranchStore) SetCeiling(ctx context.Context, org, dept, level, by string) error {
	return b.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if level == "" {
			_, err := tx.Exec(ctx, `DELETE FROM department_autonomy_ceilings WHERE org_id=$1 AND department_id=$2`, org, dept)
			return err
		}
		_, err := tx.Exec(ctx, `INSERT INTO department_autonomy_ceilings (org_id, department_id, max_level, set_by, set_at) VALUES ($1,$2,$3,$4,now())
			ON CONFLICT (org_id, department_id) DO UPDATE SET max_level=EXCLUDED.max_level, set_by=EXCLUDED.set_by, set_at=now()`, org, dept, level, by)
		return err
	})
}

func (b *BranchStore) Shares(ctx context.Context, org string) ([]branch.Share, error) {
	out := []branch.Share{}
	err := b.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT parent_id, child_id, pct::float8 FROM department_budget_shares WHERE org_id=$1 ORDER BY parent_id, child_id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var s branch.Share
			if err := rows.Scan(&s.ParentID, &s.ChildID, &s.Pct); err != nil {
				return err
			}
			out = append(out, s)
		}
		return rows.Err()
	})
	return out, err
}

// SetShares replaces the shares of one parent in a transaction under the tree lock, so two writers cannot add up to
// more than 100 together.
func (b *BranchStore) SetShares(ctx context.Context, org, parent string, shares []branch.Share, by string) error {
	if err := branch.ValidateShares(parent, shares); err != nil {
		return err
	}
	return b.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if err := lockTree(ctx, tx, org); err != nil {
			return err
		}
		if _, err := tx.Exec(ctx, `DELETE FROM department_budget_shares WHERE org_id=$1 AND parent_id=$2`, org, parent); err != nil {
			return err
		}
		for _, s := range shares {
			// a child has one share: moving it from another parent replaces that one
			if _, err := tx.Exec(ctx, `INSERT INTO department_budget_shares (org_id, child_id, parent_id, pct, set_by, set_at) VALUES ($1,$2,$3,$4,$5,now())
				ON CONFLICT (org_id, child_id) DO UPDATE SET parent_id=EXCLUDED.parent_id, pct=EXCLUDED.pct, set_by=EXCLUDED.set_by, set_at=now()`,
				org, s.ChildID, parent, s.Pct, by); err != nil {
				return err
			}
		}
		return nil
	})
}

func (b *BranchStore) DropShares(ctx context.Context, org, dept string) error {
	return b.S.exec(ctx, org, `DELETE FROM department_budget_shares WHERE org_id=$1 AND (child_id=$2 OR parent_id=$2)`, org, dept)
}

func (b *BranchStore) DropShare(ctx context.Context, org, child string) error {
	return b.S.exec(ctx, org, `DELETE FROM department_budget_shares WHERE org_id=$1 AND child_id=$2`, org, child)
}
