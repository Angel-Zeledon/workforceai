package main

import (
	"context"
	"errors"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/positions"
	"aiworkforce/backend/internal/trust"
)

// bindPositionLimits connects the limits of positions to everything that enforces them: the budget (the strictest
// monthly cap of the agent and its position), the trust ladder and the permissions (the strictest autonomy ceiling of
// the specialty and the position), and gives the positions the agents they settle when somebody sits down. It runs
// after wirePositions and wirePermissions; every part may be absent.
func bindPositionLimits(svc *positions.Service, orch *application.Orchestrator, trustSvc *trust.Service, perms *application.PermissionsService,
	store application.Store, orgCfg *application.OrgConfig) {
	if svc == nil {
		return
	}
	limits := application.PositionLimitsFunc(svc.PositionLimits)
	if orch != nil && orch.Budget() != nil {
		orch.Budget().PositionLimits = limits
	}
	if trustSvc != nil {
		trustSvc.SetPositionLimits(limits)
	}
	if perms != nil {
		perms.PositionLimits = limits
	}
	svc.SetAgentOps(positionAgents{store: store, trust: trustSvc, orgCfg: orgCfg})
}

// positionAgents is what the positions use of the agents: reading one, its level (through the trust ladder when
// there is one: ceiling, controls and audit) and its tone.
type positionAgents struct {
	store  application.Store
	trust  *trust.Service
	orgCfg *application.OrgConfig
}

func (p positionAgents) GetAgent(ctx context.Context, org, id string) (domain.Agent, error) {
	return p.store.GetAgent(ctx, org, id)
}

func (p positionAgents) SetLevel(ctx context.Context, org, agentID, autonomy, actor string) error {
	ctx = application.WithOrg(ctx, org)
	if p.trust != nil {
		return p.trust.ChooseLevel(ctx, agentID, autonomy, actor)
	}
	cs, ok := p.store.(application.ConfigStore)
	if !ok {
		return errors.New("positions: the level cannot be written")
	}
	return cs.SetAgentAutonomy(ctx, org, agentID, autonomy)
}

func (p positionAgents) SetTone(ctx context.Context, org, agentID, tone string) error {
	if p.orgCfg == nil {
		return nil
	}
	return p.orgCfg.SetAgentTone(application.WithOrg(ctx, org), agentID, tone)
}
