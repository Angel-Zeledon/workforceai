package api

import (
	"context"
	"errors"
	"net/http"
	"strconv"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/slo"
)

// Observability and objectives (internal/slo): per agent and per department (with its subdepartments) the success rate,
// the latency of a task, the cost per task, why tasks fail and how long approvals wait. The platform administration (TI)
// sets the objectives; when an error budget burns or a latency target is missed an alert opens.
//
//	GET    /observability/slo?window=days      the panel (TI and the direction of the business)
//	PUT    /observability/slo/targets          {scope, scope_id, success_pct, p95_ms, window_days} (TI)
//	DELETE /observability/slo/targets?scope=&id=   (TI)
//	POST   /observability/slo/evaluate         opens and closes the alerts now (TI)
//	GET    /api/public/v1/metrics              Prometheus text format for the company's own monitoring (token with usage:read)
//
// The departments marked private leave their agents and their figures out of every list (D3, as the rest of their
// work); they still count in the totals of the company. The metrics of a token are the ones of ITS organization.

func (s *server) mountObservability(r chi.Router) {
	if s.SLO == nil {
		return
	}
	read := s.requireFunction(auth.FuncPlatform, auth.FuncBusiness)
	ti := s.requireFunction(auth.FuncPlatform)
	r.With(read).Get("/observability/slo", s.sloPanel)
	r.With(ti).Put("/observability/slo/targets", s.sloSetTarget)
	r.With(ti).Delete("/observability/slo/targets", s.sloRemoveTarget)
	r.With(ti).Post("/observability/slo/evaluate", s.sloEvaluate)
}

// publicObservability adds the routes of this feature to the public API (governance.Handler.PublicExtra).
func (s *server) publicObservability(r chi.Router, need func(scope string) func(http.Handler) http.Handler) {
	if s.AgentID != nil {
		r.With(need("agents:read")).Post("/agent-identity/introspect", s.publicIntrospect)
	}
	if s.SLO != nil {
		r.With(need("usage:read")).Get("/metrics", s.publicMetrics)
	}
}

func (s *server) sloFail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, slo.ErrInvalid):
		codeErr(w, http.StatusBadRequest, "invalid", "invalid objective")
	case errors.Is(err, slo.ErrNotFound):
		codeErr(w, http.StatusNotFound, "not_found", "not found")
	default:
		s.fail(w, err)
	}
}

// leaveOutPrivate drops the departments marked private, and their agents and alerts, from a report. Totals stay.
func (s *server) leaveOutPrivate(ctx context.Context, org string, rep *slo.Report) error {
	if s.Offices == nil {
		return nil
	}
	m, err := s.Offices.Model(ctx, org)
	if err != nil {
		return err // fail closed: a model that cannot be read shows nothing by department
	}
	private := func(id string) bool {
		o, ok := m.Office(id)
		return ok && !o.General && o.Visibility == offices.Private
	}
	hiddenAgent := map[string]bool{}
	rep.Departments = filterRows(rep.Departments, func(r slo.Row) bool { return !private(r.ID) })
	rep.Agents = filterRows(rep.Agents, func(r slo.Row) bool {
		hide := private(m.Agent(r.ID).OfficeID)
		hiddenAgent[r.ID] = hide
		return !hide
	})
	kept := rep.Alerts[:0:0]
	for _, a := range rep.Alerts {
		if (a.Scope == slo.ScopeDepartment && private(a.ScopeID)) || (a.Scope == slo.ScopeAgent && private(m.Agent(a.ScopeID).OfficeID)) {
			continue
		}
		kept = append(kept, a)
	}
	rep.Alerts = kept
	return nil
}

func filterRows(rows []slo.Row, keep func(slo.Row) bool) []slo.Row {
	out := []slo.Row{}
	for _, r := range rows {
		if keep(r) {
			out = append(out, r)
		}
	}
	return out
}

func windowParam(r *http.Request, def int) int {
	if n, err := strconv.Atoi(r.URL.Query().Get("window")); err == nil && n > 0 {
		return min(n, slo.MaxWindowDays)
	}
	return def
}

func (s *server) sloPanel(w http.ResponseWriter, r *http.Request) {
	org := s.org(r)
	rep, err := s.SLO.Report(r.Context(), org, windowParam(r, 0))
	if err != nil {
		s.sloFail(w, err)
		return
	}
	if err := s.leaveOutPrivate(r.Context(), org, &rep); err != nil {
		s.fail(w, err)
		return
	}
	targets, _ := s.SLO.Targets(r.Context(), org)
	writeJSON(w, http.StatusOK, map[string]any{"report": rep, "targets": targets, "can_edit": s.isPlatform(r), "categories": slo.ErrorCategories})
}

type sloTargetIn struct {
	Scope      string  `json:"scope"`
	ScopeID    string  `json:"scope_id"`
	SuccessPct float64 `json:"success_pct"`
	P95MS      int     `json:"p95_ms"`
	WindowDays int     `json:"window_days"`
}

func (s *server) sloSetTarget(w http.ResponseWriter, r *http.Request) {
	var in sloTargetIn
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	t, err := s.SLO.SetTarget(r.Context(), s.org(r), s.actor(r), slo.Target{Scope: in.Scope, ScopeID: in.ScopeID, SuccessPct: in.SuccessPct, P95MS: in.P95MS, WindowDays: in.WindowDays})
	if err != nil {
		s.sloFail(w, err)
		return
	}
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "slo.target_set", Entity: "slo", EntityID: t.Scope + ":" + t.ScopeID,
			Details: map[string]any{"success_pct": t.SuccessPct, "p95_ms": t.P95MS, "window_days": t.WindowDays}})
	}
	writeJSON(w, http.StatusOK, t)
}

func (s *server) sloRemoveTarget(w http.ResponseWriter, r *http.Request) {
	scope, id := r.URL.Query().Get("scope"), r.URL.Query().Get("id")
	if (slo.Target{Scope: scope, ScopeID: id, SuccessPct: 99, WindowDays: 1}).Validate() != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "invalid objective")
		return
	}
	if err := s.SLO.RemoveTarget(r.Context(), s.org(r), scope, id); err != nil {
		s.sloFail(w, err)
		return
	}
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "slo.target_removed", Entity: "slo", EntityID: scope + ":" + id})
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) sloEvaluate(w http.ResponseWriter, r *http.Request) {
	opened, err := s.SLO.Evaluate(r.Context(), s.org(r))
	if err != nil {
		s.sloFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"opened": len(opened)})
}

func (s *server) publicMetrics(w http.ResponseWriter, r *http.Request) {
	org := application.OrgFrom(r.Context(), s.Cfg.OrgID) // the organization of the API token, set by its middleware
	rep, err := s.SLO.Report(r.Context(), org, windowParam(r, 7))
	if err != nil {
		s.sloFail(w, err)
		return
	}
	if s.AuthEnabled {
		if err := s.leaveOutPrivate(r.Context(), org, &rep); err != nil {
			s.fail(w, err)
			return
		}
	}
	w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	slo.WriteMetrics(w, rep)
}
