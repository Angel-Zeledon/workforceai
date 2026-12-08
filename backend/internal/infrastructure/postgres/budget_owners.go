package postgres

import "context"

// BudgetOwnersStore persists who answers for the budget of each department (migration 1001). It implements
// offices.BudgetOwnerStore.
type BudgetOwnersStore struct{ S *Store }

func (b *BudgetOwnersStore) ListBudgetOwners(ctx context.Context, org string) (map[string]string, error) {
	type row struct{ dept, user string }
	rows, err := many(ctx, b.S, org, func(r scanner) (row, error) {
		var x row
		err := r.Scan(&x.dept, &x.user)
		return x, err
	}, `SELECT department_id, user_id FROM department_budget_owners WHERE org_id=$1`, org)
	out := make(map[string]string, len(rows))
	for _, r := range rows {
		out[r.dept] = r.user
	}
	return out, err
}

func (b *BudgetOwnersStore) SetBudgetOwner(ctx context.Context, org, dept, user, by string) error {
	return b.S.exec(ctx, org, `INSERT INTO department_budget_owners (org_id, department_id, user_id, set_by, set_at)
		VALUES ($1,$2,$3,$4, now())
		ON CONFLICT (org_id, department_id) DO UPDATE SET user_id=EXCLUDED.user_id, set_by=EXCLUDED.set_by, set_at=EXCLUDED.set_at`,
		org, dept, user, by)
}

func (b *BudgetOwnersStore) ClearBudgetOwner(ctx context.Context, org, dept string) error {
	return b.S.exec(ctx, org, `DELETE FROM department_budget_owners WHERE org_id=$1 AND department_id=$2`, org, dept)
}
