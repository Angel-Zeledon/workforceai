package api

import (
	"net/http"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/orgchart"
	"aiworkforce/backend/internal/policy"
	"aiworkforce/backend/internal/roles"
)

// The department tree (docs/superpowers/specs/2026-12-07-arbol-de-departamentos-y-escala.md): a leader creates the
// sub-departments of their department and an admin, or the leader that holds both places, reorganizes the branches.
// Both are structure: they never open the content of a private department.

func (s *server) mountOfficeTree(r chi.Router) {
	read := s.can(auth.PermAgentsRead)
	r.With(read).Post("/offices/{id}/children", s.createSubOffice)
	r.With(read).Post("/offices/{id}/move", s.moveOffice)
	s.mountOfficeBranch(r)
}

// officeForStructure finds the office for a person who changes its structure. A private office is invisible to whoever
// can neither enter it nor administer it: that is a 404, not a refusal that confirms it exists.
func officeForStructure(m *offices.Model, v offices.Viewer, id string) (offices.Office, bool) {
	o, ok := m.Office(id)
	if !ok || o.Visibility == offices.Private && !m.CanEnter(v, id) && !m.CanAdminister(v, id) {
		return offices.Office{}, false
	}
	return o, true
}

func (s *server) createSubOffice(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Name       string `json:"name"`
		Visibility string `json:"visibility"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	v, org, parent := s.viewer(r), s.org(r), chi.URLParam(r, "id")
	m, err := s.Offices.ModelFor(r.Context(), org, v.UserID)
	if err != nil {
		s.fail(w, err)
		return
	}
	if _, ok := officeForStructure(m, v, parent); !ok {
		s.fail(w, domain.ErrNotFound)
		return
	}
	if err := s.Offices.CheckCreateUnder(r.Context(), org, v, parent); err != nil {
		s.fail(w, err)
		return
	}
	if strings.TrimSpace(body.Name) == "" {
		s.fail(w, errBad("the name of the department is required"))
		return
	}
	if lim := s.planLimits(r.Context(), org); lim.MaxDepartments > 0 {
		if all, err := s.OrgChart.Departments(r.Context()); err == nil && policy.AtLimit(len(all), lim.MaxDepartments) {
			s.fail(w, &domain.PlanLimitError{Kind: policy.LimitDepartments, Limit: lim.MaxDepartments, Plan: lim.ID})
			return
		}
	}
	under := parent
	if under == offices.GeneralID {
		under = ""
	}
	d, err := s.OrgChart.CreateDepartment(r.Context(), orgchart.DepartmentInput{Name: body.Name, ParentID: under})
	if err != nil {
		s.fail(w, err)
		return
	}
	o, err := s.Offices.Enable(r.Context(), org, v, d.ID, body.Visibility)
	if err != nil {
		_ = s.OrgChart.DeleteDepartment(r.Context(), d.ID) // no department without its office
		s.fail(w, err)
		return
	}
	s.ensureOfficeFolder(r.Context(), o, roles.ProfessionOther)
	s.writeOffice(w, r, o, http.StatusCreated)
}

func (s *server) moveOffice(w http.ResponseWriter, r *http.Request) {
	var body struct {
		ParentID     string `json:"parent_id"`
		ConfirmToken string `json:"confirm_token"` // the token of the preview (POST /offices/{id}/move/preview)
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	if s.Branch != nil { // the move needs the confirmation of what it changes
		id := chi.URLParam(r, "id")
		if _, err := s.Branch.Move(r.Context(), s.branchActor(r), id, body.ParentID, body.ConfirmToken); err != nil {
			s.branchFail(w, err)
			return
		}
		if o, ok := s.officeAfterMove(r, id); ok {
			s.writeOffice(w, r, o, http.StatusOK)
			return
		}
		w.WriteHeader(http.StatusNoContent)
		return
	}
	v, org, id := s.viewer(r), s.org(r), chi.URLParam(r, "id")
	m, err := s.Offices.ModelFor(r.Context(), org, v.UserID)
	if err != nil {
		s.fail(w, err)
		return
	}
	if _, ok := officeForStructure(m, v, id); !ok {
		s.fail(w, domain.ErrNotFound)
		return
	}
	if dest := strings.TrimSpace(body.ParentID); dest != "" && dest != offices.GeneralID {
		if _, ok := officeForStructure(m, v, dest); !ok {
			if _, isOffice := m.Office(dest); isOffice || !v.Admin {
				s.fail(w, domain.ErrNotFound)
				return
			}
		}
	}
	if id == offices.GeneralID {
		s.fail(w, errBad("General is the root and does not move"))
		return
	}
	if err := s.Offices.CheckMove(r.Context(), org, v, id, strings.TrimSpace(body.ParentID)); err != nil {
		s.fail(w, err)
		return
	}
	dest := strings.TrimSpace(body.ParentID)
	if dest == offices.GeneralID {
		dest = ""
	}
	from := m.DepartmentParent(id)
	if _, err := s.OrgChart.MoveDepartment(r.Context(), id, dest); err != nil {
		s.fail(w, err)
		return
	}
	s.Offices.AuditMove(r.Context(), org, v, id, from, dest)
	o, ok := s.officeAfterMove(r, id)
	if !ok {
		w.WriteHeader(http.StatusNoContent)
		return
	}
	s.writeOffice(w, r, o, http.StatusOK)
}

func (s *server) officeAfterMove(r *http.Request, id string) (offices.Office, bool) {
	m, err := s.Offices.Fresh(r.Context(), s.org(r))
	if err != nil {
		return offices.Office{}, false
	}
	return m.Office(id)
}
