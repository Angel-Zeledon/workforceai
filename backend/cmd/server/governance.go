package main

import (
	"context"
	"log/slog"
	"os"
	"strings"
	"time"

	"aiworkforce/backend/internal/agentchange"
	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/budgetcaps"
	"aiworkforce/backend/internal/chatread"
	"aiworkforce/backend/internal/compliance"
	"aiworkforce/backend/internal/desk"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/exceptional"
	"aiworkforce/backend/internal/finreport"
	"aiworkforce/backend/internal/governance"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/deptstart"
	"aiworkforce/backend/internal/legalhold"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/personquota"
	"aiworkforce/backend/internal/reconreview"
	"aiworkforce/backend/internal/webhooks"
)

// wireGovernance connects the company-level controls (docs/architecture/governance.md): API tokens, usage
// reports, department limits, the retention purge job and the webhook worker. Everything needs Postgres (RLS);
// without it the governance routes are not mounted. RETENTION_JOB=off disables the purge job (policies can be
// edited, previewed and run by hand, but nothing runs on its own).
func wireGovernance(ctx context.Context, log *slog.Logger, pg *postgres.Store, store application.Store, rec *application.Recorder,
	auditSvc *application.AuditService, orch *application.Orchestrator, sealer webhooks.Sealer, wh *webhooks.Service, officesSvc *offices.Service, deps *api.Deps) {
	wirePilots(ctx, log, pg, store, rec, officesSvc, func() application.OrgLister { l, _ := store.(application.OrgLister); return l }(), deps) // bounded pilots (migration 1242)
	if orch != nil && deps.DeptStart != nil {
		orch.SetPracticeClassifier(deptstart.Classifier(deps.DeptStart)) // the SERVER marks practice requests (application/practice.go)
	}
	if pg == nil {
		deps.PersonQuota = &personquota.Service{Store: personquota.NewMemStore()} // demo: quotas live in memory
		wireBudgetCaps(deps, orch, rec, budgetcaps.NewMemStore(), nil, nil)       // demo: modes and extras live in memory
		wireDesk(deps, orch, rec, desk.NewMemStore())                             // demo: the help desk lives in memory
		deps.AgentChange = &agentchange.Service{Store: agentchange.NewMemStore()} // demo: requests live in memory
		deps.FinMappings = &finreport.MemMappings{}                               // demo: column mappings and reconciliations under review live in memory
		deps.ReconReviews = &reconreview.Service{Store: reconreview.NewMemStore()}
		return
	}
	deps.FinMappings = &finreport.PgMappings{DB: pg}                              // column mapping per department and bank account (migration 1470)
	deps.ReconReviews = &reconreview.Service{Store: &reconreview.PgStore{DB: pg}} // reconciliations kept for a person to review (migration 1470)
	deps.AgentChange = &agentchange.Service{Store: &agentchange.PgStore{DB: pg}}  // change requests for an agent (migration 990)
	deps.PersonQuota = &personquota.Service{Store: &personquota.PgStore{DB: pg}}  // monthly quota per person (migration 930)
	wireDesk(deps, orch, rec, &desk.PgStore{DB: pg})                              // department help desk (migrations 975, 976)
	lister, _ := store.(application.OrgLister)
	gs := &governance.PgStore{DB: pg, Pool: pg.Pool()}

	wh.Store, wh.Sealer = &webhooks.PgStore{DB: pg}, sealer
	if lister != nil {
		wh.Start(ctx, lister)
	}

	purger := &governance.Purger{Store: gs, Orgs: lister, Log: log, Protected: map[string]bool{domain.DemoOrgID: true},
		Audit: func(c context.Context, org, action string, d map[string]any) {
			rec.Audit(application.WithOrg(c, org), domain.AuditLog{Actor: "system", Action: action, Entity: "org", EntityID: org, Details: d})
		}}
	if v := strings.ToLower(strings.TrimSpace(os.Getenv("RETENTION_JOB"))); v == "off" || v == "false" || v == "0" {
		log.Warn("RETENTION_JOB=off: retention policies are not applied automatically")
	} else if lister != nil {
		purger.Start(ctx, time.Hour)
	}

	// Legal holds (migration 880): every place that deletes asks them first.
	lh := &legalhold.PgStore{DB: pg}
	holds := &legalhold.Service{Store: lh, Expand: lh, Resolver: lh}
	purger.Holds = holds
	if orch != nil {
		orch.SetLegalHolds(holds)
	}
	if deps.Chats != nil {
		deps.Chats.Holds = holds
	}
	if deps.Memory != nil {
		deps.Memory.SetLegalHolds(holds)
	}
	if deps.Tracer != nil {
		deps.Tracer.Holds = holds
	}
	if officesSvc != nil {
		officesSvc.SetLegalHolds(holds)
	}
	if deps.Reorg != nil {
		deps.Reorg.SetLegalHolds(holds) // a department under a hold is not merged away
	}
	if deps.Branch != nil {
		deps.Branch.SetLegalHolds(holds) // nor closed
	}

	wireDocRetention(ctx, log, pg, rec, officesSvc, holds, lister, deps) // retention of documents by type (migration 1241)
	deps.Exceptional = &exceptional.Service{Store: &exceptional.PgStore{DB: pg}}
	// Reading the personal chats of the people: nobody but the owner unless the company recorded a legal basis for the
	// country of that person (migration 1301); every read is logged and audited.
	cr := &chatread.Service{Store: &chatread.PgStore{DB: pg}}
	cr.OnRead = func(c context.Context, org string, rs []chatread.Read) {
		for _, r := range rs {
			rec.Audit(application.WithOrg(c, org), domain.AuditLog{Actor: r.ReaderID, Action: "chat_read.read", Entity: "person", EntityID: r.OwnerID,
				Details: map[string]any{"via": r.Via, "legal_basis": r.Basis, "shown_to_employee": r.Notify}})
		}
	}
	deps.ChatRead = cr
	g := &api.GovernanceDeps{Tokens: &governance.TokenService{Store: gs}, Admin: gs, Reports: gs, Retention: gs, Purger: purger, Webhooks: wh,
		Holds: holds, Delegates: lh, Compliance: &compliance.Service{Source: &compliance.PgSource{DB: pg}, Expand: lh, ChatPolicy: cr}}
	if auditSvc != nil { // avoid a non-nil interface holding a nil pointer
		g.Audit = auditSvc
	}
	var dir governance.Directory // the real departments (offices); without them the console keeps the old tag
	if officesSvc != nil {
		dir = governance.OfficeDirectory{Svc: officesSvc}
		g.Directory = dir
	}
	if orch != nil { // department monthly limits are enforced by the budget guard (budget_dept.go)
		b := orch.Budget()
		b.DepartmentLimitsFor = func(c context.Context, org string) map[string]float64 {
			m, err := gs.DepartmentLimits(c, org)
			if err != nil {
				return nil
			}
			if dir == nil {
				return m
			}
			ds, err := dir.Departments(c, org) // limits are stored by office id; the guard speaks in office names
			if err != nil {
				return nil
			}
			out := map[string]float64{}
			for _, d := range ds {
				if v := m[d.ID]; v > 0 {
					out[d.Key()] = v
				}
			}
			return out
		}
		if dir != nil {
			b.DepartmentOf = func(c context.Context, org string, a domain.Agent) string {
				tag := ""
				if a.Department != nil {
					tag = *a.Department
				}
				if d, ok := dir.DepartmentOf(c, org, a.ID, tag); ok {
					return d.Key()
				}
				return ""
			}
			b.DepartmentAudience = func(c context.Context, org, name string) []string {
				ds, err := dir.Departments(c, org)
				if err != nil {
					return nil
				}
				for _, d := range ds {
					if d.Key() == name {
						return dir.Notified(c, org, d.ID)
					}
				}
				return nil
			}
		}
		g.OnLimitChange = b.Wake
	}
	if deps.Branch != nil { // a limit keeps the allocation of the tree: a department never gets more than the one above it allows
		g.LimitGuard = deps.Branch.CheckLimit
		g.AfterLimit = deps.Branch.Rebalance
		deps.Branch.SetOnLimitChange(g.OnLimitChange)
	}
	wireBudgetCaps(deps, orch, rec, &budgetcaps.PgStore{DB: pg}, dir, g) // mode and period of the caps (migrations 1060, 1061)
	deps.Governance = g
}

// wireBudgetCaps gives the budget the mode, the period and the approved extras of its department and agent caps and
// mounts the requests for an extra amount. dir (optional) maps department names to office ids; g (optional) is the
// console, whose spend then counts from the start of the budget period.
func wireBudgetCaps(deps *api.Deps, orch *application.Orchestrator, rec *application.Recorder, st budgetcaps.Store, dir governance.Directory, g *api.GovernanceDeps) {
	svc := &budgetcaps.Service{Store: st}
	if rec != nil {
		svc.Audit = func(ctx context.Context, org, action, entity, id string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: application.ActorFrom(ctx, "system"), Action: action, Entity: entity, EntityID: id, Details: d})
		}
	}
	if dir != nil {
		svc.Dept = func(ctx context.Context, org, name string) string {
			ds, err := dir.Departments(ctx, org)
			if err != nil {
				return ""
			}
			for _, d := range ds {
				if d.Key() == name || d.Name == name || d.ID == name {
					return d.ID
				}
			}
			return ""
		}
		svc.OfficeOfAgent = func(ctx context.Context, org, agentID string) string {
			if d, ok := dir.DepartmentOf(ctx, org, agentID, ""); ok {
				return d.ID
			}
			return ""
		}
	}
	if orch != nil && orch.Budget() != nil {
		b := orch.Budget()
		b.Caps = svc
		svc.OnChange = b.Wake
	}
	if g != nil {
		g.PeriodStart = func(ctx context.Context, org string) time.Time { return svc.Period(ctx, org).Start(time.Now()) }
	}
	deps.BudgetCaps = svc
}
