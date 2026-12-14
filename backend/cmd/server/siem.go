package main

import (
	"context"
	"log/slog"
	"os"
	"strings"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/siem"
	"aiworkforce/backend/internal/vault"
)

// wireSIEM builds the export of the audit trail to the security systems of each company (internal/siem, migration 1360) and starts
// the streamer. SIEM_STREAM=off keeps the screens and the stored cursors but sends nothing (a maintenance window, a standby
// instance). Without Postgres the destinations live in memory: the demo. The credentials of a destination need the vault.
func wireSIEM(ctx context.Context, log *slog.Logger, pg *postgres.Store, store application.Store, rec *application.Recorder,
	locker application.Locker, v *vault.Vault, deps *api.Deps) {
	src, ok := store.(siem.Source)
	if !ok {
		return
	}
	var st siem.Store = siem.NewMemStore()
	if pg != nil {
		st = &siem.PgStore{DB: pg}
	}
	host, _ := os.Hostname()
	svc := &siem.Service{Store: st, Source: src, Net: &siem.Net{Host: host}, Log: log,
		Lock: locker.Lock,
		Audit: func(c context.Context, org, actor, action, entity, id string, d map[string]any) {
			rec.Audit(application.WithOrg(c, org), domain.AuditLog{Actor: actor, Action: action, Entity: entity, EntityID: id, Details: d})
		}}
	if v != nil {
		svc.Sealer = v
	}
	deps.SIEM = svc
	if off := strings.ToLower(strings.TrimSpace(os.Getenv("SIEM_STREAM"))); off == "off" || off == "false" || off == "0" {
		log.Warn("SIEM_STREAM=off: the audit trail is not being sent to the companies' security systems")
		return
	}
	if lister := orgLister(store); lister != nil {
		go svc.Run(ctx, lister)
	}
}
