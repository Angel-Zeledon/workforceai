package main

import (
	"context"
	"fmt"
	"os"
	"strings"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/controls"
	"aiworkforce/backend/internal/dlp"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/erpprofiles"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/triggers"
)

// wireDLP builds the data-protection rules and plugs them into the Tool Gateway: every call of an agent through a
// connection is looked at (what leaves and what comes back). Nil gateway = nothing to protect.
func wireDLP(pg *postgres.Store, cw connWiring, of *offices.Service) *dlp.Service {
	if cw.gw == nil {
		return nil
	}
	var st dlp.Store = dlp.NewMemStore()
	if pg != nil {
		st = pg.DLPRules()
	}
	svc := &dlp.Service{Store: st, Offices: of, Exists: func(ctx context.Context, org, scope, id string) bool {
		switch scope {
		case dlp.ScopeConnection:
			if cw.conns == nil {
				return false
			}
			_, err := cw.conns.Get(ctx, org, id)
			return err == nil
		case dlp.ScopeAgent:
			return true // an agent id is checked by the offices model when the rule is used; a stale rule matches nothing
		}
		return true
	}}
	cw.gw.DLP = svc
	return svc
}

// triggerRequests starts the work of a trigger through the orchestrator: the same Submit path as POST /requests (budget
// caps, paused agents, kill switch, approvals), asked from the trigger's office on behalf of the person who configured
// it, and marked tainted because what arrived comes from a third party.
type triggerRequests struct{ inboxRequests }

func (a triggerRequests) SubmitTriggered(ctx context.Context, org string, r triggers.TriggeredRequest) (string, error) {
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
		Tasks: []application.PlannedTask{{Key: "t1", Title: title, Description: r.Text, AgentID: r.AgentID, Reason: "Started by an event trigger"}}}
	return a.orch.SubmitPlan(ctx, r.Text, plan)
}

// triggerDirectory knows the departments and where each one keeps its files.
type triggerDirectory struct {
	of *offices.Service
	dr *drive.Service
}

func (d triggerDirectory) OfficeName(ctx context.Context, org, office string) (string, bool, error) {
	m, err := d.of.Model(ctx, org)
	if err != nil {
		return "", false, err
	}
	o, ok := m.Office(office)
	return o.Name, ok, nil
}

func (d triggerDirectory) OfficeRoot(ctx context.Context, org, office string) (string, error) {
	if d.dr == nil || office == offices.GeneralID {
		return "", nil // the General office has no folder of its own to watch: a folder trigger belongs to a department
	}
	f, err := d.dr.OfficeFolder(application.WithOrg(ctx, org), office)
	if err != nil {
		if err == domain.ErrNotFound {
			return "", nil
		}
		return "", err
	}
	return f.Path, nil
}

// triggerBudget says whether a department, or one above it, has a hard stop reached ("stop" mode). The other modes keep
// working: the excess is asked from the budget owner when the work spends, not when it starts. An unreadable budget
// refuses (fail closed).
type triggerBudget struct {
	orch *application.Orchestrator
	of   *offices.Service
}

func (b triggerBudget) Blocked(ctx context.Context, org, office string) (bool, error) {
	m, err := b.of.Model(ctx, org)
	if err != nil {
		return true, err
	}
	names := map[string]bool{}
	for _, id := range append([]string{office}, m.Ancestors(office)...) {
		if o, ok := m.Office(id); ok {
			names[strings.ToLower(strings.TrimSpace(o.Name))] = true
		}
	}
	st, err := b.orch.Budget().Status(application.WithOrg(ctx, org))
	if err != nil {
		return true, err
	}
	for _, d := range st.Departments {
		if names[strings.ToLower(strings.TrimSpace(d.Department))] && d.Over && d.Mode == domain.CapModeStop {
			return true, nil
		}
	}
	return false, nil
}

// wireTriggers builds the event triggers: signed webhooks, ERP events and new files in a department's folder. The
// drive's version hook and the gateway's write hook feed it.
func wireTriggers(ctx context.Context, cfg config.Config, pg *postgres.Store, rec *application.Recorder, cw connWiring, orch *application.Orchestrator, agents inboxAgents,
	of *offices.Service, dr *drive.Service) *triggers.Service {
	if of == nil || cw.conns == nil {
		return nil
	}
	var st triggers.Store = triggers.NewMemStore()
	if pg != nil {
		st = pg.Triggers()
	}
	rq := triggerRequests{inboxRequests{orch: orch, agents: agents}}
	tcfg := triggers.Config{Store: st, Requests: rq, RequesterActive: officeStillBelongs(cfg.AuthEnabled, of), Team: rq, Directory: triggerDirectory{of: of, dr: dr}, Budget: triggerBudget{orch: orch, of: of},
		Sealer: cw.vault,
		Gate: func(ctx context.Context, org string) error {
			if cw.ctl == nil {
				return nil
			}
			s, err := cw.ctl.State(ctx, org)
			switch {
			case err != nil:
				return fmt.Errorf("controls unavailable")
			case s.KillSwitchLevel != "" && s.KillSwitchLevel != controls.LevelNone:
				return fmt.Errorf("kill switch")
			case s.Mode == controls.ModeReadOnly:
				return fmt.Errorf("read only")
			}
			return nil
		},
		ConnectionOK: func(ctx context.Context, org, id, office string) bool {
			c, err := cw.conns.Get(ctx, org, id)
			if err != nil || c.Source == nil || c.Source.Profile == "" {
				return false // only the company's own ERP/MCP connections push events
			}
			return c.OfficeID == "" || c.OfficeID == office
		},
		EventTypesOf: func(ctx context.Context, org, id string) []string {
			c, err := cw.conns.Get(ctx, org, id)
			if err != nil || c.Source == nil {
				return nil
			}
			p, ok := erpprofiles.Get(c.Source.Profile)
			if !ok {
				return nil
			}
			out := make([]string, 0, len(p.Events))
			for _, e := range p.Events {
				out = append(out, e.ID)
			}
			return out
		},
		Audit: func(ctx context.Context, org, actor, action, id string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "trigger", EntityID: id, Details: d})
		},
		Emit: func(ctx context.Context, org, typ string, payload map[string]any) {
			rec.Emit(application.WithOrg(ctx, org), application.Action{Type: typ, Entity: "trigger", Payload: payload, SkipAudit: true})
		}}
	// the first signature scheme ("v1=", event headers unsigned) keeps working, with the headers ignored, until this date
	tcfg.LegacyV1Until = time.Date(2027, 6, 30, 23, 59, 59, 0, time.UTC)
	svc := triggers.New(tcfg)
	// schedules: every instance runs the scheduler; the lease in the database lets one of them scan, and each occurrence is
	// claimed once anyway
	orgs := func(context.Context) []string { return []string{cfg.App.OrgID} }
	if pg != nil {
		orgs = func(c context.Context) []string {
			ids, _ := pg.ListOrgIDs(c)
			return append(ids, cfg.App.OrgID)
		}
	}
	host, _ := os.Hostname()
	go svc.RunScheduler(ctx, orgs, fmt.Sprintf("%s-%d", host, os.Getpid()), triggers.SchedulerTick)
	if cw.gw != nil {
		cw.gw.OnConnectionWrite = svc.NoteWrite
	}
	if dr != nil {
		dr.AddVersionHook(func(ctx context.Context, org string, f drive.File, v drive.Version) {
			origin := triggers.Origin{Kind: "human"}
			if v.Author.Kind == drive.PrincipalAgent {
				origin = triggers.Origin{Kind: "agent", AgentID: v.Author.ID}
			}
			// the hook runs inside the write: the trigger works on its own, never delaying or failing the save
			go svc.OnFile(context.WithoutCancel(ctx), org, f.Path, f.ID, v.Version, origin)
		})
	}
	return svc
}
