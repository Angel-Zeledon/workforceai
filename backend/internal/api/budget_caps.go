package api

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/budgetcaps"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/needsyou"
	"aiworkforce/backend/internal/offices"
)

// Mode and period of the spending caps (internal/budgetcaps; owner decision 2026-12-07: at 100 % the service is not
// cut by default). The direction chooses the budget period and any mode; a leader may only make the cap of their
// department (or of an agent of it) stricter; the people who may answer a request for an extra amount are the leader
// of the department, and the direction. Requests reach them in «Te necesitan».
//
//	GET  /budget/caps                      period, the mode of each cap that has one and what the viewer may change
//	PUT  /budget/caps/period               direction: {kind: monthly|fiscal_year, start_month}
//	PUT  /budget/caps/mode                 {scope: department|agent, id, mode: warn|approve|stop}
//	GET  /budget/overages                  the requests for an extra amount the viewer may answer
//	POST /budget/overages/{id}/approve     {extra_usd}: raises that cap for the period it was asked in, only
//	POST /budget/overages/{id}/deny

func (s *server) mountBudgetCaps(r chi.Router) {
	if s.BudgetCaps == nil {
		return
	}
	read := s.can(auth.PermActivityRead) // every role holds it; each handler checks who may do what
	r.With(read).Get("/budget/caps", s.capsGet)
	r.With(read).Put("/budget/caps/period", s.capsSetPeriod)
	r.With(read).Put("/budget/caps/mode", s.capsSetMode)
	r.With(read).Put("/budget/caps/alerts", s.capsSetAlerts)
	r.With(read).Get("/budget/overages", s.capsOverages)
	r.With(read).Post("/budget/overages/{id}/approve", s.capsDecide(true))
	r.With(read).Post("/budget/overages/{id}/deny", s.capsDecide(false))
}

func (s *server) capsFail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, budgetcaps.ErrInvalid):
		codeErr(w, http.StatusBadRequest, "invalid", err.Error())
	case errors.Is(err, budgetcaps.ErrNotFound):
		codeErr(w, http.StatusNotFound, "not_found", "not found")
	default:
		s.fail(w, err)
	}
}

func (s *server) capsGet(w http.ResponseWriter, r *http.Request) {
	org := s.org(r)
	sn := s.BudgetCaps.Snapshot(r.Context(), org)
	now := time.Now()
	modes := map[string]domain.CapMode{}
	for k, v := range sn.Modes {
		modes[k] = v
	}
	var leads []string
	if m := s.quotaModel(r); m != nil {
		v := s.viewer(r)
		for _, o := range m.Offices() {
			if m.CanManage(v, o.ID) {
				leads = append(leads, o.ID)
			}
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"period": map[string]any{"kind": sn.Period.Kind, "start_month": sn.Period.StartMonth, "start": sn.Period.Start(now), "end": sn.Period.End(now)},
		"modes":  modes, "default_mode": domain.DefaultCapMode, "alerts": sn.Alerts, "default_alerts": domain.DefaultAlertPcts,
		"can_edit_period": s.viewer(r).Admin, "can_edit_all": s.viewer(r).Admin, "managed_offices": leads,
	})
}

func (s *server) capsSetPeriod(w http.ResponseWriter, r *http.Request) {
	if !s.viewer(r).Admin {
		codeErr(w, http.StatusForbidden, "forbidden", "forbidden")
		return
	}
	var body domain.BudgetPeriod
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	if err := s.BudgetCaps.SetPeriod(r.Context(), s.org(r), body, application.ActorFrom(r.Context(), "user")); err != nil {
		s.capsFail(w, err)
		return
	}
	s.capsGet(w, r)
}

// capOffice is the office that owns a cap ("" = the direction only).
func (s *server) capOffice(m *offices.Model, scope domain.BudgetScope, id string) string {
	if m == nil {
		return ""
	}
	switch scope {
	case domain.ScopeDepartment:
		if _, ok := m.Office(id); ok {
			return id
		}
	case domain.ScopeAgent:
		return m.Agent(id).OfficeID
	}
	return ""
}

func (s *server) capsSetMode(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Scope domain.BudgetScope `json:"scope"`
		ID    string             `json:"id"`
		Mode  domain.CapMode     `json:"mode"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	if !body.Mode.Valid() || (body.Scope != domain.ScopeDepartment && body.Scope != domain.ScopeAgent) || body.ID == "" {
		codeErr(w, http.StatusBadRequest, "invalid", "invalid")
		return
	}
	ctx, org := r.Context(), s.org(r)
	if v := s.viewer(r); !v.Admin {
		m := s.quotaModel(r)
		office := s.capOffice(m, body.Scope, body.ID)
		if office == "" || m == nil || !m.CanManage(v, office) {
			codeErr(w, http.StatusNotFound, "not_found", "not found") // private departments answer 404 to outsiders
			return
		}
		if body.Mode.Strictness() < s.BudgetCaps.ModeOf(ctx, org, body.Scope, body.ID).Strictness() {
			codeErr(w, http.StatusForbidden, "forbidden", "a leader can only make a cap stricter") // down only, never looser
			return
		}
	}
	if err := s.BudgetCaps.SetMode(ctx, org, body.Scope, body.ID, body.Mode, application.ActorFrom(ctx, "user")); err != nil {
		s.capsFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"scope": body.Scope, "id": body.ID, "mode": body.Mode})
}

// capsSetAlerts sets the alert thresholds of a cap: {scope: department|agent, id, pcts: [50, 80, 100]}; an empty list
// goes back to the default notice. The direction may set any cap; a leader the caps of their department (and of its
// agents), like the mode.
func (s *server) capsSetAlerts(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Scope domain.BudgetScope `json:"scope"`
		ID    string             `json:"id"`
		Pcts  []int              `json:"pcts"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	if (body.Scope != domain.ScopeDepartment && body.Scope != domain.ScopeAgent) || body.ID == "" {
		codeErr(w, http.StatusBadRequest, "invalid", "invalid")
		return
	}
	ctx, org := r.Context(), s.org(r)
	if v := s.viewer(r); !v.Admin {
		m := s.quotaModel(r)
		office := s.capOffice(m, body.Scope, body.ID)
		if office == "" || m == nil || !m.CanManage(v, office) {
			codeErr(w, http.StatusNotFound, "not_found", "not found")
			return
		}
	}
	pcts, err := s.BudgetCaps.SetAlerts(ctx, org, body.Scope, body.ID, body.Pcts, application.ActorFrom(ctx, "user"))
	if err != nil {
		s.capsFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"scope": body.Scope, "id": body.ID, "pcts": pcts})
}

// capsMayDecide: the direction and whoever holds Finanzas answer every request; a leader those of the departments they lead.
func (s *server) capsMayDecide(r *http.Request, m *offices.Model, o budgetcaps.Overage) bool {
	v := s.viewer(r)
	if v.Admin {
		return true
	}
	if p, ok := auth.PrincipalFrom(r.Context()); ok && p.Role == auth.RoleAdmin && p.HasFunction(auth.FuncFinance) {
		return true // Finanzas answers the overages too
	}
	return o.OfficeID != "" && m != nil && m.CanManage(v, o.OfficeID)
}

func (s *server) capsOverages(w http.ResponseWriter, r *http.Request) {
	org := s.org(r)
	all, err := s.BudgetCaps.Store.ListOverages(r.Context(), org, "")
	if err != nil {
		s.fail(w, err)
		return
	}
	m := s.quotaModel(r)
	out := []overageView{}
	for _, o := range all {
		if s.capsMayDecide(r, m, o) {
			out = append(out, s.overageView(r.Context(), org, o))
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"requests": out})
}

func (s *server) capsDecide(approve bool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		org, id := s.org(r), chi.URLParam(r, "id")
		var body struct {
			ExtraUSD float64 `json:"extra_usd"`
		}
		if approve {
			if err := s.decode(w, r, &body); err != nil {
				s.fail(w, err)
				return
			}
		}
		o, err := s.BudgetCaps.Store.GetOverage(r.Context(), org, id)
		if err != nil {
			s.capsFail(w, err)
			return
		}
		if !s.capsMayDecide(r, s.quotaModel(r), o) {
			codeErr(w, http.StatusNotFound, "not_found", "not found")
			return
		}
		if o.Scope == domain.ScopeContract { // the person answers in the contract's currency; the guard counts our cost
			if rate, _ := s.contractRate(r.Context(), org); rate > 0 {
				body.ExtraUSD /= rate
			}
		}
		out, err := s.BudgetCaps.Resolve(r.Context(), org, id, approve, body.ExtraUSD, application.ActorFrom(r.Context(), "user"))
		if err != nil {
			s.capsFail(w, err)
			return
		}
		writeJSON(w, http.StatusOK, s.overageView(r.Context(), org, out))
	}
}

// overageView is a request as the person sees it. The pool of a contract is told in the contract's currency (never in
// the model's cost): amounts are converted and the currency named.
type overageView struct {
	budgetcaps.Overage
	Currency string `json:"currency,omitempty"`
}

// contractRate is the contract currency per USD of cost, and the currency ("" and 0 = no contract).
func (s *server) contractRate(ctx context.Context, org string) (float64, string) {
	if s.Contracts == nil {
		return 0, ""
	}
	c, ok, err := s.Contracts.GetContract(ctx, org)
	if err != nil || !ok {
		return 0, ""
	}
	return c.RatePerCostUSD, c.Currency
}

func (s *server) overageView(ctx context.Context, org string, o budgetcaps.Overage) overageView {
	v := overageView{Overage: o}
	if o.Scope == domain.ScopeContract {
		if rate, cur := s.contractRate(ctx, org); rate > 0 {
			v.CapUSD, v.SpentUSD, v.NeededUSD, v.SuggestedUSD, v.ExtraUSD = o.CapUSD*rate, o.SpentUSD*rate, o.NeededUSD*rate, o.SuggestedUSD*rate, o.ExtraUSD*rate
			v.Currency = cur
		}
	}
	return v
}

// nyOverage: the pending requests for an extra amount the person may answer (the direction: all; a leader: those of
// the departments they lead).
func (s *server) nyOverage(r *http.Request) needsyou.Source {
	if s.BudgetCaps == nil {
		return needsyou.Source{}
	}
	return needsyou.Source{Kind: needsyou.KindOverage, Collect: func(ctx context.Context, full bool) ([]needsyou.Item, error) {
		pend, err := s.BudgetCaps.Store.ListOverages(ctx, s.org(r), budgetcaps.Pending)
		if err != nil || len(pend) == 0 {
			return nil, err
		}
		m := s.quotaModel(r)
		var out []needsyou.Item
		for _, o := range pend {
			if !s.capsMayDecide(r, m, o) {
				continue
			}
			if o.Scope == domain.ScopeContract { // told in the contract's currency, never in our cost
				cv := s.overageView(ctx, s.org(r), o)
				it := needsyou.Item{ID: o.ID, CreatedAt: o.CreatedAt, OfficeID: o.OfficeID, Target: "/quota?overage=" + o.ID,
					Params: map[string]string{"scope": string(o.Scope), "label": "contrato", "suggested": fmt.Sprintf("%.2f", cv.SuggestedUSD),
						"cap": fmt.Sprintf("%.2f", cv.CapUSD), "spent": fmt.Sprintf("%.2f", cv.SpentUSD), "currency": cv.Currency}}
				if full {
					it.Title = fmt.Sprintf("Piden un extra de %s %.2f para la bolsa del contrato", cv.Currency, cv.SuggestedUSD)
					it.Detail = fmt.Sprintf("Se llegó a la bolsa contratada (%s %.2f de %s %.2f). Si lo apruebas, el extra vale solo para este periodo y el trabajo que ya corre no se corta.", cv.Currency, cv.SpentUSD, cv.Currency, cv.CapUSD)
				}
				out = append(out, it)
				continue
			}
			it := needsyou.Item{ID: o.ID, CreatedAt: o.CreatedAt, OfficeID: o.OfficeID, Target: "/quota?overage=" + o.ID,
				Params: map[string]string{"scope": string(o.Scope), "label": o.Label, "suggested": fmt.Sprintf("%.2f", o.SuggestedUSD),
					"cap": fmt.Sprintf("%.2f", o.CapUSD), "spent": fmt.Sprintf("%.2f", o.SpentUSD)}}
			if full {
				who := "el agente " + o.Label
				if o.Scope == domain.ScopeDepartment {
					who = "el departamento " + o.Label
				}
				it.Title = fmt.Sprintf("Piden un extra de $%.2f para %s", o.SuggestedUSD, who)
				it.Detail = fmt.Sprintf("Llegó a $%.2f de $%.2f del periodo. Si lo apruebas, el extra vale solo para este periodo.", o.SpentUSD, o.CapUSD)
			}
			out = append(out, it)
		}
		return out, nil
	}}
}
