package api

import (
	"net/http"
	"slices"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/controls"
	"aiworkforce/backend/internal/offices"
)

// The switch of a department (controls/officestop.go).
//
//	GET  /org/office-stops            the stopped departments the viewer may know about, and which ones they may stop or resume
//	POST /offices/{id}/stop           {reason}: stops the department and everything below it
//	POST /offices/{id}/resume         {reason}: lifts that stop (the ones above it keep holding)
//
// Who may: the leader of the department or of one above it (a leader leads their whole branch), the direction of the
// business and the administration of the platform. The server decides; the screen only shows the buttons.

func (s *server) mountOfficeStops(r chi.Router) {
	if s.Controls == nil || s.Offices == nil {
		return
	}
	read := s.can(auth.PermActivityRead) // every role holds it; each handler decides who sees and who may act
	r.With(read).Get("/org/office-stops", s.officeStopsList)
	r.With(read).Post("/offices/{id}/stop", s.officeStop)
	r.With(read).Post("/offices/{id}/resume", s.officeResume)
}

// mayStopOffice says whether the viewer may stop or resume the department.
func (s *server) mayStopOffice(r *http.Request, office string) bool {
	if s.isBusiness(r) || s.isPlatform(r) {
		return true
	}
	if office == offices.GeneralID {
		return false
	}
	return s.ledDepartments(r)[office]
}

type officeStopView struct {
	controls.OfficeStop
	Name          string `json:"name"`
	Path          string `json:"path"`
	StoppedByName string `json:"stopped_by_name,omitempty"`
	CanResume     bool   `json:"can_resume"`
}

func (s *server) officeStopsList(w http.ResponseWriter, r *http.Request) {
	stops, err := s.Controls.OfficeStops(r.Context(), s.org(r))
	if err != nil {
		s.connErr(w, err)
		return
	}
	full := s.isBusiness(r) || s.isPlatform(r)
	led := s.ledDepartments(r)
	m := s.quotaModel(r)
	out := []officeStopView{}
	for _, st := range stops {
		// a leader also learns of a stop above their branch (it is why their department does not run)
		visible := full || led[st.OfficeID]
		if !visible && m != nil {
			for id := range led {
				if slices.Contains(m.Ancestors(id), st.OfficeID) {
					visible = true
					break
				}
			}
		}
		if !visible {
			continue
		}
		v := officeStopView{OfficeStop: st, CanResume: s.mayStopOffice(r, st.OfficeID)}
		v.Name = st.OfficeID
		if m != nil {
			if o, ok := m.Office(st.OfficeID); ok {
				v.Name, v.Path = o.Name, o.Path
			}
		}
		if n := s.personName(r.Context(), s.org(r), st.StoppedBy); n != "" && n != "Guest" && n != "You" {
			v.StoppedByName = n
		}
		out = append(out, v)
	}
	writeJSON(w, http.StatusOK, map[string]any{"stops": out, "all": full, "manageable": s.manageableOffices(r, full, led)})
}

// manageableOffices are the departments the viewer may stop (nil with "all" = every one).
func (s *server) manageableOffices(r *http.Request, full bool, led map[string]bool) []string {
	out := []string{}
	if full {
		return out
	}
	for id := range led {
		out = append(out, id)
	}
	slices.Sort(out)
	return out
}

func (s *server) officeStop(w http.ResponseWriter, r *http.Request) {
	office := chi.URLParam(r, "id")
	if !s.mayStopOffice(r, office) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo los responsables del departamento o de uno superior, y la dirección, pueden detenerlo.")
		return
	}
	var body struct {
		Reason string `json:"reason"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.connErr(w, err)
		return
	}
	if _, err := s.Controls.StopOffice(r.Context(), s.org(r), office, body.Reason, s.actor(r)); err != nil {
		s.connErr(w, err)
		return
	}
	s.officeStopsList(w, r)
}

func (s *server) officeResume(w http.ResponseWriter, r *http.Request) {
	office := chi.URLParam(r, "id")
	if !s.mayStopOffice(r, office) {
		codeErr(w, http.StatusForbidden, "forbidden", "Solo los responsables del departamento o de uno superior, y la dirección, pueden reanudarlo.")
		return
	}
	var body struct {
		Reason string `json:"reason"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.connErr(w, err)
		return
	}
	if err := s.Controls.ResumeOffice(r.Context(), s.org(r), office, body.Reason, s.actor(r)); err != nil {
		s.connErr(w, err)
		return
	}
	s.officeStopsList(w, r)
}
