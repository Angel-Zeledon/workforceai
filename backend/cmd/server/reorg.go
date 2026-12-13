package main

import (
	"context"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/governance"
	"aiworkforce/backend/internal/houserules"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/orgchart"
	"aiworkforce/backend/internal/positions"
	"aiworkforce/backend/internal/reorg"
)

// wireReorg builds the reorganisations (internal/reorg): moving an agent to another department and merging
// departments. Optional: nil when the pieces it needs do not exist.
func wireReorg(pg *postgres.Store, off *offices.Service, chart *orgchart.Service, pos *positions.Service, drv *drive.Service,
	rules *houserules.Service, orch *application.Orchestrator, rec *application.Recorder, orgID string) *reorg.Service {
	if off == nil || chart == nil || pos == nil {
		return nil
	}
	cfg := reorg.Config{Offices: off, Chart: reorgChart{chart}, Positions: pos, OrgID: orgID,
		Audit: func(ctx context.Context, org, actor, action, id string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "office", EntityID: id, Details: d})
		}}
	if drv != nil {
		cfg.Drive = drv
	}
	if rules != nil {
		cfg.Rules = rules
	}
	if orch != nil {
		cfg.Tasks = reorgTasks{orch}
	}
	if pg != nil {
		cfg.Relocator = &postgres.ReorgStore{S: pg}
		cfg.Budgets = &governance.PgStore{DB: pg, Pool: pg.Pool()}
	}
	return reorg.New(cfg)
}

type reorgTasks struct{ orch *application.Orchestrator }

func (t reorgTasks) PendingFor(ctx context.Context, org, agentID, office string) (int, error) {
	return t.orch.CountOfficeTasks(ctx, org, agentID, office)
}

func (t reorgTasks) Block(ctx context.Context, org, agentID, office string) (int, error) {
	return t.orch.BlockOfficeTasks(ctx, org, agentID, office)
}

// reorgChart is the org chart as the reorganisations use it.
type reorgChart struct{ svc *orgchart.Service }

func (c reorgChart) AssignAgent(ctx context.Context, agentID, dept string) error {
	return c.svc.AssignAgent(ctx, agentID, dept)
}

func (c reorgChart) org(ctx context.Context) string {
	return application.OrgFrom(ctx, c.svc.DefaultOrg)
}

func (c reorgChart) MovePlacements(ctx context.Context, from, to string) (int, error) {
	ps, err := c.svc.Store.ListPlacements(ctx, c.org(ctx))
	if err != nil {
		return 0, err
	}
	n := 0
	for _, p := range ps {
		if p.DepartmentID != from {
			continue
		}
		p.DepartmentID = to
		if err := c.svc.Store.PutPlacement(ctx, c.org(ctx), p); err != nil {
			return n, err
		}
		n++
	}
	return n, nil
}

func (c reorgChart) CountPlacements(ctx context.Context, dept string) (int, error) {
	ps, err := c.svc.Store.ListPlacements(ctx, c.org(ctx))
	n := 0
	for _, p := range ps {
		if p.DepartmentID == dept {
			n++
		}
	}
	return n, err
}

func (c reorgChart) SubDepartments(ctx context.Context, dept string) (int, error) {
	ds, err := c.svc.Store.ListDepartments(ctx, c.org(ctx))
	n := 0
	for _, d := range ds {
		if d.ParentID == dept {
			n++
		}
	}
	return n, err
}

func (c reorgChart) DeleteDepartment(ctx context.Context, dept string) error {
	return c.svc.DeleteDepartment(ctx, dept)
}

// Reparent and CloseMerged make the chart a reorg.TreeChart: a department with sub-departments can be merged (they go
// under the destination) and the merged one is closed, not deleted (it can be restored for a period).
func (c reorgChart) Reparent(ctx context.Context, dept, newParent string) error {
	_, err := c.svc.MoveDepartment(ctx, dept, newParent)
	return err
}

func (c reorgChart) CloseMerged(ctx context.Context, dept, into string) error {
	_, err := c.svc.ArchiveBranch(ctx, dept, orgchart.ReasonMerged, into)
	return err
}
