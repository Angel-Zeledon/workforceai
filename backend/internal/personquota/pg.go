package personquota

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore is the Store on Postgres (migrations 930 and 1671). Everything goes through WithOrgTx: Row-Level Security applies.
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

func (p *PgStore) Config(ctx context.Context, org string) (Config, error) {
	var c Config
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var pcts []int32
		e := tx.QueryRow(ctx, `SELECT default_usd, leader_max_usd, alert_pcts FROM person_quota_config WHERE org_id=$1`, org).Scan(&c.DefaultUSD, &c.LeaderMaxUSD, &pcts)
		if errors.Is(e, pgx.ErrNoRows) {
			return nil
		}
		for _, v := range pcts {
			c.AlertPcts = append(c.AlertPcts, int(v))
		}
		return e
	})
	return c, err
}

func (p *PgStore) SetConfig(ctx context.Context, org string, c Config) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		pcts := make([]int32, len(c.AlertPcts))
		for i, v := range c.AlertPcts {
			pcts[i] = int32(v)
		}
		_, err := tx.Exec(ctx, `INSERT INTO person_quota_config (org_id, default_usd, leader_max_usd, alert_pcts) VALUES ($1,$2,$3,$4)
			ON CONFLICT (org_id) DO UPDATE SET default_usd=EXCLUDED.default_usd, leader_max_usd=EXCLUDED.leader_max_usd, alert_pcts=EXCLUDED.alert_pcts`,
			org, c.DefaultUSD, c.LeaderMaxUSD, pcts)
		return err
	})
}

func (p *PgStore) Overrides(ctx context.Context, org string) (map[string]float64, error) {
	out := map[string]float64{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT person_id, monthly_usd FROM person_quotas WHERE org_id=$1`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var id string
			var v float64
			if err := rows.Scan(&id, &v); err != nil {
				return err
			}
			out[id] = v
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) SetOverride(ctx context.Context, org, person string, usd float64, by string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO person_quotas (org_id, person_id, monthly_usd, set_by) VALUES ($1,$2,$3,$4)
			ON CONFLICT (org_id, person_id) DO UPDATE SET monthly_usd=EXCLUDED.monthly_usd, set_by=EXCLUDED.set_by, updated_at=now()`,
			org, person, usd, by)
		return err
	})
}

func (p *PgStore) DeleteOverride(ctx context.Context, org, person string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM person_quotas WHERE org_id=$1 AND person_id=$2`, org, person)
		return err
	})
}

func (p *PgStore) DeptQuotas(ctx context.Context, org string) (map[string]float64, error) {
	out := map[string]float64{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT office_id, monthly_usd FROM dept_account_quotas WHERE org_id=$1`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var id string
			var v float64
			if err := rows.Scan(&id, &v); err != nil {
				return err
			}
			out[id] = v
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) SetDeptQuota(ctx context.Context, org, office string, usd *float64, by string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if usd == nil {
			_, err := tx.Exec(ctx, `DELETE FROM dept_account_quotas WHERE org_id=$1 AND office_id=$2`, org, office)
			return err
		}
		_, err := tx.Exec(ctx, `INSERT INTO dept_account_quotas (org_id, office_id, monthly_usd, set_by) VALUES ($1,$2,$3,$4)
			ON CONFLICT (org_id, office_id) DO UPDATE SET monthly_usd=EXCLUDED.monthly_usd, set_by=EXCLUDED.set_by, updated_at=now()`,
			org, office, *usd, by)
		return err
	})
}

func (p *PgStore) Extras(ctx context.Context, org, month string) (map[string]float64, error) {
	out := map[string]float64{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT person_id, extra_usd FROM person_quota_extras WHERE org_id=$1 AND month=$2`, org, month)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var id string
			var v float64
			if err := rows.Scan(&id, &v); err != nil {
				return err
			}
			out[id] = v
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) AddExtra(ctx context.Context, org, person, month string, usd float64) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO person_quota_extras (org_id, person_id, month, extra_usd) VALUES ($1,$2,$3,$4)
			ON CONFLICT (org_id, person_id, month) DO UPDATE SET extra_usd = person_quota_extras.extra_usd + EXCLUDED.extra_usd`,
			org, person, month, usd)
		return err
	})
}

const reqCols = `id, person_id, office_id, month, status, extra_usd, resolved_by, created_at, resolved_at, scope, note, monthly_usd`

func scanReq(row pgx.Row) (Request, error) {
	var r Request
	err := row.Scan(&r.ID, &r.Person, &r.OfficeID, &r.Month, &r.Status, &r.ExtraUSD, &r.ResolvedBy, &r.CreatedAt, &r.ResolvedAt, &r.Scope, &r.Note, &r.MonthlyUSD)
	return r, err
}

func (p *PgStore) CreateRequest(ctx context.Context, org string, r Request) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO person_quota_requests (id, org_id, person_id, office_id, month, status, created_at, scope, note)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)`, r.ID, org, r.Person, r.OfficeID, r.Month, r.Status, r.CreatedAt, r.Scope, r.Note)
		return err
	})
}

func (p *PgStore) GetRequest(ctx context.Context, org, id string) (Request, error) {
	var r Request
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var e error
		r, e = scanReq(tx.QueryRow(ctx, `SELECT `+reqCols+` FROM person_quota_requests WHERE org_id=$1 AND id=$2`, org, id))
		return e
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return Request{}, ErrNotFound
	}
	return r, err
}

func (p *PgStore) ListRequests(ctx context.Context, org, status string) ([]Request, error) {
	var out []Request
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+reqCols+` FROM person_quota_requests WHERE org_id=$1 AND ($2='' OR status=$2) ORDER BY created_at`, org, status)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			r, e := scanReq(rows)
			if e != nil {
				return e
			}
			out = append(out, r)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) UpdateRequest(ctx context.Context, org string, r Request) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `UPDATE person_quota_requests SET status=$3, extra_usd=$4, resolved_by=$5, resolved_at=$6, monthly_usd=$7 WHERE org_id=$1 AND id=$2`,
			org, r.ID, r.Status, r.ExtraUSD, r.ResolvedBy, r.ResolvedAt, r.MonthlyUSD)
		return err
	})
}
