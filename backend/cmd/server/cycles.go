package main

import (
	"context"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/cycles"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/triggers"
)

// cyclesDirectory tells the cycle calendars about the tree of departments and the agents that work for each.
type cyclesDirectory struct {
	of     *offices.Service
	agents inboxAgents
}

func (d cyclesDirectory) Office(ctx context.Context, org, id string) (cycles.Office, bool, error) {
	m, err := d.of.Model(ctx, org)
	if err != nil {
		return cycles.Office{}, false, err
	}
	o, ok := m.Office(id)
	if !ok {
		return cycles.Office{}, false, nil
	}
	return cycles.Office{ID: o.ID, Name: o.Name, General: o.General, ParentID: m.Parent(id)}, true, nil
}

func (d cyclesDirectory) Ancestors(ctx context.Context, org, id string) ([]string, error) {
	m, err := d.of.Model(ctx, org)
	if err != nil {
		return nil, err
	}
	return m.Ancestors(id), nil
}

// Agents are the agents whose base office is the department: a personal agent of somebody, or the assistant, is not a
// colleague a department task is given to (an empty agent already means «the department's assistant plans it»).
func (d cyclesDirectory) Agents(ctx context.Context, org, office string) ([]cycles.AgentRef, error) {
	m, err := d.of.Model(ctx, org)
	if err != nil {
		return nil, err
	}
	all, err := d.agents.ListAgents(application.WithOrg(ctx, org), org)
	if err != nil {
		return nil, err
	}
	var out []cycles.AgentRef
	for _, a := range all {
		if a.Role == "assistant" {
			continue
		}
		if ea := m.Agent(a.ID); ea.OwnerKind == offices.OwnerPerson || !m.WorksFor(a.ID, office) {
			continue
		}
		out = append(out, cycles.AgentRef{ID: a.ID, Name: a.Name, Role: a.Role})
	}
	return out, nil
}

// wireCycles builds the department cycles on top of the triggers: a task a leader switches on is a schedule of the
// department, and the schedules of cycle tasks ask the cycles whether today is the day (business days and holidays).
func wireCycles(pg *postgres.Store, rec *application.Recorder, orch *application.Orchestrator, agents inboxAgents, of *offices.Service, trg *triggers.Service) *cycles.Service {
	if of == nil || trg == nil {
		return nil
	}
	var st cycles.Store = cycles.NewMemStore()
	if pg != nil {
		st = pg.Cycles()
	}
	team := inboxRequests{orch: orch, agents: agents}
	svc := cycles.New(cycles.Config{
		Store: st, Directory: cyclesDirectory{of: of, agents: agents}, Triggers: trg,
		AgentOK: func(ctx context.Context, org, agentID, office string) bool {
			ok, err := team.AgentWorksFor(ctx, org, agentID, office)
			return err != nil || ok // an agent list that cannot be read is not a reason to drop the agent
		},
		Audit: func(ctx context.Context, org, actor, action, id string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "cycle_task", EntityID: id, Details: d})
		},
	})
	trg.SetScheduleGuard(svc.Guard)
	return svc
}
