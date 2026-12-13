package api

import (
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/approvalsla"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/extapproval"
)

// Plazos de aprobación y aprobación firmada por el sistema de la empresa.
//
//	GET    /approvals/sla                    the plazos set (Dirección de negocio; leaders read the ones of their branch)
//	PUT    /approvals/sla                    {dept_id ("" = the whole organization), level_hours, remind_hours}
//	DELETE /approvals/sla/{dept}             removes one ("org" = the whole organization)
//	GET    /approvals/external/signing       {enabled}: whether the callbacks of the company's system must be signed
//	POST   /approvals/external/signing       turns it on (or rotates the secret): the secret is returned ONCE
//	DELETE /approvals/external/signing       turns it off
//
// An approval nobody answers goes up one level per plazo (leader, leader above, direction), the level in course is
// reminded, and only after the last plazo it expires as a rejection that does not count against the agent.

func (s *server) mountApprovalSLA(r chi.Router) {
	read := s.can(auth.PermActivityRead) // every role holds it; each handler checks who may do what
	if s.Corporate != nil && s.Corporate.ApprovalSLA != nil {
		r.With(read).Get("/approvals/sla", s.slaList)
		r.With(read).Put("/approvals/sla", s.slaPut)
		r.With(read).Delete("/approvals/sla/{dept}", s.slaDelete)
	}
	if s.extApprovals() != nil {
		r.With(read).Get("/approvals/external/signing", s.extSigningGet)
		r.With(read).Post("/approvals/external/signing", s.extSigningRotate)
		r.With(read).Delete("/approvals/external/signing", s.extSigningOff)
	}
}

func (s *server) extApprovals() *extapproval.Service {
	if s.Governance == nil || s.Governance.ExternalApprovals == nil {
		return nil
	}
	svc, _ := s.Governance.ExternalApprovals.(*extapproval.Service)
	return svc
}

func (s *server) slaList(w http.ResponseWriter, r *http.Request) {
	full := s.isBusiness(r)
	led := map[string]bool{}
	if !full {
		if led = s.ledDepartments(r); len(led) == 0 {
			codeErr(w, http.StatusForbidden, "forbidden", "Los plazos de aprobación los ve la dirección y los responsables de departamento.")
			return
		}
	}
	all, err := s.Corporate.ApprovalSLA.List(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	out := []approvalsla.Config{}
	for _, c := range all {
		if full || c.DeptID == approvalsla.OrgKey || led[c.DeptID] {
			out = append(out, c)
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"plazos": out, "can_edit": full})
}

func (s *server) slaPut(w http.ResponseWriter, r *http.Request) {
	if !s.isBusiness(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "Los plazos de aprobación los fija la dirección de negocio.")
		return
	}
	var c approvalsla.Config
	if err := s.decode(w, r, &c); err != nil {
		s.fail(w, err)
		return
	}
	if err := s.Corporate.ApprovalSLA.Set(r.Context(), s.org(r), c, s.actor(r)); err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (s *server) slaDelete(w http.ResponseWriter, r *http.Request) {
	if !s.isBusiness(r) {
		codeErr(w, http.StatusForbidden, "forbidden", "Los plazos de aprobación los fija la dirección de negocio.")
		return
	}
	dept := chi.URLParam(r, "dept")
	if dept == "org" {
		dept = approvalsla.OrgKey
	}
	if err := s.Corporate.ApprovalSLA.Clear(r.Context(), s.org(r), dept, s.actor(r)); err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]bool{"ok": true})
}

func (s *server) extSigningAllowed(w http.ResponseWriter, r *http.Request) bool {
	if s.isPlatform(r) || s.isBusiness(r) {
		return true
	}
	codeErr(w, http.StatusForbidden, "forbidden", "La firma de las aprobaciones externas la configura la administración de la plataforma.")
	return false
}

func (s *server) extSigningGet(w http.ResponseWriter, r *http.Request) {
	if !s.extSigningAllowed(w, r) {
		return
	}
	writeJSON(w, http.StatusOK, map[string]bool{"enabled": s.extApprovals().SigningOn(r.Context(), s.org(r))})
}

func (s *server) extSigningRotate(w http.ResponseWriter, r *http.Request) {
	if !s.extSigningAllowed(w, r) {
		return
	}
	secret, err := s.extApprovals().Signing.Rotate(r.Context(), s.org(r), s.actor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "ext_approval.signing_rotated", Entity: "organization", EntityID: s.org(r)})
	writeJSON(w, http.StatusOK, map[string]any{"enabled": true, "secret": secret, "shown_once": true})
}

func (s *server) extSigningOff(w http.ResponseWriter, r *http.Request) {
	if !s.extSigningAllowed(w, r) {
		return
	}
	if err := s.extApprovals().Signing.Disable(r.Context(), s.org(r)); err != nil {
		s.fail(w, err)
		return
	}
	s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "ext_approval.signing_off", Entity: "organization", EntityID: s.org(r)})
	writeJSON(w, http.StatusOK, map[string]bool{"enabled": false})
}
