package publicapi

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
)

// DB is what the Postgres store needs: transactions scoped to one organization (RLS) and plain ones for the lookups
// by hash. *postgres.Store implements WithOrgTx; the pool implements Begin.
type DB interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
	Begin(ctx context.Context) (pgx.Tx, error)
}

// PG implements Store on Postgres (migration 1532).
type PG struct{ DB DB }

var _ Store = (*PG)(nil)

const appCols = `id, org_id, name, kind, scopes, office_ids, rpm, on_behalf, on_behalf_users, redirect_uris, key_prefix, key_last4, created_by, created_at, revoked_at, last_used_at`

func scanApp(row pgx.Row) (App, error) {
	var a App
	err := row.Scan(&a.ID, &a.OrgID, &a.Name, &a.Kind, &a.Scopes, &a.OfficeIDs, &a.RPM, &a.OnBehalf, &a.OnBehalfUsers, &a.RedirectURIs,
		&a.KeyPrefix, &a.KeyLast4, &a.CreatedBy, &a.CreatedAt, &a.RevokedAt, &a.LastUsedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return App{}, ErrNotFound
	}
	return a, err
}

func nn(s []string) []string {
	if s == nil {
		return []string{}
	}
	return s
}

func (p *PG) Insert(ctx context.Context, a App, keyHash string) error {
	return p.DB.WithOrgTx(ctx, a.OrgID, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO api_apps (`+appCols[:len(appCols)-len(", revoked_at, last_used_at")]+`, key_hash)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15)`,
			a.ID, a.OrgID, a.Name, a.Kind, nn(a.Scopes), nn(a.OfficeIDs), a.RPM, a.OnBehalf, nn(a.OnBehalfUsers), nn(a.RedirectURIs),
			a.KeyPrefix, a.KeyLast4, a.CreatedBy, a.CreatedAt, keyHash)
		return err
	})
}

func (p *PG) List(ctx context.Context, org string) ([]App, error) {
	out := []App{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+appCols+` FROM api_apps WHERE org_id = $1 ORDER BY created_at DESC`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			a, err := scanApp(rows)
			if err != nil {
				return err
			}
			out = append(out, a)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PG) Get(ctx context.Context, org, id string) (App, error) {
	var a App
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) (err error) {
		a, err = scanApp(tx.QueryRow(ctx, `SELECT `+appCols+` FROM api_apps WHERE org_id = $1 AND id = $2`, org, id))
		return err
	})
	return a, err
}

func (p *PG) Revoke(ctx context.Context, org, id string, at time.Time) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE api_apps SET revoked_at = COALESCE(revoked_at, $3) WHERE org_id = $1 AND id = $2`, org, id, at)
		if err != nil {
			return err
		}
		if tag.RowsAffected() == 0 {
			return ErrNotFound
		}
		return nil
	})
}

// lookupTx runs fn in a transaction that only announces the hash: the lookup policies then show that single row.
func (p *PG) lookupTx(ctx context.Context, hash string, fn func(tx pgx.Tx) error) error {
	tx, err := p.DB.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(context.WithoutCancel(ctx)) }()
	if _, err := tx.Exec(ctx, `SELECT set_config('app.lookup_hash', $1, true)`, hash); err != nil {
		return err
	}
	if err := fn(tx); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

func (p *PG) Lookup(ctx context.Context, keyHash string) (App, string, error) {
	var a App
	var stored string
	err := p.lookupTx(ctx, keyHash, func(tx pgx.Tx) (err error) {
		var org string
		_ = org
		a, err = scanApp(tx.QueryRow(ctx, `SELECT `+appCols+` FROM api_apps WHERE key_hash = $1`, keyHash))
		stored = keyHash
		return err
	})
	return a, stored, err
}

func (p *PG) Touch(ctx context.Context, org, id string, at time.Time) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `UPDATE api_apps SET last_used_at = $3 WHERE org_id = $1 AND id = $2`, org, id, at)
		return err
	})
}

func (p *PG) Count(ctx context.Context, org, appID string, day time.Time, failed bool) error {
	bad := 0
	if failed {
		bad = 1
	}
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO api_app_usage (org_id, app_id, day, calls, errors) VALUES ($1,$2,$3::date,1,$4)
			ON CONFLICT (org_id, app_id, day) DO UPDATE SET calls = api_app_usage.calls + 1, errors = api_app_usage.errors + $4`,
			org, appID, day.UTC(), bad)
		return err
	})
}

func (p *PG) Usage(ctx context.Context, org string, since time.Time) ([]UsageDay, error) {
	out := []UsageDay{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT app_id, day, calls, errors FROM api_app_usage WHERE org_id = $1 AND day >= $2::date ORDER BY day DESC`, org, since.UTC())
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var u UsageDay
			if err := rows.Scan(&u.AppID, &u.Day, &u.Calls, &u.Errors); err != nil {
				return err
			}
			out = append(out, u)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PG) PutCode(ctx context.Context, hash string, c Code) error {
	return p.DB.WithOrgTx(ctx, c.OrgID, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO api_oauth_codes (code_hash, org_id, app_id, user_id, redirect_uri, challenge, scopes, expires_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8)`, hash, c.OrgID, c.AppID, c.UserID, c.RedirectURI, c.Challenge, nn(c.Scopes), c.Expires.UTC())
		return err
	})
}

func (p *PG) TakeCode(ctx context.Context, _ string, hash string) (Code, error) {
	var c Code
	err := p.lookupTx(ctx, hash, func(tx pgx.Tx) error {
		err := tx.QueryRow(ctx, `DELETE FROM api_oauth_codes WHERE code_hash = $1 RETURNING org_id, app_id, user_id, redirect_uri, challenge, scopes, expires_at`, hash).
			Scan(&c.OrgID, &c.AppID, &c.UserID, &c.RedirectURI, &c.Challenge, &c.Scopes, &c.Expires)
		if errors.Is(err, pgx.ErrNoRows) {
			return ErrNotFound
		}
		return err
	})
	return c, err
}

func (p *PG) PutToken(ctx context.Context, hash string, t Token) error {
	return p.DB.WithOrgTx(ctx, t.OrgID, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO api_oauth_tokens (token_hash, org_id, app_id, user_id, family, kind, scopes, expires_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8)`, hash, t.OrgID, t.AppID, t.UserID, t.Family, t.Kind, nn(t.Scopes), t.Expires.UTC())
		return err
	})
}

func (p *PG) LookupToken(ctx context.Context, hash string) (Token, error) {
	var t Token
	err := p.lookupTx(ctx, hash, func(tx pgx.Tx) error {
		err := tx.QueryRow(ctx, `SELECT org_id, app_id, user_id, family, kind, scopes, expires_at, revoked, used FROM api_oauth_tokens WHERE token_hash = $1`, hash).
			Scan(&t.OrgID, &t.AppID, &t.UserID, &t.Family, &t.Kind, &t.Scopes, &t.Expires, &t.Revoked, &t.Used)
		if errors.Is(err, pgx.ErrNoRows) {
			return ErrNotFound
		}
		return err
	})
	return t, err
}

func (p *PG) MarkUsed(ctx context.Context, org, hash string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `UPDATE api_oauth_tokens SET used = true WHERE org_id = $1 AND token_hash = $2`, org, hash)
		return err
	})
}

func (p *PG) RevokeFamily(ctx context.Context, org, family string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `UPDATE api_oauth_tokens SET revoked = true WHERE org_id = $1 AND family = $2`, org, family)
		return err
	})
}

func (p *PG) RevokeAppTokens(ctx context.Context, org, appID string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `UPDATE api_oauth_tokens SET revoked = true WHERE org_id = $1 AND app_id = $2`, org, appID)
		return err
	})
}
