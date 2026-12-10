package main

import (
	"context"
	"errors"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/branch"
	"aiworkforce/backend/internal/deptdefaults"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/overrides"
	"aiworkforce/backend/internal/positions"
	"aiworkforce/backend/internal/trust"
)

// bindPositionLimits connects the limits of positions to everything that enforces them: the budget (the strictest
// monthly cap of the agent and its position), the trust ladder and the permissions (the strictest autonomy ceiling of
// the specialty and the position), and gives the positions the agents they settle when somebody sits down. It runs
// after wirePositions and wirePermissions; every part may be absent.
//
// The rules of the department (internal/deptdefaults) join in the same places: its monthly cap per agent is one more
// limit (the strictest wins), its starting level is inherited below the position's, and "nothing leaves without
// approval" is enforced by the policy for every action that is not internal work.
func bindPositionLimits(svc *positions.Service, dept *deptdefaults.Service, ovr overrides.Store, policySvc *application.PolicyService,
	orch *application.Orchestrator, trustSvc *trust.Service, perms *application.PermissionsService, store application.Store, orgCfg *application.OrgConfig, br *branch.Service) {
	if svc == nil {
		return
	}
	limits := application.PositionLimitsFunc(svc.PositionLimits)
	if dept != nil {
		limits = func(ctx context.Context, org, agentID string) (application.PositionLimits, error) {
			l, err := svc.PositionLimits(ctx, org, agentID)
			if err != nil {
				return l, err
			}
			if c, derr := dept.SpendCap(ctx, org, agentID); derr == nil {
				l.SpendCapUSD = application.StrictestCap(l.SpendCapUSD, c) // the department's cap, per agent: the strictest wins
			}
			return l, nil
		}
		svc.SetLevelBelow(dept.LevelBelowPosition)
		if policySvc != nil {
			policySvc.NothingLeaves = dept.NothingLeaves
		}
		if perms != nil {
			perms.DeptLevel = dept.DefaultLevelFor
		}
	}
	if br != nil {
		// the autonomy ceilings of the departments above the agent join the specialty's and the position's: the strictest
		// wins. An unreadable tree is unknown, and the callers fail closed.
		below := limits
		limits = func(ctx context.Context, org, agentID string) (application.PositionLimits, error) {
			l, err := below(ctx, org, agentID)
			if err != nil {
				return l, err
			}
			c, cerr := br.CeilingFor(ctx, org, agentID)
			if cerr != nil {
				return l, cerr
			}
			l.AutonomyCeiling = application.StrictestCeiling(l.AutonomyCeiling, c)
			return l, nil
		}
	}
	svc.SetOverrides(ovr)
	if perms != nil {
		perms.Overrides = ovr
	}
	if orch != nil && orch.Budget() != nil {
		orch.Budget().PositionLimits = limits
	}
	if trustSvc != nil {
		trustSvc.SetPositionLimits(limits)
	}
	if perms != nil {
		perms.PositionLimits = limits
	}
	ops := positionAgents{store: store, trust: trustSvc, orgCfg: orgCfg}
	svc.SetAgentOps(ops)
	if dept != nil {
		dept.SetAgents(ops)
	}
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

// AgentTone is the tone an agent has of its own ("" = none): positions read it to know who follows a changed tone.
func (p positionAgents) AgentTone(ctx context.Context, org, agentID string) string {
	cs, ok := p.store.(application.ConfigStore)
	if !ok {
		return ""
	}
	tones, err := cs.ListAgentTones(application.WithOrg(ctx, org), org)
	if err != nil {
		return ""
	}
	return tones[agentID]
}

func (p positionAgents) SetTone(ctx context.Context, org, agentID, tone string) error {
	if p.orgCfg == nil {
		return nil
	}
	return p.orgCfg.SetAgentTone(application.WithOrg(ctx, org), agentID, tone)
}
