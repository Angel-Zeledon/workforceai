package postgres

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/byok"
)

// The companies' own data keys (migration 1282).

type byokStore struct{ s *Store }

// BYOK adapts the Store to byok.Store.
func (s *Store) BYOK() byok.Store { return byokStore{s} }

func scanBYOK(r scanner) (byok.Config, error) {
	var c byok.Config
	err := r.Scan(&c.OrgID, &c.KMSKind, &c.KeyRef, &c.Wrapped, &c.Status, &c.EnabledBy, &c.EnabledAt, &c.RevokedBy, &c.RevokedAt, &c.RevokeNote)
	c.EnabledAt = c.EnabledAt.UTC()
	if c.RevokedAt != nil {
		u := c.RevokedAt.UTC()
		c.RevokedAt = &u
	}
	return c, err
}

func (p byokStore) Get(ctx context.Context, org string) (byok.Config, bool, error) {
	c, err := one(ctx, p.s, org, scanBYOK, `SELECT org_id, kms_kind, key_ref, wrapped_dek, status, enabled_by, enabled_at, revoked_by,
		revoked_at, revoke_note FROM org_byok_keys WHERE org_id=$1`, org)
	if errors.Is(err, pgx.ErrNoRows) {
		return byok.Config{}, false, nil
	}
	return c, err == nil, err
}

func (p byokStore) Put(ctx context.Context, c byok.Config) error {
	return p.s.exec(ctx, c.OrgID, `INSERT INTO org_byok_keys (org_id, kms_kind, key_ref, wrapped_dek, status, enabled_by, enabled_at,
			revoked_by, revoked_at, revoke_note)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
		ON CONFLICT (org_id) DO UPDATE SET status=EXCLUDED.status, revoked_by=EXCLUDED.revoked_by, revoked_at=EXCLUDED.revoked_at,
			revoke_note=EXCLUDED.revoke_note`,
		c.OrgID, c.KMSKind, c.KeyRef, c.Wrapped, c.Status, c.EnabledBy, c.EnabledAt, c.RevokedBy, c.RevokedAt, c.RevokeNote)
}
