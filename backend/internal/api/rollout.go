package api

import (
	"errors"
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/rollout"
)

// Despliegue por oleadas (internal/rollout). Who may do what is decided here:
//
//	Dirección de negocio (and the owner)   plans the waves, assigns departments, starts a wave, decides go / no-go
//	Administración de la plataforma        confirms «conectores aprobados» of a department
//	leader of a department                 reads their departments; confirms «reglas» and «formación» of their own
//	anybody else                           nothing (403)
//
//	GET    /rollout                                         the plan: waves, departments, checklists, results, decisions
//	POST   /rollout/waves                                   {name, planned_start, criteria}
//	PUT    /rollout/waves/{id}                              the same, while it has not started
//	PUT    /rollout/waves/{id}/departments/{dept}           puts a department in the wave
//	DELETE /rollout/departments/{dept}                      takes it out (only before its wave starts)
//	PUT    /rollout/departments/{dept}/readiness/{item}     {done, note}: rules_set | training_done | connectors_approved
//	POST   /rollout/waves/{id}/start                        opens the wave (needs every earlier wave with a go, every checklist complete)
//	POST   /rollout/waves/{id}/decision                     {decision: go|no_go, reason, override}

func (s *server) mountRollout(r chi.Router) {
	if s.Corporate == nil || s.Corporate.Rollout == nil {
		return
	}
	read := s.can(auth.PermActivityRead) // every role holds it; each handler checks who may do what
	r.With(read).Get("/rollout", s.rolloutOverview)
	r.With(read).Post("/rollout/waves", s.rolloutCreate)
	r.With(read).Put("/rollout/waves/{id}", s.rolloutUpdate)
	r.With(read).Put("/rollout/waves/{id}/departments/{dept}", s.rolloutAssign)
	r.With(read).Delete("/rollout/departments/{dept}", s.rolloutUnassign)
	r.With(read).Put("/rollout/departments/{dept}/readiness/{item}", s.rolloutReadiness)
	r.With(read).Post("/rollout/waves/{id}/start", s.rolloutStart)
	r.With(read).Post("/rollout/waves/{id}/decision", s.rolloutDecide)
}

func (s *server) isBusiness(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && p.HasFunction(auth.FuncBusiness)
}

func (s *server) isPlatform(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && p.HasFunction(auth.FuncPlatform)
}

// ledDepartments are the departments the viewer leads (a leader leads their whole branch).
func (s *server) ledDepartments(r *http.Request) map[string]bool {
	out := map[string]bool{}
	if m := s.quotaModel(r); m != nil {
		for _, o := range m.OfficesLedBy(s.viewer(r).UserID) {
			out[o] = true
			for _, d := range m.Descendants(o) {
				out[d] = true
			}
		}
	}
	return out
}

func (s *server) rolloutDeny(w http.ResponseWriter) {
	codeErr(w, http.StatusForbidden, "forbidden", "Solo la dirección de negocio planea el despliegue por oleadas.")
}

func (s *server) rolloutOverview(w http.ResponseWriter, r *http.Request) {
	ov, err := s.Corporate.Rollout.Overview(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	full := s.isBusiness(r)
	if !full {
		led := s.ledDepartments(r)
		if len(led) == 0 {
			codeErr(w, http.StatusForbidden, "forbidden", "Solo la dirección y los responsables de un departamento ven el despliegue.")
			return
		}
		var waves []rollout.WaveView
		for _, wv := range ov.Waves {
			mine := wv.Depts[:0:0]
			for _, d := range wv.Depts {
				if led[d.DeptID] {
					mine = append(mine, d)
				}
			}
			if len(mine) > 0 {
				wv.Depts, wv.Metrics, wv.Results = mine, nil, nil // a leader reads their department, not the figures of the others
				waves = append(waves, wv)
			}
		}
		ov.Waves, ov.Decisions = append([]rollout.WaveView{}, waves...), []rollout.Decision{}
	}
	writeJSON(w, http.StatusOK, map[string]any{"rollout": ov, "can_plan": full, "can_confirm_connectors": s.isPlatform(r)})
}

type rolloutWaveBody struct {
	Name         string           `json:"name"`
	PlannedStart string           `json:"planned_start"`
	Criteria     rollout.Criteria `json:"criteria"`
}

func (s *server) rolloutCreate(w http.ResponseWriter, r *http.Request) {
	if !s.isBusiness(r) {
		s.rolloutDeny(w)
		return
	}
	var b rolloutWaveBody
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	wv, err := s.Corporate.Rollout.CreateWave(r.Context(), s.org(r), b.Name, b.PlannedStart, b.Criteria, s.actor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, wv)
}

func (s *server) rolloutUpdate(w http.ResponseWriter, r *http.Request) {
	if !s.isBusiness(r) {
		s.rolloutDeny(w)
		return
	}
	var b rolloutWaveBody
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	wv, err := s.Corporate.Rollout.UpdateWave(r.Context(), s.org(r), chi.URLParam(r, "id"), b.Name, b.PlannedStart, b.Criteria, s.actor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, wv)
}

func (s *server) rolloutAssign(w http.ResponseWriter, r *http.Request) {
	if !s.isBusiness(r) {
		s.rolloutDeny(w)
		return
	}
	if err := s.Corporate.Rollout.Assign(r.Context(), s.org(r), chi.URLParam(r, "id"), chi.URLParam(r, "dept"), s.actor(r)); err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]bool{"ok": true})
}

func (s *server) rolloutUnassign(w http.ResponseWriter, r *http.Request) {
	if !s.isBusiness(r) {
		s.rolloutDeny(w)
		return
	}
	if err := s.Corporate.Rollout.Unassign(r.Context(), s.org(r), chi.URLParam(r, "dept")); err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]bool{"ok": true})
}

func (s *server) rolloutReadiness(w http.ResponseWriter, r *http.Request) {
	dept, item := chi.URLParam(r, "dept"), chi.URLParam(r, "item")
	switch item {
	case rollout.ItemConnectors:
		if !s.isPlatform(r) { // the connectors are approved by the platform's administration, never by the department itself
			codeErr(w, http.StatusForbidden, "forbidden", "Los conectores los aprueba la administración de la plataforma.")
			return
		}
	default:
		if !s.isBusiness(r) && !s.ledDepartments(r)[dept] {
			codeErr(w, http.StatusForbidden, "forbidden", "Solo la dirección o el responsable del departamento confirman este punto.")
			return
		}
	}
	var b struct {
		Done bool   `json:"done"`
		Note string `json:"note"`
	}
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	if err := s.Corporate.Rollout.SetReadiness(r.Context(), s.org(r), dept, item, b.Done, b.Note, s.actor(r)); err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]bool{"ok": true})
}

func (s *server) rolloutStart(w http.ResponseWriter, r *http.Request) {
	if !s.isBusiness(r) {
		s.rolloutDeny(w)
		return
	}
	wv, err := s.Corporate.Rollout.Start(r.Context(), s.org(r), chi.URLParam(r, "id"), s.actor(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, wv)
}

func (s *server) rolloutDecide(w http.ResponseWriter, r *http.Request) {
	if !s.isBusiness(r) {
		s.rolloutDeny(w)
		return
	}
	var b struct {
		Decision string `json:"decision"`
		Reason   string `json:"reason"`
		Override bool   `json:"override"`
	}
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	wv, d, err := s.Corporate.Rollout.Decide(r.Context(), s.org(r), chi.URLParam(r, "id"), b.Decision, b.Reason, b.Override, s.actor(r))
	if err != nil {
		if errors.Is(err, rollout.ErrCriteria) || errors.Is(err, rollout.ErrObserving) {
			// the figures are part of the answer: Dirección sees which criterion is not met
			writeJSON(w, http.StatusConflict, map[string]any{"error": err.Error(), "code": "criteria_not_met", "results": d.Results})
			return
		}
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"wave": wv, "decision": d})
}
