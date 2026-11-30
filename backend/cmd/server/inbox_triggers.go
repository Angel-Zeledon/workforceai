package main

import (
	"context"
	"fmt"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/inboxes"
)

type inboxAgents interface {
	ListAgents(ctx context.Context, org string) ([]domain.Agent, error)
}

// inboxRequests starts the work of an inbox trigger through the orchestrator: the same Submit path as POST /requests
// (budget caps, paused agents, kill switch, approvals), asked from the trigger's office, on behalf of the person who
// configured it, and marked tainted because what arrived comes from a third party.
type inboxRequests struct {
	orch   *application.Orchestrator
	agents inboxAgents
}

func (a inboxRequests) SubmitTriggered(ctx context.Context, org string, r inboxes.TriggeredRequest) (string, error) {
	ctx = application.WithRequestOffice(application.WithActor(application.WithOrg(ctx, org), r.Requester), r.OfficeID)
	ctx = application.WithTaintedRequest(ctx, true)
	if r.AgentID == "" {
		return a.orch.Submit(ctx, r.Text)
	}
	title := r.Text
	if rs := []rune(title); len(rs) > 80 {
		title = string(rs[:80])
	}
	plan := application.PlanResponse{Objectives: []string{title},
		Tasks: []application.PlannedTask{{Key: "t1", Title: title, Description: r.Text, AgentID: r.AgentID, Reason: "Arrived through a data inbox"}}}
	return a.orch.SubmitPlan(ctx, r.Text, plan)
}

// AgentWorksFor reports whether the agent exists and works for the office (the office isolation rule).
func (a inboxRequests) AgentWorksFor(ctx context.Context, org, agentID, office string) (bool, error) {
	ctx = application.WithOrg(ctx, org)
	all, err := a.agents.ListAgents(ctx, org)
	if err != nil {
		return false, fmt.Errorf("list agents: %w", err)
	}
	for _, ag := range all {
		if ag.ID == agentID {
			for _, k := range a.orch.OfficeAgents(ctx, office, []domain.Agent{ag}) {
				if k.ID == agentID {
					return true, nil
				}
			}
			return false, nil
		}
	}
	return false, nil
}
