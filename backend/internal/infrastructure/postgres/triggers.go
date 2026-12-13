package postgres

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/triggers"
)

// TriggerStore implements triggers.Store on Postgres (migration 1250). Every call but TriggerByID runs through WithOrgTx, so
// Row-Level Security applies; TriggerByID announces only the trigger id (trigger_lookup policy).
type TriggerStore struct{ S *Store }

var _ triggers.Store = (*TriggerStore)(nil)

// Triggers adapts the Store to triggers.Store.
func (s *Store) Triggers() *TriggerStore { return &TriggerStore{S: s} }

const triggerCols = `id, office_id, name, kind, instruction, agent_id, enabled, paused_reason, max_per_hour, cooldown_seconds,
	folder_path, connection_id, event_types, allow_agent_events, secret_sealed, secret_hint, prev_secret_sealed, prev_until,
	requested_by, created_by, created_at, updated_at, last_fired_at, cron, timezone`

func scanTrigger(r scanner) (triggers.Trigger, error) {
	var t triggers.Trigger
	var types []byte
	if err := r.Scan(&t.ID, &t.OfficeID, &t.Name, &t.Kind, &t.Instruction, &t.AgentID, &t.Enabled, &t.PausedReason, &t.MaxPerHour,
		&t.CooldownSeconds, &t.FolderPath, &t.ConnectionID, &types, &t.AllowAgentEvents, &t.SecretSealed, &t.SecretHint,
		&t.PrevSecretSealed, &t.PrevUntil, &t.RequestedBy, &t.CreatedBy, &t.CreatedAt, &t.UpdatedAt, &t.LastFiredAt, &t.Cron, &t.Timezone); err != nil {
		return t, err
	}
	unmarshal(types, &t.EventTypes)
	t.EventTypes = strs(t.EventTypes)
	t.CreatedAt, t.UpdatedAt = t.CreatedAt.UTC(), t.UpdatedAt.UTC()
	return t, nil
}

func (p *TriggerStore) CreateTrigger(ctx context.Context, org string, t triggers.Trigger) error {
	err := p.S.exec(ctx, org, `INSERT INTO event_triggers (org_id, `+triggerCols+`)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20,$21,$22,$23,$24,$25,$26)`,
		org, t.ID, t.OfficeID, t.Name, t.Kind, t.Instruction, t.AgentID, t.Enabled, t.PausedReason, t.MaxPerHour, t.CooldownSeconds,
		t.FolderPath, t.ConnectionID, jb(strs(t.EventTypes)), t.AllowAgentEvents, t.SecretSealed, t.SecretHint, t.PrevSecretSealed,
		t.PrevUntil, t.RequestedBy, t.CreatedBy, t.CreatedAt, t.UpdatedAt, t.LastFiredAt, t.Cron, t.Timezone)
	if isUniqueViolation(err) {
		return domain.ErrConflict
	}
	return err
}

// UpdateTrigger writes everything an edit can change. last_fired_at is not in the list: only TouchTrigger writes it.
func (p *TriggerStore) UpdateTrigger(ctx context.Context, org string, t triggers.Trigger) error {
	tag, err := p.S.execTag(ctx, org, `UPDATE event_triggers SET name=$3, instruction=$4, agent_id=$5, enabled=$6, paused_reason=$7,
		max_per_hour=$8, cooldown_seconds=$9, folder_path=$10, event_types=$11, allow_agent_events=$12, secret_sealed=$13,
		secret_hint=$14, prev_secret_sealed=$15, prev_until=$16, requested_by=$17, updated_at=$18, cron=$19, timezone=$20
		WHERE org_id=$1 AND id=$2`,
		org, t.ID, t.Name, t.Instruction, t.AgentID, t.Enabled, t.PausedReason, t.MaxPerHour, t.CooldownSeconds, t.FolderPath,
		jb(strs(t.EventTypes)), t.AllowAgentEvents, t.SecretSealed, t.SecretHint, t.PrevSecretSealed, t.PrevUntil, t.RequestedBy, t.UpdatedAt, t.Cron, t.Timezone)
	if err == nil && tag.RowsAffected() == 0 {
		return domain.ErrNotFound
	}
	return err
}

func (p *TriggerStore) TouchTrigger(ctx context.Context, org, id string, at time.Time) error {
	tag, err := p.S.execTag(ctx, org, `UPDATE event_triggers SET last_fired_at=$3 WHERE org_id=$1 AND id=$2`, org, id, at)
	if err == nil && tag.RowsAffected() == 0 {
		return domain.ErrNotFound
	}
	return err
}

func (p *TriggerStore) GetTrigger(ctx context.Context, org, id string) (triggers.Trigger, error) {
	t, err := one(ctx, p.S, org, scanTrigger, `SELECT `+triggerCols+` FROM event_triggers WHERE org_id=$1 AND id=$2`, org, id)
	return t, mapErr(err)
}

func (p *TriggerStore) ListTriggers(ctx context.Context, org, office string) ([]triggers.Trigger, error) {
	return many(ctx, p.S, org, scanTrigger, `SELECT `+triggerCols+` FROM event_triggers
		WHERE org_id=$1 AND ($2='' OR office_id=$2) ORDER BY created_at, id`, org, office)
}

func (p *TriggerStore) DeleteTrigger(ctx context.Context, org, id string) error {
	return p.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `DELETE FROM event_triggers WHERE org_id=$1 AND id=$2`, org, id)
		if err != nil {
			return err
		}
		if tag.RowsAffected() == 0 {
			return domain.ErrNotFound
		}
		if _, err := tx.Exec(ctx, `DELETE FROM trigger_runs WHERE org_id=$1 AND trigger_id=$2`, org, id); err != nil {
			return err
		}
		_, err = tx.Exec(ctx, `DELETE FROM trigger_seen WHERE org_id=$1 AND trigger_id=$2`, org, id)
		return err
	})
}

// TriggerByID runs in a transaction that only announces the id: the trigger_lookup policy then shows that single row.
func (p *TriggerStore) TriggerByID(ctx context.Context, id string) (string, triggers.Trigger, error) {
	var org string
	var t triggers.Trigger
	err := pgx.BeginFunc(ctx, p.S.pool, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `SELECT set_config('app.trigger_id', $1, true)`, id); err != nil {
			return err
		}
		var err error
		t, err = scanTrigger(&orgScanner{row: tx.QueryRow(ctx, `SELECT org_id, `+triggerCols+` FROM event_triggers WHERE id=$1`, id), org: &org})
		return err
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return "", triggers.Trigger{}, domain.ErrNotFound
	}
	return org, t, err
}

// ClaimKey is an INSERT ... ON CONFLICT DO NOTHING: two concurrent arrivals of the same key cannot both win.
func (p *TriggerStore) ClaimKey(ctx context.Context, org, triggerID, key string, at time.Time) (bool, error) {
	tag, err := p.S.execTag(ctx, org, `INSERT INTO trigger_seen (org_id, trigger_id, key, seen_at) VALUES ($1,$2,$3,$4)
		ON CONFLICT (org_id, trigger_id, key) DO NOTHING`, org, triggerID, key, at)
	return err == nil && tag.RowsAffected() == 1, err
}

func (p *TriggerStore) AddRun(ctx context.Context, org string, r triggers.Run) error {
	return p.S.exec(ctx, org, `INSERT INTO trigger_runs (org_id, id, trigger_id, office_id, at, status, reason, request_id, event_type,
		payload_hash, agent_id, depth, lineage, origin) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)`,
		org, r.ID, r.TriggerID, r.OfficeID, r.At, r.Status, r.Reason, r.RequestID, r.EventType, r.PayloadHash, r.AgentID, r.Depth,
		jb(strs(r.Lineage)), r.Origin)
}

const triggerRunCols = `id, trigger_id, office_id, at, status, reason, request_id, event_type, payload_hash, agent_id, depth, lineage, origin`

func scanTriggerRun(r scanner) (triggers.Run, error) {
	var x triggers.Run
	var lin []byte
	if err := r.Scan(&x.ID, &x.TriggerID, &x.OfficeID, &x.At, &x.Status, &x.Reason, &x.RequestID, &x.EventType, &x.PayloadHash,
		&x.AgentID, &x.Depth, &lin, &x.Origin); err != nil {
		return x, err
	}
	unmarshal(lin, &x.Lineage)
	x.At = x.At.UTC()
	return x, nil
}

func (p *TriggerStore) Runs(ctx context.Context, org, triggerID string, limit int) ([]triggers.Run, error) {
	return many(ctx, p.S, org, scanTriggerRun, `SELECT `+triggerRunCols+` FROM trigger_runs WHERE org_id=$1 AND trigger_id=$2
		ORDER BY at DESC, id DESC LIMIT $3`, org, triggerID, limit)
}

func (p *TriggerStore) CountStarted(ctx context.Context, org, triggerID string, since time.Time) (int, error) {
	n, err := one(ctx, p.S, org, func(r scanner) (int, error) { var n int; return n, r.Scan(&n) },
		`SELECT count(*) FROM trigger_runs WHERE org_id=$1 AND status='started' AND at >= $3 AND ($2='' OR trigger_id=$2)`, org, triggerID, since)
	return n, err
}

func (p *TriggerStore) LastStarted(ctx context.Context, org, triggerID string) (time.Time, bool, error) {
	var at *time.Time
	_, err := one(ctx, p.S, org, func(r scanner) (int, error) { return 0, r.Scan(&at) },
		`SELECT max(at) FROM trigger_runs WHERE org_id=$1 AND trigger_id=$2 AND status='started'`, org, triggerID)
	if err != nil || at == nil {
		return time.Time{}, false, err
	}
	return at.UTC(), true, nil
}

func (p *TriggerStore) StartedWithPayload(ctx context.Context, org, triggerID, hash string, since time.Time) (bool, error) {
	return one(ctx, p.S, org, func(r scanner) (bool, error) { var b bool; return b, r.Scan(&b) },
		`SELECT EXISTS (SELECT 1 FROM trigger_runs WHERE org_id=$1 AND trigger_id=$2 AND status='started' AND payload_hash=$3 AND at >= $4)`,
		org, triggerID, hash, since)
}

func (p *TriggerStore) RecentStarted(ctx context.Context, org string, since time.Time) ([]triggers.Run, error) {
	return many(ctx, p.S, org, scanTriggerRun, `SELECT `+triggerRunCols+` FROM trigger_runs WHERE org_id=$1 AND status='started' AND at >= $2
		ORDER BY at DESC, id DESC LIMIT 200`, org, since)
}

func (p *TriggerStore) CountSkipped(ctx context.Context, org, triggerID string, reasons []string, since time.Time) (int, error) {
	return one(ctx, p.S, org, func(r scanner) (int, error) { var n int; return n, r.Scan(&n) },
		`SELECT count(*) FROM trigger_runs WHERE org_id=$1 AND trigger_id=$2 AND status='skipped' AND reason = ANY($3) AND at >= $4`,
		org, triggerID, reasons, since)
}

func (p *TriggerStore) Prune(ctx context.Context, org string, seenBefore, runsBefore time.Time) error {
	return p.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `DELETE FROM trigger_seen WHERE org_id=$1 AND seen_at < $2`, org, seenBefore); err != nil {
			return err
		}
		_, err := tx.Exec(ctx, `DELETE FROM trigger_runs WHERE org_id=$1 AND at < $2`, org, runsBefore)
		return err
	})
}

// TryLease is one statement: take the lease when it is free, expired or already ours.
func (p *TriggerStore) TryLease(ctx context.Context, name, holder string, ttl time.Duration, now time.Time) (bool, error) {
	var got string
	err := pgx.BeginFunc(ctx, p.S.pool, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `INSERT INTO scheduler_leases (name, holder, until) VALUES ($1,$2,$3)
		 ON CONFLICT (name) DO UPDATE SET holder=EXCLUDED.holder, until=EXCLUDED.until
		 WHERE scheduler_leases.holder = EXCLUDED.holder OR scheduler_leases.until <= $4
		 RETURNING holder`, name, holder, now.Add(ttl), now).Scan(&got)
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return false, nil
	}
	return err == nil && got == holder, err
}
