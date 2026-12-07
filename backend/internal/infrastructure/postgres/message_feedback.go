package postgres

import (
	"context"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/feedback"
)

// FeedbackStore implements feedback.Store on Postgres (migration 910). Every call runs through the org transaction,
// so Row-Level Security applies.
type FeedbackStore struct{ S *Store }

var _ feedback.Store = (*FeedbackStore)(nil)

const fbCols = `id, message_id, conversation_id, agent_id, office_id, user_id, value, reason, comment, prompt, case_id, created_at, updated_at`

func scanFeedback(r scanner) (feedback.Vote, error) {
	var v feedback.Vote
	err := r.Scan(&v.ID, &v.MessageID, &v.ConversationID, &v.AgentID, &v.OfficeID, &v.UserID, &v.Value, &v.Reason, &v.Comment, &v.Prompt,
		&v.CaseID, &v.CreatedAt, &v.UpdatedAt)
	return v, err
}

// Put keeps the id and creation date of an existing vote; the case link survives only when the vote still says the
// same thing (the same down vote with the same reason).
func (d *FeedbackStore) Put(ctx context.Context, org string, v feedback.Vote) (feedback.Vote, error) {
	out, err := one(ctx, d.S, org, scanFeedback, `INSERT INTO message_feedback (org_id, id, message_id, conversation_id, agent_id, office_id, user_id,
			value, reason, comment, prompt, case_id, created_at, updated_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,'',$12,$13)
		ON CONFLICT (org_id, user_id, message_id) DO UPDATE SET
			case_id = CASE WHEN message_feedback.value = 'down' AND EXCLUDED.value = 'down' AND message_feedback.reason = EXCLUDED.reason
				THEN message_feedback.case_id ELSE '' END,
			conversation_id=EXCLUDED.conversation_id, agent_id=EXCLUDED.agent_id, office_id=EXCLUDED.office_id,
			value=EXCLUDED.value, reason=EXCLUDED.reason, comment=EXCLUDED.comment, prompt=EXCLUDED.prompt, updated_at=EXCLUDED.updated_at
		RETURNING `+fbCols,
		org, v.ID, v.MessageID, v.ConversationID, v.AgentID, v.OfficeID, v.UserID, v.Value, v.Reason, v.Comment, v.Prompt, v.CreatedAt, v.UpdatedAt)
	return out, mapErr(err)
}

func (d *FeedbackStore) Delete(ctx context.Context, org, user, messageID string) error {
	_, err := d.S.execTag(ctx, org, `DELETE FROM message_feedback WHERE org_id=$1 AND user_id=$2 AND message_id=$3`, org, user, messageID)
	return err
}

func (d *FeedbackStore) Mine(ctx context.Context, org, user, conv string) ([]feedback.Vote, error) {
	return many(ctx, d.S, org, scanFeedback, `SELECT `+fbCols+` FROM message_feedback WHERE org_id=$1 AND user_id=$2 AND conversation_id=$3
		ORDER BY created_at, id`, org, user, conv)
}

func (d *FeedbackStore) Get(ctx context.Context, org, id string) (feedback.Vote, error) {
	v, err := one(ctx, d.S, org, scanFeedback, `SELECT `+fbCols+` FROM message_feedback WHERE org_id=$1 AND id=$2`, org, id)
	return v, mapErr(err)
}

func (d *FeedbackStore) SetCase(ctx context.Context, org, id, caseID string) error {
	tag, err := d.S.execTag(ctx, org, `UPDATE message_feedback SET case_id=$3 WHERE org_id=$1 AND id=$2`, org, id, caseID)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return domain.ErrNotFound
	}
	return nil
}

func (d *FeedbackStore) Since(ctx context.Context, org string, since time.Time) ([]feedback.Vote, error) {
	return many(ctx, d.S, org, scanFeedback, `SELECT `+fbCols+` FROM message_feedback WHERE org_id=$1 AND updated_at >= $2
		ORDER BY updated_at DESC, id LIMIT 20000`, org, since)
}
