package api

import (
	"errors"
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/branch"
	"aiworkforce/backend/internal/domain"
)

// The branch operations of the department tree (internal/branch): what a move changes before it is made, the move that
// needs the confirmation of that preview, closing (soft delete) and restoring a branch, the autonomy ceiling of a branch
// and the split of its budget. The server decides who may; a private department answers 404 to whoever is not in it.

func (s *server) mountOfficeBranch(r chi.Router) {
	if s.Branch == nil {
		return
	}
	read := s.can(auth.PermAgentsRead)
	r.With(read).Post("/offices/{id}/move/preview", s.previewMove)
	r.With(read).Post("/offices/{id}/archive/preview", s.previewArchive)
	r.With(read).Post("/offices/{id}/archive", s.archiveOffice)
	r.With(read).Get("/offices/closed", s.closedOffices)
	r.With(read).Post("/offices/{id}/restore", s.restoreOffice)
	r.With(read).Get("/offices/{id}/autonomy-ceiling", s.getCeiling)
	r.With(read).Put("/offices/{id}/autonomy-ceiling", s.putCeiling)
	r.With(read).Get("/offices/{id}/budget-split", s.getSplit)
	r.With(read).Put("/offices/{id}/budget-split", s.putSplit)
}

func (s *server) branchActor(r *http.Request) branch.Actor {
	v := s.viewer(r)
	return branch.Actor{UserID: v.UserID, Admin: v.Admin, Open: !s.AuthEnabled}
}

// branchFail maps a refusal; the stable code (and the numbers behind it) travel in the body.
func (s *server) branchFail(w http.ResponseWriter, err error) {
	var tc *branch.TreeChangedError
	if errors.As(err, &tc) {
		writeJSON(w, http.StatusConflict, map[string]any{"code": "tree_changed", "error": err.Error(), "details": tc.Preview})
		return
	}
	var be *branch.Error
	if !errors.As(err, &be) {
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
	body := map[string]any{"code": be.Code, "error": be.Msg}
	if be.Details != nil {
		body["details"] = be.Details
	}
	writeJSON(w, status, body)
}

func (s *server) previewMove(w http.ResponseWriter, r *http.Request) {
	var body struct {
		ParentID string `json:"parent_id"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	p, err := s.Branch.PreviewMove(r.Context(), s.branchActor(r), chi.URLParam(r, "id"), body.ParentID)
	if err != nil {
		s.branchFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (s *server) previewArchive(w http.ResponseWriter, r *http.Request) {
	p, err := s.Branch.PreviewArchive(r.Context(), s.branchActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.branchFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (s *server) archiveOffice(w http.ResponseWriter, r *http.Request) {
	var body struct {
		ConfirmToken string `json:"confirm_token"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	p, err := s.Branch.Archive(r.Context(), s.branchActor(r), chi.URLParam(r, "id"), body.ConfirmToken)
	if err != nil {
		s.branchFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, p)
}

func (s *server) closedOffices(w http.ResponseWriter, r *http.Request) {
	out, err := s.Branch.Closed(r.Context(), s.branchActor(r))
	if err != nil {
		s.branchFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"closed": out})
}

func (s *server) restoreOffice(w http.ResponseWriter, r *http.Request) {
	var body struct {
		ParentID *string `json:"parent_id"` // absent = where it was; "" or General = the top level
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	parent := ""
	if body.ParentID != nil {
		parent = *body.ParentID
	}
	ids, err := s.Branch.Restore(r.Context(), s.branchActor(r), chi.URLParam(r, "id"), body.ParentID != nil, parent)
	if err != nil {
		s.branchFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"restored": ids})
}

func (s *server) getCeiling(w http.ResponseWriter, r *http.Request) {
	v, err := s.Branch.Ceiling(r.Context(), s.branchActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.branchFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}

func (s *server) putCeiling(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Level  string `json:"level"` // "" removes it
		DryRun bool   `json:"dry_run"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	res, err := s.Branch.SetCeiling(r.Context(), s.branchActor(r), chi.URLParam(r, "id"), body.Level, body.DryRun)
	if err != nil {
		s.branchFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, res)
}

func (s *server) getSplit(w http.ResponseWriter, r *http.Request) {
	v, err := s.Branch.Split(r.Context(), s.branchActor(r), chi.URLParam(r, "id"))
	if err != nil {
		s.branchFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}

func (s *server) putSplit(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Shares []branch.SplitInput `json:"shares"`
		DryRun bool                `json:"dry_run"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	v, err := s.Branch.SetSplit(r.Context(), s.branchActor(r), chi.URLParam(r, "id"), body.Shares, body.DryRun)
	if err != nil {
		s.branchFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}
