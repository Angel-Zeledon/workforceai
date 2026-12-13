package postgres

import (
	"context"
	"sort"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/orgchart"
)

// The atomic operations of the department tree on Postgres (migration 1220): move, close (soft delete) and restore.
// Each runs in one transaction under an advisory lock of the organization's tree, so two people reorganizing at the
// same moment are serialized and the second one is checked against what the first one left. Nothing is deleted.

var _ orgchart.TreeStore = (*OrgChartStore)(nil)

// lockTree takes the tree lock of the organization until the end of the transaction.
func lockTree(ctx context.Context, tx pgx.Tx, org string) error {
	_, err := tx.Exec(ctx, `SELECT pg_advisory_xact_lock(hashtextextended('department-tree:' || $1::text, 0))`, org)
	return err
}

func liveDepartments(ctx context.Context, tx pgx.Tx, org string) ([]orgchart.Department, error) {
	rows, err := tx.Query(ctx, `SELECT id, name, parent_id, head_kind, head_id, cost_center, created_at, updated_at
		FROM departments WHERE org_id=$1 AND deleted_at IS NULL ORDER BY created_at, id`, org)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []orgchart.Department
	for rows.Next() {
		var d orgchart.Department
		var hk string
		if err := rows.Scan(&d.ID, &d.Name, &d.ParentID, &hk, &d.Head.ID, &d.CostCenter, &d.CreatedAt, &d.UpdatedAt); err != nil {
			return nil, err
		}
		d.Head.Kind = orgchart.Kind(hk)
		out = append(out, d)
	}
	return out, rows.Err()
}

func closedDepartments(ctx context.Context, tx pgx.Tx, org string) ([]orgchart.ArchivedDepartment, error) {
	rows, err := tx.Query(ctx, `SELECT id, name, parent_id, head_kind, head_id, cost_center, created_at, updated_at,
		deleted_at, deleted_by, delete_batch, delete_reason, merged_into, COALESCE(recover_until, deleted_at)
		FROM departments WHERE org_id=$1 AND deleted_at IS NOT NULL AND purged_at IS NULL ORDER BY deleted_at, id`, org)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []orgchart.ArchivedDepartment
	for rows.Next() {
		var d orgchart.ArchivedDepartment
		var hk string
		if err := rows.Scan(&d.ID, &d.Name, &d.ParentID, &hk, &d.Head.ID, &d.CostCenter, &d.CreatedAt, &d.UpdatedAt,
			&d.ArchivedAt, &d.ArchivedBy, &d.Batch, &d.Reason, &d.MergedInto, &d.RecoverUntil); err != nil {
			return nil, err
		}
		d.Head.Kind = orgchart.Kind(hk)
		out = append(out, d)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	// the root of a batch is the one whose parent is not in the same batch
	inBatch := map[[2]string]bool{}
	for _, d := range out {
		inBatch[[2]string{d.Batch, d.ID}] = true
	}
	for i := range out {
		out[i].Root = out[i].ParentID == "" || !inBatch[[2]string{out[i].Batch, out[i].ParentID}]
	}
	return out, nil
}

func (o *OrgChartStore) MoveChecked(ctx context.Context, org, id, newParent string, now time.Time) (before, after orgchart.Department, err error) {
	err = o.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if err := lockTree(ctx, tx, org); err != nil {
			return err
		}
		live, err := liveDepartments(ctx, tx, org)
		if err != nil {
			return err
		}
		var perr error
		if before, after, perr = orgchart.PlanMove(live, id, newParent, now); perr != nil {
			return perr
		}
		if before.ParentID == after.ParentID {
			return nil
		}
		_, err = tx.Exec(ctx, `UPDATE departments SET parent_id=$3, updated_at=$4 WHERE org_id=$1 AND id=$2 AND deleted_at IS NULL`, org, id, newParent, now)
		return err
	})
	return before, after, err
}

func (o *OrgChartStore) ArchiveBranch(ctx context.Context, org, root string, in orgchart.ArchiveInput) ([]string, error) {
	var ids []string
	err := o.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if err := lockTree(ctx, tx, org); err != nil {
			return err
		}
		live, err := liveDepartments(ctx, tx, org)
		if err != nil {
			return err
		}
		if ids, err = orgchart.PlanArchive(live, root); err != nil {
			return err
		}
		_, err = tx.Exec(ctx, `UPDATE departments SET deleted_at=$3, deleted_by=$4, delete_batch=$5, delete_reason=$6, merged_into=$7, recover_until=$8
			WHERE org_id=$1 AND id = ANY($2) AND deleted_at IS NULL`,
			org, ids, in.At, in.By, in.Batch, in.Reason, in.MergedInto, in.At.Add(orgchart.RecoveryPeriod))
		return err
	})
	return ids, err
}

func (o *OrgChartStore) RestoreBranch(ctx context.Context, org, root string, setParent bool, newParent string, now time.Time) ([]string, error) {
	var ids []string
	err := o.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if err := lockTree(ctx, tx, org); err != nil {
			return err
		}
		live, err := liveDepartments(ctx, tx, org)
		if err != nil {
			return err
		}
		closed, err := closedDepartments(ctx, tx, org)
		if err != nil {
			return err
		}
		parent, batch, err := orgchart.PlanRestore(live, closed, root, setParent, newParent, now)
		if err != nil {
			return err
		}
		for _, d := range batch {
			ids = append(ids, d.ID)
		}
		_, err = tx.Exec(ctx, `UPDATE departments SET deleted_at=NULL, deleted_by='', delete_batch='', delete_reason='', merged_into='',
			recover_until=NULL, updated_at=$3, parent_id = CASE WHEN id=$4 THEN $5 ELSE parent_id END
			WHERE org_id=$1 AND id = ANY($2)`, org, ids, now, root, parent)
		return err
	})
	return ids, err
}

func (o *OrgChartStore) ListArchived(ctx context.Context, org string) ([]orgchart.ArchivedDepartment, error) {
	var out []orgchart.ArchivedDepartment
	err := o.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var err error
		out, err = closedDepartments(ctx, tx, org)
		return err
	})
	return out, err
}

// PurgeBatch permanently closes the closed departments of a batch whose recovery period has ended.
func (o *OrgChartStore) PurgeBatch(ctx context.Context, org, batch string, now time.Time) ([]string, error) {
	var ids []string
	err := o.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if err := lockTree(ctx, tx, org); err != nil {
			return err
		}
		rows, err := tx.Query(ctx, `UPDATE departments SET purged_at=$3 WHERE org_id=$1 AND delete_batch=$2 AND deleted_at IS NOT NULL
			AND purged_at IS NULL AND COALESCE(recover_until, deleted_at) < $3 RETURNING id`, org, batch, now)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var id string
			if err := rows.Scan(&id); err != nil {
				return err
			}
			ids = append(ids, id)
		}
		return rows.Err()
	})
	sort.Strings(ids)
	return ids, err
}
