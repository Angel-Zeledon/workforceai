package main

import (
	"context"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/riskallow"
	"aiworkforce/backend/internal/rollout"
)

// wireRisk connects what the risk classes and the switch of a department need from the organization chart (migrations
// 1340 and 1341): the allowances of compliance for WRITE capabilities (gateway.WriteAllowed) and the department tree of
// the controls (a stopped department stops its agents, what is asked from it and everything below it).
func wireRisk(deps *api.Deps, pg *postgres.Store, rec *application.Recorder, cw connWiring, officesSvc *offices.Service) {
	if officesSvc == nil || cw.ctl == nil {
		return
	}
	tree := &rollout.OfficesTree{Svc: officesSvc}
	cw.ctl.Offices = officeControlTree{tree: tree}
	cw.ctl.ContextOffice = application.RequestOfficeFrom

	svc := &riskallow.Service{Tree: tree, Audit: func(ctx context.Context, org, action, id string, d map[string]any) {
		if rec != nil {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: application.ActorFrom(ctx, "system"), Action: action, Entity: "write_allowance", EntityID: id, Details: d})
		}
	}}
	if pg != nil {
		svc.Store = &riskallow.PG{DB: pg}
	} else {
		svc.Store = riskallow.NewMem()
	}
	if cw.gw != nil {
		cw.gw.WriteAllowed = func(ctx context.Context, org, agentID, capability string) bool {
			m := tree.Model(ctx, org)
			if m == nil {
				return false // the tree cannot be read: the call waits for a person
			}
			return svc.Effective(ctx, org, m.Agent(agentID).OfficeID, capability).Allowed
		}
	}
	if deps.Corporate == nil {
		deps.Corporate = &api.CorporateDeps{}
	}
	deps.Corporate.RiskAllow = svc
}

// officeControlTree is the department tree as the controls read it (controls.OfficeTree).
type officeControlTree struct{ tree *rollout.OfficesTree }

func (t officeControlTree) AgentOffice(ctx context.Context, org, agentID string) string {
	m := t.tree.Model(ctx, org)
	if m == nil {
		return ""
	}
	return m.Agent(agentID).OfficeID
}

// Chain is the department, the ones above it and General (the department of the whole company).
func (t officeControlTree) Chain(ctx context.Context, org, office string) []string {
	out := t.tree.Chain(ctx, org, office)
	for _, o := range out {
		if o == offices.GeneralID {
			return out
		}
	}
	return append(out, offices.GeneralID)
}

func (t officeControlTree) Exists(ctx context.Context, org, office string) bool {
	_, _, ok := t.tree.Dept(ctx, org, office)
	return ok
}
