package api

import (
	"net/http"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/absences"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
)

// The substitute approver ("suplente"): "while I am away, X approves for me".
//
//	GET    /me/absence          approvals:read    my delegation ({absence: null} without one)
//	PUT    /me/absence          approvals:read    {substitute_id, from, until} set it (replaces the previous one)
//	DELETE /me/absence          approvals:read    end it now
//	GET    /absences            admin             every delegation of the organization
//	PUT    /absences/{user_id}  admin             set the delegation of someone else
//	DELETE /absences/{user_id}  admin             end the delegation of someone else
//
// The substitute must be a member who may decide approvals and sees the work of the offices the absent person is
// responsible for (absences.Service.Eligible); each approval re-checks its minimum role and its requester when the
// window is active (offices.ApprovalPolicy).

func (s *server) mountAbsences(r chi.Router) {
	if s.Absences == nil {
		return
	}
	own := s.can(auth.PermApprovalsRead) // responsibles of an office decide without approvals:decide: whoever sees approvals may name a substitute
	r.With(own).Get("/me/absence", s.getMyAbsence)
	r.With(own).Put("/me/absence", s.putMyAbsence)
	r.With(own).Delete("/me/absence", s.deleteMyAbsence)
	admin := s.requireRole(auth.RoleAdmin)
	r.With(admin).Get("/absences", s.listAbsences)
	r.With(admin).Put("/absences/{user_id}", s.putAbsence)
	r.With(admin).Delete("/absences/{user_id}", s.deleteAbsence)
}

type absenceBody struct {
	SubstituteID string    `json:"substitute_id"`
	From         time.Time `json:"from"`
	Until        time.Time `json:"until"`
}

// absenceView is a delegation plus whether its window is open right now.
type absenceView struct {
	absences.Absence
	Active bool `json:"active"`
}

func viewOf(a absences.Absence) absenceView {
	return absenceView{Absence: a, Active: a.ActiveAt(time.Now().UTC())}
}

func (s *server) getMyAbsence(w http.ResponseWriter, r *http.Request) {
	a, found, err := s.Absences.Get(r.Context(), s.org(r), s.actor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	if !found {
		writeJSON(w, http.StatusOK, map[string]any{"absence": nil})
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"absence": viewOf(a)})
}

func (s *server) putMyAbsence(w http.ResponseWriter, r *http.Request) {
	s.setAbsence(w, r, s.actor(r))
}

func (s *server) putAbsence(w http.ResponseWriter, r *http.Request) {
	s.setAbsence(w, r, chi.URLParam(r, "user_id"))
}

func (s *server) setAbsence(w http.ResponseWriter, r *http.Request, userID string) {
	var body absenceBody
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	a, err := s.Absences.Set(r.Context(), s.org(r), s.actor(r), absences.Absence{UserID: userID, SubstituteID: body.SubstituteID, From: body.From, Until: body.Until})
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditAbsence(r, "approval_absence.set", userID, map[string]any{"substitute": a.SubstituteID, "from": a.From, "until": a.Until})
	writeJSON(w, http.StatusOK, map[string]any{"absence": viewOf(a)})
}

func (s *server) deleteMyAbsence(w http.ResponseWriter, r *http.Request) {
	s.clearAbsence(w, r, s.actor(r))
}

func (s *server) deleteAbsence(w http.ResponseWriter, r *http.Request) {
	s.clearAbsence(w, r, chi.URLParam(r, "user_id"))
}

func (s *server) clearAbsence(w http.ResponseWriter, r *http.Request, userID string) {
	if err := s.Absences.Delete(r.Context(), s.org(r), userID); err != nil {
		s.fail(w, err)
		return
	}
	s.auditAbsence(r, "approval_absence.cleared", userID, nil)
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) listAbsences(w http.ResponseWriter, r *http.Request) {
	all, err := s.Absences.List(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	out := make([]absenceView, 0, len(all))
	for _, a := range all {
		out = append(out, viewOf(a))
	}
	writeJSON(w, http.StatusOK, list(out))
}

func (s *server) auditAbsence(r *http.Request, action, userID string, details map[string]any) {
	if s.Rec == nil {
		return
	}
	s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: action, Entity: "approval_absence", EntityID: userID, Details: details})
}
