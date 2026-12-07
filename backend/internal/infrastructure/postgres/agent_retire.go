package postgres

import (
	"fmt"

	"context"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// Retired agents (migration 960): agents.state = 'retired' plus the record of what was decided.

var _ application.AgentRetirer = (*Store)(nil)

// RetireAgent implements application.AgentRetirer: the state and the record change together.
func (s *Store) RetireAgent(ctx context.Context, orgID string, r application.Retirement) error {
	return s.WithOrgTx(ctx, orgID, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE agents SET state='retired', activity='Dado de baja', current_task_id=NULL, progress=0
			WHERE org_id=$1 AND id=$2 AND state<>'retired'`, orgID, r.AgentID)
		if err != nil {
			return err
		}
		if tag.RowsAffected() == 0 {
			return fmt.Errorf("%w: agent %s", domain.ErrNotFound, r.AgentID)
		}
		_, err = tx.Exec(ctx, `INSERT INTO agent_retirements (org_id, agent_id, retired_by, retired_at, reason, memory_choice, memory_to,
				memory_skipped, tasks_choice, tasks_to, tasks_cancelled, tasks_moved, position_id, office_id)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)
			ON CONFLICT (org_id, agent_id) DO UPDATE SET retired_by=EXCLUDED.retired_by, retired_at=EXCLUDED.retired_at,
				reason=EXCLUDED.reason, memory_choice=EXCLUDED.memory_choice, memory_to=EXCLUDED.memory_to,
				memory_skipped=EXCLUDED.memory_skipped, tasks_choice=EXCLUDED.tasks_choice, tasks_to=EXCLUDED.tasks_to,
				tasks_cancelled=EXCLUDED.tasks_cancelled, tasks_moved=EXCLUDED.tasks_moved, position_id=EXCLUDED.position_id,
				office_id=EXCLUDED.office_id`,
			orgID, r.AgentID, r.RetiredBy, r.RetiredAt, r.Reason, r.Memory, r.MemoryTo, r.MemorySkipped, r.Tasks, r.TasksTo,
			r.TasksCancelled, r.TasksMoved, r.PositionID, r.OfficeID)
		return err
	})
}

// ReinstateAgent implements application.AgentRetirer.
func (s *Store) ReinstateAgent(ctx context.Context, orgID, agentID string) error {
	return s.WithOrgTx(ctx, orgID, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE agents SET state='idle', activity='Disponible', current_task_id=NULL, progress=0
			WHERE org_id=$1 AND id=$2 AND state='retired'`, orgID, agentID)
		if err != nil {
			return err
		}
		if tag.RowsAffected() == 0 {
			return fmt.Errorf("%w: agent %s", domain.ErrNotFound, agentID)
		}
		_, err = tx.Exec(ctx, `DELETE FROM agent_retirements WHERE org_id=$1 AND agent_id=$2`, orgID, agentID)
		return err
	})
}

const retiredCols = `a.id, a.name, a.role, a.title, a.description, a.persona, a.responsibilities, a.state, a.activity, a.current_task_id,
	a.progress, a.tools, a.permissions, a.autonomy, a.department,
	COALESCE(r.retired_by,''), COALESCE(r.retired_at, now()), COALESCE(r.reason,''), COALESCE(r.memory_choice,'archive'),
	COALESCE(r.memory_to,''), COALESCE(r.memory_skipped,false), COALESCE(r.tasks_choice,'cancel'), COALESCE(r.tasks_to,''),
	COALESCE(r.tasks_cancelled,0), COALESCE(r.tasks_moved,0), COALESCE(r.position_id,''), COALESCE(r.office_id,'')
	FROM agents a LEFT JOIN agent_retirements r ON r.org_id=a.org_id AND r.agent_id=a.id`

func scanRetired(r scanner) (application.RetiredAgent, error) {
	var x application.RetiredAgent
	var resp, tools, perms []byte
	var state string
	a := &x.Agent
	t := &x.Retirement
	err := r.Scan(&a.ID, &a.Name, &a.Role, &a.Title, &a.Description, &a.Persona, &resp, &state, &a.Activity, &a.CurrentTaskID,
		&a.Progress, &tools, &perms, &a.Autonomy, &a.Department,
		&t.RetiredBy, &t.RetiredAt, &t.Reason, &t.Memory, &t.MemoryTo, &t.MemorySkipped, &t.Tasks, &t.TasksTo,
		&t.TasksCancelled, &t.TasksMoved, &t.PositionID, &t.OfficeID)
	a.State = domain.AgentState(state)
	unmarshal(resp, &a.Responsibilities)
	unmarshal(tools, &a.Tools)
	unmarshal(perms, &a.Permissions)
	a.Responsibilities, a.Tools, a.Permissions = strs(a.Responsibilities), strs(a.Tools), strs(a.Permissions)
	t.AgentID = a.ID
	return x, err
}

// ListRetiredAgents implements application.AgentRetirer (newest retirement first).
func (s *Store) ListRetiredAgents(ctx context.Context, orgID string) ([]application.RetiredAgent, error) {
	return many(ctx, s, orgID, scanRetired, `SELECT `+retiredCols+` WHERE a.org_id=$1 AND a.state='retired'
		ORDER BY r.retired_at DESC NULLS LAST, a.id`, orgID)
}

// GetRetiredAgent implements application.AgentRetirer.
func (s *Store) GetRetiredAgent(ctx context.Context, orgID, agentID string) (application.RetiredAgent, error) {
	x, err := one(ctx, s, orgID, scanRetired, `SELECT `+retiredCols+` WHERE a.org_id=$1 AND a.id=$2 AND a.state='retired'`, orgID, agentID)
	return x, mapErr(err)
}
