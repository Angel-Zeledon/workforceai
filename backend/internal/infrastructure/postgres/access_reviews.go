package postgres

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/accessreview"
)

// Access reviews (migration 1231).

type accessReviews struct{ s *Store }

// AccessReviews adapts the Store to accessreview.Store.
func (s *Store) AccessReviews() accessreview.Store { return accessReviews{s} }

const arCampaignCols = `id, name, scope_office, scope_label, kinds, deadline, on_expire, escalation_days, repeat_days, status, created_by, created_at, closed_at, closed_by, next_id`

func scanARCampaign(r scanner) (accessreview.Campaign, error) {
	var c accessreview.Campaign
	var closed *time.Time
	err := r.Scan(&c.ID, &c.Name, &c.ScopeOffice, &c.ScopeLabel, &c.Kinds, &c.Deadline, &c.OnExpire, &c.EscalationDays, &c.RepeatDays,
		&c.Status, &c.CreatedBy, &c.CreatedAt, &closed, &c.ClosedBy, &c.NextID)
	c.Deadline, c.CreatedAt = c.Deadline.UTC(), c.CreatedAt.UTC()
	if closed != nil {
		t := closed.UTC()
		c.ClosedAt = &t
	}
	if c.Kinds == nil {
		c.Kinds = []string{}
	}
	return c, err
}

func (a accessReviews) PutCampaign(ctx context.Context, org string, c accessreview.Campaign) error {
	return a.s.exec(ctx, org, `INSERT INTO access_review_campaigns (org_id, `+arCampaignCols+`)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16)
		ON CONFLICT (org_id, id) DO UPDATE SET status=EXCLUDED.status, closed_at=EXCLUDED.closed_at, closed_by=EXCLUDED.closed_by, next_id=EXCLUDED.next_id`,
		org, c.ID, c.Name, c.ScopeOffice, c.ScopeLabel, strs(c.Kinds), c.Deadline, c.OnExpire, c.EscalationDays, c.RepeatDays, c.Status, c.CreatedBy, c.CreatedAt,
		c.ClosedAt, c.ClosedBy, c.NextID)
}

func (a accessReviews) GetCampaign(ctx context.Context, org, id string) (accessreview.Campaign, error) {
	c, err := one(ctx, a.s, org, scanARCampaign, `SELECT `+arCampaignCols+` FROM access_review_campaigns WHERE org_id=$1 AND id=$2`, org, id)
	if errors.Is(err, pgx.ErrNoRows) {
		return accessreview.Campaign{}, accessreview.ErrNotFound
	}
	return c, err
}

func (a accessReviews) ListCampaigns(ctx context.Context, org string) ([]accessreview.Campaign, error) {
	return many(ctx, a.s, org, scanARCampaign, `SELECT `+arCampaignCols+` FROM access_review_campaigns WHERE org_id=$1 ORDER BY created_at DESC, id`, org)
}

const arItemCols = `id, campaign_id, kind, office_id, office_label, subject_id, subject_label, agent_id, agent_label, connection_id, detail,
	reviewer_id, first_reviewer, level, due_at, status, decided_by, decided_at, comment, auto, escalations`

func scanARItem(r scanner) (accessreview.Item, error) {
	var it accessreview.Item
	var decided *time.Time
	err := r.Scan(&it.ID, &it.CampaignID, &it.Kind, &it.OfficeID, &it.OfficeLabel, &it.SubjectID, &it.SubjectLabel, &it.AgentID, &it.AgentLabel,
		&it.ConnectionID, &it.Detail, &it.ReviewerID, &it.FirstReviewer, &it.Level, &it.DueAt, &it.Status, &it.DecidedBy, &decided, &it.Comment,
		&it.Auto, &it.Escalations)
	it.DueAt = it.DueAt.UTC()
	if decided != nil {
		t := decided.UTC()
		it.DecidedAt = &t
	}
	return it, err
}

func (a accessReviews) PutItems(ctx context.Context, org string, items []accessreview.Item) error {
	return a.s.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		for _, it := range items {
			_, err := tx.Exec(ctx, `INSERT INTO access_review_items (org_id, `+arItemCols+`)
				VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20,$21,$22)
				ON CONFLICT (org_id, id) DO UPDATE SET reviewer_id=EXCLUDED.reviewer_id, level=EXCLUDED.level, due_at=EXCLUDED.due_at,
				  escalations=EXCLUDED.escalations WHERE access_review_items.status = 'pending'`,
				org, it.ID, it.CampaignID, it.Kind, it.OfficeID, it.OfficeLabel, it.SubjectID, it.SubjectLabel, it.AgentID, it.AgentLabel, it.ConnectionID,
				it.Detail, it.ReviewerID, it.FirstReviewer, it.Level, it.DueAt, it.Status, it.DecidedBy, it.DecidedAt, it.Comment, it.Auto, it.Escalations)
			if err != nil {
				return err
			}
		}
		return nil
	})
}

func (a accessReviews) GetItem(ctx context.Context, org, id string) (accessreview.Item, error) {
	it, err := one(ctx, a.s, org, scanARItem, `SELECT `+arItemCols+` FROM access_review_items WHERE org_id=$1 AND id=$2`, org, id)
	if errors.Is(err, pgx.ErrNoRows) {
		return accessreview.Item{}, accessreview.ErrNotFound
	}
	return it, err
}

func (a accessReviews) ListItems(ctx context.Context, org, campaign string) ([]accessreview.Item, error) {
	return many(ctx, a.s, org, scanARItem, `SELECT `+arItemCols+` FROM access_review_items WHERE org_id=$1 AND campaign_id=$2
		ORDER BY office_label, kind, subject_label, id`, org, campaign)
}

// DecideItem stores the outcome only while the line is still pending (two reviewers racing: the first one wins).
func (a accessReviews) DecideItem(ctx context.Context, org string, it accessreview.Item) (bool, error) {
	tag, err := a.s.execTag(ctx, org, `UPDATE access_review_items SET status=$3, decided_by=$4, decided_at=$5, comment=$6, auto=$7
		WHERE org_id=$1 AND id=$2 AND status='pending'`, org, it.ID, it.Status, it.DecidedBy, it.DecidedAt, it.Comment, it.Auto)
	return tag.RowsAffected() == 1, err
}

func (a accessReviews) ReviewerItems(ctx context.Context, org, reviewer string) ([]accessreview.Item, error) {
	return many(ctx, a.s, org, scanARItem, `SELECT `+arItemCols+` FROM access_review_items WHERE org_id=$1 AND reviewer_id=$2 AND status='pending'
		ORDER BY due_at, office_label, subject_label, id`, org, reviewer)
}
