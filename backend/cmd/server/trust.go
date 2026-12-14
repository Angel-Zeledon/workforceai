package main

import (
	"context"
	"log/slog"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/controls"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/employeetest"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/quality"
	"aiworkforce/backend/internal/trust"
)

// wireTrust builds the trust ladder (docs/architecture/trust-ladder.md, B1). With Postgres the evidence is SQL over
// approvals, tasks and audit_logs and the ladder's state lives in migration 791; without it the evidence comes from
// the application store and its audit trail and the state is kept in memory. The store must be able to write
// agents.autonomy (application.ConfigStore); otherwise the ladder is off.
func wireTrust(cfg config.Config, log *slog.Logger, pg *postgres.Store, store application.Store, rec *application.Recorder,
	ctl *controls.Service, qualitySvc *quality.Service, tests *employeetest.Service, rehearsal *application.RehearsalService,
	queries *application.Queries) (*trust.Service, *trust.ShadowService) {
	cs, ok := store.(application.ConfigStore)
	if !ok {
		return nil, nil
	}
	tcfg := trust.Config{Agents: store, SetAutonomy: cs.SetAgentAutonomy, Rec: rec, OrgID: cfg.App.OrgID, Log: log}
	if pg != nil {
		ts := &postgres.TrustStore{S: pg}
		tcfg.Store, tcfg.Signals = ts, ts
	} else {
		audit, _ := store.(application.AuditStore)
		tcfg.Store, tcfg.Signals = trust.NewMemStore(), trust.StoreSignals{Store: store, Audit: audit}
	}
	if qualitySvc != nil {
		tcfg.Quality = func(ctx context.Context, org, agentID string) (*trust.Quality, error) {
			rep, err := qualitySvc.ForAgent(application.WithOrg(ctx, org), agentID, quality.DefaultWindowDays)
			if err != nil || len(rep.Agents) == 0 || rep.Agents[0].Score == nil {
				return nil, err
			}
			return &trust.Quality{Score: *rep.Agents[0].Score, Trend: rep.Agents[0].Trend}, nil
		}
	}
	if tests != nil {
		tcfg.Test = tests.Latest // the owner's latest finished employee test: evidence, never a switch
	}
	if ctl != nil {
		// Raising autonomy waits while the kill switch is on, the organization or the agent is read-only, or the
		// agent is paused (the same check every side-effecting action passes).
		tcfg.Blocked = func(ctx context.Context, org, agentID string) string {
			if v := ctl.Check(ctx, org, agentID, true); !v.Allowed {
				return v.Code
			}
			return ""
		}
	}
	var shadow *trust.ShadowService
	if rehearsal != nil {
		shadow = trust.NewShadow(trust.ShadowConfig{Store: tcfg.Store.(trust.ShadowStore), OrgID: cfg.App.OrgID, Log: log, Rec: rec,
			Settings: func(ctx context.Context, org string) (trust.Settings, error) { return tcfg.Store.GetSettings(ctx, org) },
			Agent: func(ctx context.Context, org, id string) (domain.Agent, error) {
				return store.GetAgent(application.WithOrg(ctx, org), org, id)
			},
			// Shadow mode is the rehearsal switch ("Probar sin enviar"): nothing the agent proposes is executed.
			Switch: func(ctx context.Context, org, agentID string, on bool, actor string) error {
				_, err := rehearsal.SetAgent(application.WithOrg(ctx, org), agentID, on, actor)
				return err
			},
			// The tasks the agent rehearsed: what was asked and what it would have done.
			Source: func(ctx context.Context, org, agentID string) ([]trust.ShadowSeed, error) {
				octx := application.WithOrg(ctx, org)
				as, err := rehearsal.List(octx, domain.RehearsalQuery{AgentID: agentID})
				if err != nil {
					return nil, err
				}
				byTask := map[string]*trust.ShadowSeed{}
				var order []string
				for i := len(as) - 1; i >= 0; i-- { // oldest first
					a := as[i]
					sd := byTask[a.TaskID]
					if sd == nil {
						sd = &trust.ShadowSeed{Key: a.TaskID, TaskID: a.TaskID, RequestID: a.RequestID, At: a.CreatedAt}
						if t, err := store.GetTask(octx, org, a.TaskID); err == nil {
							sd.Prompt = t.Title
							if t.Description != "" {
								sd.Prompt += "\n" + t.Description
							}
							if rq, err := store.GetRequest(octx, org, t.RequestID); err == nil {
								sd.Prompt = rq.Text + "\n\n" + sd.Prompt
							}
							if t.Output != nil {
								sd.Summary = t.Output.Summary
							}
						}
						byTask[a.TaskID] = sd
						order = append(order, a.TaskID)
					}
					sd.Actions = append(sd.Actions, trust.ShadowAction{Tool: a.Tool, Action: a.Action, Recipients: a.Recipients, Preview: a.Preview, Risk: a.Risk})
				}
				out := make([]trust.ShadowSeed, 0, len(order))
				for _, k := range order {
					out = append(out, *byTask[k])
				}
				return out, nil
			}})
		tcfg.Shadow = shadow.Evidence
	}
	svc := trust.New(tcfg)
	if tests != nil {
		tests.SetHastyAfter(svc.HastyAfter) // an approval decided in seconds can never become a test case
	}
	return svc, shadow
}
