package api

import (
	"errors"
	"net/http"
	"sort"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/cycles"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

// The calendar of a department (internal/cycles).
//
//	GET    /offices/{id}/cycles                    the department's calendar: country, upcoming dates with their source and
//	                                               «confirm with your advisor» notes, holidays, the task of each date and its state
//	PUT    /offices/{id}/cycles/settings           country, region, time zone, kind of department and the company's own days
//	POST   /offices/{id}/cycles/tasks/{event}      switch a task on (one click): a schedule of the department
//	PATCH  /offices/{id}/cycles/tasks/{event}      pause, resume, another agent, another hour, another offset, another text
//	DELETE /offices/{id}/cycles/tasks/{event}      switch it off
//	GET    /cycles/countries                       countries with a calendar, their regions and zones (for the pickers)
//	GET    /me/suggestions                         what the chat offers this person now, from the cycle of their department
//
// The leader of the department (and the direction) manage it; the server decides, the screen only shows. An employee only
// gets suggestions.
func (s *server) mountCycles(r chi.Router) {
	if s.Cycles == nil || s.Offices == nil {
		return
	}
	read := s.can(auth.PermAgentsRead)
	r.With(read).Get("/offices/{id}/cycles", s.getCycles)
	r.With(read).Put("/offices/{id}/cycles/settings", s.putCycleSettings)
	r.With(read).Post("/offices/{id}/cycles/tasks/{event}", s.activateCycleTask)
	r.With(read).Patch("/offices/{id}/cycles/tasks/{event}", s.patchCycleTask)
	r.With(read).Delete("/offices/{id}/cycles/tasks/{event}", s.deleteCycleTask)
	r.With(read).Get("/cycles/countries", s.cycleCountries)
	r.Get("/me/suggestions", s.mySuggestions)
}

// cycleFail turns a refusal of the cycles into a stable code; anything else goes through the common handler.
func (s *server) cycleFail(w http.ResponseWriter, err error) {
	var ce *cycles.Error
	if !errors.As(err, &ce) {
		s.fail(w, err)
		return
	}
	status := http.StatusBadRequest
	switch {
	case errors.Is(err, domain.ErrNotFound):
		status = http.StatusNotFound
	case errors.Is(err, domain.ErrConflict):
		status = http.StatusConflict
	}
	codeErr(w, status, ce.Code, ce.Msg)
}

func (s *server) cycleLang(r *http.Request) string {
	if l := r.URL.Query().Get("lang"); l != "" {
		return cycles.Loc(l)
	}
	return cycles.Loc(s.teamLocale(r.Context(), s.org(r)))
}

func (s *server) getCycles(w http.ResponseWriter, r *http.Request) {
	office := chi.URLParam(r, "id")
	if !s.managesOffice(r, office) {
		s.fail(w, domain.ErrNotFound)
		return
	}
	v, err := s.Cycles.View(r.Context(), s.org(r), office, s.cycleLang(r))
	if err != nil {
		s.cycleFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}

func (s *server) putCycleSettings(w http.ResponseWriter, r *http.Request) {
	office := chi.URLParam(r, "id")
	if !s.managesOffice(r, office) {
		s.fail(w, domain.ErrNotFound)
		return
	}
	var in cycles.Settings
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	in.OfficeID = office
	st, err := s.Cycles.PutSettings(r.Context(), s.org(r), s.actor(r), in)
	if err != nil {
		s.cycleFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, st)
}

func (s *server) activateCycleTask(w http.ResponseWriter, r *http.Request) {
	office := chi.URLParam(r, "id")
	if !s.managesOffice(r, office) {
		s.fail(w, domain.ErrNotFound)
		return
	}
	var in cycles.ActivateInput
	if err := s.decodeOptional(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	if in.Locale == "" {
		in.Locale = s.cycleLang(r)
	}
	a, err := s.Cycles.Activate(r.Context(), s.org(r), s.actor(r), office, chi.URLParam(r, "event"), in)
	if err != nil {
		s.cycleFail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, a)
}

func (s *server) patchCycleTask(w http.ResponseWriter, r *http.Request) {
	office := chi.URLParam(r, "id")
	if !s.managesOffice(r, office) {
		s.fail(w, domain.ErrNotFound)
		return
	}
	var in cycles.UpdateInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	a, err := s.Cycles.Update(r.Context(), s.org(r), s.actor(r), office, chi.URLParam(r, "event"), in)
	if err != nil {
		s.cycleFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, a)
}

func (s *server) deleteCycleTask(w http.ResponseWriter, r *http.Request) {
	office := chi.URLParam(r, "id")
	if !s.managesOffice(r, office) {
		s.fail(w, domain.ErrNotFound)
		return
	}
	if err := s.Cycles.Deactivate(r.Context(), s.org(r), s.actor(r), office, chi.URLParam(r, "event")); err != nil {
		s.cycleFail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

type countryView struct {
	Country  string              `json:"country"`
	Name     string              `json:"name"`
	Timezone string              `json:"timezone"`
	Status   string              `json:"status"`
	Reviewed string              `json:"reviewed"`
	Regions  []map[string]string `json:"regions"`
}

func (s *server) cycleCountries(w http.ResponseWriter, r *http.Request) {
	loc := s.cycleLang(r)
	out := []countryView{}
	for _, c := range cycles.Countries() {
		cv := countryView{Country: c.Country, Name: c.Name.For(loc), Timezone: c.Timezone, Status: c.Status, Reviewed: c.Reviewed, Regions: []map[string]string{}}
		for k, n := range c.Regions {
			cv.Regions = append(cv.Regions, map[string]string{"id": k, "name": n.Name.For(loc)})
		}
		sort.Slice(cv.Regions, func(i, j int) bool { return cv.Regions[i]["id"] < cv.Regions[j]["id"] })
		out = append(out, cv)
	}
	writeJSON(w, http.StatusOK, map[string]any{"countries": out, "professions": cycles.Professions()})
}

// mySuggestions answers what the chat offers the person now: the work of the moment of their departments' cycles. An
// employee gets the work; a leader also the reviews and reports; the direction those of General. Nothing to offer (no
// department, no cycle, no country) is an empty list and the screen keeps its own suggestions.
func (s *server) mySuggestions(w http.ResponseWriter, r *http.Request) {
	empty := map[string]any{"suggestions": []cycles.Suggestion{}}
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	v := s.viewer(r)
	var refs []cycles.OfficeRef
	for _, o := range m.Offices() {
		member, lead := m.IsMember(v.UserID, o.ID), m.IsLead(v.UserID, o.ID)
		switch {
		case o.ID == offices.GeneralID:
			if v.Admin || lead { // everybody is a member of General: only its leaders and the direction get the direction's cycle
				refs = append(refs, cycles.OfficeRef{ID: o.ID, Lead: true})
			}
		case v.UserID != "" && member:
			refs = append(refs, cycles.OfficeRef{ID: o.ID, Lead: lead || m.IsWorkLead(v.UserID, o.ID)})
		}
	}
	if len(refs) == 0 {
		writeJSON(w, http.StatusOK, empty)
		return
	}
	// the deepest department first: the person's own team before the ones above
	sort.SliceStable(refs, func(i, j int) bool { return m.Depth(refs[i].ID) > m.Depth(refs[j].ID) })
	max := 4
	list, err := s.Cycles.Suggest(r.Context(), s.org(r), cycles.SuggestInput{Offices: refs, Loc: s.cycleLang(r), Max: max})
	if err != nil {
		s.fail(w, err)
		return
	}
	if list == nil {
		list = []cycles.Suggestion{}
	}
	writeJSON(w, http.StatusOK, map[string]any{"suggestions": list})
}
