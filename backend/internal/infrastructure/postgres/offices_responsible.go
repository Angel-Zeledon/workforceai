package postgres

import (
	"context"

	"aiworkforce/backend/internal/offices"
)

// Who answers for each agent (migration 920).

func (o *OfficesStore) ListResponsible(ctx context.Context, org string) ([]offices.Responsible, error) {
	return many(ctx, o.S, org, func(r scanner) (offices.Responsible, error) {
		var x offices.Responsible
		err := r.Scan(&x.AgentID, &x.UserID, &x.Lead, &x.AssignedBy, &x.AssignedAt)
		return x, err
	}, `SELECT agent_id, user_id, lead_at_assign, assigned_by, assigned_at FROM agent_responsible
		WHERE org_id=$1 ORDER BY agent_id`, org)
}

func (o *OfficesStore) PutResponsible(ctx context.Context, org string, x offices.Responsible) error {
	return o.S.exec(ctx, org, `INSERT INTO agent_responsible (org_id, agent_id, user_id, lead_at_assign, assigned_by, assigned_at)
		VALUES ($1,$2,$3,$4,$5,$6)
		ON CONFLICT (org_id, agent_id) DO UPDATE SET user_id=EXCLUDED.user_id, lead_at_assign=EXCLUDED.lead_at_assign,
			assigned_by=EXCLUDED.assigned_by, assigned_at=EXCLUDED.assigned_at`,
		org, x.AgentID, x.UserID, x.Lead, x.AssignedBy, x.AssignedAt)
}

func (o *OfficesStore) DeleteResponsible(ctx context.Context, org, agentID string) error {
	return o.S.exec(ctx, org, `DELETE FROM agent_responsible WHERE org_id=$1 AND agent_id=$2`, org, agentID)
}
