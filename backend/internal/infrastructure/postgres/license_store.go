package postgres

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
)

// LicenseStore persists the on-premise license and the clock high-water mark (migration 1600). It implements
// license.Store. The tables are installation-wide (no organization), so no tenant transaction is needed.
type LicenseStore struct{ S *Store }

func (l LicenseStore) LoadLicense(ctx context.Context) ([]byte, error) {
	var raw string
	err := l.S.pool.QueryRow(ctx, `SELECT raw FROM onprem_license WHERE id = 1`).Scan(&raw)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	return []byte(raw), err
}

func (l LicenseStore) SaveLicense(ctx context.Context, raw []byte, by string) error {
	_, err := l.S.pool.Exec(ctx, `INSERT INTO onprem_license (id, raw, uploaded_by) VALUES (1, $1, $2)
		ON CONFLICT (id) DO UPDATE SET raw = EXCLUDED.raw, uploaded_by = EXCLUDED.uploaded_by, uploaded_at = now()`, string(raw), by)
	return err
}

func (l LicenseStore) HighWater(ctx context.Context) (time.Time, error) {
	var t time.Time
	err := l.S.pool.QueryRow(ctx, `SELECT high_water FROM onprem_clock WHERE id = 1`).Scan(&t)
	if errors.Is(err, pgx.ErrNoRows) {
		return time.Time{}, nil
	}
	return t.UTC(), err
}

// SetHighWater only ever moves forward (GREATEST), whatever the caller passes.
func (l LicenseStore) SetHighWater(ctx context.Context, t time.Time) error {
	_, err := l.S.pool.Exec(ctx, `INSERT INTO onprem_clock (id, high_water) VALUES (1, $1)
		ON CONFLICT (id) DO UPDATE SET high_water = GREATEST(onprem_clock.high_water, EXCLUDED.high_water)`, t.UTC())
	return err
}

// InstallID is the random id of this installation, generated at the first call and never changed (what a license bound to
// one installation names; `server ctl license-fingerprint` prints it).
func (l LicenseStore) InstallID(ctx context.Context) (string, error) {
	if _, err := l.S.pool.Exec(ctx, `INSERT INTO onprem_clock (id, high_water) VALUES (1, now()) ON CONFLICT (id) DO NOTHING`); err != nil {
		return "", err
	}
	b := make([]byte, 8)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	if _, err := l.S.pool.Exec(ctx, `UPDATE onprem_clock SET install_id = $1 WHERE id = 1 AND install_id = ''`, "wfai-"+hex.EncodeToString(b)); err != nil {
		return "", err
	}
	var id string
	err := l.S.pool.QueryRow(ctx, `SELECT install_id FROM onprem_clock WHERE id = 1`).Scan(&id)
	return id, err
}

// NewestAuditTime is the newest instant in any organization's audit chain (the clock witness: the chain is hash-linked, so
// its timestamps cannot be rewritten without `audit-verify` noticing). Zero when there is none.
func (l LicenseStore) NewestAuditTime(ctx context.Context) time.Time {
	var t *time.Time
	// audit_chain_heads is protected by row-level security per organization; the migration/admin role used by `ctl`
	// sees all rows. Under the application role this sees only what the session's organization allows: it is a witness,
	// never the only defence (the high-water mark is the primary one).
	if err := l.S.pool.QueryRow(ctx, `SELECT max(last_ts) FROM audit_chain_heads`).Scan(&t); err != nil || t == nil {
		return time.Time{}
	}
	return t.UTC()
}
