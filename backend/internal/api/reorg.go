package api

import (
	"errors"
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/reorg"
)

// Reorganisations (P9, docs/architecture/08-api.md): move an agent to another department and merge departments. Each
// has a preview (dry_run) and the change, audited as agent.moved_office / office.merged. The server decides who may:
// the direction, or for a move who leads both departments; a private department answers 404 to whoever is not in it.
// Deleting a department that still holds agents, people or work answers 409 destination_required (see orgchart.go).
func (s *server) mountReorg(r chi.Router) {
	if s.Reorg == nil {
		return
	}
	read := s.can(auth.PermAgentsRead)
	r.With(read, s.workAgent).Post("/agents/{id}/move", s.moveAgent)
	r.With(read).Post("/offices/{id}/merge", s.mergeOffice)
}

func (s *server) reorgActor(r *http.Request) reorg.Actor {
	v := s.viewer(r)
	return reorg.Actor{UserID: v.UserID, Admin: v.Admin, Open: !s.AuthEnabled}
}

// reorgFail maps reorganisation errors; the stable code (and what the department holds) travels in the body.
func (s *server) reorgFail(w http.ResponseWriter, err error, details any) {
	var re *reorg.Error
	if !errors.As(err, &re) {
		s.fail(w, err)
		return
	}
	status := http.StatusBadRequest
	switch {
	case errors.Is(err, domain.ErrNotFound):
		status = http.StatusNotFound
	case errors.Is(err, domain.ErrForbidden):
		status = http.StatusForbidden
	case errors.Is(err, domain.ErrConflict):
		status = http.StatusConflict
	}
	body := map[string]any{"code": re.Code, "error": re.Msg}
	if re.Details != nil {
		body["details"] = re.Details
	} else if details != nil {
		body["details"] = details
	}
	writeJSON(w, status, body)
}

func (s *server) moveAgent(w http.ResponseWriter, r *http.Request) {
	var in reorg.MoveInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	plan, err := s.Reorg.MoveAgent(r.Context(), s.reorgActor(r), chi.URLParam(r, "id"), in)
	if err != nil {
		s.reorgFail(w, err, plan)
		return
	}
	writeJSON(w, http.StatusOK, plan)
}

func (s *server) mergeOffice(w http.ResponseWriter, r *http.Request) {
	var in reorg.MergeInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	var plan reorg.MergePlan
	var err error
	if in.DryRun {
		plan, err = s.Reorg.MergePreview(r.Context(), s.reorgActor(r), chi.URLParam(r, "id"), in)
	} else {
		plan, err = s.Reorg.Merge(r.Context(), s.reorgActor(r), chi.URLParam(r, "id"), in)
	}
	if err != nil {
		s.reorgFail(w, err, nil)
		return
	}
	writeJSON(w, http.StatusOK, plan)
}
