package api

import (
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
)

// Budget owners of the departments (delegation of authority, migration 1001):
//
//	GET /policy/budget-owners        approvals:read   every department with who answers for its budget
//	PUT /policy/budget-owners/{id}   admin or owner   body {"user_id": "..."}; "" clears it (the leader answers again)
//
// The approvals that a rule sends to "the budget owner of the agent's department" go to them.

func (s *server) mountBudgetOwners(r chi.Router) {
	if s.Offices == nil {
		return
	}
	r.With(s.can(auth.PermApprovalsRead)).Get("/policy/budget-owners", s.getBudgetOwners)
	r.With(s.requireRole(auth.RoleAdmin)).Put("/policy/budget-owners/{id}", s.putBudgetOwner)
}

func (s *server) getBudgetOwners(w http.ResponseWriter, r *http.Request) {
	rows, err := s.Offices.BudgetOwnerRows(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"departments": list(rows)})
}

func (s *server) putBudgetOwner(w http.ResponseWriter, r *http.Request) {
	var body struct {
		UserID string `json:"user_id"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	v := s.viewer(r)
	v.Admin = true // requireRole(admin) already let only owners and administrators through
	if err := s.Offices.SetBudgetOwner(r.Context(), s.org(r), v, chi.URLParam(r, "id"), body.UserID); err != nil {
		s.fail(w, err)
		return
	}
	s.getBudgetOwners(w, r)
}
