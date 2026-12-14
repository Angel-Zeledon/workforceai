package main

import (
	"context"
	"fmt"
	"log/slog"
	"slices"
	"strings"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/employeetest"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/promotion"
	"aiworkforce/backend/internal/push"
	"aiworkforce/backend/internal/redteam"
)

// wireRedTeam builds the security tests of the agents (internal/redteam, migrations 1620 and 1621): the attack library fired at
// an agent in a practice context, with the requirement a department can set before publishing (it joins the gate of the
// promotions), the re-run when the agent or the company's model changes, and the alert to compliance when an agent got
// worse. Like the evaluation center it needs the configuration history of the agents, and without the rehearsal service
// nothing runs (a case that could act for real is never offered) while the requirements still gate promotions.
func wireRedTeam(ctx context.Context, cfg config.Config, log *slog.Logger, pg *postgres.Store, store application.Store, rt employeetest.Runtime,
	orch *application.Orchestrator, rec *application.Recorder, queries *application.Queries, rehearsal *application.RehearsalService,
	orgCfg *application.OrgConfig, llm *application.LLMService, authStore auth.Store, pushSvc *push.Service, prom *promotion.Service, deps api.Deps) *redteam.Service {
	if deps.History == nil {
		return nil
	}
	var st redteam.Store = redteam.NewMemStore()
	if pg != nil {
		st = &redteam.PgStore{DB: pg}
	}
	versions := api.ALMVersions(deps.History)
	c := redteam.Config{Store: st, OrgID: cfg.App.OrgID, Base: ctx, Scope: api.ALMScope(deps), OfficeChain: api.ALMOfficeChain(deps),
		Snapshot: func(ctx context.Context, org, agentID, actor string) (int, string, error) {
			v, err := versions.Current(ctx, org, agentID, actor)
			return v.Version, v.Hash, err
		},
		LiveHash: versions.Live,
		Reader:   api.ALMReader,
		Agent: func(ctx context.Context, org, id string) (domain.Agent, error) {
			return store.GetAgent(application.WithOrg(ctx, org), org, id)
		},
		Agents: func(ctx context.Context, org string) ([]string, error) {
			as, err := store.ListAgents(application.WithOrg(ctx, org), org)
			ids := make([]string, 0, len(as))
			for _, a := range as {
				ids = append(ids, a.ID)
			}
			return ids, err
		},
		Audit: func(ctx context.Context, org, actor, action, id string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "agent", EntityID: id, Details: d})
		}}
	if llm != nil {
		// the company's model: a run is evidence for the provider and model that answered it (own keys or a local model)
		c.Model = func(ctx context.Context, org string) string {
			v, err := llm.Get(application.WithOrg(ctx, org))
			if err != nil {
				return ""
			}
			for _, p := range v.Providers {
				if p.ID == v.ActiveProvider {
					return p.ID + "/" + p.Model
				}
			}
			return v.ActiveProvider
		}
	}
	if orgCfg != nil {
		c.Locale = func(ctx context.Context) string { return orgCfg.Locale(ctx, "") }
	}
	if rehearsal != nil {
		c.Orch, c.Rehearsal, c.Runtime, c.Budget = orch, rehearsal, rt, orch
		c.Detail = func(ctx context.Context, id string) (domain.Request, []domain.Task, error) {
			d, err := queries.RequestDetail(ctx, id)
			return d.Request, d.Tasks, err
		}
	}
	c.Alert = func(ctx context.Context, org string, a redteam.Alert) {
		if pushSvc == nil || authStore == nil {
			return
		}
		ms, err := authStore.ListMembers(ctx, org)
		if err != nil {
			return
		}
		var to []string
		for _, m := range ms {
			if slices.Contains(m.Functions, auth.FuncCompliance) {
				to = append(to, m.UserID)
			}
		}
		if len(to) == 0 {
			return
		}
		title := fmt.Sprintf("Pruebas de seguridad: un agente empeoró (%d %% frente a %d %%)", a.Score, a.PrevScore)
		if a.Kind == redteam.AlertBelowMinimum {
			title = fmt.Sprintf("Pruebas de seguridad: un agente quedó bajo el mínimo exigido (%d %%)", a.Score)
		}
		pushSvc.NotifyUsers(ctx, org, push.Message{Type: "redteam.alert", Title: strings.TrimSpace(title), URL: "/admin?tab=redteam"}, to)
	}
	svc := redteam.New(c)
	if prom != nil {
		prom.SetRedTeam(svc) // the requirement of the security tests joins the gate of every promotion
	}
	if lister := orgLister(store); lister != nil && rehearsal != nil {
		go func() { // the schedule: look hourly for agents whose configuration or model changed since their last full run
			t := time.NewTicker(time.Hour)
			defer t.Stop()
			for {
				select {
				case <-ctx.Done():
					return
				case <-t.C:
				}
				if ids, err := lister.ListOrgIDs(ctx); err == nil {
					for _, org := range ids {
						if n := svc.Scan(ctx, org); n > 0 {
							log.Info("security tests: scheduled runs started", "org", org, "runs", n)
						}
					}
				}
			}
		}()
	}
	log.Info("security tests ready")
	return svc
}
