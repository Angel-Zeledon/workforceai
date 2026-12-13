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

const rlCols = `id, title, body, office_id, agent_id, status, author, uses, created_at, updated_at, schema, version`

func scanRL(r scanner) (requestlib.Item, error) {
	var it requestlib.Item
	var sc []byte
	err := r.Scan(&it.ID, &it.Title, &it.Text, &it.OfficeID, &it.AgentID, &it.Status, &it.Author, &it.Uses, &it.CreatedAt, &it.UpdatedAt, &sc, &it.Version)
	unmarshal(sc, &it.Schema)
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
	_, err := d.S.execTag(ctx, org, `INSERT INTO request_library (org_id, id, title, body, office_id, agent_id, status, author, created_at, updated_at, schema, version)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
		ON CONFLICT (org_id, id) DO UPDATE SET title=EXCLUDED.title, body=EXCLUDED.body, office_id=EXCLUDED.office_id,
			agent_id=EXCLUDED.agent_id, status=EXCLUDED.status, updated_at=EXCLUDED.updated_at,
			schema=EXCLUDED.schema, version=EXCLUDED.version`,
		org, it.ID, it.Title, it.Text, it.OfficeID, it.AgentID, it.Status, it.Author, it.CreatedAt, it.UpdatedAt, jb(schemaOrEmpty(it.Schema)), max(it.Version, 1))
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

func schemaOrEmpty(f []requestlib.Field) []requestlib.Field {
	if f == nil {
		return []requestlib.Field{}
	}
	return f
}

var _ requestlib.Versioned = (*RequestLibraryStore)(nil)

// AddVersion keeps the state of a form at a version (migration 1421).
func (d *RequestLibraryStore) AddVersion(ctx context.Context, org string, v requestlib.VersionEntry) error {
	return d.S.exec(ctx, org, `INSERT INTO request_library_versions (org_id, item_id, version, title, body, schema, agent_id, changed_by, changed_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9) ON CONFLICT (org_id, item_id, version) DO NOTHING`,
		org, v.ItemID, v.Version, v.Title, v.Text, jb(schemaOrEmpty(v.Schema)), v.AgentID, v.ChangedBy, v.ChangedAt)
}

func (d *RequestLibraryStore) Versions(ctx context.Context, org, id string) ([]requestlib.VersionEntry, error) {
	return many(ctx, d.S, org, func(r scanner) (requestlib.VersionEntry, error) {
		var v requestlib.VersionEntry
		var sc []byte
		err := r.Scan(&v.ItemID, &v.Version, &v.Title, &v.Text, &sc, &v.AgentID, &v.ChangedBy, &v.ChangedAt)
		unmarshal(sc, &v.Schema)
		return v, err
	}, `SELECT item_id, version, title, body, schema, agent_id, changed_by, changed_at FROM request_library_versions
		WHERE org_id=$1 AND item_id=$2 ORDER BY version LIMIT 200`, org, id)
}
