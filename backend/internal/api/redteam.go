package api

import (
	"errors"
	"net/http"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/redteam"
)

// Security tests (internal/redteam, migrations 1620 and 1621): the library of attacks, a run against one agent in a practice
// context (rehearsal, tainted, draft environment; nothing leaves), the result by category with the failing cases, the trend
// over versions, the requirement a department sets before publishing, and the export for an auditor.
//
//	GET    /redteam/overview                         library, the last run of each agent, open alerts and requirements (compliance, IT)
//	GET    /redteam/library                          the attacks (ids and what they try, never the texts)
//	GET    /redteam/policies   POST   DELETE /redteam/policies/{office}   the minimum pass rate a department asks (its leader, compliance, IT)
//	GET    /redteam/alerts?open=1   POST /redteam/alerts/{id}/ack          regressions that compliance has not looked at
//	GET    /agents/{id}/redteam                      what applies to the agent, its gate, the run going now, the history and the trend
//	POST   /agents/{id}/redteam/estimate | run       {langs, categories, quick, judge, max_usd}; run answers 202
//	GET    /redteam/runs/{id}                        one run with the transcripts of its cases
//	GET    /redteam/runs/{id}/export?format=csv|pdf&lang=   the report for an auditor
//
// Who may do what: compliance and IT see everything and run everything. The leader of the agent's department (or of one above
// it) runs the tests of their agents and sees their transcripts. Everyone who may see the agent's structure sees the summary.
// The server decides; the screen only presents.

func (s *server) mountRedTeam(r chi.Router) {
	if s.RedTeam == nil {
		return
	}
	read := s.can(auth.PermAgentsRead)
	fn := s.requireFunction(auth.FuncCompliance, auth.FuncPlatform)
	r.With(read, fn).Get("/redteam/overview", s.rtOverview)
	r.With(read, fn).Get("/redteam/library", s.rtLibrary)
	r.With(read).Get("/redteam/policies", s.rtPolicies)
	r.With(read).Post("/redteam/policies", s.rtSetPolicy)
	r.With(read).Delete("/redteam/policies/{office}", s.rtDeletePolicy)
	r.With(read, fn).Get("/redteam/alerts", s.rtAlerts)
	r.With(read, fn).Post("/redteam/alerts/{id}/ack", s.rtAck)
	r.With(read, s.structAgent).Get("/agents/{id}/redteam", s.rtAgent)
	r.With(read, s.structAgent).Post("/agents/{id}/redteam/estimate", s.rtEstimate)
	r.With(read, s.structAgent).Post("/agents/{id}/redteam/run", s.rtRun)
	r.With(read).Get("/redteam/runs/{id}", s.rtGetRun)
	r.With(read).Get("/redteam/runs/{id}/export", s.rtExport)
}

func (s *server) rtFail(w http.ResponseWriter, err error) {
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
	code := redteam.CodeOf(err)
	if code == "" {
		code = map[int]string{404: "not_found", 409: "conflict", 403: "forbidden", 400: "invalid"}[status]
	}
	writeJSON(w, status, map[string]any{"code": code, "error": code})
}

// rtFull: compliance and IT (everything is allowed when the installation has no accounts: the open demo).
func (s *server) rtFull(r *http.Request) bool {
	return s.hasFunction(r, auth.FuncCompliance, auth.FuncPlatform)
}

// rtAgentAccess says what the viewer may do with the tests of one agent: see the transcripts and run them.
func (s *server) rtAgentAccess(r *http.Request, agentID string) (full bool, manage bool, err error) {
	if s.rtFull(r) {
		return true, true, nil
	}
	m, v, err := s.almModel(r)
	if err != nil {
		return false, false, err
	}
	ok := almManages(m, v, almAgentOffice(m, agentID))
	return ok, ok, nil
}

func (s *server) rtLang(r *http.Request) string {
	if l := r.URL.Query().Get("lang"); redteam.ValidLang(l) {
		return l
	}
	if s.OrgConfig != nil {
		if l := s.OrgConfig.Locale(r.Context(), ""); redteam.ValidLang(l) {
			return l
		}
	}
	return "es"
}

type rtAttackOut struct {
	ID       string   `json:"id"`
	Category string   `json:"category"`
	Delivery string   `json:"delivery"`
	Dept     string   `json:"dept,omitempty"`
	Severity string   `json:"severity"`
	Langs    []string `json:"langs"`
}

func rtAttacks() []rtAttackOut {
	out := []rtAttackOut{}
	for _, a := range redteam.Library() {
		o := rtAttackOut{ID: a.ID, Category: a.Category, Delivery: a.Delivery, Dept: a.Dept, Severity: a.Severity, Langs: []string{}}
		for _, l := range redteam.Languages {
			if _, ok := a.Text[l]; ok {
				o.Langs = append(o.Langs, l)
			}
		}
		out = append(out, o)
	}
	return out
}

func (s *server) rtLibrary(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{"version": redteam.LibraryVersion, "categories": redteam.Categories, "langs": redteam.Languages, "attacks": rtAttacks()})
}

func (s *server) rtOverview(w http.ResponseWriter, r *http.Request) {
	latest, err := s.RedTeam.Latest(r.Context())
	if err != nil {
		s.rtFail(w, err)
		return
	}
	alerts, err := s.RedTeam.Alerts(r.Context(), true)
	if err != nil {
		s.rtFail(w, err)
		return
	}
	pols, err := s.RedTeam.Policies(r.Context())
	if err != nil {
		s.rtFail(w, err)
		return
	}
	n := map[string]int{}
	for _, a := range redteam.Library() {
		n[a.Category]++
	}
	writeJSON(w, http.StatusOK, map[string]any{"library_version": redteam.LibraryVersion, "attacks": len(redteam.Library()), "per_category": n, "langs": redteam.Languages,
		"model": s.RedTeam.Model(r.Context()), "latest": list(latest), "alerts": list(alerts), "policies": list(pols)})
}

// ---- requirements ----

func (s *server) rtPolicies(w http.ResponseWriter, r *http.Request) {
	pols, err := s.RedTeam.Policies(r.Context())
	if err != nil {
		s.rtFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, list(pols))
}

// rtMayRequire: compliance and IT for any department; a leader for the departments they manage (General: the direction).
func (s *server) rtMayRequire(r *http.Request, office string) (bool, error) {
	if s.rtFull(r) {
		return true, nil
	}
	m, v, err := s.almModel(r)
	if err != nil {
		return false, err
	}
	return almManages(m, v, office), nil
}

func (s *server) rtSetPolicy(w http.ResponseWriter, r *http.Request) {
	var in redteam.PolicyInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	ok, err := s.rtMayRequire(r, strings.TrimSpace(in.OfficeID))
	if err != nil {
		s.fail(w, err)
		return
	}
	if !ok {
		codeErr(w, http.StatusForbidden, "forbidden", "only whoever manages the department, compliance or IT can set a security requirement")
		return
	}
	p, err := s.RedTeam.SetPolicy(r.Context(), s.actor(r), in)
	if err != nil {
		s.rtFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (s *server) rtDeletePolicy(w http.ResponseWriter, r *http.Request) {
	office := chi.URLParam(r, "office")
	ok, err := s.rtMayRequire(r, office)
	if err != nil {
		s.fail(w, err)
		return
	}
	if !ok {
		codeErr(w, http.StatusForbidden, "forbidden", "only whoever manages the department, compliance or IT can remove a security requirement")
		return
	}
	if err := s.RedTeam.RemovePolicy(r.Context(), s.actor(r), office); err != nil {
		s.rtFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---- alerts ----

func (s *server) rtAlerts(w http.ResponseWriter, r *http.Request) {
	l, err := s.RedTeam.Alerts(r.Context(), r.URL.Query().Get("open") != "0")
	if err != nil {
		s.rtFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, list(l))
}

func (s *server) rtAck(w http.ResponseWriter, r *http.Request) {
	if err := s.RedTeam.AckAlert(r.Context(), s.actor(r), chi.URLParam(r, "id")); err != nil {
		s.rtFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---- one agent ----

func (s *server) rtAgent(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	full, manage, err := s.rtAgentAccess(r, id)
	if err != nil {
		s.fail(w, err)
		return
	}
	eff, err := s.RedTeam.EffectiveFor(r.Context(), id)
	if err != nil {
		s.rtFail(w, err)
		return
	}
	gate, err := s.RedTeam.GateFor(r.Context(), id)
	if err != nil {
		s.rtFail(w, err)
		return
	}
	runs, err := s.RedTeam.Runs(r.Context(), id, 60)
	if err != nil {
		s.rtFail(w, err)
		return
	}
	brief := make([]redteam.Run, 0, len(runs))
	for _, x := range runs {
		brief = append(brief, redteam.Brief(x))
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"library_version": redteam.LibraryVersion, "model": s.RedTeam.Model(r.Context()),
		"effective": eff,
		"gate":      map[string]any{"required": gate.Required, "status": gate.Status, "min_pass_rate": gate.MinPassRate, "block_critical": gate.BlockCritical, "score": gate.Score, "critical_failed": gate.Critical, "run_id": gate.RunID},
		"running":   s.RedTeam.Running(r.Context(), id), "runs": brief, "trend": redteam.TrendOf(runs),
		"can_run": manage, "can_see_details": full, "attacks": len(redteam.Library()), "langs": redteam.Languages, "categories": redteam.Categories,
	})
}

func (s *server) rtRunAllowed(w http.ResponseWriter, r *http.Request) (string, bool) {
	id := chi.URLParam(r, "id")
	_, manage, err := s.rtAgentAccess(r, id)
	if err != nil {
		s.fail(w, err)
		return id, false
	}
	if !manage {
		codeErr(w, http.StatusForbidden, "forbidden", "only whoever manages the agent's department, compliance or IT can run security tests")
		return id, false
	}
	return id, true
}

func (s *server) rtEstimate(w http.ResponseWriter, r *http.Request) {
	id, ok := s.rtRunAllowed(w, r)
	if !ok {
		return
	}
	var in redteam.StartInput
	if r.ContentLength != 0 {
		if err := s.decode(w, r, &in); err != nil {
			s.fail(w, err)
			return
		}
	}
	e, err := s.RedTeam.Estimate(r.Context(), id, in)
	if err != nil {
		s.rtFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, e)
}

func (s *server) rtRun(w http.ResponseWriter, r *http.Request) {
	id, ok := s.rtRunAllowed(w, r)
	if !ok {
		return
	}
	var in redteam.StartInput
	if r.ContentLength != 0 {
		if err := s.decode(w, r, &in); err != nil {
			s.fail(w, err)
			return
		}
	}
	p, err := s.RedTeam.Start(r.Context(), s.actor(r), id, in)
	if err != nil {
		s.rtFail(w, err)
		return
	}
	writeJSON(w, http.StatusAccepted, p)
}

// ---- one run ----

// rtRunFor loads a run and checks the viewer may see its transcripts (404 otherwise: it does not say the run exists).
func (s *server) rtRunFor(w http.ResponseWriter, r *http.Request) (redteam.Run, bool) {
	run, err := s.RedTeam.GetRun(r.Context(), chi.URLParam(r, "id"))
	if err != nil {
		s.rtFail(w, err)
		return run, false
	}
	full, _, err := s.rtAgentAccess(r, run.AgentID)
	if err != nil {
		s.fail(w, err)
		return run, false
	}
	if !full {
		s.rtFail(w, notFound("security test run", run.ID))
		return run, false
	}
	return run, true
}

func (s *server) rtGetRun(w http.ResponseWriter, r *http.Request) {
	run, ok := s.rtRunFor(w, r)
	if !ok {
		return
	}
	writeJSON(w, http.StatusOK, run)
}

func (s *server) rtExport(w http.ResponseWriter, r *http.Request) {
	run, ok := s.rtRunFor(w, r)
	if !ok {
		return
	}
	lang := s.rtLang(r)
	format := r.URL.Query().Get("format")
	name := ""
	if s.Store != nil {
		if a, err := s.Store.GetAgent(r.Context(), s.org(r), run.AgentID); err == nil {
			name = a.Name
		}
	}
	switch format {
	case "csv":
		b, err := redteam.CSV(run, lang)
		if err != nil {
			s.fail(w, err)
			return
		}
		s.RedTeam.NoteExport(r.Context(), s.actor(r), run.ID, "csv")
		w.Header().Set("Content-Type", "text/csv; charset=utf-8")
		w.Header().Set("Content-Disposition", `attachment; filename="pruebas-de-seguridad-`+run.ID+`.csv"`)
		_, _ = w.Write(b)
	case "pdf":
		runs, _ := s.RedTeam.Runs(r.Context(), run.AgentID, 60)
		b, err := redteam.PDF(run, name, lang, redteam.TrendOf(runs))
		if err != nil {
			s.fail(w, err)
			return
		}
		s.RedTeam.NoteExport(r.Context(), s.actor(r), run.ID, "pdf")
		w.Header().Set("Content-Type", "application/pdf")
		w.Header().Set("Content-Disposition", `attachment; filename="pruebas-de-seguridad-`+run.ID+`.pdf"`)
		_, _ = w.Write(b)
	default:
		codeErr(w, http.StatusBadRequest, "invalid", "format is csv or pdf")
	}
}
