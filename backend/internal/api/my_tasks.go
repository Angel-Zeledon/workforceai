package api

import (
	"net/http"
	"slices"
	"strconv"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/mytasks"
	"aiworkforce/backend/internal/triggers"
)

// Scheduled tasks of a person (internal/mytasks): «cada lunes a las 9 mándame el resumen de ventas».
//
//	POST   /my-tasks/propose        {text, timezone}: reads the sentence and answers the card to confirm ({proposal} or {proposal:null});
//	                                nothing is saved
//	GET    /my-tasks[?office=ID]    mine and the ones shared with me; with office=ID, every task of that department (its leader)
//	POST   /my-tasks                {title, instruction, cron, timezone, office_id, agent_id?, destination?}: the person confirms
//	PATCH  /my-tasks/{id}           the owner edits (or pauses / resumes with {enabled})
//	POST   /my-tasks/{id}/pause     the owner, or the leader of the department
//	POST   /my-tasks/{id}/resume    the owner only
//	PUT    /my-tasks/{id}/share     {users: [...]}: people of the same department who may see it
//	DELETE /my-tasks/{id}           the owner, or the leader of the department
//	GET    /my-tasks/{id}/runs      when it ran and what happened
//
// The server decides who sees what: a task that is not yours, not shared with you and not of your department is a 404.
func (s *server) mountMyTasks(r chi.Router) {
	if s.MyTasks == nil || s.Offices == nil {
		return
	}
	write := s.can(auth.PermRequestsCreate)
	r.With(write).Post("/my-tasks/propose", s.myTaskPropose)
	r.Get("/my-tasks", s.myTaskList)
	r.With(write).Post("/my-tasks", s.myTaskCreate)
	r.With(write).Patch("/my-tasks/{id}", s.myTaskPatch)
	r.With(write).Post("/my-tasks/{id}/pause", s.myTaskPause)
	r.With(write).Post("/my-tasks/{id}/resume", s.myTaskResume)
	r.With(write).Put("/my-tasks/{id}/share", s.myTaskShare)
	r.With(write).Delete("/my-tasks/{id}", s.myTaskDelete)
	r.Get("/my-tasks/{id}/runs", s.myTaskRuns)
}

func (s *server) uid(r *http.Request) string {
	if u := s.viewer(r).UserID; u != "" {
		return u
	}
	return "local"
}

// myTaskView is a task as the person sees it.
type myTaskView struct {
	mytasks.Task
	Mine   bool `json:"mine"`
	Leader bool `json:"leader"` // the viewer leads the department: may pause and delete, never edit
}

func (s *server) myTaskLoad(w http.ResponseWriter, r *http.Request) (mytasks.Task, myTaskView, bool) {
	t, err := s.MyTasks.Get(r.Context(), s.org(r), chi.URLParam(r, "id"))
	if err != nil {
		s.fail(w, err)
		return t, myTaskView{}, false
	}
	uid := s.uid(r)
	v := myTaskView{Task: t, Mine: t.Owner == uid, Leader: s.managesOffice(r, t.OfficeID)}
	if !v.Mine && !v.Leader && !slices.Contains(t.SharedWith, uid) {
		s.fail(w, domain.ErrNotFound)
		return t, v, false
	}
	return t, v, true
}

func (s *server) myTaskPropose(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Text     string `json:"text"`
		Timezone string `json:"timezone"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	if len(in.Text) > 2000 {
		s.fail(w, domain.ErrInvalid)
		return
	}
	tz := strings.TrimSpace(in.Timezone)
	if _, err := triggers.LoadZone(tz); err != nil {
		tz = "UTC"
	}
	p, ok := mytasks.ParseSchedule(in.Text, tz)
	if !ok {
		writeJSON(w, http.StatusOK, map[string]any{"proposal": nil})
		return
	}
	// the departments the person can choose, so the card can ask where it works
	offs := []map[string]string{}
	if m, err := s.Offices.Model(r.Context(), s.org(r)); err == nil {
		for _, id := range m.OfficesOf(s.uid(r)) {
			if o, ok := m.Office(id); ok {
				offs = append(offs, map[string]string{"id": o.ID, "name": o.Name})
			}
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"proposal": p, "offices": offs})
}

func (s *server) myTaskList(w http.ResponseWriter, r *http.Request) {
	uid, org := s.uid(r), s.org(r)
	office := strings.TrimSpace(r.URL.Query().Get("office"))
	if office != "" && !s.managesOffice(r, office) {
		s.fail(w, domain.ErrNotFound)
		return
	}
	list, err := s.MyTasks.List(r.Context(), org, func(t mytasks.Task) bool {
		if office != "" {
			return t.OfficeID == office
		}
		return t.Owner == uid || slices.Contains(t.SharedWith, uid)
	})
	if err != nil {
		s.fail(w, err)
		return
	}
	out := make([]myTaskView, 0, len(list))
	for _, t := range list {
		out = append(out, myTaskView{Task: t, Mine: t.Owner == uid, Leader: office != ""})
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) auditMyTask(r *http.Request, action, id string, d map[string]any) {
	if s.Rec == nil {
		return
	}
	s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: action, Entity: "my_task", EntityID: id, Details: d})
}

func (s *server) myTaskCreate(w http.ResponseWriter, r *http.Request) {
	var in mytasks.Input
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	t, err := s.MyTasks.Create(r.Context(), s.org(r), s.uid(r), in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, myTaskView{Task: t, Mine: true})
}

func (s *server) myTaskPatch(w http.ResponseWriter, r *http.Request) {
	cur, _, ok := s.myTaskLoad(w, r)
	if !ok {
		return
	}
	var in mytasks.Input
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	if in.OfficeID == "" {
		in.OfficeID = cur.OfficeID
	}
	t, err := s.MyTasks.Update(r.Context(), s.org(r), s.uid(r), cur.ID, in)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, myTaskView{Task: t, Mine: true})
}

func (s *server) myTaskToggle(w http.ResponseWriter, r *http.Request, enabled bool) {
	cur, v, ok := s.myTaskLoad(w, r)
	if !ok {
		return
	}
	t, err := s.MyTasks.SetEnabled(r.Context(), s.org(r), s.uid(r), v.Leader && !v.Mine, cur.ID, enabled)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, myTaskView{Task: t, Mine: v.Mine, Leader: v.Leader})
}

func (s *server) myTaskPause(w http.ResponseWriter, r *http.Request)  { s.myTaskToggle(w, r, false) }
func (s *server) myTaskResume(w http.ResponseWriter, r *http.Request) { s.myTaskToggle(w, r, true) }

func (s *server) myTaskShare(w http.ResponseWriter, r *http.Request) {
	cur, _, ok := s.myTaskLoad(w, r)
	if !ok {
		return
	}
	var in struct {
		Users []string `json:"users"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	t, err := s.MyTasks.Share(r.Context(), s.org(r), s.uid(r), cur.ID, in.Users)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, myTaskView{Task: t, Mine: true})
}

func (s *server) myTaskDelete(w http.ResponseWriter, r *http.Request) {
	cur, v, ok := s.myTaskLoad(w, r)
	if !ok {
		return
	}
	if err := s.MyTasks.Delete(r.Context(), s.org(r), s.uid(r), v.Leader, cur.ID); err != nil {
		s.fail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) myTaskRuns(w http.ResponseWriter, r *http.Request) {
	cur, _, ok := s.myTaskLoad(w, r)
	if !ok {
		return
	}
	if s.Triggers == nil {
		writeJSON(w, http.StatusOK, map[string]any{"runs": []any{}})
		return
	}
	limit, _ := strconv.Atoi(r.URL.Query().Get("limit"))
	runs, err := s.Triggers.RunsOf(r.Context(), s.org(r), cur.ID, limit)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"runs": runs})
}
