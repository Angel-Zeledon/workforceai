package api

import (
	"errors"
	"net/http"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/byok"
	"aiworkforce/backend/internal/dataguard"
	"aiworkforce/backend/internal/domain"
)

// Data protection (internal/dataguard, internal/byok; docs/seguridad-datos-y-retencion.md):
//
//	GET /settings/data-guard             the company's choices, what applies at company level, the catalogues, the state of the own key
//	PUT /settings/data-guard             zero retention, contract attestations, home region, allowed regions, region of each provider
//	GET /offices/{id}/zero-retention     the rule of a department (own, or inherited from the department above or the company)
//	PUT /offices/{id}/zero-retention     {required} make it mandatory for a department and everything under it
//	GET /settings/byok                   state of the company's own key
//	POST /settings/byok/enable           {kind, key_ref} encrypt the company's data under a key the company controls
//	POST /settings/byok/revoke           {note} stop reading: the data becomes unreadable at once (the platform fails closed)
//	POST /settings/byok/restore          the company gave the key back: reading resumes
//
// Only the platform administration (TI) or compliance changes any of it; every change is audited with old and new values. The
// server decides; the screens only show.
func (s *server) mountDataGuard(r chi.Router) {
	fn := s.requireFunction(auth.FuncPlatform, auth.FuncCompliance)
	if s.DataGuard != nil {
		r.With(fn).Get("/settings/data-guard", s.getDataGuard)
		r.With(fn).Put("/settings/data-guard", s.putDataGuard)
		r.With(s.can(auth.PermAgentsRead)).Get("/offices/{id}/zero-retention", s.getOfficeZDR)
		r.With(fn).Put("/offices/{id}/zero-retention", s.putOfficeZDR)
	}
	if s.BYOK != nil {
		r.With(fn).Get("/settings/byok", s.getBYOK)
		r.With(fn).Post("/settings/byok/enable", s.enableBYOK)
		r.With(fn).Post("/settings/byok/revoke", s.revokeBYOK)
		r.With(fn).Post("/settings/byok/restore", s.restoreBYOK)
	}
}

func (s *server) auditGuard(r *http.Request, action, entity, id string, details map[string]any) {
	if s.Rec == nil {
		return
	}
	s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: action, Entity: entity, EntityID: id, Details: details})
}

func (s *server) getDataGuard(w http.ResponseWriter, r *http.Request) {
	o, err := s.DataGuard.GetOrg(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"settings":  o,
		"effective": s.DataGuard.Effective(r.Context(), s.org(r), ""),
		"providers": dataguard.Providers,
		"regions":   dataguard.Regions,
	})
}

func (s *server) putDataGuard(w http.ResponseWriter, r *http.Request) {
	var in dataguard.OrgSettings
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	old, now, err := s.DataGuard.PutOrg(r.Context(), s.org(r), s.actor(r), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditGuard(r, "data_guard.changed", "data_guard", s.org(r), map[string]any{
		"zero_retention":   map[string]any{"old": old.ZeroRetention, "new": now.ZeroRetention},
		"attested":         map[string]any{"old": old.ZDRAttested, "new": now.ZDRAttested},
		"home_region":      map[string]any{"old": old.HomeRegion, "new": now.HomeRegion},
		"allowed":          map[string]any{"old": old.AllowedRegions, "new": now.AllowedRegions},
		"provider_regions": map[string]any{"old": old.ProviderRegions, "new": now.ProviderRegions},
	})
	s.getDataGuard(w, r)
}

func (s *server) getOfficeZDR(w http.ResponseWriter, r *http.Request) {
	v, err := s.DataGuard.ViewOffice(r.Context(), s.org(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}

func (s *server) putOfficeZDR(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Required bool `json:"required"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	office := chi.URLParam(r, "id")
	old, err := s.DataGuard.SetOffice(r.Context(), s.org(r), s.actor(r), office, in.Required)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditGuard(r, "data_guard.office_changed", "data_guard", office, map[string]any{"old": old, "new": in.Required})
	s.getOfficeZDR(w, r)
}

// ---- BYOK ----

type byokOut struct {
	Enabled bool         `json:"enabled"`
	Config  *byok.Config `json:"config,omitempty"`
	Kinds   []string     `json:"kinds"`
}

func (s *server) byokView(r *http.Request) (byokOut, error) {
	c, ok, err := s.BYOK.Status(r.Context(), s.org(r))
	if err != nil {
		return byokOut{}, err
	}
	out := byokOut{Kinds: s.BYOK.Kinds()}
	if ok {
		out.Config = &c
		out.Enabled = c.Status == byok.StatusActive
	}
	return out, nil
}

func (s *server) getBYOK(w http.ResponseWriter, r *http.Request) {
	v, err := s.byokView(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}

func (s *server) byokFail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, byok.ErrKeyRevoked):
		codeErr(w, http.StatusConflict, "data_key_revoked", "La llave de la empresa está revocada: los datos no se pueden leer hasta que se restituya.")
	case errors.Is(err, byok.ErrKeyUnavailable):
		codeErr(w, http.StatusBadGateway, "key_service_unavailable", "No se pudo hablar con el servicio de llaves de la empresa. Revisa la llave e inténtalo de nuevo.")
	case errors.Is(err, byok.ErrNotEnabled):
		codeErr(w, http.StatusNotFound, "byok_not_enabled", "La empresa todavía no usa una llave propia.")
	case errors.Is(err, byok.ErrUnknownKMS):
		codeErr(w, http.StatusBadRequest, "unknown_key_service", "Ese servicio de llaves no está disponible en esta instalación.")
	case err != nil && (strings.Contains(err.Error(), "already has a key") || strings.Contains(err.Error(), "key reference")):
		codeErr(w, http.StatusConflict, "byok_conflict", "La empresa ya tiene una llave propia (restitúyela si la revocaste) o falta indicar cuál usar.")
	default:
		s.fail(w, err)
	}
}

func (s *server) enableBYOK(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Kind   string `json:"kind"`
		KeyRef string `json:"key_ref"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	if _, err := s.BYOK.Enable(r.Context(), s.org(r), s.actor(r), in.Kind, in.KeyRef); err != nil {
		s.byokFail(w, err)
		return
	}
	s.auditGuard(r, "byok.enabled", "byok", s.org(r), map[string]any{"kind": in.Kind})
	s.getBYOK(w, r)
}

func (s *server) revokeBYOK(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Note string `json:"note"`
	}
	_ = s.decodeOptional(w, r, &in)
	if _, err := s.BYOK.Revoke(r.Context(), s.org(r), s.actor(r), in.Note); err != nil {
		s.byokFail(w, err)
		return
	}
	s.auditGuard(r, "byok.revoked", "byok", s.org(r), map[string]any{"note": in.Note})
	s.getBYOK(w, r)
}

func (s *server) restoreBYOK(w http.ResponseWriter, r *http.Request) {
	if _, err := s.BYOK.Restore(r.Context(), s.org(r), s.actor(r)); err != nil {
		s.byokFail(w, err)
		return
	}
	s.auditGuard(r, "byok.restored", "byok", s.org(r), nil)
	s.getBYOK(w, r)
}
