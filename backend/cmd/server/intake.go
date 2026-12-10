package main

import (
	"context"
	"log/slog"
	"sort"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/intake"
)

// wireIntake builds the ficha of the agents (internal/intake). The systems and the outside actions of an agent are
// read from its connections (the grants it holds and the side effects of each capability); a new agent works only in
// test until its ficha is approved (the hold of the rehearsal service); every agent hired from a template opens its ficha.
func wireIntake(cfg config.Config, log *slog.Logger, pg *postgres.Store, rec *application.Recorder, conns *connections.Service,
	rehearsal *application.RehearsalService, orch *application.Orchestrator) *intake.Service {
	var st intake.Store = intake.NewMemStore()
	if pg != nil {
		st = &postgres.IntakeStore{S: pg}
	}
	c := intake.Config{Store: st, OrgID: cfg.App.OrgID,
		Audit: func(ctx context.Context, org, actor, action, agentID string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "agent", EntityID: agentID, Details: d})
		}}
	if conns != nil {
		c.Derive = func(ctx context.Context, org, agentID string) (intake.Derived, error) {
			return deriveIntake(ctx, conns, org, agentID)
		}
	}
	svc := intake.New(c)
	orch.SetPeopleDecisions(svc) // the ficha category «decisiones sobre personas» makes any decision verb need a person's signature
	// Without the rehearsal service nothing could keep a new agent in test, so no ficha is opened for it (it would only lie).
	if rehearsal != nil {
		rehearsal.SetHold(func(ctx context.Context, org, agentID string) (bool, error) { return svc.Held(ctx, org, agentID) })
		orch.SetOnHire(func(ctx context.Context, a domain.Agent) {
			if err := svc.OpenFor(ctx, application.OrgFrom(ctx, cfg.App.OrgID), a, application.ActorFrom(ctx, "user"), application.IsStarter(ctx)); err != nil {
				log.Warn("intake: the ficha of a new agent could not be opened", "agent", a.ID, "err", err)
			}
		})
	}
	log.Info("agent fichas ready")
	return svc
}

// deriveIntake lists the connections an agent holds and what they let it do outside the platform.
func deriveIntake(ctx context.Context, conns *connections.Service, org, agentID string) (intake.Derived, error) {
	access, err := conns.AgentConnections(ctx, org, agentID)
	if err != nil {
		return intake.Derived{}, err
	}
	d := intake.Derived{Systems: []intake.System{}, Actions: []string{}}
	all := map[string]bool{}
	for _, a := range access {
		if a.Grant.Status != connections.GrantActive && a.Grant.Status != connections.GrantPendingApproval {
			continue
		}
		m, known := conns.Manifest(a.Connection.Provider)
		own := map[string]bool{}
		for _, capName := range a.Grant.Capabilities {
			spec, ok := m.Capabilities[capName]
			switch {
			case known && ok && spec.SideEffects:
				for _, t := range append([]string{capName}, spec.Tools...) {
					if act := intake.ClassifyAction(t); act != "" {
						own[act] = true
					}
				}
				if len(own) == 0 {
					own[intake.ActionChangeRecords] = true // it has side effects we cannot name: counts as changing records
				}
			case !known || !ok:
				// a connection of the company's own (API, database, MCP): what it can do is not known, so a write-looking
				// capability counts and anything unknown is read as changing records
				if act := intake.ClassifyAction(capName); act != "" {
					own[act] = true
				} else if a.Connection.Provider == connections.MCPProvider {
					own[intake.ActionChangeRecords] = true
				}
			}
		}
		acts := []string{}
		for _, x := range intake.Actions {
			if own[x] {
				acts = append(acts, x)
				all[x] = true
			}
		}
		d.Systems = append(d.Systems, intake.System{ConnectionID: a.Connection.ID, Label: a.Connection.Label, Provider: a.Connection.Provider, Actions: acts})
	}
	for x := range all {
		d.Actions = append(d.Actions, x)
	}
	sort.Strings(d.Actions)
	return d, nil
}
