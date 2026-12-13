package projectteams

import (
	"context"
	"errors"
	"fmt"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/domain"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore is the Store on Postgres (migration 1312). Everything goes through WithOrgTx: RLS applies.
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

const teamCols = `id, name, description, owner_id, starts_at, ends_at, closed_at, created_by, created_at`

func scanTeam(row pgx.Row) (Team, error) {
	var t Team
	err := row.Scan(&t.ID, &t.Name, &t.Description, &t.OwnerID, &t.StartsAt, &t.EndsAt, &t.ClosedAt, &t.CreatedBy, &t.CreatedAt)
	return t, err
}

func (p *PgStore) CreateTeam(ctx context.Context, org string, t Team, lead Member) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `INSERT INTO project_teams (id, org_id, name, description, owner_id, starts_at, ends_at, closed_at, created_by, created_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)`, t.ID, org, t.Name, t.Description, t.OwnerID, t.StartsAt, t.EndsAt, t.ClosedAt, t.CreatedBy, t.CreatedAt); err != nil {
			return err
		}
		_, err := tx.Exec(ctx, `INSERT INTO project_team_members (org_id, team_id, user_id, role, added_by, added_at) VALUES ($1,$2,$3,$4,$5,$6)`,
			org, lead.TeamID, lead.UserID, lead.Role, lead.AddedBy, lead.AddedAt)
		return err
	})
}

func (p *PgStore) GetTeam(ctx context.Context, org, id string) (Team, error) {
	var t Team
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var e error
		t, e = scanTeam(tx.QueryRow(ctx, `SELECT `+teamCols+` FROM project_teams WHERE org_id=$1 AND id=$2`, org, id))
		return e
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return Team{}, fmt.Errorf("%w: team", domain.ErrNotFound)
	}
	return t, err
}

func (p *PgStore) ListTeams(ctx context.Context, org string) ([]Team, error) {
	out := []Team{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+teamCols+` FROM project_teams WHERE org_id=$1 ORDER BY created_at, id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			t, err := scanTeam(rows)
			if err != nil {
				return err
			}
			out = append(out, t)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) UpdateTeam(ctx context.Context, org string, t Team) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE project_teams SET name=$3, description=$4, owner_id=$5, ends_at=$6, closed_at=$7 WHERE org_id=$1 AND id=$2`,
			org, t.ID, t.Name, t.Description, t.OwnerID, t.EndsAt, t.ClosedAt)
		if err == nil && tag.RowsAffected() == 0 {
			return fmt.Errorf("%w: team", domain.ErrNotFound)
		}
		return err
	})
}

func (p *PgStore) PutMember(ctx context.Context, org string, m Member) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO project_team_members (org_id, team_id, user_id, role, added_by, added_at) VALUES ($1,$2,$3,$4,$5,$6)
			ON CONFLICT (org_id, team_id, user_id) DO UPDATE SET role=$4`, org, m.TeamID, m.UserID, m.Role, m.AddedBy, m.AddedAt)
		return err
	})
}

func (p *PgStore) DeleteMember(ctx context.Context, org, team, user string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM project_team_members WHERE org_id=$1 AND team_id=$2 AND user_id=$3`, org, team, user)
		return err
	})
}

func (p *PgStore) DeleteUserEverywhere(ctx context.Context, org, user string) (int, error) {
	n := 0
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `DELETE FROM project_team_members WHERE org_id=$1 AND user_id=$2`, org, user)
		n = int(tag.RowsAffected())
		return err
	})
	return n, err
}

func (p *PgStore) ListMembers(ctx context.Context, org string) ([]Member, error) {
	out := []Member{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT team_id, user_id, role, added_by, added_at FROM project_team_members WHERE org_id=$1 ORDER BY team_id, user_id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var m Member
			if err := rows.Scan(&m.TeamID, &m.UserID, &m.Role, &m.AddedBy, &m.AddedAt); err != nil {
				return err
			}
			out = append(out, m)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) PutAgent(ctx context.Context, org string, g AgentGrant) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO project_team_agents (org_id, team_id, agent_id, granted_by, granted_at) VALUES ($1,$2,$3,$4,$5)
			ON CONFLICT (org_id, team_id, agent_id) DO NOTHING`, org, g.TeamID, g.AgentID, g.GrantedBy, g.GrantedAt)
		return err
	})
}

func (p *PgStore) DeleteAgent(ctx context.Context, org, team, agent string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM project_team_agents WHERE org_id=$1 AND team_id=$2 AND agent_id=$3`, org, team, agent)
		return err
	})
}

func (p *PgStore) ListAgents(ctx context.Context, org string) ([]AgentGrant, error) {
	out := []AgentGrant{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT team_id, agent_id, granted_by, granted_at FROM project_team_agents WHERE org_id=$1 ORDER BY team_id, agent_id`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var g AgentGrant
			if err := rows.Scan(&g.TeamID, &g.AgentID, &g.GrantedBy, &g.GrantedAt); err != nil {
				return err
			}
			out = append(out, g)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) AddNote(ctx context.Context, org string, n Note) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO project_team_notes (org_id, id, team_id, text, created_by, created_at) VALUES ($1,$2,$3,$4,$5,$6)`,
			org, n.ID, n.TeamID, n.Text, n.CreatedBy, n.CreatedAt)
		return err
	})
}

func (p *PgStore) ListNotes(ctx context.Context, org, team string) ([]Note, error) {
	out := []Note{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT id, team_id, text, created_by, created_at FROM project_team_notes WHERE org_id=$1 AND team_id=$2 ORDER BY created_at, id`, org, team)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var n Note
			if err := rows.Scan(&n.ID, &n.TeamID, &n.Text, &n.CreatedBy, &n.CreatedAt); err != nil {
				return err
			}
			out = append(out, n)
		}
		return rows.Err()
	})
	return out, err
}
