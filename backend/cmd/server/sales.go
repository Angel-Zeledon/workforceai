package main

import (
	"context"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/cases"
	"aiworkforce/backend/internal/consumer"
	"aiworkforce/backend/internal/crmsync"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/kb"
	"aiworkforce/backend/internal/pricelist"
	"aiworkforce/backend/internal/salesops"
	"aiworkforce/backend/internal/sdoc"
)

// wireSales installs Sales and Customer Service (ventas-y-servicio.md, C2 to C19): price lists, CRM proposed changes,
// cases with SLA calendars, the knowledge base built from tickets, PROFECO complaints, renewals and forecast. They share
// one document table (migration 1510, forced RLS) in Postgres or memory in the demo. The price list also guards the
// policy: a quote with an expired, unknown or below-floor price is denied before it leaves.
func wireSales(pg *postgres.Store, rec *application.Recorder, deps *api.Deps, policySvc *application.PolicyService) {
	var st sdoc.Store = sdoc.NewMemStore()
	if pg != nil {
		st = &sdoc.PgStore{DB: pg}
	}
	audit := func(ctx context.Context, org, actor, action, id string, d map[string]any) {
		if rec != nil {
			rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "sales", EntityID: id, Details: d})
		}
	}
	prices := &pricelist.Service{Store: st, Audit: audit}
	cs := &cases.Service{Store: st, Audit: audit}
	deps.Sales = &api.SalesHub{
		Prices:     prices,
		CRM:        &crmsync.Service{Store: st, Audit: audit},
		Cases:      cs,
		KB:         &kb.Service{Store: st, Audit: audit},
		Complaints: &consumer.Service{Store: st, Audit: audit, Cal: func(ctx context.Context, org, office string) cases.Calendar { return cs.CalendarOf(ctx, org, office, "") }},
		Ops:        &salesops.Service{Store: st},
	}
	if policySvc != nil {
		policySvc.SalesGuard = func(ctx context.Context, org, office string, in application.PolicyInput) (bool, string, string) {
			if office == "" {
				office = "general"
			}
			return prices.Guard(ctx, org, office, in.Args)
		}
	}
}
