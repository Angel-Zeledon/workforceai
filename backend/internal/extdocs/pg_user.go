package extdocs

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
)

var _ UserStore = (*PgStore)(nil)

func (p *PgStore) UserConn(ctx context.Context, org, user string, pr Provider) (UserConn, error) {
	c := UserConn{Org: org, UserID: user, Provider: pr}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT sealed, account, created_at, updated_at FROM extdocs_user_conns WHERE org_id=$1 AND user_id=$2 AND provider=$3`,
			org, user, string(pr)).Scan(&c.Sealed, &c.Account, &c.CreatedAt, &c.UpdatedAt)
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return UserConn{}, ErrNotFound
	}
	return c, err
}

func (p *PgStore) PutUserConn(ctx context.Context, c UserConn) error {
	return p.DB.WithOrgTx(ctx, c.Org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO extdocs_user_conns (org_id, user_id, provider, sealed, account, created_at, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7)
			ON CONFLICT (org_id, user_id, provider) DO UPDATE SET sealed=EXCLUDED.sealed, account=EXCLUDED.account, updated_at=EXCLUDED.updated_at`,
			c.Org, c.UserID, string(c.Provider), c.Sealed, c.Account, c.CreatedAt, c.UpdatedAt)
		return err
	})
}

func (p *PgStore) DeleteUserConn(ctx context.Context, org, user string, pr Provider) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM extdocs_user_conns WHERE org_id=$1 AND user_id=$2 AND provider=$3`, org, user, string(pr))
		return err
	})
}

func (p *PgStore) take(ctx context.Context, org, q string, args ...any) ([]UserConn, error) {
	var out []UserConn
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, q, args...)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			c := UserConn{Org: org}
			var pr string
			if err := rows.Scan(&c.UserID, &pr, &c.Sealed, &c.Account, &c.CreatedAt, &c.UpdatedAt); err != nil {
				return err
			}
			c.Provider = Provider(pr)
			out = append(out, c)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) TakeUserConns(ctx context.Context, org, user string) ([]UserConn, error) {
	return p.take(ctx, org, `DELETE FROM extdocs_user_conns WHERE org_id=$1 AND user_id=$2 RETURNING user_id, provider, sealed, account, created_at, updated_at`, org, user)
}

func (p *PgStore) TakeProviderUserConns(ctx context.Context, org string, pr Provider) ([]UserConn, error) {
	return p.take(ctx, org, `DELETE FROM extdocs_user_conns WHERE org_id=$1 AND provider=$2 RETURNING user_id, provider, sealed, account, created_at, updated_at`, org, string(pr))
}

func (p *PgStore) CountUserConns(ctx context.Context, org string, pr Provider) (int, error) {
	n := 0
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT count(*) FROM extdocs_user_conns WHERE org_id=$1 AND provider=$2`, org, string(pr)).Scan(&n)
	})
	return n, err
}

func (p *PgStore) PutOAuthState(ctx context.Context, s OAuthState) error {
	return p.DB.WithOrgTx(ctx, s.Org, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `DELETE FROM extdocs_oauth_state WHERE org_id=$1 AND expires_at < now()`, s.Org); err != nil {
			return err
		}
		_, err := tx.Exec(ctx, `INSERT INTO extdocs_oauth_state (org_id, hash, user_id, provider, verifier, expires_at) VALUES ($1,$2,$3,$4,$5,$6)`,
			s.Org, s.Hash, s.UserID, string(s.Provider), s.Verifier, s.Expires)
		return err
	})
}

func (p *PgStore) TakeOAuthState(ctx context.Context, org, hash string, now time.Time) (OAuthState, error) {
	st := OAuthState{Org: org, Hash: hash}
	var pr string
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `DELETE FROM extdocs_oauth_state WHERE org_id=$1 AND hash=$2 RETURNING user_id, provider, verifier, expires_at`, org, hash).
			Scan(&st.UserID, &pr, &st.Verifier, &st.Expires)
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return OAuthState{}, ErrNotFound
	}
	if err != nil {
		return OAuthState{}, err
	}
	st.Provider = Provider(pr)
	if !now.Before(st.Expires) {
		return OAuthState{}, ErrNotFound
	}
	return st, nil
}
