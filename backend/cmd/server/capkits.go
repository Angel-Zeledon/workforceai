package main

import (
	"context"
	"log/slog"
	"slices"
	"strings"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/capkits"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/skills"
)

// officeDirectory tells capkits where an agent or a department sits in the tree.
type officeDirectory struct{ svc *offices.Service }

func (d officeDirectory) OfficeChain(ctx context.Context, org, office string) ([]capkits.Named, error) {
	if d.svc == nil || office == "" {
		return nil, nil
	}
	m, err := d.svc.Model(ctx, org)
	if err != nil {
		return nil, err
	}
	var out []capkits.Named
	for _, id := range slices.Backward(append([]string{office}, m.Ancestors(office)...)) {
		if o, ok := m.Office(id); ok {
			out = append(out, capkits.Named{ID: o.ID, Name: o.Name})
		}
	}
	return out, nil
}

func (d officeDirectory) AgentOffice(ctx context.Context, org, agentID string) (string, error) {
	if d.svc == nil {
		return "", nil
	}
	m, err := d.svc.Model(ctx, org)
	if err != nil {
		return "", err
	}
	return m.Agent(agentID).OfficeID, nil
}

// wireCapabilities builds the capability policy (skills, tools and connections a company, a department or an agent turned
// off or locked) and hands it to the runtime: tools are taken from the agent in the orchestrator, skills in the skill
// library. A lock reads live; an agent's own choice reads from the production snapshot once the agent is promoted.
func wireCapabilities(log *slog.Logger, pg *postgres.Store, rec *application.Recorder, officesSvc *offices.Service,
	orch *application.Orchestrator, skillsSvc *skills.Service) *capkits.Service {
	if err := capkits.LoadError(); err != nil {
		log.Error("capability kits: data unreadable", "err", err)
	}
	var st capkits.Store = capkits.NewMemStore()
	if pg != nil {
		st = pg.Capabilities()
	}
	svc := capkits.New(capkits.Config{Store: st, Directory: officeDirectory{svc: officesSvc},
		Audit: func(ctx context.Context, org, actor, action, id string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "capability", EntityID: id, Details: d})
		}})
	blocked := func(ctx context.Context, org, agentID string, pin *application.EnvPin) map[string]string {
		var off, on []string
		if pin != nil {
			off, on = pin.CapabilitiesOff, pin.CapabilitiesOn
		}
		m, err := svc.Blocked(ctx, org, agentID, off, on, pin != nil)
		if err != nil {
			log.Warn("capabilities: policy unreadable, nothing extra is blocked", "agent", agentID, "err", err)
			return nil
		}
		return m
	}
	orch.SetToolFilter(func(ctx context.Context, org, agentID string, pin *application.EnvPin) []string {
		var tools []string
		for k := range blocked(ctx, org, agentID, pin) {
			if t, ok := strings.CutPrefix(k, capkits.KindTool+":"); ok {
				tools = append(tools, t)
			}
		}
		return tools
	})
	if skillsSvc != nil {
		skillsSvc.SetBlocked(func(ctx context.Context, org, agentID string) map[string]string {
			out := map[string]string{}
			for k, by := range blocked(ctx, org, agentID, application.PinFrom(ctx)) {
				if n, ok := strings.CutPrefix(k, capkits.KindSkill+":"); ok {
					out[n] = by
				}
			}
			return out
		})
	}
	log.Info("capability policy ready", "kits", len(capkits.Kits()), "catalog", len(capkits.Catalog()))
	return svc
}
