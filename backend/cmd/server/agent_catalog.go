package main

import (
	"context"
	"log/slog"

	"aiworkforce/backend/internal/agentbuilder"
	"aiworkforce/backend/internal/agentcatalog"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/employeetest"
	"aiworkforce/backend/internal/infrastructure/postgres"
)

// agentBuilderStore keeps the drafts of "Crear un agente": Postgres when there is one, memory in the open demo.
func agentBuilderStore(pg *postgres.Store) agentbuilder.Store {
	if pg != nil {
		return &postgres.AgentBuilderStore{S: pg}
	}
	return agentbuilder.NewMemStore()
}

// wireAgentCatalog builds the company catalog of agents. Its quality gate is the agent's latest employee test, so it
// is off when employee tests are.
func wireAgentCatalog(cfg config.Config, log *slog.Logger, pg *postgres.Store, store application.Store, rec *application.Recorder,
	tests *employeetest.Service) *agentcatalog.Service {
	if tests == nil {
		return nil
	}
	var st agentcatalog.Store = agentcatalog.NewMemStore()
	if pg != nil {
		st = &postgres.AgentCatalogStore{S: pg}
	}
	log.Info("agent catalog ready")
	return agentcatalog.New(agentcatalog.Config{Store: st, OrgID: cfg.App.OrgID,
		Agent: func(ctx context.Context, org, id string) (domain.Agent, error) {
			return store.GetAgent(application.WithOrg(ctx, org), org, id)
		},
		Runs: tests.Runs,
		Audit: func(ctx context.Context, org, actor, action, id string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "agent_catalog", EntityID: id, Details: d})
		}})
}
