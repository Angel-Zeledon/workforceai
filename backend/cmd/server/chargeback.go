package main

import (
	"context"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/chargeback"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
)

// wireChargeback mounts «Imputación» (migration 1140): the monthly allocation of the consumption to cost centres. It needs
// the contract (the unit and the rate) and the offices (the departments); without them the routes stay off. In the demo
// (no Postgres) the figures come from the in-memory ledger and the closed months live in memory.
func wireChargeback(deps *api.Deps, pg *postgres.Store, store application.Store, rec *application.Recorder, officesSvc *offices.Service) {
	if deps.Contracts == nil || officesSvc == nil {
		return
	}
	svc := &chargeback.Service{Contracts: deps.Contracts}
	src := &chargebackSource{offices: officesSvc, rebill: sharedServiceRebill(deps)}
	if pg != nil {
		svc.Store = &chargeback.PG{DB: pg}
		src.usage = func(ctx context.Context, org string, from, to time.Time) ([]chargeback.Use, error) {
			return chargeback.UsageSQL(ctx, pg, org, from, to)
		}
	} else {
		svc.Store = chargeback.NewMem()
		src.usage = func(ctx context.Context, org string, from, to time.Time) ([]chargeback.Use, error) {
			all, err := store.ListUsage(ctx, org)
			if err != nil {
				return nil, err
			}
			practice, err := application.PracticeIDs(ctx, store, org) // practice work is not billed to a department
			if err != nil {
				return nil, err
			}
			var out []chargeback.Use
			for _, u := range all {
				if practice[u.RequestID] {
					continue
				}
				if !u.TS.Before(from) && u.TS.Before(to) && u.CostUSD > 0 {
					out = append(out, chargeback.Use{AgentID: u.AgentID, OfficeID: u.OfficeID, Class: chargeback.KindAgents, CostUSD: u.CostUSD, RequestID: u.RequestID})
				}
			}
			return out, nil
		}
	}
	svc.Src = src
	if deps.OrgChart != nil {
		svc.Legacy = func(ctx context.Context, org string) map[string]string {
			ds, err := deps.OrgChart.Departments(application.WithOrg(ctx, org))
			if err != nil {
				return nil
			}
			out := map[string]string{}
			for _, d := range ds {
				if d.CostCenter != "" {
					out[d.ID] = d.CostCenter
				}
			}
			return out
		}
	}
	if rec != nil {
		svc.Audit = func(ctx context.Context, org, action, entity, id string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: application.ActorFrom(ctx, "system"), Action: action, Entity: entity, EntityID: id, Details: d})
		}
	}
	deps.Chargeback = svc
}

// chargebackSource gives the allocation the departments (the offices, General first), who is in them and where every
// agent works.
type chargebackSource struct {
	offices *offices.Service
	usage   func(ctx context.Context, org string, from, to time.Time) ([]chargeback.Use, error)
	// rebill (optional) maps the work request of a shared service to the department that asked for it: what it cost is
	// charged to that department, not to the service (shared_service.go).
	rebill func(ctx context.Context, org string) map[string]string
}

func (c *chargebackSource) Departments(ctx context.Context, org string) ([]chargeback.Dept, error) {
	m, err := c.offices.Model(ctx, org)
	if err != nil {
		return nil, err
	}
	parent := map[string]string{}
	for _, d := range m.Departments() {
		parent[d.ID] = d.ParentID
	}
	out := make([]chargeback.Dept, 0, len(m.Offices()))
	for _, o := range m.Offices() {
		out = append(out, chargeback.Dept{ID: o.ID, Name: o.Name, ParentID: parent[o.ID], Headcount: len(o.Members)})
	}
	return out, nil
}

func (c *chargebackSource) Usage(ctx context.Context, org string, from, to time.Time) ([]chargeback.Use, error) {
	uses, err := c.usage(ctx, org, from, to)
	if err != nil || c.rebill == nil {
		return uses, err
	}
	asked := c.rebill(ctx, org)
	for i := range uses {
		if office, ok := asked[uses[i].RequestID]; ok && uses[i].RequestID != "" {
			uses[i].OfficeID = office
		}
	}
	return uses, nil
}

func (c *chargebackSource) AgentOffice(ctx context.Context, org, agentID string) string {
	m, err := c.offices.Model(ctx, org)
	if err != nil {
		return ""
	}
	return m.Agent(agentID).OfficeID
}

func (c *chargebackSource) AgentName(ctx context.Context, org, agentID string) string {
	m, err := c.offices.Model(ctx, org)
	if err != nil {
		return ""
	}
	for _, a := range m.Agents() {
		if a.ID == agentID {
			return a.Name
		}
	}
	return ""
}
