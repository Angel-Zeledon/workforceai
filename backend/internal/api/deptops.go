package api

import (
	"net/http"
	"strconv"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/deptops"
	"aiworkforce/backend/internal/finrules"
)

// Finanzas and Compras records (internal/deptops, WP-9 of the completeness audit): the month-end close checklist, the
// FP&A consolidation, the supplier file, framework contracts and the purchase commitments, the quotation table and the
// spend against budget. Who reads what is decided by deptops (the department of the record: its members and the leaders
// of the branch above); a route only asks for the usual permission. Every refusal is a CODE the screen writes in the
// language of the person (dops.err.<code>).
//
//	POST /fin/tax-id/validate                       {country, tax_id}        format check, «sin verificar»
//	GET|POST /deptops/close, GET /deptops/close/{id}, POST /deptops/close/{id}/tasks|close
//	POST /deptops/close/tasks/{id}/status|review|accept|assign
//	GET /deptops/fpa, POST /deptops/fpa/actuals|explain
//	GET|POST /deptops/suppliers, POST /deptops/suppliers/{id}/docs|block, DELETE /deptops/suppliers/{id}/docs/{doc}
//	GET|POST /deptops/frameworks, POST /deptops/frameworks/{id}/close
//	GET|POST /deptops/orders, POST /deptops/orders/check|{id}/cancel
//	GET|POST /deptops/quotes, POST /deptops/quotes/{id}/decide
//	GET /deptops/spend, PUT /deptops/spend/budget

func (s *server) mountDeptOps(r chi.Router) {
	if s.DeptOps == nil {
		return
	}
	read, write := s.can(auth.PermRequestsRead), s.can(auth.PermRequestsCreate)
	r.With(read).Post("/fin/tax-id/validate", s.validateTaxID)
	r.Route("/deptops", func(r chi.Router) {
		r.Use(noStore)
		r.With(read).Get("/close", s.dopsClosePeriods)
		r.With(write).Post("/close", s.dopsCloseOpen)
		r.With(read).Get("/close/{id}", s.dopsCloseGet)
		r.With(write).Post("/close/{id}/tasks", s.dopsCloseAddTask)
		r.With(write).Post("/close/{id}/close", s.dopsCloseDone)
		r.With(write).Post("/close/tasks/{id}/status", s.dopsTaskStatus)
		r.With(write).Post("/close/tasks/{id}/review", s.dopsTaskReview)
		r.With(write).Post("/close/tasks/{id}/accept", s.dopsTaskAccept)
		r.With(write).Post("/close/tasks/{id}/assign", s.dopsTaskAssign)

		r.With(read).Get("/fpa", s.dopsFPA)
		r.With(write).Post("/fpa/actuals", s.dopsActuals)
		r.With(write).Post("/fpa/explain", s.dopsExplain)

		r.With(read).Get("/suppliers", s.dopsSuppliers)
		r.With(read).Get("/suppliers/org", s.dopsOrgSuppliers)
		r.With(write).Post("/suppliers", s.dopsSupplierSave)
		r.With(write).Post("/suppliers/{id}/docs", s.dopsDocAdd)
		r.With(write).Delete("/suppliers/{id}/docs/{doc}", s.dopsDocRemove)
		r.With(write).Post("/suppliers/{id}/block", s.dopsSupplierBlock)

		r.With(read).Get("/frameworks", s.dopsFrameworks)
		r.With(write).Post("/frameworks", s.dopsFrameworkSave)
		r.With(write).Post("/frameworks/{id}/close", s.dopsFrameworkClose)

		r.With(read).Get("/orders", s.dopsOrders)
		r.With(write).Post("/orders/check", s.dopsOrderCheck)
		r.With(write).Post("/orders", s.dopsOrderPlace)
		r.With(write).Post("/orders/{id}/cancel", s.dopsOrderCancel)

		r.With(read).Get("/quotes", s.dopsQuotes)
		r.With(write).Post("/quotes", s.dopsQuoteCreate)
		r.With(write).Post("/quotes/{id}/decide", s.dopsQuoteDecide)

		r.With(read).Get("/spend", s.dopsSpend)
		r.With(write).Put("/spend/budget", s.dopsSpendBudget)
	})
}

// dopsDo runs a call of the service and answers with its result or its coded refusal.
func (s *server) dopsDo(w http.ResponseWriter, status int, key string, v any, err error) {
	if err != nil {
		s.fail(w, err)
		return
	}
	if key == "" {
		writeJSON(w, status, v)
		return
	}
	writeJSON(w, status, map[string]any{key: v})
}

func intQ(r *http.Request, name string, def int) int {
	if v, err := strconv.Atoi(r.URL.Query().Get(name)); err == nil {
		return v
	}
	return def
}

func (s *server) validateTaxID(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Country string `json:"country"`
		TaxID   string `json:"tax_id"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, finrules.CheckTaxID(r.Context(), s.VIES, in.Country, in.TaxID))
}

// ---- close ----

func (s *server) dopsClosePeriods(w http.ResponseWriter, r *http.Request) {
	l, err := s.DeptOps.Periods(r.Context(), s.org(r), s.bizActor(r), r.URL.Query().Get("office"))
	s.dopsDo(w, 200, "periods", list(l), err)
}

func (s *server) dopsCloseOpen(w http.ResponseWriter, r *http.Request) {
	var in deptops.OpenInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	v, err := s.DeptOps.OpenPeriod(r.Context(), s.org(r), s.bizActor(r), in)
	s.dopsDo(w, http.StatusCreated, "", v, err)
}

func (s *server) dopsCloseGet(w http.ResponseWriter, r *http.Request) {
	v, err := s.DeptOps.Period(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"))
	s.dopsDo(w, 200, "", v, err)
}

func (s *server) dopsCloseAddTask(w http.ResponseWriter, r *http.Request) {
	var in deptops.TaskInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	t, err := s.DeptOps.AddTask(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"), in)
	s.dopsDo(w, http.StatusCreated, "", t, err)
}

func (s *server) dopsCloseDone(w http.ResponseWriter, r *http.Request) {
	v, err := s.DeptOps.ClosePeriodNow(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"))
	s.dopsDo(w, 200, "", v, err)
}

func (s *server) dopsTaskStatus(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Status       string `json:"status"`
		Note         string `json:"note"`
		ExceptionDue string `json:"exception_due"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	t, err := s.DeptOps.SetStatus(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"), in.Status, in.Note, in.ExceptionDue)
	s.dopsDo(w, 200, "", t, err)
}

func (s *server) dopsTaskReview(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Approve bool `json:"approve"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	t, err := s.DeptOps.Review(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"), in.Approve)
	s.dopsDo(w, 200, "", t, err)
}

func (s *server) dopsTaskAccept(w http.ResponseWriter, r *http.Request) {
	t, err := s.DeptOps.AcceptException(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"))
	s.dopsDo(w, 200, "", t, err)
}

func (s *server) dopsTaskAssign(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Owner string `json:"owner"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	t, err := s.DeptOps.Assign(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"), in.Owner)
	s.dopsDo(w, 200, "", t, err)
}

// ---- FP&A ----

func (s *server) dopsFPA(w http.ResponseWriter, r *http.Request) {
	th, _ := strconv.ParseFloat(r.URL.Query().Get("threshold"), 64)
	rep, err := s.DeptOps.Consolidate(r.Context(), s.org(r), s.bizActor(r), r.URL.Query().Get("office"), intQ(r, "year", 0), intQ(r, "month", 0), th)
	s.dopsDo(w, 200, "", rep, err)
}

func (s *server) dopsActuals(w http.ResponseWriter, r *http.Request) {
	var in struct {
		OfficeID string                `json:"office_id"`
		Year     int                   `json:"year"`
		Month    int                   `json:"month"`
		Lines    []deptops.ActualInput `json:"lines"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	n, err := s.DeptOps.PutActuals(r.Context(), s.org(r), s.bizActor(r), in.OfficeID, in.Year, in.Month, in.Lines)
	s.dopsDo(w, 200, "", map[string]int{"saved": n}, err)
}

func (s *server) dopsExplain(w http.ResponseWriter, r *http.Request) {
	var in deptops.VarianceInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	v, err := s.DeptOps.Explain(r.Context(), s.org(r), s.bizActor(r), in)
	s.dopsDo(w, 200, "", v, err)
}

// ---- suppliers ----

func (s *server) dopsSuppliers(w http.ResponseWriter, r *http.Request) {
	l, err := s.DeptOps.Suppliers(r.Context(), s.org(r), s.bizActor(r), r.URL.Query().Get("office"))
	s.dopsDo(w, 200, "suppliers", list(l), err)
}

func (s *server) dopsOrgSuppliers(w http.ResponseWriter, r *http.Request) {
	l, err := s.DeptOps.OrgSuppliers(r.Context(), s.org(r), s.bizActor(r))
	s.dopsDo(w, 200, "suppliers", list(l), err)
}

func (s *server) dopsSupplierSave(w http.ResponseWriter, r *http.Request) {
	var in struct {
		ID string `json:"id"`
		deptops.SupplierInput
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	sp, err := s.DeptOps.SaveSupplier(r.Context(), s.org(r), s.bizActor(r), in.ID, in.SupplierInput)
	s.dopsDo(w, 200, "", sp, err)
}

func (s *server) dopsDocAdd(w http.ResponseWriter, r *http.Request) {
	var in deptops.DocInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	sp, err := s.DeptOps.AddDoc(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"), in)
	s.dopsDo(w, 200, "", sp, err)
}

func (s *server) dopsDocRemove(w http.ResponseWriter, r *http.Request) {
	sp, err := s.DeptOps.RemoveDoc(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"), chi.URLParam(r, "doc"))
	s.dopsDo(w, 200, "", sp, err)
}

func (s *server) dopsSupplierBlock(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Blocked bool   `json:"blocked"`
		Reason  string `json:"reason"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	sp, err := s.DeptOps.SetBlocked(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"), in.Blocked, in.Reason)
	s.dopsDo(w, 200, "", sp, err)
}

// ---- frameworks and orders ----

func (s *server) dopsFrameworks(w http.ResponseWriter, r *http.Request) {
	l, err := s.DeptOps.Frameworks(r.Context(), s.org(r), s.bizActor(r), r.URL.Query().Get("office"))
	s.dopsDo(w, 200, "frameworks", list(l), err)
}

func (s *server) dopsFrameworkSave(w http.ResponseWriter, r *http.Request) {
	var in deptops.FrameworkInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	f, err := s.DeptOps.SaveFramework(r.Context(), s.org(r), s.bizActor(r), in)
	s.dopsDo(w, http.StatusCreated, "", f, err)
}

func (s *server) dopsFrameworkClose(w http.ResponseWriter, r *http.Request) {
	f, err := s.DeptOps.CloseFramework(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"))
	s.dopsDo(w, 200, "", f, err)
}

func (s *server) dopsOrders(w http.ResponseWriter, r *http.Request) {
	l, err := s.DeptOps.Orders(r.Context(), s.org(r), s.bizActor(r), r.URL.Query().Get("office"))
	s.dopsDo(w, 200, "orders", list(l), err)
}

func (s *server) dopsOrderCheck(w http.ResponseWriter, r *http.Request) {
	var in deptops.OrderInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	res, err := s.DeptOps.CheckOrder(r.Context(), s.org(r), s.bizActor(r), in)
	s.dopsDo(w, 200, "", res, err)
}

// dopsOrderPlace answers 201 when the order was committed and 409 (with the reasons) when it was not: a blocked order or
// one that still waits for the person to accept its warnings.
func (s *server) dopsOrderPlace(w http.ResponseWriter, r *http.Request) {
	var in deptops.OrderInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	res, err := s.DeptOps.PlaceOrder(r.Context(), s.org(r), s.bizActor(r), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	status := http.StatusCreated
	if !res.Committed {
		status = http.StatusConflict
	}
	writeJSON(w, status, res)
}

func (s *server) dopsOrderCancel(w http.ResponseWriter, r *http.Request) {
	o, err := s.DeptOps.CancelOrder(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"))
	s.dopsDo(w, 200, "", o, err)
}

// ---- quotes and spend ----

func (s *server) dopsQuotes(w http.ResponseWriter, r *http.Request) {
	l, err := s.DeptOps.Comparisons(r.Context(), s.org(r), s.bizActor(r), r.URL.Query().Get("office"))
	s.dopsDo(w, 200, "comparisons", list(l), err)
}

func (s *server) dopsQuoteCreate(w http.ResponseWriter, r *http.Request) {
	var in deptops.ComparisonInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	v, err := s.DeptOps.CreateComparison(r.Context(), s.org(r), s.bizActor(r), in)
	s.dopsDo(w, http.StatusCreated, "", v, err)
}

func (s *server) dopsQuoteDecide(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Chosen        int    `json:"chosen"`
		Justification string `json:"justification"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	v, err := s.DeptOps.Decide(r.Context(), s.org(r), s.bizActor(r), chi.URLParam(r, "id"), in.Chosen, in.Justification)
	s.dopsDo(w, 200, "", v, err)
}

func (s *server) dopsSpend(w http.ResponseWriter, r *http.Request) {
	rep, err := s.DeptOps.Spend(r.Context(), s.org(r), s.bizActor(r), r.URL.Query().Get("office"), intQ(r, "year", 0))
	s.dopsDo(w, 200, "", rep, err)
}

func (s *server) dopsSpendBudget(w http.ResponseWriter, r *http.Request) {
	var in deptops.ProcBudget
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	b, err := s.DeptOps.PutProcBudget(r.Context(), s.org(r), s.bizActor(r), in)
	s.dopsDo(w, 200, "", b, err)
}
