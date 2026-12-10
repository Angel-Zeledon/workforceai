package postgres

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/channels"
	"aiworkforce/backend/internal/domain"
)

// Entry channels (migration 1283).

type channelStore struct{ s *Store }

// Channels adapts the Store to channels.Store.
func (s *Store) Channels() channels.Store { return channelStore{s} }

const chanCols = `org_id, id, kind, name, office_id, sponsor_id, secret_prefix, allowed_origins, allowed_senders, daily_limit,
	created_by, created_at, revoked_at, last_used_at`

func scanChannel(r scanner) (channels.Channel, error) {
	var c channels.Channel
	var origins, senders []byte
	err := r.Scan(&c.OrgID, &c.ID, &c.Kind, &c.Name, &c.OfficeID, &c.SponsorID, &c.SecretPrefix, &origins, &senders, &c.DailyLimit,
		&c.CreatedBy, &c.CreatedAt, &c.RevokedAt, &c.LastUsedAt)
	if err != nil {
		return c, err
	}
	c.CreatedAt = c.CreatedAt.UTC()
	for _, p := range []**time.Time{&c.RevokedAt, &c.LastUsedAt} {
		if *p != nil {
			u := (*p).UTC()
			*p = &u
		}
	}
	c.AllowedOrigins, c.AllowedSenders = jsonStrings(origins), jsonStrings(senders)
	return c, nil
}

func (p channelStore) Insert(ctx context.Context, c channels.Channel, secretHash, addressHash string) error {
	var addr any
	if addressHash != "" {
		addr = addressHash
	}
	return p.s.exec(ctx, c.OrgID, `INSERT INTO entry_channels (org_id, id, kind, name, office_id, sponsor_id, secret_hash, secret_prefix, address_hash,
			allowed_origins, allowed_senders, daily_limit, created_by, created_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)`,
		c.OrgID, c.ID, c.Kind, c.Name, c.OfficeID, c.SponsorID, secretHash, c.SecretPrefix, addr, jb(c.AllowedOrigins), jb(c.AllowedSenders),
		c.DailyLimit, c.CreatedBy, c.CreatedAt)
}

func (p channelStore) List(ctx context.Context, org string) ([]channels.Channel, error) {
	return many(ctx, p.s, org, scanChannel, `SELECT `+chanCols+` FROM entry_channels WHERE org_id=$1 ORDER BY created_at, id`, org)
}

func (p channelStore) Get(ctx context.Context, org, id string) (channels.Channel, error) {
	c, err := one(ctx, p.s, org, scanChannel, `SELECT `+chanCols+` FROM entry_channels WHERE org_id=$1 AND id=$2`, org, id)
	if errors.Is(err, pgx.ErrNoRows) {
		return c, fmt.Errorf("%w: channel", domain.ErrNotFound)
	}
	return c, err
}

func (p channelStore) Revoke(ctx context.Context, org, id string, at time.Time) error {
	tag, err := p.s.execTag(ctx, org, `UPDATE entry_channels SET revoked_at=COALESCE(revoked_at,$3) WHERE org_id=$1 AND id=$2`, org, id, at)
	if err == nil && tag.RowsAffected() == 0 {
		return fmt.Errorf("%w: channel", domain.ErrNotFound)
	}
	return err
}

// lookup runs in a transaction with no organization that only announces the hash: the lookup policy then shows that single row.
func (p channelStore) lookup(ctx context.Context, setting, col, hash string) (channels.Channel, error) {
	tx, err := p.s.Pool().Begin(ctx)
	if err != nil {
		return channels.Channel{}, err
	}
	defer func() { _ = tx.Rollback(context.WithoutCancel(ctx)) }()
	if _, err := tx.Exec(ctx, `SELECT set_config($1, $2, true)`, setting, hash); err != nil {
		return channels.Channel{}, err
	}
	c, err := scanChannel(tx.QueryRow(ctx, `SELECT `+chanCols+` FROM entry_channels WHERE `+col+`=$1`, hash))
	if errors.Is(err, pgx.ErrNoRows) {
		return channels.Channel{}, channels.ErrUnauthorized
	}
	return c, err
}

func (p channelStore) BySecret(ctx context.Context, hash string) (channels.Channel, error) {
	return p.lookup(ctx, "app.token_hash", "secret_hash", hash)
}

func (p channelStore) ByAddress(ctx context.Context, hash string) (channels.Channel, error) {
	return p.lookup(ctx, "app.addr_hash", "address_hash", hash)
}

func (p channelStore) Touch(ctx context.Context, org, id string, at time.Time) error {
	return p.s.exec(ctx, org, `UPDATE entry_channels SET last_used_at=$3 WHERE org_id=$1 AND id=$2`, org, id, at)
}

func jsonStrings(b []byte) []string {
	out := []string{}
	_ = json.Unmarshal(b, &out)
	if out == nil {
		out = []string{}
	}
	return out
}

// Allow is one atomic upsert: the counter only moves while it is under the limit.
func (p channelStore) Allow(ctx context.Context, org, id string, day time.Time, limit int) (bool, error) {
	var n int
	err := p.s.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		err := tx.QueryRow(ctx, `INSERT INTO entry_usage (org_id, channel_id, day, n) VALUES ($1,$2,$3::date,1)
			ON CONFLICT (org_id, channel_id, day) DO UPDATE SET n = entry_usage.n + 1 WHERE entry_usage.n < $4
			RETURNING n`, org, id, day.UTC().Format("2006-01-02"), limit).Scan(&n)
		if errors.Is(err, pgx.ErrNoRows) {
			return nil // over the limit: the conditional update touched nothing
		}
		return err
	})
	return n > 0, err
}
