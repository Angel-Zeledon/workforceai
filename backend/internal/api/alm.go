package api

import (
	"context"
	"errors"
	"net/http"
	"strconv"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/agenthistory"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/evalcenter"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/promotion"
)

// Evaluation center, environments and promotion (internal/evalcenter, internal/promotion):
//
//	GET    /eval-sets                                 the sets the viewer may see (the cases only to whoever manages the department)
//	POST   /eval-sets                                 {office_id, agent_id?, name, description, cases[]}  who manages that department
//	GET    /eval-sets/{id}      PUT /eval-sets/{id}   DELETE /eval-sets/{id}
//	GET    /agents/{id}/evals                         the sets that apply to the agent, the run going now and the latest runs
//	GET    /agents/{id}/evals/runs?set_id&limit       history (newest first)
//	POST   /agents/{id}/evals/{setId}/estimate        the most a run would cost, and whether the budget allows it
//	POST   /agents/{id}/evals/{setId}/run             {"max_usd"}: runs every case in REHEARSAL (nothing external executes); 202
//	GET    /eval-runs/{id}                            one run
//	GET    /eval-runs/compare?a=&b=                   two runs of the same set and agent side by side
//
//	GET    /agents/{id}/environments                  draft / test / production, the gate, what waits, the rollback targets, the history
//	POST   /agents/{id}/environments/test             {note}  the draft goes to test (whoever manages the agent)
//	POST   /agents/{id}/environments/production       {note}  asks to publish what is in test
//	POST   /agents/{id}/environments/rollback         {version, note}  asks to bring production back to a version it held
//	PUT    /agents/{id}/environments/{env}/bindings   {connector, connection_id}   DELETE .../bindings/{connector}
//	GET    /promotions?status=pending                 what the viewer decides
//	POST   /promotions/{id}/approve|reject|cancel     {note, override, reason}
//	GET    /promotion-requirements   POST   DELETE /promotion-requirements/{id}   mandatory evaluations of a department
//
// What a person may do follows the department tree: whoever manages the agent's department (its leader, the leader of a
// department above it, or the direction for General) decides promotions and writes requirements; only the direction
// overrides a failing gate; nobody decides what they asked for or wrote. A set of another branch never runs.

func (s *server) mountALM(r chi.Router) {
	read := s.can(auth.PermAgentsRead)
	if s.EvalCenter != nil {
		r.With(read).Get("/eval-sets", s.listEvalSets)
		r.With(read).Post("/eval-sets", s.createEvalSet)
		r.With(read).Get("/eval-sets/{id}", s.getEvalSet)
		r.With(read).Put("/eval-sets/{id}", s.updateEvalSet)
		r.With(read).Delete("/eval-sets/{id}", s.deleteEvalSet)
		r.With(read, s.workAgent).Get("/agents/{id}/evals", s.agentEvals)
		r.With(read, s.workAgent).Get("/agents/{id}/evals/runs", s.agentEvalRuns)
		r.With(read, s.workAgent, s.employeeTestEditor).Post("/agents/{id}/evals/{setId}/estimate", s.estimateEval)
		r.With(read, s.workAgent, s.employeeTestEditor).Post("/agents/{id}/evals/{setId}/run", s.runEval)
		r.With(read).Get("/eval-runs/compare", s.compareEvalRuns)
		r.With(read).Get("/eval-runs/{id}", s.getEvalRun)
	}
	if s.Promotion != nil {
		r.With(read, s.structAgent).Get("/agents/{id}/environments", s.agentEnvironments)
		r.With(read, s.structAgent).Post("/agents/{id}/environments/test", s.promoteToTest)
		r.With(read, s.structAgent).Post("/agents/{id}/environments/production", s.requestProduction)
		r.With(read, s.structAgent).Post("/agents/{id}/environments/rollback", s.requestRollback)
		r.With(read, s.structAgent).Put("/agents/{id}/environments/{env}/bindings", s.putEnvBinding)
		r.With(read, s.structAgent).Delete("/agents/{id}/environments/{env}/bindings/{connector}", s.deleteEnvBinding)
		r.With(read).Get("/promotions", s.listPromotions)
		r.With(read).Post("/promotions/{id}/approve", s.approvePromotion)
		r.With(read).Post("/promotions/{id}/reject", s.rejectPromotion)
		r.With(read).Post("/promotions/{id}/cancel", s.cancelPromotion)
		r.With(read).Get("/promotion-requirements", s.listPromotionRequirements)
		r.With(read).Post("/promotion-requirements", s.setPromotionRequirement)
		r.With(read).Delete("/promotion-requirements/{id}", s.deletePromotionRequirement)
	}
}

// ---- who may do what ----

// almModel is the department tree for the viewer (nil without offices: then the administrators decide everything).
func (s *server) almModel(r *http.Request) (*offices.Model, offices.Viewer, error) {
	v := s.viewer(r)
	if s.Offices == nil {
		return nil, v, nil
	}
	m, err := s.Offices.Model(r.Context(), s.org(r))
	return m, v, err
}

// manages: the viewer manages the department (its leader, the leader of one above it, the direction; General: the direction).
func almManages(m *offices.Model, v offices.Viewer, office string) bool {
	if m == nil {
		return v.Admin
	}
	return m.CanAdminister(v, office)
}

// almEnters: the viewer may know the department's sets exist (an open one, or one of theirs).
func almEnters(m *offices.Model, v offices.Viewer, office string) bool {
	if m == nil {
		return v.Admin
	}
	return m.CanEnter(v, office)
}

func almAgentOffice(m *offices.Model, agentID string) string {
	if m == nil {
		return offices.GeneralID
	}
	return m.Agent(agentID).OfficeID
}

// almDecider is who decides promotions of an agent: its department's leader (or above), or the direction for General.
func (s *server) almDecider(r *http.Request, m *offices.Model, v offices.Viewer, agentID string) promotion.Decider {
	return promotion.Decider{Actor: s.actor(r), MayDecide: almManages(m, v, almAgentOffice(m, agentID)), Direction: v.Admin, Solo: !s.AuthEnabled,
		SoleApprover: s.almSole(r, m, agentID)}
}

// almSole reports whether nobody but the caller could decide a promotion of the agent: they hold the direction of the
// business and no other person holds it or leads the agent's branch (same idea as offices.NoOtherApprover). It fails
// closed: when the members cannot be read the exception does not apply.
func (s *server) almSole(r *http.Request, m *offices.Model, agentID string) bool {
	if !s.AuthEnabled || s.Auth == nil {
		return false
	}
	p, ok := auth.PrincipalFrom(r.Context())
	if !ok || !p.HasAnyFunction(auth.FuncBusiness) {
		return false
	}
	members, err := s.Auth.ListMembers(r.Context(), p)
	if err != nil {
		return false
	}
	office := almAgentOffice(m, agentID)
	for _, mb := range members {
		if mb.UserID == p.UserID {
			continue
		}
		for _, f := range mb.Functions {
			if f == auth.FuncBusiness {
				return false
			}
		}
		if m != nil && almManages(m, offices.Viewer{UserID: mb.UserID}, office) {
			return false
		}
	}
	return true
}

func (s *server) almFail(w http.ResponseWriter, err error) {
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
	code := evalcenter.CodeOf(err)
	if code == "" {
		code = promotion.CodeOf(err)
	}
	if code == "" {
		code = map[int]string{404: "not_found", 409: "conflict", 403: "forbidden", 400: "invalid"}[status]
	}
	out := map[string]any{"code": code, "error": err.Error()}
	var pe *promotion.Error
	if errors.As(err, &pe) {
		out["error"] = pe.Msg
		if pe.Gate != nil {
			out["gate"] = pe.Gate
		}
	}
	var ee *evalcenter.Error
	if errors.As(err, &ee) {
		out["error"] = ee.Msg
	}
	writeJSON(w, status, out)
}

// ---- evaluation sets ----

type evalSetOut struct {
	ID          string `json:"id"`
	OfficeID    string `json:"office_id"`
	OfficeName  string `json:"office_name"`
	AgentID     string `json:"agent_id"`
	Name        string `json:"name"`
	Description string `json:"description"`
	CaseCount   int    `json:"case_count"`
	Revision    int    `json:"revision"`
	// Cases only for whoever manages the department; the others see that the set exists and how big it is.
	Cases     []evalcenter.Case `json:"cases"`
	CanEdit   bool              `json:"can_edit"`
	UpdatedBy string            `json:"updated_by"`
	UpdatedAt string            `json:"updated_at"`
}

func (s *server) evalSetOut(m *offices.Model, v offices.Viewer, set evalcenter.Set) (evalSetOut, bool) {
	edit := almManages(m, v, set.OfficeID)
	if !edit && !almEnters(m, v, set.OfficeID) {
		return evalSetOut{}, false
	}
	o := evalSetOut{ID: set.ID, OfficeID: set.OfficeID, AgentID: set.AgentID, Name: set.Name, Description: set.Description, CaseCount: len(set.Cases),
		Revision: set.Revision, Cases: []evalcenter.Case{}, CanEdit: edit, UpdatedBy: set.UpdatedBy, UpdatedAt: set.UpdatedAt.Format("2006-01-02T15:04:05Z")}
	if m != nil {
		if of, ok := m.Office(set.OfficeID); ok {
			o.OfficeName = of.Name
		}
	}
	if edit {
		o.Cases = set.Cases
	}
	return o, true
}

func (s *server) listEvalSets(w http.ResponseWriter, r *http.Request) {
	m, v, err := s.almModel(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	all, err := s.EvalCenter.Sets(r.Context())
	if err != nil {
		s.almFail(w, err)
		return
	}
	out := []evalSetOut{}
	for _, set := range all {
		if o, ok := s.evalSetOut(m, v, set); ok {
			out = append(out, o)
		}
	}
	writeJSON(w, http.StatusOK, list(out))
}

func (s *server) createEvalSet(w http.ResponseWriter, r *http.Request) {
	var in evalcenter.SetInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	m, v, err := s.almModel(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	if !almManages(m, v, in.OfficeID) {
		codeErr(w, http.StatusForbidden, "forbidden", "only whoever manages the department can write its evaluation sets")
		return
	}
	set, err := s.EvalCenter.SaveSet(r.Context(), s.actor(r), "", in)
	if err != nil {
		s.almFail(w, err)
		return
	}
	o, _ := s.evalSetOut(m, v, set)
	writeJSON(w, http.StatusCreated, o)
}

// evalSetFor loads a set the viewer may enter (404 otherwise) and says whether they manage it.
func (s *server) evalSetFor(w http.ResponseWriter, r *http.Request) (evalcenter.Set, *offices.Model, offices.Viewer, bool) {
	m, v, err := s.almModel(r)
	if err != nil {
		s.fail(w, err)
		return evalcenter.Set{}, nil, v, false
	}
	set, err := s.EvalCenter.GetSet(r.Context(), chi.URLParam(r, "id"))
	if err != nil || !almEnters(m, v, set.OfficeID) && !almManages(m, v, set.OfficeID) {
		s.almFail(w, notFound("evaluation set", chi.URLParam(r, "id")))
		return evalcenter.Set{}, nil, v, false
	}
	return set, m, v, true
}

func (s *server) getEvalSet(w http.ResponseWriter, r *http.Request) {
	set, m, v, ok := s.evalSetFor(w, r)
	if !ok {
		return
	}
	o, _ := s.evalSetOut(m, v, set)
	writeJSON(w, http.StatusOK, o)
}

func (s *server) updateEvalSet(w http.ResponseWriter, r *http.Request) {
	var in evalcenter.SetInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	set, m, v, ok := s.evalSetFor(w, r)
	if !ok {
		return
	}
	if !almManages(m, v, set.OfficeID) {
		codeErr(w, http.StatusForbidden, "forbidden", "only whoever manages the department can edit its evaluation sets")
		return
	}
	saved, err := s.EvalCenter.SaveSet(r.Context(), s.actor(r), set.ID, in)
	if err != nil {
		s.almFail(w, err)
		return
	}
	o, _ := s.evalSetOut(m, v, saved)
	writeJSON(w, http.StatusOK, o)
}

func (s *server) deleteEvalSet(w http.ResponseWriter, r *http.Request) {
	set, m, v, ok := s.evalSetFor(w, r)
	if !ok {
		return
	}
	if !almManages(m, v, set.OfficeID) {
		codeErr(w, http.StatusForbidden, "forbidden", "only whoever manages the department can delete its evaluation sets")
		return
	}
	if err := s.EvalCenter.DeleteSet(r.Context(), s.actor(r), set.ID); err != nil {
		s.almFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---- runs ----

// redactRun hides the content of the cases of a set whose department the viewer does not manage: the score and the verdicts
// say how the agent did, the questions and answers of another department's set stay with that department.
func redactRun(run evalcenter.Run) evalcenter.Run {
	rs := make([]evalcenter.CaseResult, len(run.Results))
	for i, c := range run.Results {
		rs[i] = evalcenter.CaseResult{CaseID: c.CaseID, Title: "Caso " + strconv.Itoa(i+1), Verdict: c.Verdict, Code: c.Code, Checks: []evalcenter.CheckResult{},
			Would: []evalcenter.Would{}, CostUSD: c.CostUSD, Duration: c.Duration, At: c.At}
	}
	run.Results = rs
	return run
}

func (s *server) runsFor(m *offices.Model, v offices.Viewer, runs []evalcenter.Run) []evalcenter.Run {
	out := make([]evalcenter.Run, 0, len(runs))
	for _, run := range runs {
		if !almManages(m, v, run.SetOffice) {
			run = redactRun(run)
		}
		out = append(out, run)
	}
	return out
}

func (s *server) agentEvals(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	m, v, err := s.almModel(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	sets, err := s.EvalCenter.SetsFor(r.Context(), id)
	if err != nil {
		s.almFail(w, err)
		return
	}
	outs := []evalSetOut{}
	for _, set := range sets {
		if o, ok := s.evalSetOut(m, v, set); ok {
			outs = append(outs, o)
		} else { // a set from above that applies to this agent: its name and size, never its cases
			outs = append(outs, evalSetOut{ID: set.ID, OfficeID: set.OfficeID, AgentID: set.AgentID, Name: set.Name, CaseCount: len(set.Cases), Revision: set.Revision, Cases: []evalcenter.Case{}})
		}
	}
	runs, err := s.EvalCenter.Runs(r.Context(), id, "", 20)
	if err != nil {
		s.almFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"sets": outs, "running": s.EvalCenter.Running(r.Context(), id), "runs": s.runsFor(m, v, runs)})
}

func (s *server) agentEvalRuns(w http.ResponseWriter, r *http.Request) {
	m, v, err := s.almModel(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	limit, _ := strconv.Atoi(r.URL.Query().Get("limit"))
	runs, err := s.EvalCenter.Runs(r.Context(), chi.URLParam(r, "id"), r.URL.Query().Get("set_id"), limit)
	if err != nil {
		s.almFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, list(s.runsFor(m, v, runs)))
}

func (s *server) estimateEval(w http.ResponseWriter, r *http.Request) {
	e, err := s.EvalCenter.Estimate(r.Context(), chi.URLParam(r, "id"), chi.URLParam(r, "setId"))
	if err != nil {
		s.almFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, e)
}

func (s *server) runEval(w http.ResponseWriter, r *http.Request) {
	var in evalcenter.StartInput
	if r.ContentLength != 0 {
		if err := s.decode(w, r, &in); err != nil {
			s.fail(w, err)
			return
		}
	}
	p, err := s.EvalCenter.Start(r.Context(), s.actor(r), chi.URLParam(r, "id"), chi.URLParam(r, "setId"), in)
	if err != nil {
		s.almFail(w, err)
		return
	}
	writeJSON(w, http.StatusAccepted, p)
}

// runVisible loads a run and checks the viewer sees the work of its agent (404 otherwise).
func (s *server) runVisible(w http.ResponseWriter, r *http.Request, id string) (evalcenter.Run, bool) {
	run, err := s.EvalCenter.GetRun(r.Context(), id)
	if err != nil {
		s.almFail(w, err)
		return run, false
	}
	ws := s.work(r)
	if err := ws.load(); err != nil {
		s.fail(w, err)
		return run, false
	}
	if !ws.agent(run.AgentID) {
		s.almFail(w, notFound("evaluation run", id))
		return run, false
	}
	return run, true
}

func (s *server) getEvalRun(w http.ResponseWriter, r *http.Request) {
	run, ok := s.runVisible(w, r, chi.URLParam(r, "id"))
	if !ok {
		return
	}
	m, v, err := s.almModel(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, s.runsFor(m, v, []evalcenter.Run{run})[0])
}

func (s *server) compareEvalRuns(w http.ResponseWriter, r *http.Request) {
	a, ok := s.runVisible(w, r, r.URL.Query().Get("a"))
	if !ok {
		return
	}
	if _, ok := s.runVisible(w, r, r.URL.Query().Get("b")); !ok {
		return
	}
	cmp, err := s.EvalCenter.Compare(r.Context(), a.ID, r.URL.Query().Get("b"))
	if err != nil {
		s.almFail(w, err)
		return
	}
	m, v, err := s.almModel(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	if !almManages(m, v, a.SetOffice) { // the titles of the cases belong to the set's department
		for i := range cmp.Cases {
			cmp.Cases[i].Title = "Caso " + strconv.Itoa(i+1)
		}
		cmp.A, cmp.B = redactRun(cmp.A), redactRun(cmp.B)
	}
	writeJSON(w, http.StatusOK, cmp)
}

// ---- environments and promotion ----

type envOut struct {
	promotion.State
	CanRequest  bool `json:"can_request"`
	CanDecide   bool `json:"can_decide"`
	CanOverride bool `json:"can_override"`
	// SoleApprover: the viewer is the only person who could decide (they may approve their own request with a written reason).
	SoleApprover    bool                  `json:"sole_approver"`
	RollbackTargets []int                 `json:"rollback_targets"`
	History         []promotion.Promotion `json:"history"`
}

func (s *server) agentEnvironments(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	m, v, err := s.almModel(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	st, err := s.Promotion.State(r.Context(), id)
	if err != nil {
		s.almFail(w, err)
		return
	}
	out := envOut{State: st, RollbackTargets: []int{}, History: []promotion.Promotion{}}
	out.CanRequest = s.mayManageStay(m, v, id)
	d := s.almDecider(r, m, v, id)
	out.CanDecide, out.CanOverride = d.MayDecide, d.MayDecide && d.Direction
	out.SoleApprover = d.MayDecide && d.Direction && d.SoleApprover
	if out.RollbackTargets, err = s.Promotion.RollbackTargets(r.Context(), id); err != nil {
		s.almFail(w, err)
		return
	}
	if out.History, err = s.Promotion.History(r.Context(), id, 20); err != nil {
		s.almFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

// mayRequest: whoever manages the agent (the direction, the leader of its department, the person who answers for it).
func (s *server) mayRequest(w http.ResponseWriter, r *http.Request) bool {
	m, v, err := s.almModel(r)
	if err != nil {
		s.fail(w, err)
		return false
	}
	if !s.mayManageStay(m, v, chi.URLParam(r, "id")) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the direction, the leader of the department or the person who answers for the agent can move it between environments")
		return false
	}
	return true
}

type noteIn struct {
	Note    string `json:"note"`
	Version int    `json:"version"`
}

func (s *server) promoteToTest(w http.ResponseWriter, r *http.Request) {
	var in noteIn
	if err := s.decodeOptional(w, r, &in); err != nil || !s.mayRequest(w, r) {
		if err != nil {
			s.fail(w, err)
		}
		return
	}
	p, err := s.Promotion.SendToTest(r.Context(), s.actor(r), chi.URLParam(r, "id"), in.Note)
	if err != nil {
		s.almFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, p)
}

func (s *server) requestProduction(w http.ResponseWriter, r *http.Request) {
	var in noteIn
	if err := s.decodeOptional(w, r, &in); err != nil || !s.mayRequest(w, r) {
		if err != nil {
			s.fail(w, err)
		}
		return
	}
	p, err := s.Promotion.RequestProduction(r.Context(), s.actor(r), chi.URLParam(r, "id"), in.Note)
	if err != nil {
		s.almFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, p)
}

func (s *server) requestRollback(w http.ResponseWriter, r *http.Request) {
	var in noteIn
	if err := s.decode(w, r, &in); err != nil || !s.mayRequest(w, r) {
		if err != nil {
			s.fail(w, err)
		}
		return
	}
	p, err := s.Promotion.RequestRollback(r.Context(), s.actor(r), chi.URLParam(r, "id"), in.Version, in.Note)
	if err != nil {
		s.almFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, p)
}

type bindingIn struct {
	Connector    string `json:"connector"`
	ConnectionID string `json:"connection_id"`
}

// mayBind: the test connections are set by whoever manages the agent; the production ones by whoever decides its promotions
// (a production connection changes what the agent really touches).
func (s *server) mayBind(w http.ResponseWriter, r *http.Request) bool {
	id, env := chi.URLParam(r, "id"), chi.URLParam(r, "env")
	m, v, err := s.almModel(r)
	if err != nil {
		s.fail(w, err)
		return false
	}
	ok := s.mayManageStay(m, v, id)
	if env == promotion.EnvProduction {
		ok = almManages(m, v, almAgentOffice(m, id))
	}
	if !ok {
		codeErr(w, http.StatusForbidden, "forbidden", "you cannot change the connections of this environment")
	}
	return ok
}

func (s *server) putEnvBinding(w http.ResponseWriter, r *http.Request) {
	var in bindingIn
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	if !s.mayBind(w, r) {
		return
	}
	b, err := s.Promotion.SetBinding(r.Context(), s.actor(r), chi.URLParam(r, "id"), chi.URLParam(r, "env"), in.Connector, in.ConnectionID)
	if err != nil {
		s.almFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, b)
}

func (s *server) deleteEnvBinding(w http.ResponseWriter, r *http.Request) {
	if !s.mayBind(w, r) {
		return
	}
	if err := s.Promotion.RemoveBinding(r.Context(), s.actor(r), chi.URLParam(r, "id"), chi.URLParam(r, "env"), chi.URLParam(r, "connector")); err != nil {
		s.almFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// promotionFor loads a promotion whose agent the viewer sees as structure (404 otherwise).
func (s *server) promotionFor(w http.ResponseWriter, r *http.Request) (promotion.Promotion, *offices.Model, offices.Viewer, bool) {
	m, v, err := s.almModel(r)
	if err != nil {
		s.fail(w, err)
		return promotion.Promotion{}, nil, v, false
	}
	p, err := s.Promotion.Get(r.Context(), chi.URLParam(r, "id"))
	if err != nil {
		s.almFail(w, err)
		return p, nil, v, false
	}
	ws := s.work(r)
	if err := ws.load(); err != nil || !ws.structure(p.AgentID) {
		s.almFail(w, notFound("promotion", p.ID))
		return p, nil, v, false
	}
	return p, m, v, true
}

func (s *server) listPromotions(w http.ResponseWriter, r *http.Request) {
	m, v, err := s.almModel(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	pend, err := s.Promotion.Pending(r.Context())
	if err != nil {
		s.almFail(w, err)
		return
	}
	out := []promotion.Promotion{}
	for _, p := range pend {
		if almManages(m, v, almAgentOffice(m, p.AgentID)) || p.RequestedBy == s.actor(r) {
			out = append(out, p)
		}
	}
	writeJSON(w, http.StatusOK, list(out))
}

type decisionIn struct {
	Note     string `json:"note"`
	Override bool   `json:"override"`
	Reason   string `json:"reason"`
}

func (s *server) approvePromotion(w http.ResponseWriter, r *http.Request) {
	var in decisionIn
	if err := s.decodeOptional(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	p, m, v, ok := s.promotionFor(w, r)
	if !ok {
		return
	}
	d := s.almDecider(r, m, v, p.AgentID)
	ai := promotion.ApproveInput{ID: p.ID, Decider: d, Note: in.Note, Override: in.Override, Reason: in.Reason}
	if p.Kind == promotion.KindRollback {
		if !s.canRestore(r) {
			codeErr(w, http.StatusForbidden, "forbidden", "you need the right to change agents to bring a version back")
			return
		}
		ai.Restore = s.restoreForPromotion(r, p.AgentID)
	}
	got, err := s.Promotion.Approve(r.Context(), ai)
	if err != nil {
		s.almFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, got)
}

// restoreForPromotion brings a version back through the history service with the approver's own rights (every field goes
// through the service that owns it, never to something freer).
func (s *server) restoreForPromotion(r *http.Request, agentID string) func(ctx context.Context, version int) (promotion.VersionInfo, bool, error) {
	return func(ctx context.Context, version int) (promotion.VersionInfo, bool, error) {
		if s.History == nil {
			return promotion.VersionInfo{}, false, errors.New("history unavailable")
		}
		cause := agenthistory.Cause{Actor: s.actor(r)}
		if !agenthistory.IsMachine(cause.Actor) && cause.Actor != "user" {
			cause.ActorName = s.authorName(ctx)
		}
		res, err := s.History.Restore(ctx, s.org(r), agentID, version, cause, historyExec{s: s, r: r}, s.planEnv(r, agentID))
		if err != nil {
			return promotion.VersionInfo{}, false, err
		}
		cur, err := ALMVersions(s.History).Current(ctx, s.org(r), agentID, cause.Actor)
		if err != nil {
			return promotion.VersionInfo{}, false, err
		}
		return cur, len(res.Skipped) > 0, nil
	}
}

func (s *server) rejectPromotion(w http.ResponseWriter, r *http.Request) {
	var in decisionIn
	if err := s.decodeOptional(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	p, m, v, ok := s.promotionFor(w, r)
	if !ok {
		return
	}
	got, err := s.Promotion.Reject(r.Context(), s.almDecider(r, m, v, p.AgentID), p.ID, in.Note)
	if err != nil {
		s.almFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, got)
}

func (s *server) cancelPromotion(w http.ResponseWriter, r *http.Request) {
	p, m, v, ok := s.promotionFor(w, r)
	if !ok {
		return
	}
	got, err := s.Promotion.Cancel(r.Context(), s.almDecider(r, m, v, p.AgentID), p.ID)
	if err != nil {
		s.almFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, got)
}

// ---- mandatory evaluations ----

func (s *server) listPromotionRequirements(w http.ResponseWriter, r *http.Request) {
	m, v, err := s.almModel(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	all, err := s.Promotion.Requirements(r.Context())
	if err != nil {
		s.almFail(w, err)
		return
	}
	out := []promotion.Requirement{}
	for _, q := range all {
		if almManages(m, v, q.OfficeID) || almEnters(m, v, q.OfficeID) {
			out = append(out, q)
		}
	}
	writeJSON(w, http.StatusOK, list(out))
}

type requirementIn struct {
	OfficeID string `json:"office_id"`
	SetID    string `json:"set_id"`
	MinScore int    `json:"min_score"`
	Note     string `json:"note"`
}

func (s *server) setPromotionRequirement(w http.ResponseWriter, r *http.Request) {
	var in requirementIn
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	m, v, err := s.almModel(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	if !almManages(m, v, in.OfficeID) {
		codeErr(w, http.StatusForbidden, "forbidden", "only whoever manages the department can require evaluations of it")
		return
	}
	q, err := s.Promotion.SetRequirement(r.Context(), s.actor(r), in.OfficeID, in.SetID, in.MinScore, in.Note)
	if err != nil {
		s.almFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, q)
}

func (s *server) deletePromotionRequirement(w http.ResponseWriter, r *http.Request) {
	m, v, err := s.almModel(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	q, err := s.Promotion.GetRequirement(r.Context(), chi.URLParam(r, "id"))
	if err != nil || !almEnters(m, v, q.OfficeID) && !almManages(m, v, q.OfficeID) {
		s.almFail(w, notFound("requirement", chi.URLParam(r, "id")))
		return
	}
	if !almManages(m, v, q.OfficeID) {
		codeErr(w, http.StatusForbidden, "forbidden", "only whoever manages the department can remove its requirements")
		return
	}
	if err := s.Promotion.RemoveRequirement(r.Context(), s.actor(r), q.ID); err != nil {
		s.almFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}
