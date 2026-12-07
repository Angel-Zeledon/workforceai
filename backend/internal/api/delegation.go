package api

import (
	"net/http"

	"aiworkforce/backend/internal/offices"
)

// GET /org/delegation and PUT /org/delegation: what the responsibles of a department may do on their own
// (invite people to it, hire agents for it). Off until the direction turns it on.

func (s *server) getDelegation(w http.ResponseWriter, r *http.Request) {
	d, err := s.Offices.Delegation(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, d)
}

func (s *server) putDelegation(w http.ResponseWriter, r *http.Request) {
	var body offices.Delegation
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	d, err := s.Offices.SetDelegation(r.Context(), s.org(r), s.viewer(r), body)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, d)
}
