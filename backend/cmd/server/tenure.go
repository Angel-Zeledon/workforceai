package main

import (
	"context"
	"log/slog"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/controls"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/tenure"
)

// wireTenure builds the temporary helpers (end date, notice, stop at the end) and the origin of catalog copies.
// An ended helper is paused gracefully with the agent switch of the controls: it takes no new work and finishes what
// it has. Extending lifts only that pause (the one written with tenure.PauseMarker), never one a person set.
func wireTenure(cfg config.Config, log *slog.Logger, pg *postgres.Store, store application.Store, rec *application.Recorder,
	ctl *controls.Service) *tenure.Service {
	var st tenure.Store = tenure.NewMemStore()
	if pg != nil {
		st = &postgres.TenureStore{S: pg}
	}
	c := tenure.Config{Store: st, OrgID: cfg.App.OrgID,
		Busy: func(ctx context.Context, org, agentID string) []tenure.Work {
			tasks, err := store.ListTasks(application.WithOrg(ctx, org), org, agentID, "")
			if err != nil {
				return nil
			}
			var out []tenure.Work
			for _, t := range tasks {
				if t.Status == domain.TaskDone || t.Status == domain.TaskFailed || len(out) >= 20 {
					continue
				}
				out = append(out, tenure.Work{ID: t.ID, Title: t.Title})
			}
			return out
		},
		Audit: func(ctx context.Context, org, actor, action, id string, d map[string]any) {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "agent", EntityID: id, Details: d})
		}}
	if ctl != nil {
		c.Pause = func(ctx context.Context, org, agentID, reason, actor string) error {
			_, err := ctl.PauseAgent(ctx, org, agentID, controls.DrainGraceful, reason, actor)
			return err
		}
		c.Resume = func(ctx context.Context, org, agentID, actor string) error {
			cur, err := ctl.Agent(ctx, org, agentID)
			if err != nil {
				return err
			}
			if cur.Control == controls.AgentPaused && cur.PausedBy != tenure.PauseMarker {
				return nil // a person paused it: extending the stay does not undo that
			}
			_, err = ctl.ResumeAgent(ctx, org, agentID, actor)
			return err
		}
	}
	log.Info("temporary helpers ready")
	return tenure.New(c)
}

// tenureLoop ends the helpers whose last day is over and sends the notices, organization by organization. The status
// people see is computed from the clock on every read, so this loop only has to be punctual about stopping the work.
func tenureLoop(ctx context.Context, log *slog.Logger, svc *tenure.Service, store application.Store) {
	tick := time.NewTicker(time.Minute)
	defer tick.Stop()
	for {
		orgs := []string{domain.DemoOrgID}
		if l, ok := store.(application.OrgLister); ok {
			if ids, err := l.ListOrgIDs(ctx); err == nil {
				orgs = application.WithDefaultOrg(ids, domain.DemoOrgID)
			}
		}
		for _, org := range orgs {
			if r, err := svc.Sweep(application.WithOrg(ctx, org), org); err != nil {
				log.Warn("temporary helpers sweep", "org", org, "err", err)
			} else if r.Ended+r.Notified > 0 {
				log.Info("temporary helpers", "org", org, "ended", r.Ended, "notified", r.Notified)
			}
		}
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
		}
	}
}
