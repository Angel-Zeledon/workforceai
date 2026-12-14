package reconreview

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore is the Store on Postgres (migration 1470). Everything goes through WithOrgTx: Row-Level Security applies.
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

// state is what is stored as JSON: the run and the decisions (the columns hold the rest).
type state struct {
	Result    json.RawMessage `json:"result"`
	Decisions []Decision      `json:"decisions"`
}

func (p *PgStore) Create(ctx context.Context, org string, r Review) error {
	st, err := encode(r)
	if err != nil {
		return err
	}
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO recon_reviews (org_id, id, office_id, title, created_by, created_at, updated_at, version, state) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)`,
			org, r.ID, r.OfficeID, r.Title, r.CreatedBy, r.CreatedAt, r.UpdatedAt, r.Version, st)
		return err
	})
}

func encode(r Review) ([]byte, error) {
	res, err := json.Marshal(r.Result)
	if err != nil {
		return nil, err
	}
	d := r.Decisions
	if d == nil {
		d = []Decision{}
	}
	return json.Marshal(state{Result: res, Decisions: d})
}

func scan(row pgx.Row) (Review, error) {
	var r Review
	var raw []byte
	if err := row.Scan(&r.ID, &r.OfficeID, &r.Title, &r.CreatedBy, &r.CreatedAt, &r.UpdatedAt, &r.Version, &raw); err != nil {
		return Review{}, err
	}
	var st state
	if err := json.Unmarshal(raw, &st); err != nil {
		return Review{}, err
	}
	if err := json.Unmarshal(st.Result, &r.Result); err != nil {
		return Review{}, err
	}
	r.Decisions = st.Decisions
	return r, nil
}

const cols = `id, office_id, title, created_by, created_at, updated_at, version, state`

func (p *PgStore) Get(ctx context.Context, org, id string) (Review, error) {
	var r Review
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var e error
		r, e = scan(tx.QueryRow(ctx, `SELECT `+cols+` FROM recon_reviews WHERE org_id=$1 AND id=$2`, org, id))
		return e
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return Review{}, ErrNotFound
	}
	return r, err
}

func (p *PgStore) Save(ctx context.Context, org string, r Review) error {
	st, err := encode(r)
	if err != nil {
		return err
	}
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE recon_reviews SET state=$3, version=$4, updated_at=$5 WHERE org_id=$1 AND id=$2 AND version=$4-1`, org, r.ID, st, r.Version, r.UpdatedAt)
		if err != nil {
			return err
		}
		if tag.RowsAffected() == 0 {
			var one int
			if e := tx.QueryRow(ctx, `SELECT 1 FROM recon_reviews WHERE org_id=$1 AND id=$2`, org, r.ID).Scan(&one); errors.Is(e, pgx.ErrNoRows) {
				return ErrNotFound
			}
			return ErrConflict
		}
		return nil
	})
}

func (p *PgStore) List(ctx context.Context, org, office string, limit int) ([]Review, error) {
	var out []Review
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+cols+` FROM recon_reviews WHERE org_id=$1 AND ($2='' OR office_id=$2) ORDER BY created_at DESC, id LIMIT $3`, org, office, limit)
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
