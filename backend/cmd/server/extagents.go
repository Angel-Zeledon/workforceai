package main

import (
	"context"
	"log/slog"
	"strings"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/extagents"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
)

// wireExtAgents builds the registry of external agents (internal/extagents): agents of other platforms that are governed,
// audited and paid for here. The secret of each endpoint is sealed with the vault; the rules of the department (who may
// call whom) come from the offices; the budget asks the cap of the department of the agent and counts what the external
// calls already cost it; and our agents reach it through the tool external_agent.call (application/ext_flow.go).
func wireExtAgents(log *slog.Logger, pg *postgres.Store, rec *application.Recorder, sealer extagents.Sealer, officesSvc *offices.Service, orch *application.Orchestrator) *extagents.Service {
	var st extagents.Store = extagents.NewMemStore()
	if pg != nil {
		st = &postgres.ExtAgentStore{S: pg}
	}
	tr := &extagents.HTTPTransport{}
	cfg := extagents.Config{Store: st, Sealer: sealer, Transport: tr,
		Audit: func(ctx context.Context, org, actor, action, id string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "external_agent", EntityID: id, Details: d})
		}}
	if officesSvc != nil {
		// Gate: a person needs to enter the department of the agent; one of our agents calls agents of its own department or of
		// General (the company's), and the person it works for must be able to enter that department too.
		cfg.Gate = func(ctx context.Context, org string, r extagents.Request, a extagents.Agent) string {
			m, err := officesSvc.Model(ctx, org)
			if err != nil {
				return "unknown" // fail closed
			}
			person := func(id string) bool {
				p, ok := m.Person(id)
				return ok && m.CanEnter(offices.Viewer{UserID: id, Admin: p.Admin}, a.OfficeID)
			}
			if r.CallerKind == "agent" {
				if o := m.Agent(r.Caller).OfficeID; o != a.OfficeID && a.OfficeID != offices.GeneralID {
					return "other department"
				}
				if r.OnBehalfOf != "" && !person(r.OnBehalfOf) {
					return "person cannot enter"
				}
				return ""
			}
			if !person(r.Caller) {
				return "person cannot enter"
			}
			return ""
		}
		cfg.Room = func(ctx context.Context, org, officeID string, need float64) extagents.Room {
			m, err := officesSvc.Model(ctx, org)
			if err != nil {
				return extagents.Room{}
			}
			of, ok := m.Office(officeID)
			if !ok || orch == nil {
				return extagents.Room{}
			}
			bs, err := orch.Budget().Status(application.WithOrg(ctx, org))
			if err != nil {
				return extagents.Room{}
			}
			for _, d := range bs.Departments {
				if !strings.EqualFold(d.Department, of.Name) || d.LimitUSD <= 0 {
					continue
				}
				ext, _ := st.Spend(ctx, org, "", officeID, bs.Period.Start)
				if d.SpentUSD+ext+need > d.LimitUSD+1e-9 {
					return extagents.Room{Over: true, Mode: string(d.Mode)}
				}
			}
			return extagents.Room{}
		}
	}
	svc := extagents.New(cfg)
	tr.Internal = svc.Internal // the private network an organization allowed (off unless the platform administration turned it on)
	if orch != nil && officesSvc != nil {
		orch.SetExtAgentRunner(extRunner{svc: svc, offices: officesSvc})
	}
	log.Info("external agents registry ready")
	return svc
}

// extRunner adapts the registry to the orchestrator's port.
type extRunner struct {
	svc     *extagents.Service
	offices *offices.Service
}

func (e extRunner) Run(ctx context.Context, c application.ExtCall) application.ExtResult {
	list, err := e.svc.List(ctx, c.Org)
	m, merr := e.offices.Model(ctx, c.Org)
	if err != nil || merr != nil {
		return application.ExtResult{Status: "failed", Notice: "external_agent.call was not executed: the registry could not be read"}
	}
	home := m.Agent(c.AgentID).OfficeID
	var target *extagents.Agent
	for i, a := range list { // the agent names an external agent of its department or of General, by id or by name
		if a.OfficeID != home && a.OfficeID != offices.GeneralID {
			continue
		}
		if a.ID == c.Target || strings.EqualFold(a.Name, c.Target) {
			target = &list[i]
			break
		}
	}
	if target == nil {
		return application.ExtResult{Status: "unknown", Notice: "external_agent.call was not executed: no external agent with that name is available to this agent"}
	}
	res, err := e.svc.Call(ctx, c.Org, extagents.Request{ExtID: target.ID, Skill: c.Skill, Input: c.Input, Caller: c.AgentID, CallerKind: "agent",
		OnBehalfOf: c.OnBehalfOf, CallerOffice: home})
	if err != nil {
		return application.ExtResult{Status: "failed", Name: target.Name, Notice: "external_agent.call was not executed: " + err.Error()}
	}
	switch res.Status {
	case extagents.CallOK:
		return application.ExtResult{Status: "ok", Name: target.Name + " (" + target.Platform + ")", Output: res.Output}
	case extagents.CallPending:
		return application.ExtResult{Status: "pending", Name: target.Name, Notice: "external_agent.call is waiting for a person to approve it; tell the user it was requested and is pending approval"}
	case extagents.CallDenied, extagents.CallRejected:
		return application.ExtResult{Status: "denied", Name: target.Name, Notice: "external_agent.call was denied by the company's rules (" + strings.Join(res.Reasons, ", ") + ")"}
	}
	return application.ExtResult{Status: "failed", Name: target.Name, Notice: "external_agent.call failed: the external agent did not answer"}
}
