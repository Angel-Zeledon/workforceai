package agentid

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PG is the Store on Postgres (migration 1270).
type PG struct {
	DB OrgTx
	// Purger deletes across organizations (the janitor); nil: PurgeExpired does nothing. postgres.Store.Pool() is not
	// bound to an organization, so the janitor visits the organizations through OrgIDs.
	OrgIDs func(ctx context.Context) []string
}

var _ Store = (*PG)(nil)

func (p *PG) Keys(ctx context.Context, org string) ([]Key, error) {
	var out []Key
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT kid, public_key, sealed_private, status, created_at, retired_at FROM agent_signing_keys
			WHERE org_id=$1 AND status <> 'revoked' ORDER BY created_at`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var k Key
			var retired *time.Time
			if err := rows.Scan(&k.KID, &k.Public, &k.Sealed, &k.Status, &k.CreatedAt, &retired); err != nil {
				return err
			}
			if retired != nil {
				k.RetiredAt = *retired
			}
			out = append(out, k)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PG) AddKey(ctx context.Context, org string, k Key) error {
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO agent_signing_keys (org_id, kid, public_key, sealed_private, status, created_at) VALUES ($1,$2,$3,$4,$5,$6)`,
			org, k.KID, []byte(k.Public), k.Sealed, k.Status, k.CreatedAt)
		return err
	})
	var pe *pgconn.PgError
	if errors.As(err, &pe) && pe.Code == "23505" {
		return ErrActiveExists
	}
	return err
}

func (p *PG) SetKeyStatus(ctx context.Context, org, kid, status string, at time.Time) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE agent_signing_keys SET status=$3, retired_at = CASE WHEN $3::text='active' THEN NULL::timestamptz ELSE $4::timestamptz END
			WHERE org_id=$1 AND kid=$2`, org, kid, status, at)
		if err == nil && tag.RowsAffected() == 0 {
			return ErrNotFound
		}
		return err
	})
}

func (p *PG) State(ctx context.Context, org, subject string) (State, error) {
	var st State
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var at *time.Time
		err := tx.QueryRow(ctx, `SELECT epoch, reason, revoked_by, revoked_at FROM agent_identities WHERE org_id=$1 AND subject=$2`, org, subject).
			Scan(&st.Epoch, &st.Reason, &st.RevokedBy, &at)
		if errors.Is(err, pgx.ErrNoRows) {
			return nil
		}
		if at != nil {
			st.RevokedAt = *at
		}
		return err
	})
	return st, err
}

func (p *PG) Revoke(ctx context.Context, org, subject, by, reason string, at time.Time) (State, error) {
	var st State
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var t time.Time
		err := tx.QueryRow(ctx, `INSERT INTO agent_identities (org_id, subject, epoch, revoked_by, reason, revoked_at, updated_at) VALUES ($1,$2,1,$3,$4,$5,$5)
			ON CONFLICT (org_id, subject) DO UPDATE SET epoch = agent_identities.epoch + 1, revoked_by=EXCLUDED.revoked_by, reason=EXCLUDED.reason,
				revoked_at=EXCLUDED.revoked_at, updated_at=EXCLUDED.updated_at
			RETURNING epoch, reason, revoked_by, revoked_at`, org, subject, by, reason, at).Scan(&st.Epoch, &st.Reason, &st.RevokedBy, &t)
		st.RevokedAt = t
		return err
	})
	return st, err
}

func (p *PG) Add(ctx context.Context, org string, r Record) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO agent_credentials (org_id, jti, subject, audience, on_behalf_of, kid, epoch, issued_at, expires_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)`, org, r.JTI, r.Subject, r.Audience, r.OnBehalfOf, r.KID, r.Epoch, r.IssuedAt, r.ExpiresAt)
		return err
	})
}

func (p *PG) Touch(ctx context.Context, org, jti string, consume bool, at time.Time) (Record, error) {
	var r Record
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		scan := func(row pgx.Row) error {
			var used *time.Time
			if err := row.Scan(&r.JTI, &r.Subject, &r.Audience, &r.OnBehalfOf, &r.KID, &r.Epoch, &r.IssuedAt, &r.ExpiresAt, &used); err != nil {
				return err
			}
			if used != nil {
				r.UsedAt = *used
			}
			return nil
		}
		const cols = `jti, subject, audience, on_behalf_of, kid, epoch, issued_at, expires_at, used_at`
		if consume {
			// one statement decides who was first: a replay finds used_at already set and updates nothing
			err := scan(tx.QueryRow(ctx, `UPDATE agent_credentials SET used_at=$3 WHERE org_id=$1 AND jti=$2 AND used_at IS NULL RETURNING `+cols, org, jti, at))
			if !errors.Is(err, pgx.ErrNoRows) {
				return err
			}
			var n int
			if err := tx.QueryRow(ctx, `SELECT count(*) FROM agent_credentials WHERE org_id=$1 AND jti=$2`, org, jti).Scan(&n); err != nil {
				return err
			}
			if n == 0 {
				return ErrUnknownJTI
			}
			return ErrReplay
		}
		err := scan(tx.QueryRow(ctx, `SELECT `+cols+` FROM agent_credentials WHERE org_id=$1 AND jti=$2`, org, jti))
		if errors.Is(err, pgx.ErrNoRows) {
			return ErrUnknownJTI
		}
		return err
	})
	return r, err
}

func (p *PG) Recent(ctx context.Context, org, subject string, since time.Time, limit int) ([]Record, error) {
	var out []Record
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT jti, subject, audience, on_behalf_of, kid, epoch, issued_at, expires_at, used_at FROM agent_credentials
			WHERE org_id=$1 AND subject=$2 AND issued_at >= $3 ORDER BY issued_at DESC LIMIT $4`, org, subject, since, limit)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var r Record
			var used *time.Time
			if err := rows.Scan(&r.JTI, &r.Subject, &r.Audience, &r.OnBehalfOf, &r.KID, &r.Epoch, &r.IssuedAt, &r.ExpiresAt, &used); err != nil {
				return err
			}
			if used != nil {
				r.UsedAt = *used
			}
			out = append(out, r)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PG) PurgeExpired(ctx context.Context, before time.Time) (int, error) {
	if p.OrgIDs == nil {
		return 0, nil
	}
	total := 0
	for _, org := range p.OrgIDs(ctx) {
		err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
			tag, err := tx.Exec(ctx, `DELETE FROM agent_credentials WHERE org_id=$1 AND expires_at < $2`, org, before)
			total += int(tag.RowsAffected())
			return err
		})
		if err != nil {
			return total, err
		}
	}
	return total, nil
}
