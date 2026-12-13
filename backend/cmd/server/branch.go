package main

import (
	"context"
	"log/slog"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/branch"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/governance"
	"aiworkforce/backend/internal/houserules"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/orgchart"
	"aiworkforce/backend/internal/trust"
)

// wireBranch builds the branch operations of the department tree (internal/branch): the preview and the confirmed move,
// closing and restoring a branch, the autonomy ceilings of a branch and the split of a budget. Optional: nil when the
// offices or the org chart do not exist. Without Postgres the ceilings and shares live in memory.
func wireBranch(pg *postgres.Store, off *offices.Service, chart *orgchart.Service, store application.Store, trustSvc *trust.Service,
	orgCfg *application.OrgConfig, rules *houserules.Service, rec *application.Recorder, orgID string) *branch.Service {
	if off == nil || chart == nil {
		return nil
	}
	cfg := branch.Config{Offices: off, Chart: chart, Store: branch.NewMemStore(), OrgID: orgID,
		Agents: branchAgents{positionAgents{store: store, trust: trustSvc, orgCfg: orgCfg}},
		Work:   branchWork{store: store, off: off},
		Placements: func(ctx context.Context, org string) (map[string]int, error) {
			ps, err := chart.Store.ListPlacements(ctx, org)
			out := map[string]int{}
			for _, p := range ps {
				out[p.DepartmentID]++
			}
			return out, err
		},
		Audit: func(ctx context.Context, org, actor, action, id string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "office", EntityID: id, Details: d})
		}}
	if pg != nil {
		cfg.Store = &postgres.BranchStore{S: pg}
		cfg.Limits = &governance.PgStore{DB: pg, Pool: pg.Pool()}
	}
	if rules != nil {
		cfg.Rules = func(ctx context.Context, org, office string) string {
			v, err := rules.Get(ctx, org, offices.Viewer{Admin: true}, houserules.ScopeOffice, office)
			if err != nil {
				return ""
			}
			return v.Body
		}
	}
	return branch.New(cfg)
}

// branchAgents lists the agents and lowers a level through the trust ladder.
type branchAgents struct{ positionAgents }

func (b branchAgents) ListAgents(ctx context.Context, org string) ([]domain.Agent, error) {
	return b.store.ListAgents(ctx, org)
}

// branchWork counts the approvals that wait, by the office they belong to (the office of their task, else of their agent).
type branchWork struct {
	store application.Store
	off   *offices.Service
}

func (w branchWork) PendingApprovals(ctx context.Context, org string) (map[string]int, error) {
	m, err := w.off.Model(ctx, org)
	if err != nil {
		return nil, err
	}
	tasks, err := w.store.ListTasks(ctx, org, "", "")
	if err != nil {
		return nil, err
	}
	taskOffice := map[string]string{}
	for _, t := range tasks {
		taskOffice[t.ID] = t.OfficeID
	}
	aps, err := w.store.ListApprovals(ctx, org, string(domain.ApprovalPending))
	if err != nil {
		return nil, err
	}
	out := map[string]int{}
	for _, ap := range aps {
		o := taskOffice[ap.TaskID]
		if _, ok := m.Office(o); !ok || o == "" {
			o = m.Agent(ap.AgentID).OfficeID
		}
		out[o]++
	}
	return out, nil
}

// startBranchJanitor closes for good, once an hour, the closed branches past their recovery period (never one under a legal
// hold; nothing is physically deleted) in EVERY organization. It runs until ctx ends.
func startBranchJanitor(ctx context.Context, log *slog.Logger, br *branch.Service, orgs application.OrgLister) {
	if br == nil {
		return
	}
	go func() {
		t := time.NewTicker(time.Hour)
		defer t.Stop()
		for {
			var ids []string // the default organization is always swept (it has no memberships, so it is never listed)
			if orgs != nil {
				var err error
				if ids, err = orgs.ListOrgIDs(ctx); err != nil {
					log.Warn("branch janitor: list organizations", "err", err)
				}
			}
			if rep := br.SweepAll(ctx, ids); rep.Purged+rep.Held+rep.Errors > 0 {
				log.Info("branch janitor", "closed_for_good", rep.Purged, "held", rep.Held, "errors", rep.Errors)
			}
			select {
			case <-ctx.Done():
				return
			case <-t.C:
			}
		}
	}()
}
