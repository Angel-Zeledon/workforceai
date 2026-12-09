package extdocs

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/textfold"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore is the Store on Postgres (migration 1070).
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

func nz(t time.Time) *time.Time {
	if t.IsZero() {
		return nil
	}
	return &t
}

func strs(s []string) []string {
	if s == nil {
		return []string{}
	}
	return s
}

func (p *PgStore) Connection(ctx context.Context, org string, pr Provider) (Connection, error) {
	var out Connection
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		cs, err := p.connections(ctx, tx, org, pr)
		if err != nil {
			return err
		}
		if len(cs) == 0 {
			return ErrNotFound
		}
		out = cs[0]
		return nil
	})
	return out, err
}

func (p *PgStore) Connections(ctx context.Context, org string) ([]Connection, error) {
	var out []Connection
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) (err error) {
		out, err = p.connections(ctx, tx, org, "")
		return err
	})
	return out, err
}

func (p *PgStore) connections(ctx context.Context, tx pgx.Tx, org string, pr Provider) ([]Connection, error) {
	q := `SELECT provider, config, sealed_secret, allowed_labels, last_error, last_sync_at, connected_by, created_at FROM extdocs_connections WHERE org_id=$1`
	args := []any{org}
	if pr != "" {
		q += ` AND provider=$2`
		args = append(args, string(pr))
	}
	rows, err := tx.Query(ctx, q+` ORDER BY provider`, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Connection
	for rows.Next() {
		c := Connection{Org: org}
		var prov string
		var cfg []byte
		var last *time.Time
		if err := rows.Scan(&prov, &cfg, &c.Sealed, &c.AllowedLabels, &c.LastError, &last, &c.ConnectedBy, &c.CreatedAt); err != nil {
			return nil, err
		}
		c.Provider = Provider(prov)
		if json.Unmarshal(cfg, &c.Config) != nil {
			c.Config = Config{}
		}
		if last != nil {
			c.LastSync = *last
		}
		out = append(out, c)
	}
	return out, rows.Err()
}

func (p *PgStore) SaveConnection(ctx context.Context, c Connection) error {
	cfg, _ := json.Marshal(c.Config)
	return p.DB.WithOrgTx(ctx, c.Org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO extdocs_connections (org_id, provider, config, sealed_secret, allowed_labels, connected_by, last_sync_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7)
			ON CONFLICT (org_id, provider) DO UPDATE SET config=EXCLUDED.config, sealed_secret=EXCLUDED.sealed_secret,
			  allowed_labels=EXCLUDED.allowed_labels, connected_by=EXCLUDED.connected_by, last_error='', updated_at=now()`,
			c.Org, string(c.Provider), cfg, c.Sealed, strs(c.AllowedLabels), c.ConnectedBy, nz(c.LastSync))
		return err
	})
}

func (p *PgStore) DeleteConnection(ctx context.Context, org string, pr Provider) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		for _, t := range []string{"extdocs_documents", "extdocs_cursors", "extdocs_office_groups", "extdocs_connections"} { // passages go with their documents
			if _, err := tx.Exec(ctx, `DELETE FROM `+t+` WHERE org_id=$1 AND provider=$2`, org, string(pr)); err != nil {
				return err
			}
		}
		return nil
	})
}

func (p *PgStore) SetSyncResult(ctx context.Context, org string, pr Provider, at time.Time, errCode string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if errCode == "" {
			_, err := tx.Exec(ctx, `UPDATE extdocs_connections SET last_error='', last_sync_at=$3 WHERE org_id=$1 AND provider=$2`, org, string(pr), at)
			return err
		}
		_, err := tx.Exec(ctx, `UPDATE extdocs_connections SET last_error=$3 WHERE org_id=$1 AND provider=$2`, org, string(pr), errCode)
		return err
	})
}

func (p *PgStore) Cursor(ctx context.Context, org string, pr Provider, scope string) (string, error) {
	var cur string
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		e := tx.QueryRow(ctx, `SELECT cursor FROM extdocs_cursors WHERE org_id=$1 AND provider=$2 AND scope=$3`, org, string(pr), scope).Scan(&cur)
		if errors.Is(e, pgx.ErrNoRows) {
			return nil
		}
		return e
	})
	return cur, err
}

func (p *PgStore) SetCursor(ctx context.Context, org string, pr Provider, scope, cursor string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO extdocs_cursors (org_id, provider, scope, cursor) VALUES ($1,$2,$3,$4)
			ON CONFLICT (org_id, provider, scope) DO UPDATE SET cursor=EXCLUDED.cursor, updated_at=now()`, org, string(pr), scope, cursor)
		return err
	})
}

const docCols = `id, scope, parent_id, name, link, mime, etag, modified_at, status, labels, readers, perms_checked_at, indexed_at`

func scanDoc(row pgx.Row, org string, pr Provider) (Document, error) {
	d := Document{Org: org, Provider: pr}
	var mod, idx *time.Time
	if err := row.Scan(&d.ID, &d.Scope, &d.ParentID, &d.Name, &d.Link, &d.Mime, &d.ETag, &mod, &d.Status, &d.Labels, &d.Readers, &d.PermsCheckedAt, &idx); err != nil {
		return Document{}, err
	}
	if mod != nil {
		d.Modified = *mod
	}
	if idx != nil {
		d.IndexedAt = *idx
	}
	return d, nil
}

func (p *PgStore) docs(ctx context.Context, org string, pr Provider, where string, args ...any) ([]Document, error) {
	var out []Document
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+docCols+` FROM extdocs_documents WHERE org_id=$1 AND provider=$2 AND `+where, append([]any{org, string(pr)}, args...)...)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			d, err := scanDoc(rows, org, pr)
			if err != nil {
				return err
			}
			out = append(out, d)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) Doc(ctx context.Context, org string, pr Provider, id string) (Document, error) {
	ds, err := p.docs(ctx, org, pr, `id=$3`, id)
	if err != nil {
		return Document{}, err
	}
	if len(ds) == 0 {
		return Document{}, ErrNotFound
	}
	return ds[0], nil
}

func (p *PgStore) PutDoc(ctx context.Context, d Document, passages []Passage) error {
	return p.DB.WithOrgTx(ctx, d.Org, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `INSERT INTO extdocs_documents (org_id, provider, id, scope, parent_id, name, link, mime, etag, modified_at, status, labels, readers, perms_checked_at, indexed_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15)
			ON CONFLICT (org_id, provider, id) DO UPDATE SET scope=EXCLUDED.scope, parent_id=EXCLUDED.parent_id, name=EXCLUDED.name, link=EXCLUDED.link,
			  mime=EXCLUDED.mime, etag=EXCLUDED.etag, modified_at=EXCLUDED.modified_at, status=EXCLUDED.status, labels=EXCLUDED.labels,
			  readers=EXCLUDED.readers, perms_checked_at=EXCLUDED.perms_checked_at, indexed_at=EXCLUDED.indexed_at`,
			d.Org, string(d.Provider), d.ID, d.Scope, d.ParentID, d.Name, d.Link, d.Mime, d.ETag, nz(d.Modified), d.Status, strs(d.Labels), strs(d.Readers),
			d.PermsCheckedAt, nz(d.IndexedAt)); err != nil {
			return err
		}
		if passages == nil {
			return nil
		}
		if _, err := tx.Exec(ctx, `DELETE FROM extdocs_passages WHERE org_id=$1 AND provider=$2 AND doc_id=$3`, d.Org, string(d.Provider), d.ID); err != nil {
			return err
		}
		for _, ps := range passages {
			var vec []float32
			if len(ps.Vec) > 0 {
				vec = ps.Vec
			}
			if _, err := tx.Exec(ctx, `INSERT INTO extdocs_passages (org_id, provider, doc_id, idx, heading, page, text, fts, embedding, model)
				VALUES ($1,$2,$3,$4,$5,$6,$7,to_tsvector('simple', $8),$9,$10)`,
				d.Org, string(d.Provider), d.ID, ps.Idx, ps.Heading, ps.Page, ps.Text, textfold.Fold(d.Name+" "+ps.Text), vec, ps.Model); err != nil {
				return err
			}
		}
		return nil
	})
}

func (p *PgStore) SetReaders(ctx context.Context, org string, pr Provider, id string, readers []string, at time.Time) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		ct, err := tx.Exec(ctx, `UPDATE extdocs_documents SET readers=$4, perms_checked_at=$5 WHERE org_id=$1 AND provider=$2 AND id=$3`, org, string(pr), id, strs(readers), at)
		if err == nil && ct.RowsAffected() == 0 {
			return ErrNotFound
		}
		return err
	})
}

func (p *PgStore) DeleteDoc(ctx context.Context, org string, pr Provider, id string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM extdocs_documents WHERE org_id=$1 AND provider=$2 AND id=$3`, org, string(pr), id)
		return err
	})
}

func (p *PgStore) Children(ctx context.Context, org string, pr Provider, parent string) ([]string, error) {
	var out []string
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT id FROM extdocs_documents WHERE org_id=$1 AND provider=$2 AND parent_id=$3`, org, string(pr), parent)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var id string
			if err := rows.Scan(&id); err != nil {
				return err
			}
			out = append(out, id)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) StaleReaders(ctx context.Context, org string, pr Provider, cutoff time.Time, limit int) ([]Document, error) {
	return p.docs(ctx, org, pr, `perms_checked_at < $3 ORDER BY perms_checked_at LIMIT $4`, cutoff, max(limit, 1))
}

func (p *PgStore) WithLabels(ctx context.Context, org string, pr Provider) ([]Document, error) {
	return p.docs(ctx, org, pr, `cardinality(labels) > 0 ORDER BY id`)
}

func (p *PgStore) Stats(ctx context.Context, org string, pr Provider) (Stats, error) {
	st := Stats{Labels: map[string]int{}}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if err := tx.QueryRow(ctx, `SELECT count(*) FILTER (WHERE status='indexed'), count(*) FILTER (WHERE status<>'indexed') FROM extdocs_documents WHERE org_id=$1 AND provider=$2`,
			org, string(pr)).Scan(&st.Indexed, &st.Excluded); err != nil {
			return err
		}
		rows, err := tx.Query(ctx, `SELECT l, count(*) FROM extdocs_documents, unnest(labels) AS l WHERE org_id=$1 AND provider=$2 GROUP BY l`, org, string(pr))
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var l string
			var n int
			if err := rows.Scan(&l, &n); err != nil {
				return err
			}
			st.Labels[l] = n
		}
		return rows.Err()
	})
	return st, err
}

func (p *PgStore) List(ctx context.Context, org string, pr Provider, keys []string, limit int) ([]Document, error) {
	return p.docs(ctx, org, pr, `status='indexed' AND readers && $3::text[] ORDER BY modified_at DESC NULLS LAST, id LIMIT $4`, strs(keys), max(limit, 1))
}

// tsQuery turns the words of a question into an OR query (words are letters and digits only: safe to embed).
func tsQuery(q string) string { return strings.Join(textfold.Terms(q, 12), " | ") }

func (p *PgStore) Keyword(ctx context.Context, org string, pr Provider, keys []string, query string, limit int) ([]Found, error) {
	tq := tsQuery(query)
	if tq == "" {
		return nil, nil
	}
	var out []Found
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT p.doc_id, p.idx, ts_rank(p.fts, to_tsquery('simple', $4)) AS r
			FROM extdocs_passages p JOIN extdocs_documents d ON d.org_id=p.org_id AND d.provider=p.provider AND d.id=p.doc_id
			WHERE p.org_id=$1 AND p.provider=$2 AND d.status='indexed' AND d.readers && $3::text[] AND p.fts @@ to_tsquery('simple', $4)
			ORDER BY r DESC, p.doc_id, p.idx LIMIT $5`, org, string(pr), strs(keys), tq, max(limit, 1))
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var f Found
			if err := rows.Scan(&f.DocID, &f.Idx, &f.Score); err != nil {
				return err
			}
			out = append(out, f)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) Candidates(ctx context.Context, org string, pr Provider, keys []string, model string, limit int) ([]Candidate, error) {
	var out []Candidate
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT p.doc_id, p.idx, p.embedding
			FROM extdocs_passages p JOIN extdocs_documents d ON d.org_id=p.org_id AND d.provider=p.provider AND d.id=p.doc_id
			WHERE p.org_id=$1 AND p.provider=$2 AND d.status='indexed' AND d.readers && $3::text[] AND p.model=$4 AND p.embedding IS NOT NULL
			ORDER BY p.doc_id, p.idx LIMIT $5`, org, string(pr), strs(keys), model, max(limit, 1))
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var c Candidate
			if err := rows.Scan(&c.DocID, &c.Idx, &c.Vec); err != nil {
				return err
			}
			out = append(out, c)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) Passage(ctx context.Context, org string, pr Provider, docID string, idx int) (Document, Passage, error) {
	d, err := p.Doc(ctx, org, pr, docID)
	if err != nil {
		return Document{}, Passage{}, err
	}
	var ps Passage
	err = p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		e := tx.QueryRow(ctx, `SELECT idx, heading, page, text, model FROM extdocs_passages WHERE org_id=$1 AND provider=$2 AND doc_id=$3 AND idx=$4`,
			org, string(pr), docID, idx).Scan(&ps.Idx, &ps.Heading, &ps.Page, &ps.Text, &ps.Model)
		if errors.Is(e, pgx.ErrNoRows) {
			return ErrNotFound
		}
		return e
	})
	return d, ps, err
}

func (p *PgStore) OfficeGroups(ctx context.Context, org string, pr Provider, office string) ([]string, error) {
	out := []string{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT group_ref FROM extdocs_office_groups WHERE org_id=$1 AND provider=$2 AND office_id=$3 ORDER BY group_ref`, org, string(pr), office)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var g string
			if err := rows.Scan(&g); err != nil {
				return err
			}
			out = append(out, g)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) SetOfficeGroups(ctx context.Context, org string, pr Provider, office string, groups []string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `DELETE FROM extdocs_office_groups WHERE org_id=$1 AND provider=$2 AND office_id=$3`, org, string(pr), office); err != nil {
			return err
		}
		for _, g := range groups {
			if _, err := tx.Exec(ctx, `INSERT INTO extdocs_office_groups (org_id, provider, office_id, group_ref) VALUES ($1,$2,$3,$4) ON CONFLICT DO NOTHING`, org, string(pr), office, g); err != nil {
				return err
			}
		}
		return nil
	})
}
