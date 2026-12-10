package api

import (
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/dlp"
	"aiworkforce/backend/internal/domain"
)

// Data protection per connector and per agent (internal/dlp).
//
//	GET    /dlp/detectors            the kinds of data the rules know, with their name in Spanish
//	GET    /offices/{id}/dlp         the rules of a department and the ones that come down to it (who leads it, or direction)
//	GET    /dlp/rules                every rule of the company (platform administration or compliance)
//	POST   /dlp/rules                create one (platform administration or compliance)
//	PATCH  /dlp/rules/{id}           edit one
//	DELETE /dlp/rules/{id}
//
// Rules are looked at on every call of an agent through a connection (internal/gateway). The server decides; the screen only
// shows.
func (s *server) mountDLP(r chi.Router) {
	if s.DLP == nil {
		return
	}
	read := s.can(auth.PermAgentsRead)
	change := s.requireFunction(auth.FuncPlatform, auth.FuncCompliance)
	r.With(read).Get("/dlp/detectors", s.dlpDetectors)
	if s.Offices != nil {
		r.With(read).Get("/offices/{id}/dlp", s.dlpOffice)
	}
	r.With(read, change).Get("/dlp/rules", s.dlpList)
	r.With(read, change).Post("/dlp/rules", s.dlpCreate)
	r.With(read, change).Patch("/dlp/rules/{id}", s.dlpUpdate)
	r.With(read, change).Delete("/dlp/rules/{id}", s.dlpDelete)
}

func (s *server) canChangeDLP(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && (p.HasFunction(auth.FuncPlatform) || p.HasFunction(auth.FuncCompliance))
}

func (s *server) auditDLP(r *http.Request, action, id string, d map[string]any) {
	if s.Rec == nil {
		return
	}
	s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: action, Entity: "dlp_rule", EntityID: id, Details: d})
}

func ruleDetails(x dlp.Rule) map[string]any {
	return map[string]any{"scope": x.Scope, "target_id": x.TargetID, "direction": x.Direction, "detectors": x.Detectors,
		"keyword_count": len(x.Keywords), "action": x.Action}
}

func (s *server) dlpDetectors(w http.ResponseWriter, r *http.Request) {
	type item struct {
		ID    string `json:"id"`
		Label string `json:"label"`
	}
	out := make([]item, 0, len(dlp.Detectors))
	for _, d := range dlp.Detectors {
		out = append(out, item{ID: d, Label: dlp.Label(d)})
	}
	writeJSON(w, http.StatusOK, map[string]any{"detectors": out, "can_change": s.canChangeDLP(r)})
}

func (s *server) dlpOffice(w http.ResponseWriter, r *http.Request) {
	office := chi.URLParam(r, "id")
	if !s.managesOffice(r, office) {
		s.fail(w, domain.ErrNotFound)
		return
	}
	v, err := s.DLP.ForOffice(r.Context(), s.org(r), office)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"office_id": v.OfficeID, "office_name": v.OfficeName, "own": nonNilRules(v.Own),
		"inherited": nonNilRules(v.Inherited), "can_change": s.canChangeDLP(r)})
}

func nonNilRules(in []dlp.Rule) []dlp.Rule {
	if in == nil {
		return []dlp.Rule{}
	}
	return in
}

func (s *server) dlpList(w http.ResponseWriter, r *http.Request) {
	rules, err := s.DLP.Store.ListRules(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"rules": nonNilRules(rules)})
}

func (s *server) dlpCreate(w http.ResponseWriter, r *http.Request) {
	var in dlp.Input
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	rule, err := s.DLP.Create(r.Context(), s.org(r), s.actor(r), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditDLP(r, "dlp.rule_created", rule.ID, ruleDetails(rule))
	writeJSON(w, http.StatusCreated, rule)
}

func (s *server) dlpUpdate(w http.ResponseWriter, r *http.Request) {
	var in dlp.Input
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	old, now, err := s.DLP.Update(r.Context(), s.org(r), chi.URLParam(r, "id"), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	d := ruleDetails(now)
	d["was_action"], d["was_detectors"], d["was_direction"] = old.Action, old.Detectors, old.Direction
	s.auditDLP(r, "dlp.rule_changed", now.ID, d)
	writeJSON(w, http.StatusOK, now)
}

func (s *server) dlpDelete(w http.ResponseWriter, r *http.Request) {
	old, err := s.DLP.Delete(r.Context(), s.org(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditDLP(r, "dlp.rule_deleted", old.ID, ruleDetails(old))
	w.WriteHeader(http.StatusNoContent)
}
