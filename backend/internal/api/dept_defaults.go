package api

import (
	"errors"
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/deptdefaults"
	"aiworkforce/backend/internal/domain"
)

// Rules of a department (spec 2026-12-07, P5): GET/PUT /offices/{id}/defaults. Only the direction and the leader of the
// department see them; the direction sets anything, the leader only tightens. PUT with dry_run answers the impact
// (who follows, who keeps an own value) without saving. Private departments answer 404 to outsiders; every change is
// audited (office.defaults_updated).
func (s *server) mountDeptDefaults(r chi.Router) {
	if s.DeptDefaults == nil {
		return
	}
	read := s.can(auth.PermAgentsRead)
	r.With(read).Get("/offices/{id}/defaults", s.getDeptDefaults)
	r.With(read).Put("/offices/{id}/defaults", s.putDeptDefaults)
}

func (s *server) deptActor(r *http.Request) deptdefaults.Actor {
	v := s.viewer(r)
	return deptdefaults.Actor{ID: s.actor(r), Admin: v.Admin, Open: !s.AuthEnabled}
}

func (s *server) deptFail(w http.ResponseWriter, err error) {
	var de *deptdefaults.Error
	if !errors.As(err, &de) {
		s.fail(w, err)
		return
	}
	status := http.StatusBadRequest
	switch {
	case errors.Is(err, domain.ErrNotFound):
		status = http.StatusNotFound
	case errors.Is(err, domain.ErrForbidden):
		status = http.StatusForbidden
	}
	writeJSON(w, status, map[string]any{"code": de.Code, "error": de.Msg})
}

func (s *server) getDeptDefaults(w http.ResponseWriter, r *http.Request) {
	v, err := s.DeptDefaults.Get(r.Context(), s.deptActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.deptFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}

func (s *server) putDeptDefaults(w http.ResponseWriter, r *http.Request) {
	var in struct {
		deptdefaults.Input
		DryRun bool `json:"dry_run"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	d, imp, err := s.DeptDefaults.Put(r.Context(), s.deptActor(r), chi.URLParam(r, "id"), in.Input, in.DryRun)
	if err != nil {
		s.deptFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"defaults": d, "impact": imp.Summarize(), "dry_run": in.DryRun})
}
