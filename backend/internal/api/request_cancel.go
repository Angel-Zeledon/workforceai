package api

import (
	"net/http"

	"github.com/go-chi/chi/v5"
)

// cancelRequest stops a request that is running or waiting (POST /requests/{id}/cancel, optional {reason}) and
// answers what it stopped. Idempotent; a finished request answers 409.
func (s *server) cancelRequest(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Reason string `json:"reason"`
	}
	if r.ContentLength != 0 {
		if err := s.decode(w, r, &body); err != nil {
			s.fail(w, err)
			return
		}
	}
	res, err := s.Orch.CancelRequest(r.Context(), chi.URLParam(r, "id"), body.Reason)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, res)
}
