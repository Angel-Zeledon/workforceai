package postgres

import (
	"context"
	"errors"
	"fmt"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/trust"
)

// Evidence rules of the organization (migration 1010) and shadow mode (migration 1011) on Postgres.

var _ trust.ShadowStore = (*TrustStore)(nil)

func (q *TrustStore) GetSettings(ctx context.Context, org string) (trust.Settings, error) {
	s, err := one(ctx, q.S, org, func(r scanner) (trust.Settings, error) {
		var s trust.Settings
		err := r.Scan(&s.MinCases, &s.ShadowTasks, &s.HastySeconds)
		return s, err
	}, `SELECT min_cases, shadow_tasks, hasty_seconds FROM trust_settings WHERE org_id=$1`, org)
	if errors.Is(err, pgx.ErrNoRows) {
		return trust.DefaultSettings(), nil
	}
	return s, err
}

func (q *TrustStore) PutSettings(ctx context.Context, org string, s trust.Settings) error {
	return q.S.exec(ctx, org, `INSERT INTO trust_settings (org_id, min_cases, shadow_tasks, hasty_seconds) VALUES ($1,$2,$3,$4)
		ON CONFLICT (org_id) DO UPDATE SET min_cases=EXCLUDED.min_cases, shadow_tasks=EXCLUDED.shadow_tasks, hasty_seconds=EXCLUDED.hasty_seconds, updated_at=now()`,
		org, s.MinCases, s.ShadowTasks, s.HastySeconds)
}

func (q *TrustStore) GetShadowMode(ctx context.Context, org, agentID string) (trust.ShadowMode, bool, error) {
	m, err := one(ctx, q.S, org, func(r scanner) (trust.ShadowMode, error) {
		var m trust.ShadowMode
		err := r.Scan(&m.AgentID, &m.Enabled, &m.Target, &m.StartedBy, &m.StartedAt, &m.StoppedAt)
		return m, err
	}, `SELECT agent_id, enabled, target, started_by, started_at, stopped_at FROM trust_shadow_modes WHERE org_id=$1 AND agent_id=$2`, org, agentID)
	if errors.Is(err, pgx.ErrNoRows) {
		return trust.ShadowMode{}, false, nil
	}
	return m, err == nil, err
}

func (q *TrustStore) PutShadowMode(ctx context.Context, org string, m trust.ShadowMode) error {
	return q.S.exec(ctx, org, `INSERT INTO trust_shadow_modes (org_id, agent_id, enabled, target, started_by, started_at, stopped_at) VALUES ($1,$2,$3,$4,$5,$6,$7)
		ON CONFLICT (org_id, agent_id) DO UPDATE SET enabled=EXCLUDED.enabled, target=EXCLUDED.target, started_by=EXCLUDED.started_by,
		started_at=EXCLUDED.started_at, stopped_at=EXCLUDED.stopped_at`,
		org, m.AgentID, m.Enabled, m.Target, m.StartedBy, m.StartedAt, m.StoppedAt)
}

const shadowCols = `id, agent_id, source_key, task_id, request_id, prompt, proposal, summary, status, opened_at, answer, answered_by, answered_at, hasty, agreed, compared_at, created_at`

func scanShadowCase(r scanner) (trust.ShadowCase, error) {
	var c trust.ShadowCase
	var prop []byte
	if err := r.Scan(&c.ID, &c.AgentID, &c.SourceKey, &c.TaskID, &c.RequestID, &c.Prompt, &prop, &c.Summary, &c.Status, &c.OpenedAt, &c.Answer,
		&c.AnsweredBy, &c.AnsweredAt, &c.Hasty, &c.Agreed, &c.ComparedAt, &c.CreatedAt); err != nil {
		return c, err
	}
	unmarshal(prop, &c.Proposal)
	return c, nil
}

func (q *TrustStore) AddShadowCase(ctx context.Context, org string, c trust.ShadowCase) (bool, error) {
	if c.Proposal == nil {
		c.Proposal = []trust.ShadowAction{}
	}
	tag, err := q.S.execTag(ctx, org, `INSERT INTO trust_shadow_cases (org_id, id, agent_id, source_key, task_id, request_id, prompt, proposal, summary, status, created_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11) ON CONFLICT (org_id, agent_id, source_key) DO NOTHING`,
		org, c.ID, c.AgentID, c.SourceKey, c.TaskID, c.RequestID, c.Prompt, jb(c.Proposal), c.Summary, c.Status, c.CreatedAt)
	if err != nil {
		return false, err
	}
	return tag.RowsAffected() == 1, nil
}

func (q *TrustStore) GetShadowCase(ctx context.Context, org, id string) (trust.ShadowCase, error) {
	c, err := one(ctx, q.S, org, scanShadowCase, `SELECT `+shadowCols+` FROM trust_shadow_cases WHERE org_id=$1 AND id=$2`, org, id)
	return c, mapErr(err)
}

func (q *TrustStore) UpdateShadowCase(ctx context.Context, org string, c trust.ShadowCase, from string) error {
	tag, err := q.S.execTag(ctx, org, `UPDATE trust_shadow_cases SET status=$4, opened_at=$5, answer=$6, answered_by=$7, answered_at=$8, hasty=$9, agreed=$10, compared_at=$11
		WHERE org_id=$1 AND id=$2 AND status=$3`, org, c.ID, from, c.Status, c.OpenedAt, c.Answer, c.AnsweredBy, c.AnsweredAt, c.Hasty, c.Agreed, c.ComparedAt)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		if _, gerr := q.GetShadowCase(ctx, org, c.ID); gerr != nil {
			return gerr
		}
		return fmt.Errorf("%w: the task is not %s", domain.ErrConflict, from)
	}
	return nil
}

func (q *TrustStore) ListShadowCases(ctx context.Context, org, agentID string, limit int) ([]trust.ShadowCase, error) {
	if limit <= 0 {
		limit = 100
	}
	return many(ctx, q.S, org, scanShadowCase, `SELECT `+shadowCols+` FROM trust_shadow_cases WHERE org_id=$1 AND agent_id=$2
		ORDER BY created_at DESC, id DESC LIMIT $3`, org, agentID, limit)
}
