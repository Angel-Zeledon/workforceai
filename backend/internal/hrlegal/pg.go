package hrlegal

import (
	"context"
	"encoding/json"
	"time"

	"github.com/jackc/pgx/v5"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PG is the Store on Postgres (migration 1490).
type PG struct{ DB OrgTx }

var _ Store = (*PG)(nil)
var _ Store = (*Mem)(nil)

func table(kind string) string {
	if IsPrivate(kind) {
		return "hl_private"
	}
	return "hl_docs"
}

func (p *PG) Put(ctx context.Context, org string, d Doc) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if IsPrivate(d.Kind) {
			_, err := tx.Exec(ctx, `INSERT INTO hl_private (org_id, kind, id, case_id, data, created_by) VALUES ($1,$2,$3,$4,$5,$6)
				ON CONFLICT (org_id, kind, id) DO UPDATE SET data=EXCLUDED.data, case_id=EXCLUDED.case_id, updated_at=now()`,
				org, d.Kind, d.ID, d.CaseID, []byte(d.Data), d.CreatedBy)
			return err
		}
		_, err := tx.Exec(ctx, `INSERT INTO hl_docs (org_id, kind, id, dept_id, data, created_by) VALUES ($1,$2,$3,$4,$5,$6)
			ON CONFLICT (org_id, kind, id) DO UPDATE SET data=EXCLUDED.data, dept_id=EXCLUDED.dept_id, updated_at=now()`,
			org, d.Kind, d.ID, d.Dept, []byte(d.Data), d.CreatedBy)
		return err
	})
}

func scan(rows pgx.Rows, priv bool) ([]Doc, error) {
	defer rows.Close()
	out := []Doc{}
	for rows.Next() {
		var d Doc
		var raw []byte
		var extra string
		var c, u time.Time
		if err := rows.Scan(&d.Kind, &d.ID, &extra, &raw, &d.CreatedBy, &c, &u); err != nil {
			return nil, err
		}
		if priv {
			d.CaseID = extra
		} else {
			d.Dept = extra
		}
		d.Data, d.CreatedAt, d.UpdatedAt = json.RawMessage(raw), c, u
		out = append(out, d)
	}
	return out, rows.Err()
}

func (p *PG) Get(ctx context.Context, org, kind, id string) (Doc, bool, error) {
	var out []Doc
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		col := "dept_id"
		if IsPrivate(kind) {
			col = "case_id"
		}
		rows, err := tx.Query(ctx, `SELECT kind, id, `+col+`, data, created_by, created_at, updated_at FROM `+table(kind)+` WHERE org_id=$1 AND kind=$2 AND id=$3`, org, kind, id)
		if err != nil {
			return err
		}
		out, err = scan(rows, IsPrivate(kind))
		return err
	})
	if err != nil || len(out) == 0 {
		return Doc{}, false, err
	}
	return out[0], true, nil
}

func (p *PG) List(ctx context.Context, org, kind string) ([]Doc, error) {
	var out []Doc
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		col := "dept_id"
		if IsPrivate(kind) {
			col = "case_id"
		}
		rows, err := tx.Query(ctx, `SELECT kind, id, `+col+`, data, created_by, created_at, updated_at FROM `+table(kind)+` WHERE org_id=$1 AND kind=$2 ORDER BY created_at, id`, org, kind)
		if err != nil {
			return err
		}
		out, err = scan(rows, IsPrivate(kind))
		return err
	})
	return out, err
}
