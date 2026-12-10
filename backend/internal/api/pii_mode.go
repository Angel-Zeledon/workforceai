package api

import (
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/piimode"
)

// Personal data of a department (internal/piimode): what its agents do with national and bank identifiers.
//
//	GET  /offices/{id}/pii-mode           the mode (mask | strict | allow) and whether the viewer can ask for a change
//	PUT  /offices/{id}/pii-mode           {mode} change it: only the platform administration (TI) or compliance
//	POST /offices/{id}/pii-mode/request   {mode, note} the leader of the department asks for a change (audited)
//
// The server decides; the screen only shows. Every change and every request is audited: who, when, old -> new.
func (s *server) mountPIIMode(r chi.Router) {
	if s.PIIMode == nil {
		return
	}
	read := s.can(auth.PermAgentsRead)
	r.With(read).Get("/offices/{id}/pii-mode", s.getPIIMode)
	r.With(read, s.requireFunction(auth.FuncPlatform, auth.FuncCompliance)).Put("/offices/{id}/pii-mode", s.putPIIMode)
	r.With(read).Post("/offices/{id}/pii-mode/request", s.requestPIIMode)
}

type piiModeBody struct {
	Mode string `json:"mode"`
	Note string `json:"note"`
}

type piiModeOut struct {
	piimode.View
	// CanChange: the viewer holds the platform administration or compliance function (presentation only; PUT checks again).
	CanChange bool `json:"can_change"`
}

func (s *server) canChangePIIMode(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && (p.HasFunction(auth.FuncPlatform) || p.HasFunction(auth.FuncCompliance))
}

func (s *server) getPIIMode(w http.ResponseWriter, r *http.Request) {
	v, err := s.PIIMode.Get(r.Context(), s.org(r), s.viewer(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, piiModeOut{View: v, CanChange: s.canChangePIIMode(r)})
}

func (s *server) putPIIMode(w http.ResponseWriter, r *http.Request) {
	var in piiModeBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	office := chi.URLParam(r, "id")
	old, now, err := s.PIIMode.Set(r.Context(), s.org(r), s.actor(r), office, in.Mode)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditPIIMode(r, "pii_mode.changed", office, map[string]any{"old": old, "new": now.Mode, "at": now.UpdatedAt})
	v, err := s.PIIMode.Get(r.Context(), s.org(r), s.viewer(r), office)
	if err != nil { // the administrator may not "enter" a private department: answer with what was saved
		writeJSON(w, http.StatusOK, piiModeOut{View: piimode.View{OfficeID: office, Mode: now.Mode, UpdatedBy: now.UpdatedBy, UpdatedAt: &now.UpdatedAt}, CanChange: true})
		return
	}
	writeJSON(w, http.StatusOK, piiModeOut{View: v, CanChange: true})
}

func (s *server) requestPIIMode(w http.ResponseWriter, r *http.Request) {
	var in piiModeBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	office := chi.URLParam(r, "id")
	v, err := s.PIIMode.Get(r.Context(), s.org(r), s.viewer(r), office)
	if err != nil {
		s.fail(w, err)
		return
	}
	if !v.CanRequest {
		s.fail(w, domain.ErrForbidden)
		return
	}
	if !piimode.Valid(in.Mode) {
		codeErr(w, http.StatusBadRequest, "invalid", "mode must be mask, strict or allow")
		return
	}
	note := in.Note
	if r := []rune(note); len(r) > 500 {
		note = string(r[:500])
	}
	notified := s.notifyPIIRequest(r, v, in.Mode, note)
	s.auditPIIMode(r, "pii_mode.requested", office, map[string]any{"current": v.Mode, "requested": in.Mode, "note": note, "notified": notified})
	writeJSON(w, http.StatusAccepted, map[string]any{"requested": in.Mode, "current": v.Mode, "notified": notified})
}

// notifyPIIRequest e-mails whoever can decide the change (platform administration and compliance holders). It returns
// how many people were told; the request itself never fails because of it.
func (s *server) notifyPIIRequest(r *http.Request, v piimode.View, requested, note string) int {
	if s.Auth == nil || s.Notify == nil {
		return 0
	}
	org := s.org(r)
	holders, err := s.Auth.FunctionHolders(r.Context(), org, auth.FuncPlatform, auth.FuncCompliance)
	if err != nil {
		return 0
	}
	var to []string
	for _, m := range holders {
		to = append(to, m.Email)
	}
	by := ""
	if p, ok := auth.PrincipalFrom(r.Context()); ok {
		by = s.Auth.MemberLabel(r.Context(), org, p.UserID)
	}
	return s.Notify.NotifyPIIRequest(r.Context(), org, to, v.OfficeName, by, v.Mode, requested, note)
}

func (s *server) auditPIIMode(r *http.Request, action, office string, details map[string]any) {
	if s.Rec == nil {
		return
	}
	details["office"] = office
	s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: action, Entity: "pii_mode", EntityID: office, Details: details})
}
