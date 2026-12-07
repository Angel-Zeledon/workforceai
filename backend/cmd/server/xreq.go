package main

import (
	"context"
	"log/slog"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/xreq"
)

// wireXreq installs "Pedir a otro departamento" (internal/xreq): the requests live in Postgres (migration 978) or, in
// the demo, in memory; the work runs through the orchestrator in the receiving department's office and its result goes
// to the requester's department folder. A timer moves the running requests along (delivers the finished ones) even when
// nobody looks at the screen; reading a request does the same, so a restart loses nothing.
func wireXreq(ctx context.Context, log *slog.Logger, pg *postgres.Store, store application.Store, orch *application.Orchestrator, deps *api.Deps) {
	var st xreq.Store = xreq.NewMemStore()
	if pg != nil {
		st = &xreq.PgStore{DB: pg}
	}
	svc := &xreq.Service{Store: st, Runner: &xreq.OrchRunner{Orch: orch, Store: store}, Filer: &xreq.DriveFiler{Drive: deps.Drive}}
	deps.Xreq = svc
	lister, ok := store.(application.OrgLister)
	if !ok {
		return
	}
	go func() {
		t := time.NewTicker(20 * time.Second)
		defer t.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-t.C:
				ids, err := lister.ListOrgIDs(ctx)
				if err != nil {
					continue
				}
				for _, id := range ids {
					if err := svc.Sync(ctx, id); err != nil {
						log.Warn("requests between departments: sync failed", "org", id, "err", err)
					}
				}
			}
		}
	}()
}
