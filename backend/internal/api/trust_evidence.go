package api

import (
	"fmt"
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/trust"
)

// Evidence for raising autonomy (docs/auditoria-negocio/modelo-de-trabajo.md, error 3):
//
//	GET  /trust/settings                                         agents:read   the organization's evidence rules and the platform's floors
//	PUT  /trust/settings                                         org:manage    {"min_cases","shadow_tasks","hasty_seconds"}: never under the floors
//	GET  /agents/{id}/shadow                                     agents:read   shadow mode: switch, agreement so far, the cases (a pending one without the proposal)
//	POST /agents/{id}/shadow/start                               (autonomy)    {"target"}: the agent proposes in rehearsal, nothing external runs
//	POST /agents/{id}/shadow/stop                                (autonomy)
//	POST /agents/{id}/shadow/next                                (autonomy)    the next task WITHOUT the proposal (the reading clock starts)
//	POST /agents/{id}/shadow/cases/{caseId}/answer               (autonomy)    {"answer"}: the person's own decision, locked; reveals the proposal
//	POST /agents/{id}/shadow/cases/{caseId}/compare              (autonomy)    {"agreed"}: do they coincide
//	POST /agents/{id}/employee-test/cases/from-approval          (autonomy)    {"approval_id"}: an approved or rejected outcome becomes a case
//
// Who may do what is decided by the services (a promotion is accepted by someone independent of the agent's responsible
// and of whoever wrote the cases; shadow answers only by people); the routes check visibility and the same right as
// changing the agent's autonomy.

func (s *server) mountTrustEvidence(r chi.Router) {
	read := s.can(auth.PermAgentsRead)
	if s.Trust != nil {
		r.With(read).Get("/trust/settings", s.trustSettingsGet)
		r.With(s.can(auth.PermOrgManage)).Put("/trust/settings", s.trustSettingsPut)
	}
	if s.TrustShadow != nil {
		r.With(read, s.workAgent).Get("/agents/{id}/shadow", s.shadowStatus)
		r.With(read, s.workAgent, s.employeeTestEditor).Post("/agents/{id}/shadow/start", s.shadowStart)
		r.With(read, s.workAgent, s.employeeTestEditor).Post("/agents/{id}/shadow/stop", s.shadowStop)
		r.With(read, s.workAgent, s.employeeTestEditor).Post("/agents/{id}/shadow/next", s.shadowNext)
		r.With(read, s.workAgent, s.employeeTestEditor).Post("/agents/{id}/shadow/cases/{caseId}/answer", s.shadowAnswer)
		r.With(read, s.workAgent, s.employeeTestEditor).Post("/agents/{id}/shadow/cases/{caseId}/compare", s.shadowCompare)
	}
	if s.EmployeeTests != nil {
		r.With(read, s.workAgent, s.employeeTestEditor).Post("/agents/{id}/employee-test/cases/from-approval", s.employeeTestFromApproval)
	}
}

// trustDeciderOrResponsible lets through the direction (agents:write and approvals:decide) and, for a proposal that lowers
// the level, the agent's responsible. The service applies the rule again when it decides.
func (s *server) trustDeciderOrResponsible(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if s.has(r, auth.PermAgentsWrite) && s.has(r, auth.PermApprovalsDecide) {
			next.ServeHTTP(w, r)
			return
		}
		p, err := s.Trust.Proposal(r.Context(), chi.URLParam(r, "id"))
		if err != nil {
			s.fail(w, err)
			return
		}
		if !s.Trust.MayDecideProposal(r.Context(), p) {
			codeErr(w, http.StatusForbidden, "forbidden", "only the direction, or the person responsible for the agent when the level goes down, can decide this")
			return
		}
		next.ServeHTTP(w, r)
	})
}

func (s *server) trustSettingsGet(w http.ResponseWriter, r *http.Request) {
	set, err := s.Trust.Settings(r.Context())
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"settings": set, "floors": map[string]int{"min_cases": trust.DefaultMinCases, "shadow_tasks": trust.MinShadowTasks,
		"hasty_seconds": 1, "max_hasty_seconds": trust.MaxHastySeconds}})
}

func (s *server) trustSettingsPut(w http.ResponseWriter, r *http.Request) {
	var in trust.Settings
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	set, err := s.Trust.SetSettings(r.Context(), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"settings": set})
}

func (s *server) shadowStatus(w http.ResponseWriter, r *http.Request) {
	st, err := s.TrustShadow.Status(r.Context(), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, st)
}

func (s *server) shadowStart(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Target int `json:"target"`
	}
	if r.ContentLength != 0 {
		if err := s.decode(w, r, &body); err != nil {
			s.fail(w, err)
			return
		}
	}
	st, err := s.TrustShadow.Start(r.Context(), chi.URLParam(r, "id"), body.Target)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, st)
}

func (s *server) shadowStop(w http.ResponseWriter, r *http.Request) {
	st, err := s.TrustShadow.Stop(r.Context(), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, st)
}

// shadowNext brings in the tasks the agent rehearsed and returns the next one to decide, without the agent's proposal.
func (s *server) shadowNext(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	if _, err := s.TrustShadow.Pull(r.Context(), id); err != nil {
		s.fail(w, err)
		return
	}
	c, err := s.TrustShadow.Next(r.Context(), id)
	if err != nil {
		s.fail(w, err)
		return
	}
	st, err := s.TrustShadow.Status(r.Context(), id)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"case": c, "status": st})
}

// shadowCase checks the case belongs to the agent of the route (another agent's case answers 404).
func (s *server) shadowCase(w http.ResponseWriter, r *http.Request) (string, bool) {
	caseID := chi.URLParam(r, "caseId")
	agent, err := s.TrustShadow.CaseAgent(r.Context(), caseID)
	if err != nil || agent != chi.URLParam(r, "id") {
		if err == nil {
			err = fmt.Errorf("%w: task", domain.ErrNotFound)
		}
		s.fail(w, err)
		return "", false
	}
	return caseID, true
}

func (s *server) shadowAnswer(w http.ResponseWriter, r *http.Request) {
	caseID, ok := s.shadowCase(w, r)
	if !ok {
		return
	}
	var body struct {
		Answer string `json:"answer"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	c, err := s.TrustShadow.Answer(r.Context(), caseID, body.Answer)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, c)
}

func (s *server) shadowCompare(w http.ResponseWriter, r *http.Request) {
	caseID, ok := s.shadowCase(w, r)
	if !ok {
		return
	}
	var body struct {
		Agreed bool `json:"agreed"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	c, err := s.TrustShadow.Compare(r.Context(), caseID, body.Agreed)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, c)
}

func (s *server) employeeTestFromApproval(w http.ResponseWriter, r *http.Request) {
	var body struct {
		ApprovalID string `json:"approval_id"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	c, err := s.EmployeeTests.CaseFromApproval(r.Context(), s.actor(r), chi.URLParam(r, "id"), body.ApprovalID)
	if err != nil {
		s.employeeTestFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, c)
}
