package api

import (
	"fmt"
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

// What the agents remember about the person asking (the employee's "Lo que recuerda tu agente"): GET /memory/me,
// PUT /memory/me (the switch), DELETE /memory/me/notes (forget everything) and PATCH /memory/notes/{id} (correct
// one). Adding and deleting a single note reuses POST and DELETE /memory/notes. Everything is about the caller:
// there is no way to name another person, and a note of somebody else answers 404.
func (s *server) mountPersonMemory(r chi.Router) {
	read := s.can(auth.PermAgentsRead)
	r.With(read).Get("/memory/me", s.getPersonMemory)
	r.With(read).Put("/memory/me", s.putPersonMemory)
	r.With(read).Delete("/memory/me/notes", s.clearPersonMemory)
	r.With(read).Patch("/memory/notes/{id}", s.editPersonNote)
}

type personNoteView struct {
	noteView
	AgentName string `json:"agent_name,omitempty"` // the agent that saved it; empty when the person wrote it
}

func (s *server) getPersonMemory(w http.ResponseWriter, r *http.Request) {
	v, org := s.viewer(r), s.org(r)
	l, err := s.Offices.Notes(r.Context(), org, v, offices.ScopePerson, "")
	if err != nil {
		s.fail(w, err)
		return
	}
	m, err := s.Offices.Model(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	names := map[string]string{}
	for _, a := range m.Agents() {
		names[a.ID] = a.Name
	}
	notes := make([]personNoteView, 0, len(l.Notes))
	for _, n := range l.Notes {
		notes = append(notes, personNoteView{noteView: s.noteView(m, v, n), AgentName: names[n.AgentID]})
	}
	shared, err := s.Offices.Shared(r.Context(), org, v)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"enabled": s.Offices.PersonMemoryOn(r.Context(), org, v.UserID), "can_write": l.CanWrite,
		"notes": notes, "shared": shared})
}

func (s *server) putPersonMemory(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Enabled *bool `json:"enabled"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	if body.Enabled == nil {
		s.fail(w, fmt.Errorf("%w: enabled is required", domain.ErrInvalid))
		return
	}
	v, org := s.viewer(r), s.org(r)
	if err := s.Offices.SetPersonMemory(r.Context(), org, v, *body.Enabled); err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"enabled": *body.Enabled})
}

func (s *server) clearPersonMemory(w http.ResponseWriter, r *http.Request) {
	n, err := s.Offices.ClearPersonNotes(r.Context(), s.org(r), s.viewer(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"removed": n})
}

func (s *server) editPersonNote(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Text string `json:"text"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	v := s.viewer(r)
	n, err := s.Offices.EditNote(r.Context(), s.org(r), v, chi.URLParam(r, "id"), body.Text)
	if err != nil {
		s.fail(w, err)
		return
	}
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, s.noteView(m, v, n))
}
