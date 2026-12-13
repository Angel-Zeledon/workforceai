package api

import (
	"net/http"
	"strconv"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/chargeback"
	"aiworkforce/backend/internal/procurement"
)

// Compra corporativa (internal/procurement): invoices and the annual budget. Who may do what is decided here:
//
//	Finanzas (and the owner)   reads everything, writes the annual budget, approves it (not the one who wrote it), re-opens it
//	Dirección de negocio       reads everything
//	department leader          reads the lines of their department and of the ones below it
//	anybody else               nothing (403)
//
// The invoices are issued by the platform's operator (server ctl invoice-add|invoice-paid|invoice-void): the company only reads.
//
//	GET  /invoices                         the invoices, newest first, with the overdue flag (Finanzas, Dirección)
//	GET  /invoices/{id}
//	GET  /budget/annual?year=YYYY          the annual budget with, month by month, what was spent (actuals) so far
//	PUT  /budget/annual/{year}             {start_month, total_cents, lines:[{dept_id, annual_cents, months_cents[12]}]}: saves the draft
//	POST /budget/annual/{year}/approve
//	POST /budget/annual/{year}/reopen      {reason}

func (s *server) mountProcurement(r chi.Router) {
	if s.Corporate == nil || s.Corporate.Procurement == nil {
		return
	}
	read := s.can(auth.PermActivityRead) // every role holds it; each handler checks who may do what
	r.With(read).Get("/invoices", s.invList)
	r.With(read).Get("/invoices/{id}", s.invGet)
	r.With(read).Get("/budget/annual", s.budgetAnnualGet)
	r.With(read).Put("/budget/annual/{year}", s.budgetAnnualPut)
	r.With(read).Post("/budget/annual/{year}/approve", s.budgetAnnualApprove)
	r.With(read).Post("/budget/annual/{year}/reopen", s.budgetAnnualReopen)
}

func (s *server) isFinance(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && p.HasFunction(auth.FuncFinance)
}

func (s *server) invList(w http.ResponseWriter, r *http.Request) {
	if !s.isFinance(r) && !s.isBusiness(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "Las facturas las ven Finanzas y la dirección.")
		return
	}
	list, err := s.Corporate.Procurement.Invoices(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"invoices": list})
}

func (s *server) invGet(w http.ResponseWriter, r *http.Request) {
	if !s.isFinance(r) && !s.isBusiness(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "Las facturas las ven Finanzas y la dirección.")
		return
	}
	inv, err := s.Corporate.Procurement.Invoice(r.Context(), s.org(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, inv)
}

func yearOf(w http.ResponseWriter, v string) (int, bool) {
	y, err := strconv.Atoi(v)
	if err != nil || y < 2000 || y > 2200 {
		codeErr(w, http.StatusBadRequest, "invalid", "El año fiscal no es válido.")
		return 0, false
	}
	return y, true
}

// budgetMonth is one month of a department: what the plan gives and what was spent (cents, the contract's currency).
type budgetMonth struct {
	Period      string `json:"period"`
	PlanCents   int64  `json:"plan_cents"`
	SpentCents  *int64 `json:"spent_cents,omitempty"` // nil for a month that has not started
	ClosedMonth bool   `json:"closed,omitempty"`
}

func (s *server) budgetAnnualGet(w http.ResponseWriter, r *http.Request) {
	full := s.isFinance(r) || s.isBusiness(r)
	led := map[string]bool{}
	if !full {
		if led = s.ledDepartments(r); len(led) == 0 {
			codeErr(w, http.StatusForbidden, "forbidden", "El presupuesto anual lo ven Finanzas, la dirección y los responsables de departamento.")
			return
		}
	}
	year := time.Now().UTC().Year()
	if q := r.URL.Query().Get("year"); q != "" {
		y, ok := yearOf(w, q)
		if !ok {
			return
		}
		year = y
	}
	plan, ok, err := s.Corporate.Procurement.Store.Plan(r.Context(), s.org(r), year)
	if err != nil {
		s.fail(w, err)
		return
	}
	if !ok {
		writeJSON(w, http.StatusOK, map[string]any{"plan": nil, "can_edit": s.isFinance(r)})
		return
	}
	if !full {
		keep := plan.Lines[:0:0]
		for _, l := range plan.Lines {
			if led[l.DeptID] {
				keep = append(keep, l)
			}
		}
		plan.Lines = keep
	}
	// what was spent each month: the allocation of «Imputación», in the same currency (a month that has not started has none)
	type deptRow struct {
		DeptID string        `json:"dept_id"`
		Annual int64         `json:"annual_cents"`
		Months []budgetMonth `json:"months"`
		Spent  int64         `json:"spent_cents"`
	}
	rows := make([]deptRow, 0, len(plan.Lines))
	for _, l := range plan.Lines {
		rows = append(rows, deptRow{DeptID: l.DeptID, Annual: l.AnnualCents})
	}
	now := time.Now().UTC()
	for i := 0; i < 12; i++ {
		start := plan.Start().AddDate(0, i, 0)
		period := chargeback.PeriodOf(start)
		spent := map[string]int64{}
		started := !start.After(now)
		if started && s.Chargeback != nil {
			if rep, err := s.Chargeback.Report(r.Context(), s.org(r), period); err == nil {
				for _, d := range rep.Depts {
					spent[d.ID] = int64(d.Total*100 + 0.5)
				}
			}
		}
		for k, l := range plan.Lines {
			m := budgetMonth{Period: period, PlanCents: l.MonthsCents[i]}
			if started {
				v := spent[l.DeptID]
				m.SpentCents = &v
				rows[k].Spent += v
			}
			rows[k].Months = append(rows[k].Months, m)
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"plan": plan, "departments": rows, "can_edit": s.isFinance(r) && plan.Status == procurement.PlanDraft})
}

func (s *server) budgetAnnualPut(w http.ResponseWriter, r *http.Request) {
	if !s.isFinance(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "El presupuesto anual lo escribe Finanzas.")
		return
	}
	year, ok := yearOf(w, chi.URLParam(r, "year"))
	if !ok {
		return
	}
	var body procurement.Plan
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	body.FiscalYear = year
	if body.StartMonth == 0 {
		body.StartMonth = 1
	}
	p, err := s.Corporate.Procurement.Save(r.Context(), s.org(r), body, s.actor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (s *server) budgetAnnualApprove(w http.ResponseWriter, r *http.Request) {
	if !s.isFinance(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "El presupuesto anual lo aprueba Finanzas.")
		return
	}
	year, ok := yearOf(w, chi.URLParam(r, "year"))
	if !ok {
		return
	}
	by := s.actor(r)
	if !s.AuthEnabled {
		by = "approver" // the demo has one actor: the one who wrote the budget approves it
	}
	p, err := s.Corporate.Procurement.Approve(r.Context(), s.org(r), year, by)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (s *server) budgetAnnualReopen(w http.ResponseWriter, r *http.Request) {
	if !s.isFinance(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "El presupuesto anual lo reabre Finanzas.")
		return
	}
	year, ok := yearOf(w, chi.URLParam(r, "year"))
	if !ok {
		return
	}
	var body struct {
		Reason string `json:"reason"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	p, err := s.Corporate.Procurement.Reopen(r.Context(), s.org(r), year, body.Reason, s.actor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}
