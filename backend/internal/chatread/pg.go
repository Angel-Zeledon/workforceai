package chatread

import (
	"context"

	"github.com/jackc/pgx/v5"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore implements Store on Postgres (migration 1301).
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

func (p *PgStore) Rules(ctx context.Context, org string) ([]Rule, error) {
	out := []Rule{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT country, mode, legal_basis, notify_employee, updated_by, updated_at
			FROM chat_read_rules WHERE org_id=$1 ORDER BY country`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var r Rule
			if err := rows.Scan(&r.Country, &r.Mode, &r.LegalBasis, &r.NotifyEmployee, &r.UpdatedBy, &r.UpdatedAt); err != nil {
				return err
			}
			out = append(out, r)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) PutRule(ctx context.Context, org string, r Rule) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO chat_read_rules (org_id, country, mode, legal_basis, notify_employee, updated_by, updated_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7)
			ON CONFLICT (org_id, country) DO UPDATE SET mode=EXCLUDED.mode, legal_basis=EXCLUDED.legal_basis,
				notify_employee=EXCLUDED.notify_employee, updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at`,
			org, r.Country, r.Mode, r.LegalBasis, r.NotifyEmployee, r.UpdatedBy, r.UpdatedAt)
		return err
	})
}

func (p *PgStore) DeleteRule(ctx context.Context, org, country string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM chat_read_rules WHERE org_id=$1 AND country=$2`, org, country)
		return err
	})
}

func (p *PgStore) Countries(ctx context.Context, org string) (map[string]string, error) {
	out := map[string]string{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT user_id, country FROM person_countries WHERE org_id=$1`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var u, c string
			if err := rows.Scan(&u, &c); err != nil {
				return err
			}
			out[u] = c
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) SetCountry(ctx context.Context, org, user, country, by string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if country == "" {
			_, err := tx.Exec(ctx, `DELETE FROM person_countries WHERE org_id=$1 AND user_id=$2`, org, user)
			return err
		}
		_, err := tx.Exec(ctx, `INSERT INTO person_countries (org_id, user_id, country, updated_by, updated_at)
			VALUES ($1,$2,$3,$4,now())
			ON CONFLICT (org_id, user_id) DO UPDATE SET country=EXCLUDED.country, updated_by=EXCLUDED.updated_by, updated_at=now()`,
			org, user, country, by)
		return err
	})
}

func (p *PgStore) AddReads(ctx context.Context, org string, rs []Read) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		for _, r := range rs {
			if _, err := tx.Exec(ctx, `INSERT INTO chat_read_log (org_id, id, owner_id, reader_id, via, basis, at, notify)
				VALUES ($1,$2,$3,$4,$5,$6,$7,$8)`, org, r.ID, r.OwnerID, r.ReaderID, r.Via, r.Basis, r.At, r.Notify); err != nil {
				return err
			}
		}
		return nil
	})
}

func (p *PgStore) Reads(ctx context.Context, org, owner string, limit int) ([]Read, error) {
	out := []Read{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT id, owner_id, reader_id, via, basis, at, notify FROM chat_read_log
			WHERE org_id=$1 AND owner_id=$2 ORDER BY at DESC, id DESC LIMIT $3`, org, owner, limit)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var r Read
			if err := rows.Scan(&r.ID, &r.OwnerID, &r.ReaderID, &r.Via, &r.Basis, &r.At, &r.Notify); err != nil {
				return err
			}
			out = append(out, r)
		}
		return rows.Err()
	})
	return out, err
}
