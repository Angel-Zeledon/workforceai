package main

import (
	"context"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/deptdefaults"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/overrides"
	"aiworkforce/backend/internal/positions"
)

// wireOverrides builds the own values of the agents (migration 945): Postgres when there is a database, memory
// otherwise. A position or a department that changes a value leaves alone the agents that have an own one.
func wireOverrides(pg *postgres.Store) overrides.Store {
	if pg != nil {
		return &postgres.OverridesStore{S: pg}
	}
	return overrides.NewMemStore()
}

// wireDeptDefaults builds the rules of the departments (migration 946): the starting level, the monthly cap per agent
// and "nothing leaves without approval". Nil without offices: there are no departments to give rules to.
func wireDeptDefaults(pg *postgres.Store, off *offices.Service, ovr overrides.Store, posSvc *positions.Service, store application.Store,
	orch *application.Orchestrator, rec *application.Recorder, orgID string) *deptdefaults.Service {
	if off == nil {
		return nil
	}
	var st deptdefaults.Store = deptdefaults.NewMemStore()
	if pg != nil {
		st = &postgres.DeptDefaultsStore{S: pg}
	}
	cfg := deptdefaults.Config{Store: st, Model: off.Model, Overrides: ovr, OrgID: orgID,
		Audit: func(ctx context.Context, org, actor, action, id string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "office", EntityID: id, Details: d})
		}}
	if posSvc != nil {
		cfg.Position = posSvc.PositionLimits // the pure limits of the position, without the department's
	}
	if cs, ok := store.(application.ConfigStore); ok {
		cfg.CompanyLevel = func(ctx context.Context, org string) string {
			if s, err := cs.GetOrgSettings(ctx, org); err == nil && s.Rules.Permissions != nil {
				return s.Rules.Permissions.DefaultLevel
			}
			return ""
		}
	}
	if orch != nil && orch.Budget() != nil {
		cfg.AgentCap = func(ctx context.Context, org, agentID string) float64 {
			bs, err := orch.Budget().Status(application.WithOrg(ctx, org))
			if err != nil {
				return 0
			}
			for _, a := range bs.Agents {
				if a.AgentID == agentID {
					return a.CapUSD
				}
			}
			return 0
		}
	}
	return deptdefaults.New(cfg)
}
