package api

import (
	"errors"
	"net/http"
	"slices"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

// Authority tiers of a department (policy/dept_authority.go): GET/PUT /offices/{id}/authority-tiers, in «Mi departamento»
// › Reglas. They sit on top of the company's authority matrix, apply to the department and the ones below it, and only
// make the approval stricter (the strictest approver of each level wins). The direction sets anything; the leader of the
// department may only tighten; everybody else gets 404. Every change is audited (authority.department_tiers_changed).
func (s *server) mountDeptAuthority(r chi.Router) {
	if s.SoD == nil || s.Offices == nil {
		return
	}
	read := s.can(auth.PermAgentsRead)
	r.With(read).Get("/offices/{id}/authority-tiers", s.getDeptTiers)
	r.With(read).Put("/offices/{id}/authority-tiers", s.putDeptTiers)
}

type tiersView struct {
	OfficeID string                `json:"office_id"`
	Rows     []policy.AuthorityRow `json:"rows"`
	Currency string                `json:"currency"`
	// ViewerLevel is "direction" or "leader"; a leader may only tighten (LowerOnly).
	ViewerLevel string `json:"viewer_level"`
	LowerOnly   bool   `json:"lower_only"`
	// Inherited are the rows of the company and of the departments above that already apply to this department.
	Inherited []policy.AuthorityRow `json:"inherited"`
}

// deptTiersAccess says who the person is for the department ("direction" or "leader") and its path from the root.
func (s *server) deptTiersAccess(w http.ResponseWriter, r *http.Request, id string) (level string, path []string, ok bool) {
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return "", nil, false
	}
	o, found := m.Office(id)
	v := s.viewer(r)
	switch {
	case !found || o.General:
		writeJSON(w, http.StatusNotFound, map[string]any{"code": "not_found"})
		return "", nil, false
	case v.Admin:
		level = "direction"
	case v.UserID != "" && m.IsLead(v.UserID, id):
		level = "leader"
	default:
		writeJSON(w, http.StatusNotFound, map[string]any{"code": "not_found"})
		return "", nil, false
	}
	anc := m.Ancestors(id)
	slices.Reverse(anc)
	return level, append(anc, id), true
}

func (s *server) getDeptTiers(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	level, path, ok := s.deptTiersAccess(w, r, id)
	if !ok {
		return
	}
	ctx := application.WithOrg(r.Context(), s.org(r))
	view := tiersView{OfficeID: id, Rows: s.SoD.DepartmentTiers(ctx, id), Currency: s.SoD.OrgAuthorityCurrency(ctx), ViewerLevel: level, LowerOnly: level == "leader", Inherited: []policy.AuthorityRow{}}
	if view.Rows == nil {
		view.Rows = []policy.AuthorityRow{}
	}
	if m := s.SoD.Authority(ctx); m != nil {
		for _, row := range m.Rows {
			if row.Dept == "" || slices.Contains(path, row.Dept) {
				view.Inherited = append(view.Inherited, row)
			}
		}
	}
	for _, d := range path[:len(path)-1] {
		view.Inherited = append(view.Inherited, s.SoD.DepartmentTiers(ctx, d)...)
	}
	writeJSON(w, http.StatusOK, view)
}

func (s *server) putDeptTiers(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	level, path, ok := s.deptTiersAccess(w, r, id)
	if !ok {
		return
	}
	var in struct {
		Rows []policy.AuthorityRow `json:"rows"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	name := id
	if m, err := s.Offices.Model(r.Context(), s.org(r)); err == nil {
		if o, found := m.Office(id); found {
			name = o.Name
		}
	}
	ctx := application.WithOrg(r.Context(), s.org(r))
	rows, err := s.SoD.SetDepartmentTiers(ctx, s.actor(r), id, name, path, in.Rows, level == "leader")
	if err != nil {
		if errors.Is(err, domain.ErrForbidden) {
			writeJSON(w, http.StatusForbidden, map[string]any{"code": "limits_only_down"})
			return
		}
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"rows": rows})
}
