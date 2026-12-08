package main

import (
	"context"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/desk"
	"aiworkforce/backend/internal/domain"
)

// wireDesk connects the department help desk, «Ventanilla» (internal/desk): the questions live in store (Postgres, or
// memory in the demo), the documents come from the drive and the agent answers through the orchestrator (the same kill
// switch, pause and budget as any chat reply). Without the drive or the orchestrator the routes stay off.
func wireDesk(deps *api.Deps, orch *application.Orchestrator, rec *application.Recorder, store desk.Store) {
	if deps.Drive == nil || orch == nil || rec == nil {
		return
	}
	lib := api.NewDeskLibrary(deps.Drive)
	deps.Desk = &desk.Service{Store: store, Library: lib, Answerer: api.NewDeskAnswerer(orch),
		Audit: func(ctx context.Context, org, actor, action, entity, id string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: entity, EntityID: id, Details: d})
		},
		Notify: func(ctx context.Context, org string, q desk.Question) {
			// the asker's own live event: only them receive it, and it carries no text (the screen reads its list)
			rec.Emit(application.WithOrg(ctx, org), application.Action{Type: "desk.answered", Entity: "desk_question", EntityID: q.ID, SkipAudit: true,
				Audience: []string{q.AskerID}, Payload: map[string]any{"question_id": q.ID}})
		}}
	deps.DeskLibrary = lib
}
