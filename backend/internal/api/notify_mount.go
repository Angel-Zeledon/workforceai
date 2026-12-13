package api

import (
	"context"
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/notify"
)

// Approvals from outside the app, notification channels, the free-plan cap and
// the daily goal (docs/architecture/approvals-notify.md).
//
//	GET  /notify/a?t=...           public  confirmation page of a signed link (changes nothing)
//	POST /notify/a                 public  confirms and decides (single-use token)
//	GET  /notify/settings          approvals:decide
//	PUT  /notify/settings          approvals:decide
//	POST /notify/test              approvals:decide
//	GET  /notify/outbox/dead       approvals:decide  messages that ran out of attempts
//	POST /notify/outbox/dead/{id}/retry  approvals:decide  back to pending, attempts reset (audited)
//	GET  /plan/usage               metrics:read    spent / estimated / cap of the plan
//	GET  /plan                     metrics:read    plan, limits, what is used and the catalog (plan.go)
//	PUT  /plan                     billing:manage  change the plan (PLAN_SELF_SERVE only)
//	GET  /plans                    public          the catalog: prices and limits
//	POST /plan/subscribe, /plan/confirm, /plan/cancel, /billing/onvo/webhook: ONVO Pay (billing.go)
//	GET  /rewards/daily-goal       shop:read
func (s *server) mountNotifyPublic(r chi.Router) {
	if s.Notify == nil {
		return
	}
	r.Handle("/notify/a", s.Notify.Landing())
	r.Get("/plans", s.listPlans)
}

func (s *server) notifyAPI() notify.API {
	return notify.API{
		Svc:      s.Notify,
		Org:      s.org,
		Actor:    s.actor,
		Fail:     s.fail,
		Write:    writeJSON,
		URLParam: func(r *http.Request, name string) string { return chi.URLParam(r, name) },
		Audit: func(r *http.Request, action, entity, id string, details map[string]any) {
			if s.Rec == nil {
				return
			}
			s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: action, Entity: entity, EntityID: id, Details: details})
		},
		Usage: func(ctx context.Context, org string) (float64, float64, float64, error) {
			st, err := s.Orch.Budget().Status(ctx)
			if err != nil {
				return 0, 0, 0, err
			}
			return s.Cfg.BudgetUSD, st.Org.UsedUSD, st.Org.ReservedUSD, nil
		},
	}
}

func (s *server) mountNotify(r chi.Router) {
	if s.Notify != nil {
		a := s.notifyAPI()
		decide := s.can(auth.PermApprovalsDecide)
		r.With(decide).Get("/notify/settings", a.GetSettings)
		r.With(decide).Put("/notify/settings", a.PutSettings)
		r.With(decide).Post("/notify/test", a.Test)
		r.With(decide).Get("/notify/outbox/dead", a.DeadLetters)
		r.With(decide).Post("/notify/outbox/dead/{id}/retry", a.RetryDeadLetter)
		if s.Notify.Plans != nil {
			r.With(s.can(auth.PermMetricsRead)).Get("/plan/usage", a.PlanUsage)
			r.With(s.can(auth.PermMetricsRead)).Get("/plan", s.getOrgPlan)
			r.With(s.can(auth.PermBillingManage)).Put("/plan", s.putOrgPlan)
			if s.Contracts != nil {
				r.With(s.can(auth.PermContractRead)).Get("/contract", s.getContract)
			}
			if s.Billing != nil {
				r.With(s.can(auth.PermBillingManage)).Post("/plan/subscribe", s.planSubscribe)
				r.With(s.can(auth.PermBillingManage)).Post("/plan/confirm", s.planConfirm)
				r.With(s.can(auth.PermBillingManage)).Post("/plan/cancel", s.planCancel)
			}
		}
	}
	if s.Rewards != nil {
		r.With(s.can(auth.PermShopRead)).Get("/rewards/daily-goal", s.Rewards.DailyGoalHandler(s.org, writeJSON, s.fail))
	}
}
