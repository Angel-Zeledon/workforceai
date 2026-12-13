package api

import (
	"errors"
	"fmt"
	"net/http"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/legalhold"
	"aiworkforce/backend/internal/tenantdata"
)

// mountPersonData registers the right of access and erasure for one person (internal/tenantdata/person.go):
//
//	GET  /me/data-export                    any member; ZIP of everything the company holds about the caller
//	GET  /compliance/people/{id}/erasure    compliance; preview (counts, whether a legal hold stops it)
//	GET  /compliance/people/{id}/export     compliance; ZIP of everything about that person
//	POST /compliance/people/{id}/erasure    compliance; {confirm, reason}: erases the person, audited
//	GET  /compliance/erasures               compliance; the record of past erasures (counts, never names)
//
// The compliance routes are the owner's and the administrators with the function Cumplimiento (canCompliance).
func (s *server) mountPersonData(r chi.Router) {
	r.Get("/me/data-export", s.exportMyData)
	r.Route("/compliance", func(r chi.Router) {
		r.Use(s.complianceGuard())
		r.Get("/people/{id}/erasure", s.personErasurePreview)
		r.Get("/people/{id}/export", s.exportPersonData)
		r.Post("/people/{id}/erasure", s.erasePerson)
		r.Get("/erasures", s.listErasures)
	})
}

func (s *server) personFail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, tenantdata.ErrPersonHeld):
		codeErr(w, http.StatusConflict, "person_legal_hold",
			"Esta persona, su departamento o la empresa tienen una conservación legal abierta: sus datos no se pueden borrar hasta que se cierre. Puedes descargar sus datos.")
	case errors.Is(err, tenantdata.ErrConfirmMismatch):
		codeErr(w, http.StatusBadRequest, "name_mismatch", "La confirmación no coincide con el nombre de la persona.")
	case errors.Is(err, tenantdata.ErrEraseSelf):
		codeErr(w, http.StatusForbidden, "erase_self", "No puedes borrar tus propios datos desde aquí: pídeselo a otra persona de Cumplimiento.")
	case errors.Is(err, tenantdata.ErrLastOwner):
		codeErr(w, http.StatusConflict, "last_owner", "Es el único propietario de la empresa (o solo un propietario puede borrar a otro): traspasa la propiedad primero.")
	case errors.Is(err, tenantdata.ErrNoOwnerConnection):
		codeErr(w, http.StatusServiceUnavailable, "unavailable", "El borrado de una persona no está disponible en esta instalación.")
	case errors.Is(err, tenantdata.ErrPersonNotFound):
		codeErr(w, http.StatusNotFound, "not_found", "No hay datos de esa persona en esta empresa.")
	case errors.Is(err, tenantdata.ErrProtected):
		codeErr(w, http.StatusConflict, "protected", "La empresa de demostración no admite borrados.")
	default:
		s.tenantDataFail(w, err)
	}
}

func (s *server) writePersonZip(w http.ResponseWriter, r *http.Request, org, target string) (tenantdata.PersonManifest, bool) {
	ctx := r.Context()
	actor := application.ActorFrom(ctx, "user")
	if err := s.TenantData.AllowPersonExport(ctx, org, actor); err != nil {
		s.tenantDataFail(w, err)
		return tenantdata.PersonManifest{}, false
	}
	// Plan first: a stranger or a wrong id fails with a JSON error before any byte of the ZIP is sent.
	if _, err := s.TenantData.PersonPlan(ctx, org, target); err != nil {
		s.personFail(w, err)
		return tenantdata.PersonManifest{}, false
	}
	_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(30 * time.Minute))
	w.Header().Set("Content-Type", "application/zip")
	w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="datos-persona-%s.zip"`, time.Now().UTC().Format("20060102-1504")))
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.WriteHeader(http.StatusOK)
	m, err := s.TenantData.ExportPerson(ctx, org, target, actor, w)
	if err != nil {
		s.Log.Error("person export failed mid-stream", "org", org, "err", err)
		return m, false
	}
	return m, true
}

func (s *server) auditPerson(r *http.Request, org, action, target string, details map[string]any) {
	if s.Rec == nil {
		return
	}
	s.Rec.Audit(r.Context(), domain.AuditLog{Actor: application.ActorFrom(r.Context(), "user"), Action: action, Entity: "person", EntityID: target, Details: details})
}

func (s *server) exportMyData(w http.ResponseWriter, r *http.Request) {
	if s.TenantData == nil {
		codeErr(w, http.StatusNotFound, "not_found", "No disponible.")
		return
	}
	org := s.org(r)
	user, ok := auth.UserIDFrom(r.Context())
	if !ok || user == "" || !s.AuthEnabled {
		codeErr(w, http.StatusForbidden, "auth_required", "Necesitas iniciar sesión para descargar tus datos.")
		return
	}
	// Always the caller's own data: the id comes from the verified token, never from the request.
	if m, ok := s.writePersonZip(w, r, org, user); ok {
		var rows int64
		for _, t := range m.Tables {
			rows += t.Rows
		}
		s.auditPerson(r, org, "person.exported_own", user, map[string]any{"files": len(m.Tables), "rows": rows})
	}
}

func (s *server) personErasurePreview(w http.ResponseWriter, r *http.Request) {
	org, target := s.org(r), chi.URLParam(r, "id")
	plan, err := s.TenantData.PersonPlan(r.Context(), org, target)
	if err != nil {
		s.personFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, plan)
}

func (s *server) exportPersonData(w http.ResponseWriter, r *http.Request) {
	org, target := s.org(r), chi.URLParam(r, "id")
	if m, ok := s.writePersonZip(w, r, org, target); ok {
		var rows int64
		for _, t := range m.Tables {
			rows += t.Rows
		}
		s.auditPerson(r, org, "person.exported", target, map[string]any{"files": len(m.Tables), "rows": rows})
	}
}

func (s *server) erasePerson(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Confirm string `json:"confirm"`
		Reason  string `json:"reason"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	ctx, org, target := r.Context(), s.org(r), chi.URLParam(r, "id")
	by, role := "", ""
	if p, ok := auth.PrincipalFrom(ctx); ok {
		by, role = p.UserID, string(p.Role)
	}
	if by == "" {
		by = application.ActorFrom(ctx, "user")
	}
	res, err := s.TenantData.ErasePerson(ctx, org, target, tenantdata.ErasureOptions{By: by, ByRole: role, Confirm: body.Confirm, Reason: body.Reason})
	if err != nil {
		if errors.Is(err, legalhold.ErrHeld) {
			s.auditPerson(r, org, "person.erasure_denied", target, map[string]any{"reason": "legal_hold"})
		}
		s.personFail(w, err)
		return
	}
	// The person's id is gone from the data: the audit entry of the erasure itself names only the pseudonym.
	s.auditPerson(r, org, "person.erased", res.Pseudonym, map[string]any{"erasure": res.ID, "deleted_rows": res.Deleted, "deattributed_rows": res.Deattributed,
		"mention_rows": res.Mentions, "audit_entries": res.AuditEntries, "account_deleted": res.AccountGone, "reason_given": body.Reason != ""})
	writeJSON(w, http.StatusOK, res)
}

func (s *server) listErasures(w http.ResponseWriter, r *http.Request) {
	out, err := s.TenantData.Erasures(r.Context(), s.org(r))
	if err != nil {
		s.personFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"erasures": out})
}
