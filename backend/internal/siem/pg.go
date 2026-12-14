package siem

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore implements Store on Postgres (migration 1360).
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

const cols = `id, kind, name, url, pii, enabled, (secret_enc IS NOT NULL), cursor_seq, cursor_hash, status, last_error, fail_streak,
	next_attempt, last_ok_at, delivered, created_by, created_at`

func scan(org string, row pgx.Row) (Sink, error) {
	s := Sink{OrgID: org}
	err := row.Scan(&s.ID, &s.Kind, &s.Name, &s.URL, &s.PII, &s.Enabled, &s.HasSecret, &s.CursorSeq, &s.CursorHash, &s.Status, &s.LastError,
		&s.FailStreak, &s.NextAttempt, &s.LastOKAt, &s.Delivered, &s.CreatedBy, &s.CreatedAt)
	s.NextAttempt, s.CreatedAt = s.NextAttempt.UTC(), s.CreatedAt.UTC()
	if s.LastOKAt != nil {
		u := s.LastOKAt.UTC()
		s.LastOKAt = &u
	}
	if !s.Enabled && s.Status != StatusTampered {
		s.Status = StatusPaused
	}
	return s, err
}

func (p *PgStore) Put(ctx context.Context, s Sink, sealed []byte) error {
	return p.DB.WithOrgTx(ctx, s.OrgID, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO audit_sinks (org_id, id, kind, name, url, pii, enabled, secret_enc, cursor_seq, cursor_hash, status, created_by, created_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)`, s.OrgID, s.ID, s.Kind, s.Name, s.URL, s.PII, s.Enabled, sealed, s.CursorSeq, s.CursorHash,
			s.Status, s.CreatedBy, s.CreatedAt)
		return err
	})
}

func (p *PgStore) Update(ctx context.Context, s Sink, sealed []byte) error {
	return p.DB.WithOrgTx(ctx, s.OrgID, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE audit_sinks SET name=$3, url=$4, pii=$5, enabled=$6, secret_enc=COALESCE($7, secret_enc)
			WHERE org_id=$1 AND id=$2`, s.OrgID, s.ID, s.Name, s.URL, s.PII, s.Enabled, sealed)
		if err == nil && tag.RowsAffected() == 0 {
			err = ErrNotFound
		}
		return err
	})
}

func (p *PgStore) Get(ctx context.Context, org, id string) (Sink, []byte, bool, error) {
	var s Sink
	var sealed []byte
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var e error
		s, e = scan(org, tx.QueryRow(ctx, `SELECT `+cols+` FROM audit_sinks WHERE org_id=$1 AND id=$2`, org, id))
		if e != nil {
			return e
		}
		return tx.QueryRow(ctx, `SELECT secret_enc FROM audit_sinks WHERE org_id=$1 AND id=$2`, org, id).Scan(&sealed)
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return Sink{}, nil, false, nil
	}
	return s, sealed, err == nil, err
}

func (p *PgStore) List(ctx context.Context, org string) ([]Sink, error) {
	var out []Sink
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+cols+` FROM audit_sinks WHERE org_id=$1 ORDER BY created_at, id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			s, err := scan(org, rows)
			if err != nil {
				return err
			}
			out = append(out, s)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) Delete(ctx context.Context, org, id string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM audit_sinks WHERE org_id=$1 AND id=$2`, org, id)
		return err
	})
}

func (p *PgStore) Advance(ctx context.Context, org, id string, from, to int64, hash string, n int, at time.Time) (bool, error) {
	moved := false
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE audit_sinks SET cursor_seq=$4, cursor_hash=$5, delivered=delivered+$6, status='ok', last_error='', fail_streak=0,
			last_ok_at=$7, next_attempt='epoch' WHERE org_id=$1 AND id=$2 AND cursor_seq=$3`, org, id, from, to, hash, n, at)
		moved = err == nil && tag.RowsAffected() == 1
		return err
	})
	return moved, err
}

func (p *PgStore) SetState(ctx context.Context, org, id, status, lastErr string, fails int, next time.Time) error {
	if next.IsZero() {
		next = time.Unix(0, 0).UTC()
	}
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `UPDATE audit_sinks SET status=$3, last_error=$4, fail_streak=$5, next_attempt=$6 WHERE org_id=$1 AND id=$2`, org, id, status, lastErr, fails, next)
		return err
	})
}

func (p *PgStore) SetCursor(ctx context.Context, org, id string, seq int64, hash string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE audit_sinks SET cursor_seq=$3, cursor_hash=$4, status='new', last_error='', fail_streak=0, next_attempt='epoch'
			WHERE org_id=$1 AND id=$2`, org, id, seq, hash)
		if err == nil && tag.RowsAffected() == 0 {
			err = ErrNotFound
		}
		return err
	})
}
