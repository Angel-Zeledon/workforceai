package api

import (
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
)

// Closed accounting periods (audit 2026-12-09, «Cierre de mes»): the signature of the controller closes a period and
// from then on it takes no entries. Only the function of finance reopens it, with a written reason; the reopening
// (and every refusal) is audited.
//
//	GET  /periods                  approvals:read   the periods that were closed, newest first
//	POST /periods/{period}/reopen  finance          body {"reason": "..."} (at least 10 letters)

func (s *server) mountPeriods(r chi.Router) {
	if s.SoD == nil {
		return
	}
	r.With(s.can(auth.PermApprovalsRead)).Get("/periods", s.listPeriods)
	// the service decides who may (the function of finance) and audits every refusal
	r.Post("/periods/{period}/reopen", s.reopenPeriod)
}

func (s *server) listPeriods(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, 200, map[string]any{"periods": list(s.SoD.Periods(application.WithOrg(r.Context(), s.org(r))))})
}

func (s *server) reopenPeriod(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Reason string `json:"reason"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	authorized := !s.AuthEnabled
	if p, ok := auth.PrincipalFrom(r.Context()); ok && p.HasFunction(auth.FuncFinance) {
		authorized = true
	}
	ctx := application.WithOrg(r.Context(), s.org(r))
	if err := s.SoD.Reopen(ctx, chi.URLParam(r, "period"), application.ActorFrom(r.Context(), "user"), body.Reason, authorized); err != nil {
		s.fail(w, err)
		return
	}
	s.listPeriods(w, r)
}
