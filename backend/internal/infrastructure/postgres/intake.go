package postgres

import (
	"context"
	"errors"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/intake"
)

// IntakeStore implements intake.Store on Postgres (migration 1040). Every call runs through WithOrgTx, so Row-Level
// Security applies.
type IntakeStore struct{ S *Store }

var _ intake.Store = (*IntakeStore)(nil)

const intakeCols = `agent_id, purpose, data, status, legacy, registered, self_approved, fingerprint, level, route, review_reason, created_by, submitted_by, submitted_at, decided_by, decided_at, decision_note, created_at, updated_at`

func scanIntake(r scanner) (intake.Card, error) {
	var c intake.Card
	var data []byte
	var sub, dec *time.Time
	if err := r.Scan(&c.AgentID, &c.Purpose, &data, &c.Status, &c.Legacy, &c.Registered, &c.SelfApproved, &c.Fingerprint, &c.Level, &c.Route, &c.ReviewReason, &c.CreatedBy,
		&c.SubmittedBy, &sub, &c.DecidedBy, &dec, &c.DecisionNote, &c.CreatedAt, &c.UpdatedAt); err != nil {
		return c, err
	}
	unmarshal(data, &c.Data)
	if c.Data == nil {
		c.Data = []string{}
	}
	if sub != nil {
		c.SubmittedAt = *sub
	}
	if dec != nil {
		c.DecidedAt = *dec
	}
	return c, nil
}

func (d *IntakeStore) Get(ctx context.Context, org, agentID string) (intake.Card, error) {
	c, err := one(ctx, d.S, org, scanIntake, `SELECT `+intakeCols+` FROM agent_intake WHERE org_id=$1 AND agent_id=$2`, org, agentID)
	if err = mapErr(err); errors.Is(err, domain.ErrNotFound) {
		return c, intake.ErrNotFound
	}
	return c, err
}

func (d *IntakeStore) List(ctx context.Context, org string) ([]intake.Card, error) {
	return many(ctx, d.S, org, scanIntake, `SELECT `+intakeCols+` FROM agent_intake WHERE org_id=$1 ORDER BY agent_id`, org)
}

func (d *IntakeStore) Put(ctx context.Context, org string, c intake.Card) error {
	data := c.Data
	if data == nil {
		data = []string{}
	}
	return d.S.exec(ctx, org, `INSERT INTO agent_intake (org_id, agent_id, purpose, data, status, legacy, registered, self_approved, fingerprint, level, route, review_reason, created_by, submitted_by, submitted_at, decided_by, decided_at, decision_note, created_at, updated_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20)
		ON CONFLICT (org_id, agent_id) DO UPDATE SET purpose=EXCLUDED.purpose, data=EXCLUDED.data, status=EXCLUDED.status, legacy=EXCLUDED.legacy, registered=EXCLUDED.registered, self_approved=EXCLUDED.self_approved,
			fingerprint=EXCLUDED.fingerprint, level=EXCLUDED.level, route=EXCLUDED.route, review_reason=EXCLUDED.review_reason,
			submitted_by=EXCLUDED.submitted_by, submitted_at=EXCLUDED.submitted_at, decided_by=EXCLUDED.decided_by, decided_at=EXCLUDED.decided_at,
			decision_note=EXCLUDED.decision_note, updated_at=EXCLUDED.updated_at`,
		org, c.AgentID, c.Purpose, jb(data), c.Status, c.Legacy, c.Registered, c.SelfApproved, c.Fingerprint, c.Level, c.Route, c.ReviewReason, c.CreatedBy, c.SubmittedBy,
		nilTime(c.SubmittedAt), c.DecidedBy, nilTime(c.DecidedAt), c.DecisionNote, c.CreatedAt, c.UpdatedAt)
}
