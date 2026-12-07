package api

import (
	"net/http"
	"unicode/utf8"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/houserules"
)

// "Cómo trabajamos": the instructions every agent follows (internal/houserules).
//
//	GET  /rules?scope=company|office&ref=<office>   the current text and whether the viewer may change it
//	PUT  /rules                                     {scope, ref, body} save it as a new version
//	GET  /rules/history?scope=&ref=                 the versions (who, when), newest first; only who may change it
//	POST /rules/restore                             {scope, ref, version} go back to an earlier version (a new one)
//
// The server decides: direction writes the company's and any department's, the responsible of a department writes
// theirs, everybody else reads the company's and the ones of departments they can enter. Every change is audited.
func (s *server) mountHouseRules(r chi.Router) {
	if s.HouseRules == nil {
		return
	}
	read := s.can(auth.PermAgentsRead)
	r.With(read).Get("/rules", s.getHouseRules)
	r.With(read).Put("/rules", s.putHouseRules)
	r.With(read).Get("/rules/history", s.houseRulesHistory)
	r.With(read).Post("/rules/restore", s.restoreHouseRules)
}

type houseRulesBody struct {
	Scope   string `json:"scope"`
	Ref     string `json:"ref"`
	Body    string `json:"body"`
	Version int    `json:"version"`
}

func (s *server) getHouseRules(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	v, err := s.HouseRules.Get(r.Context(), s.org(r), s.viewer(r), q.Get("scope"), q.Get("ref"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}

func (s *server) putHouseRules(w http.ResponseWriter, r *http.Request) {
	var in houseRulesBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	ver, err := s.HouseRules.Set(r.Context(), s.org(r), s.viewer(r), in.Scope, in.Ref, in.Body)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditHouseRules(r, "house_rules.saved", ver)
	writeJSON(w, http.StatusOK, ver)
}

func (s *server) houseRulesHistory(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	vs, err := s.HouseRules.History(r.Context(), s.org(r), s.viewer(r), q.Get("scope"), q.Get("ref"))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, list(vs))
}

func (s *server) restoreHouseRules(w http.ResponseWriter, r *http.Request) {
	var in houseRulesBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	ver, err := s.HouseRules.Restore(r.Context(), s.org(r), s.viewer(r), in.Scope, in.Ref, in.Version)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditHouseRules(r, "house_rules.restored", ver)
	writeJSON(w, http.StatusOK, ver)
}

// auditHouseRules records who changed which layer and to which version (the text itself is in the history).
func (s *server) auditHouseRules(r *http.Request, action string, v houserules.Version) {
	if s.Rec == nil {
		return
	}
	ref := v.Scope
	if v.Ref != "" {
		ref += ":" + v.Ref
	}
	s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: action, Entity: "house_rules", EntityID: ref,
		Details: map[string]any{"scope": v.Scope, "office": v.Ref, "version": v.Version, "restored_from": v.RestoredFrom, "chars": utf8.RuneCountInString(v.Body)}})
}
