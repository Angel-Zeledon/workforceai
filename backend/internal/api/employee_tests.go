package api

import (
	"errors"
	"net/http"
	"strconv"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/employeetest"
)

// "Prueba de empleado" (docs/architecture/employee-test.md):
//
//	GET    /agents/{id}/employee-test                 agents:read   cases, history, the test running now, limits
//	GET    /agents/{id}/employee-test/runs?limit      agents:read   history (newest first)
//	POST   /agents/{id}/employee-test/cases           (autonomy)    create a case
//	PUT    /agents/{id}/employee-test/cases/{caseId}  (autonomy)    replace a case
//	DELETE /agents/{id}/employee-test/cases/{caseId}  (autonomy)    delete a case (history keeps its copy)
//	POST   /agents/{id}/employee-test/estimate        (autonomy)    the most a run would cost, before running
//	POST   /agents/{id}/employee-test/run             (autonomy)    {"max_usd"}: runs every case in rehearsal; 202
//
// Reading follows the agent's visibility (an agent whose work the person cannot see answers 404). Everything that
// writes or spends (cases, estimate, run) needs the same right as changing the agent's autonomy: admins, the owner or
// the person responsible for its office (PermissionsService), plus the right to use the agent. A test only ever
// runs as a rehearsal: nothing external is executed.

func (s *server) mountEmployeeTests(r chi.Router) {
	if s.EmployeeTests == nil {
		return
	}
	read := s.can(auth.PermAgentsRead)
	r.With(read, s.workAgent).Get("/agents/{id}/employee-test", s.employeeTestOverview)
	r.With(read, s.workAgent).Get("/agents/{id}/employee-test/runs", s.employeeTestRuns)
	r.With(read, s.workAgent, s.employeeTestEditor).Post("/agents/{id}/employee-test/cases", s.employeeTestSaveCase)
	r.With(read, s.workAgent, s.employeeTestEditor).Put("/agents/{id}/employee-test/cases/{caseId}", s.employeeTestSaveCase)
	r.With(read, s.workAgent, s.employeeTestEditor).Delete("/agents/{id}/employee-test/cases/{caseId}", s.employeeTestDeleteCase)
	r.With(read, s.workAgent, s.employeeTestEditor).Post("/agents/{id}/employee-test/estimate", s.employeeTestEstimate)
	r.With(read, s.workAgent, s.employeeTestEditor).Post("/agents/{id}/employee-test/run", s.employeeTestRun)
}

// employeeTestEditor lets through whoever may change the agent's autonomy and use the agent.
func (s *server) employeeTestEditor(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		id := chi.URLParam(r, "id")
		ok := s.has(r, auth.PermAgentsWrite)
		if s.Permissions != nil {
			v, err := s.Permissions.View(r.Context(), id)
			if errors.Is(err, domain.ErrNotFound) {
				s.fail(w, err)
				return
			}
			ok = err == nil && v.CanEdit
		}
		if !ok {
			codeErr(w, http.StatusForbidden, "forbidden", "only admins, the owner or the person responsible for the agent's office can test it")
			return
		}
		if err := s.checkAgentUse(r, "agent:"+id); err != nil {
			s.fail(w, err)
			return
		}
		next.ServeHTTP(w, r)
	})
}

func (s *server) employeeTestFail(w http.ResponseWriter, err error) {
	status := 0
	switch {
	case errors.Is(err, domain.ErrNotFound):
		status = http.StatusNotFound
	case errors.Is(err, domain.ErrConflict):
		status = http.StatusConflict
	case errors.Is(err, domain.ErrForbidden):
		status = http.StatusForbidden
	case errors.Is(err, domain.ErrInvalid):
		status = http.StatusBadRequest
	default:
		s.fail(w, err)
		return
	}
	code := employeetest.CodeOf(err)
	if code == "" {
		code = map[int]string{404: "not_found", 409: "conflict", 403: "forbidden", 400: "invalid"}[status]
	}
	writeJSON(w, status, map[string]string{"code": code, "error": err.Error()})
}

func (s *server) employeeTestOverview(w http.ResponseWriter, r *http.Request) {
	o, err := s.EmployeeTests.Overview(r.Context(), chi.URLParam(r, "id"))
	if err != nil {
		s.employeeTestFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, o)
}

func (s *server) employeeTestRuns(w http.ResponseWriter, r *http.Request) {
	limit, _ := strconv.Atoi(r.URL.Query().Get("limit"))
	l, err := s.EmployeeTests.Runs(r.Context(), chi.URLParam(r, "id"), limit)
	if err != nil {
		s.employeeTestFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, list(l))
}

func (s *server) employeeTestSaveCase(w http.ResponseWriter, r *http.Request) {
	var in employeetest.CaseInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	c, err := s.EmployeeTests.SaveCase(r.Context(), s.actor(r), chi.URLParam(r, "id"), chi.URLParam(r, "caseId"), in)
	if err != nil {
		s.employeeTestFail(w, err)
		return
	}
	status := http.StatusOK
	if r.Method == http.MethodPost {
		status = http.StatusCreated
	}
	writeJSON(w, status, c)
}

func (s *server) employeeTestDeleteCase(w http.ResponseWriter, r *http.Request) {
	if err := s.EmployeeTests.DeleteCase(r.Context(), s.actor(r), chi.URLParam(r, "id"), chi.URLParam(r, "caseId")); err != nil {
		s.employeeTestFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) employeeTestEstimate(w http.ResponseWriter, r *http.Request) {
	e, err := s.EmployeeTests.Estimate(r.Context(), chi.URLParam(r, "id"))
	if err != nil {
		s.employeeTestFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, e)
}

func (s *server) employeeTestRun(w http.ResponseWriter, r *http.Request) {
	var in employeetest.StartInput
	if r.ContentLength != 0 {
		if err := s.decode(w, r, &in); err != nil {
			s.fail(w, err)
			return
		}
	}
	p, err := s.EmployeeTests.Start(r.Context(), s.actor(r), chi.URLParam(r, "id"), in)
	if err != nil {
		s.employeeTestFail(w, err)
		return
	}
	writeJSON(w, http.StatusAccepted, p)
}
