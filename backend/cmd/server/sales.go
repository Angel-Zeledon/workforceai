package main

import (
	"context"
	"log/slog"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/cases"
	"aiworkforce/backend/internal/consumer"
	"aiworkforce/backend/internal/crmsync"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/kb"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/pricelist"
	"aiworkforce/backend/internal/push"
	"aiworkforce/backend/internal/salesops"
	"aiworkforce/backend/internal/sdoc"
	"aiworkforce/backend/internal/triggers"
)

// wireSales installs Sales and Customer Service (ventas-y-servicio.md, C2 to C19): price lists, CRM proposed changes,
// cases with SLA calendars, the knowledge base built from tickets, PROFECO complaints, renewals and forecast. They share
// one document table (migration 1510, forced RLS) in Postgres or memory in the demo. The price list also guards the
// policy: a quote with an expired, unknown or below-floor price is denied before it leaves.
func wireSales(ctx context.Context, log *slog.Logger, pg *postgres.Store, rec *application.Recorder, deps *api.Deps, policySvc *application.PolicyService,
	offs *offices.Service, pushSvc *push.Service, orgs func(context.Context) []string) {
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
	// the people who must know (a clock about to breach, a breach, a handover to a person): the leaders of the
	// department and the owner of the case, by push
	cs.Notify = func(c context.Context, org, office, kind string, k cases.Case) {
		if pushSvc == nil || offs == nil {
			return
		}
		to := []string{}
		if k.OwnerID != "" {
			to = append(to, k.OwnerID)
		}
		if m, err := offs.Model(c, org); err == nil {
			if o, ok := m.Office(office); ok {
				for _, l := range o.Leads {
					to = append(to, l)
				}
			}
		}
		title := "Caso " + k.Number + ": el tiempo de respuesta está por vencer o venció"
		if kind == "handoff" {
			title = "Caso " + k.Number + ": el cliente pidió hablar con una persona"
		}
		pushSvc.NotifyUsers(c, org, push.Message{Type: "case." + kind, Title: title, URL: "/departamento?tab=casos&case=" + k.ID}, to)
	}
	deps.Sales = &api.SalesHub{
		Prices: prices,
		CRM:    &crmsync.Service{Store: st, Audit: audit},
		Cases:  cs,
		KB:     &kb.Service{Store: st, Audit: audit},
		Complaints: &consumer.Service{Store: st, Audit: audit, Cal: func(ctx context.Context, org, office string) cases.Calendar {
			return cs.CalendarOf(ctx, org, office, "")
		}},
		Ops:       &salesops.Service{Store: st},
		Templates: deps.DocTemplates, // the quote and the forecast leave in the department's «Mi plantilla» when one is mapped
	}
	startSLASweep(ctx, log, cs, orgs)
	if policySvc != nil {
		policySvc.SalesGuard = func(ctx context.Context, org, office string, in application.PolicyInput) (bool, string, string) {
			if office == "" {
				office = "general"
			}
			return prices.Guard(ctx, org, office, in.Args)
		}
	}
}

// slaSweepCron is the schedule of the SLA alert sweep: every 10 minutes, read with the same cron parser and scheduler
// tick as the schedules of internal/triggers. Each instance may run it: a warning or breach is flagged on the case once,
// so a second instance finds nothing new to tell.
const slaSweepCron = "*/10 * * * *"

func startSLASweep(ctx context.Context, log *slog.Logger, cs *cases.Service, orgs func(context.Context) []string) {
	cron, err := triggers.ParseCron(slaSweepCron)
	if err != nil || orgs == nil {
		return
	}
	go func() {
		last := time.Now()
		tk := time.NewTicker(triggers.SchedulerTick)
		defer tk.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case now := <-tk.C:
				if len(cron.Between(time.UTC, last, now, 1)) == 0 {
					continue
				}
				last = now
				for _, org := range orgs(ctx) {
					if _, err := cs.SweepAll(ctx, org); err != nil && log != nil {
						log.Warn("sales: the SLA sweep failed for one department", "err", err)
					}
				}
			}
		}
	}()
}
