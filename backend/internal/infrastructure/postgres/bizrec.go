package postgres

import (
	"context"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/bizrec"
)

// BizRecStore implements bizrec.Store on Postgres (migration 1500). Every call runs through WithOrgTx, so Row-Level
// Security isolates the organizations; the org_id filters are a second barrier.
type BizRecStore struct{ S *Store }

var _ bizrec.Store = (*BizRecStore)(nil)

const bizCols = `id, kind, office_id, parent_id, status, audience, embargo, embargo_until, data, created_by, created_at, updated_at`

func scanBiz(r scanner) (bizrec.Record, error) {
	var x bizrec.Record
	var data []byte
	err := r.Scan(&x.ID, &x.Kind, &x.OfficeID, &x.ParentID, &x.Status, &x.Audience, &x.Embargo, &x.EmbargoUntil, &data, &x.CreatedBy, &x.CreatedAt, &x.UpdatedAt)
	x.Data = data
	if len(x.Audience) == 0 {
		x.Audience = nil
	}
	return x, err
}

func (s *BizRecStore) Put(ctx context.Context, org string, r bizrec.Record) error {
	aud := r.Audience
	if aud == nil {
		aud = []string{}
	}
	data := []byte(r.Data)
	if len(data) == 0 {
		data = []byte("{}")
	}
	return s.S.exec(ctx, org, `INSERT INTO work_records (org_id, id, kind, office_id, parent_id, status, audience, embargo, embargo_until, data, created_by, created_at, updated_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)
		ON CONFLICT (org_id, id) DO UPDATE SET office_id=EXCLUDED.office_id, parent_id=EXCLUDED.parent_id, status=EXCLUDED.status,
		  audience=EXCLUDED.audience, embargo=EXCLUDED.embargo, embargo_until=EXCLUDED.embargo_until, data=EXCLUDED.data, updated_at=EXCLUDED.updated_at`,
		org, r.ID, r.Kind, r.OfficeID, r.ParentID, r.Status, aud, r.Embargo, r.EmbargoUntil, data, r.CreatedBy, r.CreatedAt, r.UpdatedAt)
}

func (s *BizRecStore) Get(ctx context.Context, org, id string) (bizrec.Record, error) {
	r, err := one(ctx, s.S, org, scanBiz, `SELECT `+bizCols+` FROM work_records WHERE org_id=$1 AND id=$2`, org, id)
	return r, mapErr(err)
}

func (s *BizRecStore) List(ctx context.Context, org, kind string) ([]bizrec.Record, error) {
	if kind == "" {
		return many(ctx, s.S, org, scanBiz, `SELECT `+bizCols+` FROM work_records WHERE org_id=$1 ORDER BY created_at DESC, id DESC`, org)
	}
	return many(ctx, s.S, org, scanBiz, `SELECT `+bizCols+` FROM work_records WHERE org_id=$1 AND kind=$2 ORDER BY created_at DESC, id DESC`, org, kind)
}

var _ bizrec.RowLocker = (*BizRecStore)(nil)

// WithRowLock holds SELECT ... FOR UPDATE on one record while fn runs. Whoever else asks for the same record waits for
// the transaction to end, on this server or any other, so what fn checks and writes is not raced.
func (s *BizRecStore) WithRowLock(ctx context.Context, org, id string, fn func(ctx context.Context) error) error {
	return s.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var got string
		if err := tx.QueryRow(ctx, `SELECT id FROM work_records WHERE org_id=$1 AND id=$2 FOR UPDATE`, org, id).Scan(&got); err != nil {
			return mapErr(err)
		}
		return fn(ctx)
	})
}
