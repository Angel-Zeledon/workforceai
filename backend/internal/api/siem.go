package api

import (
	"errors"
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/siem"
)

// Export of the audit trail to the company's security systems (internal/siem; docs/seguridad-datos-y-retencion.md):
//
//	GET    /settings/siem                      the destinations with their cursor, lag and state
//	POST   /settings/siem/sinks                {kind, name, url, pii, from_start, headers, signing_secret, ca_pem}
//	PATCH  /settings/siem/sinks/{id}           {name, url, pii, enabled, headers, signing_secret, ca_pem}
//	DELETE /settings/siem/sinks/{id}
//	POST   /settings/siem/sinks/{id}/test      sends one test entry
//	POST   /settings/siem/sinks/{id}/resume    after a broken chain was investigated: continue from the head of the chain
//
// Only the platform administration (TI) sets it up and watches it. The credentials of a destination are sealed in the vault and are
// never returned: the screens only learn that they exist.
func (s *server) mountSIEM(r chi.Router) {
	if s.SIEM == nil {
		return
	}
	fn := s.requireFunction(auth.FuncPlatform)
	r.With(fn).Get("/settings/siem", s.getSIEM)
	r.With(fn).Post("/settings/siem/sinks", s.createSink)
	r.With(fn).Patch("/settings/siem/sinks/{id}", s.changeSink)
	r.With(fn).Delete("/settings/siem/sinks/{id}", s.removeSink)
	r.With(fn).Post("/settings/siem/sinks/{id}/test", s.testSink)
	r.With(fn).Post("/settings/siem/sinks/{id}/resume", s.resumeSink)
}

type sinkIn struct {
	Kind          string            `json:"kind"`
	Name          string            `json:"name"`
	URL           string            `json:"url"`
	PII           string            `json:"pii"`
	Enabled       *bool             `json:"enabled"`
	FromStart     bool              `json:"from_start"`
	Headers       map[string]string `json:"headers"`
	SigningSecret string            `json:"signing_secret"`
	CAPEM         string            `json:"ca_pem"`
}

func (in sinkIn) input() siem.Input {
	out := siem.Input{Kind: in.Kind, Name: in.Name, URL: in.URL, PII: in.PII, Enabled: in.Enabled, FromStart: in.FromStart}
	if len(in.Headers) > 0 || in.SigningSecret != "" || in.CAPEM != "" {
		out.Creds = &siem.Credentials{Headers: in.Headers, SigningSecret: in.SigningSecret, CAPEM: in.CAPEM}
	}
	return out
}

func (s *server) siemFail(w http.ResponseWriter, err error) {
	var se siem.SendError
	switch {
	case errors.Is(err, siem.ErrInvalid):
		codeErr(w, http.StatusBadRequest, "siem_invalid", "Revisa el destino: el nombre, el tipo y la dirección segura (https; para syslog, servidor:puerto) son obligatorios, y no puede apuntar a una red interna.")
	case errors.Is(err, siem.ErrNotFound):
		codeErr(w, http.StatusNotFound, "siem_not_found", "Ese destino ya no existe.")
	case errors.Is(err, siem.ErrNoVault):
		codeErr(w, http.StatusConflict, "siem_no_vault", "Esta instalación todavía no puede guardar credenciales de forma cifrada; pide a TI que active la bóveda.")
	case errors.As(err, &se):
		codeErr(w, http.StatusBadGateway, "siem_unreachable", "El sistema de destino no aceptó la entrega de prueba. Revisa la dirección, las credenciales y el certificado.")
	default:
		s.fail(w, err)
	}
}

func (s *server) getSIEM(w http.ResponseWriter, r *http.Request) {
	v, err := s.SIEM.Status(r.Context(), s.org(r))
	if err != nil {
		s.siemFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"sinks": v, "kinds": siem.Kinds, "pii_modes": []string{siem.PIIMask, siem.PIIStrict, siem.PIIAllow}})
}

func (s *server) createSink(w http.ResponseWriter, r *http.Request) {
	var in sinkIn
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	sk, err := s.SIEM.Create(r.Context(), s.org(r), s.actor(r), in.input())
	if err != nil {
		s.siemFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, sk)
}

func (s *server) changeSink(w http.ResponseWriter, r *http.Request) {
	var in sinkIn
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	sk, err := s.SIEM.Change(r.Context(), s.org(r), s.actor(r), chi.URLParam(r, "id"), in.input())
	if err != nil {
		s.siemFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, sk)
}

func (s *server) removeSink(w http.ResponseWriter, r *http.Request) {
	if err := s.SIEM.Remove(r.Context(), s.org(r), s.actor(r), chi.URLParam(r, "id")); err != nil {
		s.siemFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) testSink(w http.ResponseWriter, r *http.Request) {
	if err := s.SIEM.Test(r.Context(), s.org(r), chi.URLParam(r, "id")); err != nil {
		s.siemFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true})
}

func (s *server) resumeSink(w http.ResponseWriter, r *http.Request) {
	if err := s.SIEM.ResumeAtHead(r.Context(), s.org(r), s.actor(r), chi.URLParam(r, "id")); err != nil {
		s.siemFail(w, err)
		return
	}
	s.getSIEM(w, r)
}
