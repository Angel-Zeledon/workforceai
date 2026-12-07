package postgres

import (
	"context"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/requestlib"
)

// RequestLibraryStore implements requestlib.Store on Postgres (migration 860). Every call runs through WithOrgTx, so
// Row-Level Security applies.
type RequestLibraryStore struct{ S *Store }

var _ requestlib.Store = (*RequestLibraryStore)(nil)

const rlCols = `id, title, body, office_id, agent_id, status, author, uses, created_at, updated_at`

func scanRL(r scanner) (requestlib.Item, error) {
	var it requestlib.Item
	err := r.Scan(&it.ID, &it.Title, &it.Text, &it.OfficeID, &it.AgentID, &it.Status, &it.Author, &it.Uses, &it.CreatedAt, &it.UpdatedAt)
	return it, err
}

func (d *RequestLibraryStore) List(ctx context.Context, org string) ([]requestlib.Item, error) {
	return many(ctx, d.S, org, scanRL, `SELECT `+rlCols+` FROM request_library WHERE org_id=$1 ORDER BY created_at, id`, org)
}

func (d *RequestLibraryStore) Get(ctx context.Context, org, id string) (requestlib.Item, error) {
	it, err := one(ctx, d.S, org, scanRL, `SELECT `+rlCols+` FROM request_library WHERE org_id=$1 AND id=$2`, org, id)
	return it, mapErr(err)
}

func (d *RequestLibraryStore) Put(ctx context.Context, org string, it requestlib.Item) error {
	_, err := d.S.execTag(ctx, org, `INSERT INTO request_library (org_id, id, title, body, office_id, agent_id, status, author, created_at, updated_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
		ON CONFLICT (org_id, id) DO UPDATE SET title=EXCLUDED.title, body=EXCLUDED.body, office_id=EXCLUDED.office_id,
			agent_id=EXCLUDED.agent_id, status=EXCLUDED.status, updated_at=EXCLUDED.updated_at`,
		org, it.ID, it.Title, it.Text, it.OfficeID, it.AgentID, it.Status, it.Author, it.CreatedAt, it.UpdatedAt)
	return err
}

func (d *RequestLibraryStore) AddUse(ctx context.Context, org, id string) (int, error) {
	n, err := one(ctx, d.S, org, func(r scanner) (int, error) { var n int; return n, r.Scan(&n) },
		`UPDATE request_library SET uses = uses + 1 WHERE org_id=$1 AND id=$2 RETURNING uses`, org, id)
	if err != nil {
		if e := mapErr(err); e != nil {
			return 0, e
		}
		return 0, domain.ErrNotFound
	}
	return n, nil
}
