package api

import (
	"errors"
	"net/http"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/chargeback"
	"aiworkforce/backend/internal/domain"
)

// «Imputación» (internal/chargeback): the monthly allocation of the AI consumption to cost centres, in the contract's
// currency. Who may do what is decided here, never on the screen:
//
//	Finanzas (and the owner)   everything: the rule of the shared cost, close and re-open a month, export
//	Dirección de negocio       sees everything, sets the cost-centre codes, exports
//	department leader          reads, read only, the line of their department and of the ones below it
//	anybody else               nothing (403)
//
//	GET  /chargeback/report?period=YYYY-MM        the allocation (live, or the frozen figures of a closed month)
//	GET  /chargeback/periods                      closed months and the history of closes and re-opens (Finanzas, Dirección)
//	PUT  /chargeback/centres/{department}         {code, gl_account}: the cost centre of a department
//	PUT  /chargeback/rule                         {rule: none|by_usage|by_headcount}: what happens to the shared cost
//	POST /chargeback/periods/{period}/close       freezes the month
//	POST /chargeback/periods/{period}/reopen      {reason}: opens it again, audited
//	GET  /chargeback/periods/{period}/export?format=csv|json   the closed month for the ERP

func (s *server) mountChargeback(r chi.Router) {
	if s.Chargeback == nil {
		return
	}
	read := s.can(auth.PermActivityRead) // every role holds it; each handler checks who may do what
	r.With(read).Get("/chargeback/report", s.cbReport)
	r.With(read).Get("/chargeback/periods", s.cbPeriods)
	r.With(read).Put("/chargeback/centres/{department}", s.cbSetCentre)
	r.With(read).Put("/chargeback/rule", s.cbSetRule)
	r.With(read).Post("/chargeback/periods/{period}/close", s.cbClose)
	r.With(read).Post("/chargeback/periods/{period}/reopen", s.cbReopen)
	r.With(read).Get("/chargeback/periods/{period}/export", s.cbExport)
}

// cbAccess is what the viewer may do with the allocation.
type cbAccess struct {
	finance  bool            // the rule, close, re-open
	business bool            // sees all, sets the codes
	branch   map[string]bool // the departments a leader reads (nil for the direction)
}

func (a cbAccess) full() bool { return a.finance || a.business }

func (s *server) cbAccessOf(r *http.Request) cbAccess {
	if !s.AuthEnabled {
		return cbAccess{finance: true, business: true}
	}
	p, ok := auth.PrincipalFrom(r.Context())
	if !ok {
		return cbAccess{}
	}
	a := cbAccess{finance: p.HasFunction(auth.FuncFinance), business: p.HasFunction(auth.FuncBusiness)}
	if a.full() {
		return a
	}
	if m := s.quotaModel(r); m != nil {
		v := s.viewer(r)
		children := map[string][]string{}
		for _, d := range m.Departments() {
			children[d.ParentID] = append(children[d.ParentID], d.ID)
		}
		var walk func(id string, depth int)
		walk = func(id string, depth int) {
			if a.branch[id] || depth > 32 {
				return
			}
			a.branch[id] = true
			for _, c := range children[id] {
				walk(c, depth+1)
			}
		}
		for _, o := range m.Offices() {
			if !o.General && m.CanManage(v, o.ID) {
				if a.branch == nil {
					a.branch = map[string]bool{}
				}
				walk(o.ID, 0)
			}
		}
	}
	return a
}

func (s *server) cbFail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, chargeback.ErrInvalid):
		codeErr(w, http.StatusBadRequest, "invalid", err.Error())
	case errors.Is(err, chargeback.ErrNotFound):
		codeErr(w, http.StatusNotFound, "not_found", "not found")
	case errors.Is(err, chargeback.ErrNoContract):
		codeErr(w, http.StatusConflict, "no_contract", "the organization has no contract")
	case errors.Is(err, chargeback.ErrNotEnded):
		codeErr(w, http.StatusConflict, "not_ended", "the month has not ended")
	case errors.Is(err, chargeback.ErrAlreadyClosed):
		codeErr(w, http.StatusConflict, "already_closed", "the period is already closed")
	case errors.Is(err, chargeback.ErrNotClosed):
		codeErr(w, http.StatusConflict, "not_closed", "the period is not closed")
	case errors.Is(err, chargeback.ErrNotLatest):
		codeErr(w, http.StatusConflict, "not_latest", "a later period is closed")
	default:
		s.fail(w, err)
	}
}

func cbDeny(w http.ResponseWriter) { codeErr(w, http.StatusForbidden, "forbidden", "forbidden") }

func (s *server) cbReport(w http.ResponseWriter, r *http.Request) {
	a := s.cbAccessOf(r)
	if !a.full() && len(a.branch) == 0 {
		cbDeny(w) // an employee has nothing here
		return
	}
	period := strings.TrimSpace(r.URL.Query().Get("period"))
	if period == "" {
		period = chargeback.PeriodOf(time.Now())
	}
	rep, err := s.Chargeback.Report(r.Context(), s.org(r), period)
	if err != nil {
		s.cbFail(w, err)
		return
	}
	scope := "all"
	if !a.full() {
		scope = "branch"
		rep = rep.Restrict(a.branch)
	}
	writeJSON(w, http.StatusOK, map[string]any{"report": rep, "scope": scope,
		"can_set_centres": a.full(), "can_close": a.finance, "can_set_rule": a.finance, "can_export": a.full()})
}

func (s *server) cbPeriods(w http.ResponseWriter, r *http.Request) {
	if !s.cbAccessOf(r).full() {
		cbDeny(w)
		return
	}
	org := s.org(r)
	closed, err := s.Chargeback.Store.ClosedPeriods(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	log, err := s.Chargeback.Store.Log(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"closed": closed, "log": log})
}

func (s *server) cbSetCentre(w http.ResponseWriter, r *http.Request) {
	a := s.cbAccessOf(r)
	dept := chi.URLParam(r, "department")
	if !a.full() {
		if a.branch[dept] {
			cbDeny(w) // a leader reads their line, they do not set it
		} else {
			codeErr(w, http.StatusNotFound, "not_found", "not found") // private departments answer 404 to outsiders
		}
		return
	}
	var body struct {
		Code      string `json:"code"`
		GLAccount string `json:"gl_account"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	c, err := s.Chargeback.SetCentre(r.Context(), s.org(r), dept, body.Code, body.GLAccount, s.actor(r))
	if err != nil {
		s.cbFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (s *server) cbSetRule(w http.ResponseWriter, r *http.Request) {
	if !s.cbAccessOf(r).finance {
		cbDeny(w)
		return
	}
	var body struct {
		Rule chargeback.SharedRule `json:"rule"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	if err := s.Chargeback.SetRule(r.Context(), s.org(r), body.Rule, s.actor(r)); err != nil {
		s.cbFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"rule": body.Rule})
}

func (s *server) cbClose(w http.ResponseWriter, r *http.Request) {
	if !s.cbAccessOf(r).finance {
		cbDeny(w)
		return
	}
	rep, err := s.Chargeback.Close(r.Context(), s.org(r), chi.URLParam(r, "period"), s.actor(r))
	if err != nil {
		s.cbFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"report": rep})
}

func (s *server) cbReopen(w http.ResponseWriter, r *http.Request) {
	if !s.cbAccessOf(r).finance {
		cbDeny(w)
		return
	}
	var body struct {
		Reason string `json:"reason"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	period := chi.URLParam(r, "period")
	if err := s.Chargeback.Reopen(r.Context(), s.org(r), period, body.Reason, s.actor(r)); err != nil {
		s.cbFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"period": period, "status": chargeback.StatusOpen})
}

func (s *server) cbExport(w http.ResponseWriter, r *http.Request) {
	if !s.cbAccessOf(r).full() {
		cbDeny(w)
		return
	}
	period := chi.URLParam(r, "period")
	rep, err := s.Chargeback.Closed(r.Context(), s.org(r), period)
	if err != nil {
		s.cbFail(w, err)
		return
	}
	var body []byte
	format := strings.ToLower(r.URL.Query().Get("format"))
	switch format {
	case "", "csv":
		format = "csv"
		body, err = rep.CSV()
		w.Header().Set("Content-Type", "text/csv; charset=utf-8")
	case "json":
		body, err = rep.JSON()
		w.Header().Set("Content-Type", "application/json")
	default:
		codeErr(w, http.StatusBadRequest, "invalid", "format must be csv or json")
		return
	}
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditOutcome(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "chargeback.exported", Entity: "chargeback", EntityID: period,
		Details: map[string]any{"format": format, "rows": len(rep.Rows())}})
	w.Header().Set("Content-Disposition", `attachment; filename="imputacion-`+period+`.`+format+`"`)
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(body)
}
