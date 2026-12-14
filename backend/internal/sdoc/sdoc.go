// Package sdoc is the small document store under the sales and customer-service modules (price lists, cases, CRM
// proposed changes, complaints...). A document is typed JSON with an id and the department (office) it belongs to; the
// store is scoped to one organization (Row-Level Security in Postgres) and the modules filter by office before they
// show anything.
package sdoc

import (
	"context"
	"encoding/json"
	"errors"
	"sort"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/domain"
)

// Doc is one stored document.
type Doc struct {
	Kind      string
	ID        string
	OfficeID  string
	Data      json.RawMessage
	CreatedAt time.Time
	UpdatedAt time.Time
}

// Store keeps documents by (org, kind, id).
type Store interface {
	Put(ctx context.Context, org string, d Doc) error
	Get(ctx context.Context, org, kind, id string) (Doc, error)
	List(ctx context.Context, org, kind string) ([]Doc, error)
	Delete(ctx context.Context, org, kind, id string) error
}

// PutJSON stores v as a document; created is kept when the document already exists.
func PutJSON(ctx context.Context, s Store, org, kind, id, office string, v any, now time.Time) error {
	raw, err := json.Marshal(v)
	if err != nil {
		return err
	}
	created := now
	if cur, err := s.Get(ctx, org, kind, id); err == nil {
		created = cur.CreatedAt
	}
	return s.Put(ctx, org, Doc{Kind: kind, ID: id, OfficeID: office, Data: raw, CreatedAt: created, UpdatedAt: now})
}

// GetJSON reads one document into T (domain.ErrNotFound when it does not exist).
func GetJSON[T any](ctx context.Context, s Store, org, kind, id string) (T, error) {
	var out T
	d, err := s.Get(ctx, org, kind, id)
	if err != nil {
		return out, err
	}
	return out, json.Unmarshal(d.Data, &out)
}

// ListJSON reads every document of a kind, oldest first.
func ListJSON[T any](ctx context.Context, s Store, org, kind string) ([]T, error) {
	docs, err := s.List(ctx, org, kind)
	if err != nil {
		return nil, err
	}
	out := make([]T, 0, len(docs))
	for _, d := range docs {
		var v T
		if err := json.Unmarshal(d.Data, &v); err != nil {
			return nil, err
		}
		out = append(out, v)
	}
	return out, nil
}

// MemStore is the in-memory Store (tests and the demo).
type MemStore struct {
	mu   sync.Mutex
	docs map[string]map[string]Doc // org -> kind/id
}

func NewMemStore() *MemStore { return &MemStore{docs: map[string]map[string]Doc{}} }

var _ Store = (*MemStore)(nil)

func key(kind, id string) string { return kind + "\x00" + id }

func (m *MemStore) Put(_ context.Context, org string, d Doc) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.docs[org] == nil {
		m.docs[org] = map[string]Doc{}
	}
	d.Data = append(json.RawMessage(nil), d.Data...)
	m.docs[org][key(d.Kind, d.ID)] = d
	return nil
}

func (m *MemStore) Get(_ context.Context, org, kind, id string) (Doc, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	d, ok := m.docs[org][key(kind, id)]
	if !ok {
		return Doc{}, domain.ErrNotFound
	}
	return d, nil
}

func (m *MemStore) List(_ context.Context, org, kind string) ([]Doc, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Doc
	for _, d := range m.docs[org] {
		if d.Kind == kind {
			out = append(out, d)
		}
	}
	sort.SliceStable(out, func(i, j int) bool {
		if !out[i].CreatedAt.Equal(out[j].CreatedAt) {
			return out[i].CreatedAt.Before(out[j].CreatedAt)
		}
		return out[i].ID < out[j].ID
	})
	return out, nil
}

func (m *MemStore) Delete(_ context.Context, org, kind, id string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.docs[org], key(kind, id))
	return nil
}

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore is the Store on Postgres (migration 1510).
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

func (p *PgStore) Put(ctx context.Context, org string, d Doc) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO sales_docs (org_id, kind, id, office_id, data, created_at, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7)
			ON CONFLICT (org_id, kind, id) DO UPDATE SET office_id=EXCLUDED.office_id, data=EXCLUDED.data, updated_at=EXCLUDED.updated_at`,
			org, d.Kind, d.ID, d.OfficeID, []byte(d.Data), d.CreatedAt, d.UpdatedAt)
		return err
	})
}

func (p *PgStore) Get(ctx context.Context, org, kind, id string) (Doc, error) {
	var d Doc
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT kind, id, office_id, data, created_at, updated_at FROM sales_docs WHERE org_id=$1 AND kind=$2 AND id=$3`,
			org, kind, id).Scan(&d.Kind, &d.ID, &d.OfficeID, &d.Data, &d.CreatedAt, &d.UpdatedAt)
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return Doc{}, domain.ErrNotFound
	}
	return d, err
}

func (p *PgStore) List(ctx context.Context, org, kind string) ([]Doc, error) {
	var out []Doc
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT kind, id, office_id, data, created_at, updated_at FROM sales_docs WHERE org_id=$1 AND kind=$2 ORDER BY created_at, id`, org, kind)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var d Doc
			if err := rows.Scan(&d.Kind, &d.ID, &d.OfficeID, &d.Data, &d.CreatedAt, &d.UpdatedAt); err != nil {
				return err
			}
			out = append(out, d)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) Delete(ctx context.Context, org, kind, id string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM sales_docs WHERE org_id=$1 AND kind=$2 AND id=$3`, org, kind, id)
		return err
	})
}
