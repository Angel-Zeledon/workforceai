package main

import (
	"context"
	"log/slog"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/employeetest"
	"aiworkforce/backend/internal/evalcenter"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/promotion"
)

// wireALM builds the evaluation center (batch evaluations in rehearsal) and the environments with promotion (draft, test,
// production, mandatory evaluations). Both need the configuration history of the agents (deps.History): without it they
// are off. Batch runs only run in rehearsal: without the rehearsal service the evaluation center is off (a run that could
// act for real is never offered), and promotions still work without it (no evidence can exist, so a department that
// requires evaluations blocks).
func wireALM(ctx context.Context, cfg config.Config, log *slog.Logger, pg *postgres.Store, store application.Store, rt employeetest.Runtime,
	orch *application.Orchestrator, rec *application.Recorder, queries *application.Queries, rehearsal *application.RehearsalService,
	orgCfg *application.OrgConfig, deps api.Deps) (*evalcenter.Service, *promotion.Service) {
	if deps.History == nil {
		return nil, nil
	}
	audit := func(ctx context.Context, org, actor, action, id string, d map[string]any) {
		rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "agent", EntityID: id, Details: d})
	}
	var es evalcenter.Store = evalcenter.NewMemStore()
	var ps promotion.Store = promotion.NewMemStore()
	if pg != nil {
		es, ps = &evalcenter.PgStore{DB: pg}, &promotion.PgStore{DB: pg}
	}
	versions := api.ALMVersions(deps.History)
	scope := api.ALMScope(deps)
	prom := promotion.New(promotion.Config{Store: ps, Evals: es, Versions: versions, Scope: scope, OfficeChain: api.ALMOfficeChain(deps),
		ConnectionOffice: api.ALMConnectionOffice(deps), Audit: audit, OrgID: cfg.App.OrgID})
	wireEnvironments(log, orch, deps, ps)
	log.Info("environments and promotion ready")
	if rehearsal == nil {
		return nil, prom
	}
	ec := evalcenter.Config{Store: es, Orch: orch, Rehearsal: rehearsal, Runtime: rt, Budget: orch, OrgID: cfg.App.OrgID, Base: ctx,
		Detail: func(ctx context.Context, id string) (domain.Request, []domain.Task, error) {
			d, err := queries.RequestDetail(ctx, id)
			return d.Request, d.Tasks, err
		},
		Agent: func(ctx context.Context, org, id string) (domain.Agent, error) {
			return store.GetAgent(application.WithOrg(ctx, org), org, id)
		},
		Scope: scope,
		Snapshot: func(ctx context.Context, org, agentID, actor string) (int, string, error) {
			v, err := versions.Current(ctx, org, agentID, actor)
			return v.Version, v.Hash, err
		},
		LiveHash:   versions.Live,
		Reader:     api.ALMReader,
		Referenced: prom.SetRequired,
		Audit:      audit}
	if orgCfg != nil {
		ec.Locale = func(ctx context.Context) string { return orgCfg.Locale(ctx, "") }
	}
	log.Info("evaluation center ready")
	return evalcenter.New(ec), prom
}
