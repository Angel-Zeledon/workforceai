package legalhold

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/domain"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore implements Store, Expander, Resolver and the compliance delegates on Postgres (migration 880).
type PgStore struct{ DB OrgTx }

var (
	_ Store    = (*PgStore)(nil)
	_ Expander = (*PgStore)(nil)
	_ Resolver = (*PgStore)(nil)
)

const holdCols = `id, scope, target, target_label, reason, matter_date, opened_by, opened_at, closed_by, closed_at, close_note`

func (p *PgStore) Insert(ctx context.Context, org string, h Hold) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO legal_holds (org_id, id, scope, target, target_label, reason, matter_date, opened_by, opened_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)`, org, h.ID, h.Scope, h.Target, h.TargetLabel, h.Reason, h.Date, h.OpenedBy, h.OpenedAt)
		return err
	})
}

func (p *PgStore) List(ctx context.Context, org string, activeOnly bool) ([]Hold, error) {
	out := []Hold{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		q := `SELECT ` + holdCols + ` FROM legal_holds WHERE org_id=$1`
		if activeOnly {
			q += ` AND closed_at IS NULL`
		}
		rows, err := tx.Query(ctx, q+` ORDER BY opened_at DESC, id DESC LIMIT 1000`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var h Hold
			if err := rows.Scan(&h.ID, &h.Scope, &h.Target, &h.TargetLabel, &h.Reason, &h.Date, &h.OpenedBy, &h.OpenedAt, &h.ClosedBy, &h.ClosedAt, &h.CloseNote); err != nil {
				return err
			}
			out = append(out, h)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) Close(ctx context.Context, org, id, by, note string, at time.Time) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE legal_holds SET closed_by=$3, close_note=$4, closed_at=$5 WHERE org_id=$1 AND id=$2 AND closed_at IS NULL`,
			org, id, by, note, at)
		if err == nil && tag.RowsAffected() == 0 {
			return fmt.Errorf("%w: legal hold %s", domain.ErrNotFound, id)
		}
		return err
	})
}

// Expand names everything the holds on departments and people cover: their ids, the agents of the department
// (agents.department, agent_offices) and the members of its office, and the agents a held person owns.
func (p *PgStore) Expand(ctx context.Context, org string, holds []Hold) ([]string, error) {
	var depts, people []string
	for _, h := range holds {
		switch h.Scope {
		case ScopeDepartment:
			depts = append(depts, h.Target)
		case ScopePerson:
			people = append(people, h.Target)
		}
	}
	ids := append(append([]string{}, depts...), people...)
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if len(depts) > 0 {
			rows, err := tx.Query(ctx, `
				SELECT agent_id FROM agent_offices WHERE org_id=$1 AND office_id = ANY($2)
				UNION SELECT id FROM agents WHERE org_id=$1 AND (department = ANY($2)
					OR department IN (SELECT name FROM departments WHERE org_id=$1 AND id = ANY($2)))
				UNION SELECT user_id FROM office_members WHERE org_id=$1 AND office_id = ANY($2)`, org, depts)
			if err != nil {
				return err
			}
			got, err := pgx.CollectRows(rows, pgx.RowTo[string])
			if err != nil {
				return err
			}
			ids = append(ids, got...)
		}
		if len(people) > 0 {
			rows, err := tx.Query(ctx, `SELECT agent_id FROM agent_access WHERE org_id=$1 AND owner_kind='person' AND owner_id = ANY($2)`, org, people)
			if err != nil {
				return err
			}
			got, err := pgx.CollectRows(rows, pgx.RowTo[string])
			if err != nil {
				return err
			}
			ids = append(ids, got...)
		}
		return nil
	})
	return ids, err
}

// Label checks that the department or the person exists in the organization and returns the name to show.
func (p *PgStore) Label(ctx context.Context, org, scope, target string) (string, error) {
	var name string
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		switch scope {
		case ScopeDepartment:
			return tx.QueryRow(ctx, `SELECT name FROM departments WHERE org_id=$1 AND id=$2`, org, target).Scan(&name)
		case ScopePerson:
			return tx.QueryRow(ctx, `SELECT COALESCE(NULLIF(u.name,''), u.email) FROM users u
				JOIN memberships m ON m.user_id = u.id WHERE m.org_id=$1 AND u.id=$2`, org, target).Scan(&name)
		}
		return nil
	})
	if errors.Is(err, pgx.ErrNoRows) {
		if scope == ScopeDepartment {
			return "", invalid("that department does not exist")
		}
		return "", invalid("that person is not a member of the organization")
	}
	return name, err
}

// ---- compliance delegates (admins the owner allowed to search and export) ----

// Delegates returns the user ids of the administrators the owner gave the compliance export to.
func (p *PgStore) Delegates(ctx context.Context, org string) ([]string, error) {
	out := []string{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT user_id FROM compliance_delegates WHERE org_id=$1 ORDER BY user_id`, org)
		if err != nil {
			return err
		}
		out, err = pgx.CollectRows(rows, pgx.RowTo[string])
		return err
	})
	return out, err
}

// SetDelegates replaces the delegates.
func (p *PgStore) SetDelegates(ctx context.Context, org string, userIDs []string, by string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `DELETE FROM compliance_delegates WHERE org_id=$1`, org); err != nil {
			return err
		}
		for _, u := range userIDs {
			if _, err := tx.Exec(ctx, `INSERT INTO compliance_delegates (org_id, user_id, granted_by) VALUES ($1,$2,$3) ON CONFLICT DO NOTHING`, org, u, by); err != nil {
				return err
			}
		}
		return nil
	})
}
