package main

import (
	"context"
	"log/slog"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/employeetest"
	"aiworkforce/backend/internal/infrastructure/postgres"
)

// wireEmployeeTests builds "Prueba de empleado": the owner's cases for an agent, run as rehearsal requests (nothing
// external executes) and graded through the runtime under the orchestrator's budget guard. Without the rehearsal
// service the feature is off (a test that could act for real is never offered).
func wireEmployeeTests(ctx context.Context, cfg config.Config, log *slog.Logger, pg *postgres.Store, store application.Store, rt employeetest.Runtime,
	orch *application.Orchestrator, rec *application.Recorder, queries *application.Queries, rehearsal *application.RehearsalService,
	orgCfg *application.OrgConfig) *employeetest.Service {
	if rehearsal == nil {
		return nil
	}
	var st employeetest.Store = employeetest.NewMemStore()
	if pg != nil {
		st = &postgres.EmployeeTestStore{S: pg}
	}
	c := employeetest.Config{Store: st, Orch: orch, Rehearsal: rehearsal, Runtime: rt, Budget: orch, OrgID: cfg.App.OrgID, Base: ctx,
		Detail: func(ctx context.Context, id string) (domain.Request, []domain.Task, error) {
			d, err := queries.RequestDetail(ctx, id)
			return d.Request, d.Tasks, err
		},
		Agent: func(ctx context.Context, org, id string) (domain.Agent, error) {
			return store.GetAgent(application.WithOrg(ctx, org), org, id)
		},
		// An approved or rejected outcome of the agent's own past work can become a case with one click.
		Approval: func(ctx context.Context, org, id string) (employeetest.ApprovalInfo, error) {
			ap, err := store.GetApproval(application.WithOrg(ctx, org), org, id)
			if err != nil {
				return employeetest.ApprovalInfo{}, err
			}
			info := employeetest.ApprovalInfo{AgentID: ap.AgentID, Status: ap.Status, Note: ap.Note, Title: ap.Title, Details: ap.Details, CreatedAt: ap.CreatedAt, ResolvedAt: ap.ResolvedAt}
			if t, err := store.GetTask(application.WithOrg(ctx, org), org, ap.TaskID); err == nil {
				if rq, err := store.GetRequest(application.WithOrg(ctx, org), org, t.RequestID); err == nil {
					info.Prompt = rq.Text
				}
			}
			return info, nil
		},
		Audit: func(ctx context.Context, org, actor, action, id string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "agent", EntityID: id, Details: d})
		}}
	if orgCfg != nil {
		c.Locale = func(ctx context.Context) string { return orgCfg.Locale(ctx, "") }
	}
	log.Info("employee tests ready")
	return employeetest.New(c)
}
