package desk

import (
	"context"
	"errors"
	"strconv"
	"time"

	"github.com/jackc/pgx/v5"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore is the Store on Postgres (migrations 975 and 976). Everything goes through WithOrgTx: Row-Level Security applies.
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

func (p *PgStore) GetSettings(ctx context.Context, org, office string) (Settings, bool, error) {
	var s Settings
	found := true
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		e := tx.QueryRow(ctx, `SELECT office_id, enabled, agent_id, paths, updated_by, updated_at FROM desk_settings WHERE org_id=$1 AND office_id=$2`,
			org, office).Scan(&s.OfficeID, &s.Enabled, &s.AgentID, &s.Paths, &s.UpdatedBy, &s.UpdatedAt)
		if errors.Is(e, pgx.ErrNoRows) {
			found = false
			return nil
		}
		return e
	})
	return s, found, err
}

func (p *PgStore) PutSettings(ctx context.Context, org string, s Settings) error {
	if s.Paths == nil {
		s.Paths = []string{}
	}
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO desk_settings (org_id, office_id, enabled, agent_id, paths, updated_by, updated_at) VALUES ($1,$2,$3,$4,$5,$6,$7)
			ON CONFLICT (org_id, office_id) DO UPDATE SET enabled=EXCLUDED.enabled, agent_id=EXCLUDED.agent_id, paths=EXCLUDED.paths,
			updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at`,
			org, s.OfficeID, s.Enabled, s.AgentID, s.Paths, s.UpdatedBy, s.UpdatedAt)
		return err
	})
}

func (p *PgStore) ListEnabled(ctx context.Context, org string) ([]Settings, error) {
	var out []Settings
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT office_id, enabled, agent_id, paths, updated_by, updated_at FROM desk_settings WHERE org_id=$1 AND enabled ORDER BY office_id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var s Settings
			if err := rows.Scan(&s.OfficeID, &s.Enabled, &s.AgentID, &s.Paths, &s.UpdatedBy, &s.UpdatedAt); err != nil {
				return err
			}
			out = append(out, s)
		}
		return rows.Err()
	})
	return out, err
}

const qCols = `id, office_id, asker_id, asker_name, question, status, reason, answer, cites, agent_id, answered_by, answered_by_name,
	wrong, wrong_note, case_id, created_at, answered_at`

func scanQ(row pgx.Row) (Question, error) {
	var q Question
	err := row.Scan(&q.ID, &q.OfficeID, &q.AskerID, &q.AskerName, &q.Text, &q.Status, &q.Reason, &q.Answer, &q.Cites, &q.AgentID, &q.AnsweredBy,
		&q.AnsweredByName, &q.Wrong, &q.WrongNote, &q.CaseID, &q.CreatedAt, &q.AnsweredAt)
	if q.Cites == nil {
		q.Cites = []string{}
	}
	return q, err
}

func (p *PgStore) AddQuestion(ctx context.Context, org string, q Question) error {
	if q.Cites == nil {
		q.Cites = []string{}
	}
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO desk_questions (org_id, `+qCols+`) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18)`,
			org, q.ID, q.OfficeID, q.AskerID, q.AskerName, q.Text, q.Status, q.Reason, q.Answer, q.Cites, q.AgentID, q.AnsweredBy, q.AnsweredByName,
			q.Wrong, q.WrongNote, q.CaseID, q.CreatedAt, q.AnsweredAt)
		return err
	})
}

func (p *PgStore) GetQuestion(ctx context.Context, org, id string) (Question, error) {
	var q Question
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var e error
		q, e = scanQ(tx.QueryRow(ctx, `SELECT `+qCols+` FROM desk_questions WHERE org_id=$1 AND id=$2`, org, id))
		return e
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return Question{}, ErrNotFound
	}
	return q, err
}

func (p *PgStore) UpdateQuestion(ctx context.Context, org string, q Question) error {
	if q.Cites == nil {
		q.Cites = []string{}
	}
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE desk_questions SET status=$3, reason=$4, answer=$5, cites=$6, answered_by=$7, answered_by_name=$8,
			wrong=$9, wrong_note=$10, case_id=$11, answered_at=$12 WHERE org_id=$1 AND id=$2`,
			org, q.ID, q.Status, q.Reason, q.Answer, q.Cites, q.AnsweredBy, q.AnsweredByName, q.Wrong, q.WrongNote, q.CaseID, q.AnsweredAt)
		if err == nil && tag.RowsAffected() == 0 {
			return ErrNotFound
		}
		return err
	})
}

func (p *PgStore) list(ctx context.Context, org, where string, args []any, order string, limit int) ([]Question, error) {
	var out []Question
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		q := `SELECT ` + qCols + ` FROM desk_questions WHERE org_id=$1 AND ` + where + ` ORDER BY created_at ` + order
		if limit > 0 {
			q += ` LIMIT ` + strconv.Itoa(limit)
		}
		rows, err := tx.Query(ctx, q, append([]any{org}, args...)...)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			x, err := scanQ(rows)
			if err != nil {
				return err
			}
			out = append(out, x)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) ByOffice(ctx context.Context, org, office, status string, limit int) ([]Question, error) {
	if status == "" {
		return p.list(ctx, org, `office_id=$2`, []any{office}, "DESC", limit)
	}
	return p.list(ctx, org, `office_id=$2 AND status=$3`, []any{office, status}, "DESC", limit)
}

func (p *PgStore) ByAsker(ctx context.Context, org, asker string, limit int) ([]Question, error) {
	return p.list(ctx, org, `asker_id=$2`, []any{asker}, "DESC", limit)
}

func (p *PgStore) Escalated(ctx context.Context, org string) ([]Question, error) {
	return p.list(ctx, org, `status=$2`, []any{StatusEscalated}, "ASC", 0)
}

func (p *PgStore) CountSince(ctx context.Context, org, asker string, since time.Time) (int, error) {
	var n int
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT count(*) FROM desk_questions WHERE org_id=$1 AND asker_id=$2 AND created_at >= $3`, org, asker, since).Scan(&n)
	})
	return n, err
}
