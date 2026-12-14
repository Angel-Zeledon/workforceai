package opsit

import (
	"context"
	"encoding/json"
	"sort"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"
)

// Kinds of document (one table, migration 1540).
const (
	KindAccessReq      = "access_request"
	KindAccessTemplate = "access_template"
	KindGrant          = "access_grant" // the ledger: what was really granted to whom, under which template version
	KindTicket         = "ticket"
	KindDeskSettings   = "desk_settings"
	KindCapture        = "capture"
	KindSOP            = "sop"
	KindSOPRun         = "sop_run"
	KindValidity       = "validity"
	KindFormRun        = "form_run"
	KindWindow         = "change_window"
	KindRFC            = "rfc"
	KindAsset          = "asset"
	KindLicense        = "license"
	KindHandoff        = "handoff"
	KindStamp          = "stamp" // an event worth counting (for the metrics of an area), never about a person's performance
)

// Doc is one stored document.
type Doc struct {
	Kind      string
	ID        string
	Dept      string
	Ref       string
	Data      json.RawMessage
	CreatedBy string
	CreatedAt time.Time
	UpdatedAt time.Time
}

// Store keeps the documents of an organization.
type Store interface {
	Put(ctx context.Context, org string, d Doc) error
	Get(ctx context.Context, org, kind, id string) (Doc, bool, error)
	// List returns the documents of a kind, oldest first.
	List(ctx context.Context, org, kind string) ([]Doc, error)
	// ByRef returns the documents of a kind with that secondary key, oldest first.
	ByRef(ctx context.Context, org, kind, ref string) ([]Doc, error)
	Delete(ctx context.Context, org, kind, id string) error
}

// Mem is the Store in memory (tests and the demo without Postgres).
type Mem struct {
	mu   sync.Mutex
	docs map[string]map[string]Doc
}

// NewMem builds an empty Mem.
func NewMem() *Mem { return &Mem{docs: map[string]map[string]Doc{}} }

func (m *Mem) Put(_ context.Context, org string, d Doc) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := org + "|" + d.Kind
	if m.docs[k] == nil {
		m.docs[k] = map[string]Doc{}
	}
	if old, ok := m.docs[k][d.ID]; ok {
		d.CreatedAt, d.CreatedBy = old.CreatedAt, old.CreatedBy
	} else if d.CreatedAt.IsZero() {
		d.CreatedAt = time.Now().UTC()
	}
	d.UpdatedAt = time.Now().UTC()
	d.Data = append(json.RawMessage(nil), d.Data...)
	m.docs[k][d.ID] = d
	return nil
}

func (m *Mem) Get(_ context.Context, org, kind, id string) (Doc, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	d, ok := m.docs[org+"|"+kind][id]
	return d, ok, nil
}

func (m *Mem) list(org, kind, ref string, byRef bool) []Doc {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Doc{}
	for _, d := range m.docs[org+"|"+kind] {
		if byRef && d.Ref != ref {
			continue
		}
		out = append(out, d)
	}
	sort.Slice(out, func(i, j int) bool {
		if !out[i].CreatedAt.Equal(out[j].CreatedAt) {
			return out[i].CreatedAt.Before(out[j].CreatedAt)
		}
		return out[i].ID < out[j].ID
	})
	return out
}

func (m *Mem) List(_ context.Context, org, kind string) ([]Doc, error) {
	return m.list(org, kind, "", false), nil
}

func (m *Mem) ByRef(_ context.Context, org, kind, ref string) ([]Doc, error) {
	return m.list(org, kind, ref, true), nil
}

func (m *Mem) Delete(_ context.Context, org, kind, id string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.docs[org+"|"+kind], id)
	return nil
}

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PG is the Store on Postgres (migration 1540).
type PG struct{ DB OrgTx }

var _ Store = (*PG)(nil)
var _ Store = (*Mem)(nil)

func (p *PG) Put(ctx context.Context, org string, d Doc) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO opsit_docs (org_id, kind, id, dept_id, ref, data, created_by) VALUES ($1,$2,$3,$4,$5,$6,$7)
			ON CONFLICT (org_id, kind, id) DO UPDATE SET data=EXCLUDED.data, dept_id=EXCLUDED.dept_id, ref=EXCLUDED.ref, updated_at=now()`,
			org, d.Kind, d.ID, d.Dept, d.Ref, []byte(d.Data), d.CreatedBy)
		return err
	})
}

func scan(rows pgx.Rows) ([]Doc, error) {
	defer rows.Close()
	out := []Doc{}
	for rows.Next() {
		var d Doc
		var raw []byte
		if err := rows.Scan(&d.Kind, &d.ID, &d.Dept, &d.Ref, &raw, &d.CreatedBy, &d.CreatedAt, &d.UpdatedAt); err != nil {
			return nil, err
		}
		d.Data = json.RawMessage(raw)
		out = append(out, d)
	}
	return out, rows.Err()
}

const selSQL = `SELECT kind, id, dept_id, ref, data, created_by, created_at, updated_at FROM opsit_docs WHERE org_id=$1 AND kind=$2`

func (p *PG) query(ctx context.Context, org string, q string, args ...any) ([]Doc, error) {
	var out []Doc
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, q, args...)
		if err != nil {
			return err
		}
		out, err = scan(rows)
		return err
	})
	return out, err
}

func (p *PG) Get(ctx context.Context, org, kind, id string) (Doc, bool, error) {
	out, err := p.query(ctx, org, selSQL+` AND id=$3`, org, kind, id)
	if err != nil || len(out) == 0 {
		return Doc{}, false, err
	}
	return out[0], true, nil
}

func (p *PG) List(ctx context.Context, org, kind string) ([]Doc, error) {
	return p.query(ctx, org, selSQL+` ORDER BY created_at, id`, org, kind)
}

func (p *PG) ByRef(ctx context.Context, org, kind, ref string) ([]Doc, error) {
	return p.query(ctx, org, selSQL+` AND ref=$3 ORDER BY created_at, id`, org, kind, ref)
}

func (p *PG) Delete(ctx context.Context, org, kind, id string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM opsit_docs WHERE org_id=$1 AND kind=$2 AND id=$3`, org, kind, id)
		return err
	})
}
