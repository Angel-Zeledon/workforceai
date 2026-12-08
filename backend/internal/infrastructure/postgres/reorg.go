package postgres

import (
	"context"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/reorg"
)

// ReorgStore implements reorg.Relocator on Postgres: everything keyed to a department id (migrations 818-860, 900,
// 960). Every call runs through WithOrgTx, so Row-Level Security applies, and a move is one transaction.
type ReorgStore struct{ S *Store }

var _ reorg.Relocator = (*ReorgStore)(nil)

// reorgTable is a table with an office column and where it counts in the preview.
type reorgTable struct {
	table, column string
	bucket        func(*reorg.Counts) *int
}

var reorgTables = []reorgTable{
	{"memory_docs", "office_id", func(c *reorg.Counts) *int { return &c.Memory }},
	{"skills", "office_id", func(c *reorg.Counts) *int { return &c.Skills }},
	{"connections", "office_id", func(c *reorg.Counts) *int { return &c.Connections }},
	{"goals", "office_id", func(c *reorg.Counts) *int { return &c.Goals }},
	{"schedules", "office_id", func(c *reorg.Counts) *int { return &c.Schedules }},
	{"meetings", "office_id", func(c *reorg.Counts) *int { return &c.Meetings }},
	{"request_library", "office_id", func(c *reorg.Counts) *int { return &c.Library }},
	{"agent_catalog_entries", "office_id", func(c *reorg.Counts) *int { return &c.Catalog }},
	{"drive_office_shares", "owner_office_id", func(c *reorg.Counts) *int { return &c.Shares }},
	{"requests", "office_id", func(c *reorg.Counts) *int { return &c.History }},
	{"tasks", "office_id", func(c *reorg.Counts) *int { return &c.History }},
	{"messages", "office_id", func(c *reorg.Counts) *int { return &c.History }},
	{"usage_entries", "office_id", nil},
	{"agent_retirements", "office_id", nil},
}

// Count says how much is keyed to the department.
func (r *ReorgStore) Count(ctx context.Context, org, office string) (reorg.Counts, error) {
	var out reorg.Counts
	err := r.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		for _, t := range reorgTables {
			if t.bucket == nil {
				continue
			}
			var n int
			if err := tx.QueryRow(ctx, `SELECT count(*) FROM `+t.table+` WHERE org_id=$1 AND `+t.column+`=$2`, org, office).Scan(&n); err != nil {
				return err
			}
			*t.bucket(&out) += n
		}
		return nil
	})
	return out, err
}

// Move gives everything keyed to `from` to `to`.
func (r *ReorgStore) Move(ctx context.Context, org, from, to, pathFrom, pathTo string) (reorg.Counts, error) {
	var out reorg.Counts
	err := r.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		for _, t := range reorgTables {
			tag, err := tx.Exec(ctx, `UPDATE `+t.table+` SET `+t.column+`=$3 WHERE org_id=$1 AND `+t.column+`=$2`, org, from, to)
			if err != nil {
				return err
			}
			if t.bucket != nil {
				*t.bucket(&out) += int(tag.RowsAffected())
			}
		}
		// the departments that were shown a file of this one now are shown it as the new one's
		if _, err := tx.Exec(ctx, `UPDATE drive_office_shares SET target_office_id=$3 WHERE org_id=$1 AND target_office_id=$2`, org, from, to); err != nil {
			return err
		}
		if pathFrom != "" && pathTo != "" {
			if _, err := tx.Exec(ctx, `UPDATE drive_office_shares SET path=$4 || substr(path, char_length($3)+1)
				WHERE org_id=$1 AND owner_office_id=$2 AND (path=$3 OR path LIKE $3 || '/%')`, org, to, pathFrom, pathTo); err != nil {
				return err
			}
		}
		return nil
	})
	return out, err
}
