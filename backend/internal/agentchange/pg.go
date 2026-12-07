package agentchange

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore is the Store on Postgres (migration 990). Everything goes through WithOrgTx: Row-Level Security applies.
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

const cols = `id, person_id, agent_id, office_id, text, status, note, resolved_by, seen, created_at, resolved_at`

func scan(row pgx.Row) (Request, error) {
	var r Request
	err := row.Scan(&r.ID, &r.Person, &r.AgentID, &r.OfficeID, &r.Text, &r.Status, &r.Note, &r.ResolvedBy, &r.Seen, &r.CreatedAt, &r.ResolvedAt)
	return r, err
}

func (p *PgStore) Create(ctx context.Context, org string, r Request) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO agent_change_requests (id, org_id, person_id, agent_id, office_id, text, status, created_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8)`, r.ID, org, r.Person, r.AgentID, r.OfficeID, r.Text, r.Status, r.CreatedAt)
		return err
	})
}

func (p *PgStore) Get(ctx context.Context, org, id string) (Request, error) {
	var r Request
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var e error
		r, e = scan(tx.QueryRow(ctx, `SELECT `+cols+` FROM agent_change_requests WHERE org_id=$1 AND id=$2`, org, id))
		return e
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return Request{}, ErrNotFound
	}
	return r, err
}

func (p *PgStore) List(ctx context.Context, org, status, person string) ([]Request, error) {
	var out []Request
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+cols+` FROM agent_change_requests
			WHERE org_id=$1 AND ($2='' OR status=$2) AND ($3='' OR person_id=$3) ORDER BY created_at, id`, org, status, person)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			r, e := scan(rows)
			if e != nil {
				return e
			}
			out = append(out, r)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) Update(ctx context.Context, org string, r Request) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE agent_change_requests SET status=$3, note=$4, resolved_by=$5, resolved_at=$6
			WHERE org_id=$1 AND id=$2`, org, r.ID, r.Status, r.Note, r.ResolvedBy, r.ResolvedAt)
		if err == nil && tag.RowsAffected() == 0 {
			return ErrNotFound
		}
		return err
	})
}

func (p *PgStore) MarkSeen(ctx context.Context, org, person string) (int, error) {
	n := 0
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE agent_change_requests SET seen=true WHERE org_id=$1 AND person_id=$2 AND status<>'pending' AND NOT seen`, org, person)
		n = int(tag.RowsAffected())
		return err
	})
	return n, err
}
