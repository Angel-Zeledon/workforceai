package api

import (
	"cmp"
	"context"
	"errors"
	"net/http"
	"net/url"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/desk"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/employeetest"
	"aiworkforce/backend/internal/needsyou"
	"aiworkforce/backend/internal/offices"
)

// Department help desk, «Ventanilla» (internal/desk). Any person of the company asks a department without being in it;
// the department's agent answers ONLY from the documents the department published, citing them, or the question is
// passed to a person of the department (it lands in their «Te necesitan»).
//
// Employee side (every role that may chat):
//
//	GET  /desk/departments        the departments with an open desk (a door: id and name, nothing of what is inside)
//	POST /desk/questions          {office_id, text}: the question and its answer (or «lo pasé a una persona»)
//	GET  /desk/questions/mine     the person's own questions with their answers and the names of the cited documents
//
// Department side (the people of the department and the direction; a private department answers 404 to everybody
// else, and an admin who is not in it cannot read its questions):
//
//	GET  /offices/{id}/desk                          settings and the published folder; the responsible and the direction
//	PUT  /offices/{id}/desk                          {enabled, agent_id, paths}: the responsible or the direction
//	GET  /offices/{id}/desk/questions?status=        the questions, with who asked
//	POST /offices/{id}/desk/questions/{q}/answer     {text}: a person answers a question that was passed to them
//	POST /offices/{id}/desk/questions/{q}/wrong      {note, make_case}: marks the agent's answer as wrong; optionally a test case
//
// The asker never receives another person's question, a path, a file or anything of the department but the answer and
// the names of the cited documents. A desk that is off answers like a department that has none (404).

func (s *server) mountDesk(r chi.Router) {
	if s.Desk == nil {
		return
	}
	read, post := s.can(auth.PermActivityRead), s.can(auth.PermConversationsPost)
	r.With(read).Get("/desk/departments", s.deskDepartments)
	r.With(post).Post("/desk/questions", s.deskAsk)
	r.With(read).Get("/desk/questions/mine", s.deskMine)
	r.With(read).Get("/offices/{id}/desk", s.deskGet)
	r.With(read).Put("/offices/{id}/desk", s.deskPut)
	r.With(read).Get("/offices/{id}/desk/questions", s.deskQuestions)
	r.With(post).Post("/offices/{id}/desk/questions/{qid}/answer", s.deskAnswer)
	r.With(post).Post("/offices/{id}/desk/questions/{qid}/wrong", s.deskWrong)
}

const deskRateMsg = "Hiciste muchas preguntas seguidas. Espera un rato antes de preguntar de nuevo."

func (s *server) deskFail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, desk.ErrNotFound):
		codeErr(w, http.StatusNotFound, "not_found", "not found")
	case errors.Is(err, desk.ErrInvalid):
		codeErr(w, http.StatusBadRequest, "invalid", "invalid")
	case errors.Is(err, desk.ErrRateLimited):
		codeErr(w, http.StatusTooManyRequests, "desk_rate_limited", deskRateMsg)
	case errors.Is(err, desk.ErrForbidden):
		codeErr(w, http.StatusForbidden, "forbidden", "forbidden")
	default:
		s.fail(w, err)
	}
}

// deskPerson is the person of the request (the demo acts as «demo»). ok=false: not a person (an agent, a token).
func (s *server) deskPerson(r *http.Request, m *offices.Model) (desk.Person, bool) {
	id := application.PersonFrom(r.Context())
	if id == "" && !s.AuthEnabled {
		id = "demo"
	}
	if id == "" {
		return desk.Person{}, false
	}
	p := desk.Person{ID: id, Name: id}
	if m != nil {
		if x, ok := m.Person(id); ok && strings.TrimSpace(x.Name) != "" {
			p.Name = x.Name
		}
	}
	return p, true
}

func (s *server) deskModel(r *http.Request) *offices.Model {
	if s.Offices == nil {
		return nil
	}
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		return nil
	}
	return m
}

func (s *server) deskOrgCtx(r *http.Request) context.Context {
	return application.WithOrg(r.Context(), s.org(r))
}

// deskStaff reports whether the viewer works the desk of the department: its members, and the direction where it may
// look inside (never the inside of a private department it is not in; the company office is the direction's only).
func deskStaff(m *offices.Model, v offices.Viewer, o offices.Office) bool {
	if o.General {
		return v.Admin
	}
	if m.IsMember(v.UserID, o.ID) {
		return true
	}
	return v.Admin && m.CanSeeOfficeWork(v, o.ID)
}

// deskOffice resolves {id}. It answers 404 itself when the viewer has nothing to do with the department's desk.
func (s *server) deskOffice(w http.ResponseWriter, r *http.Request, needManage bool) (*offices.Model, offices.Office, bool) {
	m := s.deskModel(r)
	if m == nil {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return nil, offices.Office{}, false
	}
	o, ok := m.Office(chi.URLParam(r, "id"))
	v := s.viewer(r)
	manage := ok && m.CanManage(v, o.ID)
	if !ok || !manage && !deskStaff(m, v, o) {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return nil, offices.Office{}, false
	}
	if needManage && !manage {
		codeErr(w, http.StatusForbidden, "forbidden", "forbidden")
		return nil, offices.Office{}, false
	}
	return m, o, true
}

// ---- the person who asks ----

type deskDoor struct {
	OfficeID string `json:"office_id"`
	Name     string `json:"name"`
	General  bool   `json:"general,omitempty"`
}

func (s *server) deskDepartments(w http.ResponseWriter, r *http.Request) {
	m := s.deskModel(r)
	out := []deskDoor{}
	if m != nil {
		on, err := s.Desk.Enabled(r.Context(), s.org(r))
		if err != nil {
			s.deskFail(w, err)
			return
		}
		for _, st := range on {
			if o, ok := m.Office(st.OfficeID); ok && st.AgentID != "" {
				out = append(out, deskDoor{OfficeID: o.ID, Name: o.Name, General: o.General})
			}
		}
	}
	writeJSON(w, http.StatusOK, out)
}

// deskAsked is a question as its ASKER sees it: the answer and the names of the cited documents, nothing else.
type deskAsked struct {
	ID         string   `json:"id"`
	OfficeID   string   `json:"office_id"`
	OfficeName string   `json:"office_name"`
	Text       string   `json:"text"`
	Status     string   `json:"status"`
	Reason     string   `json:"reason,omitempty"`
	Answer     string   `json:"answer,omitempty"`
	Cites      []string `json:"cites"`
	AnsweredBy string   `json:"answered_by,omitempty"` // the person's name when a person of the department answered
	CreatedAt  string   `json:"created_at"`
	AnsweredAt string   `json:"answered_at,omitempty"`
}

func askedView(q desk.Question, officeName string) deskAsked {
	a := deskAsked{ID: q.ID, OfficeID: q.OfficeID, OfficeName: officeName, Text: q.Text, Status: q.Status, Reason: q.Reason, Answer: q.Answer,
		Cites: q.Cites, AnsweredBy: q.AnsweredByName, CreatedAt: q.CreatedAt.Format("2006-01-02T15:04:05Z07:00")}
	if a.Cites == nil {
		a.Cites = []string{}
	}
	if q.AnsweredAt != nil {
		a.AnsweredAt = q.AnsweredAt.Format("2006-01-02T15:04:05Z07:00")
	}
	return a
}

func (s *server) deskAsk(w http.ResponseWriter, r *http.Request) {
	var body struct {
		OfficeID string `json:"office_id"`
		Text     string `json:"text"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	m := s.deskModel(r)
	who, ok := s.deskPerson(r, m)
	if !ok {
		codeErr(w, http.StatusForbidden, "forbidden", "only a person can ask")
		return
	}
	o, found := offices.Office{}, false
	if m != nil {
		o, found = m.Office(body.OfficeID)
	}
	if !found {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return
	}
	if !s.quotaGate(w, r) { // asking costs the person's quota like any chat message
		return
	}
	ctx := s.deskOrgCtx(r)
	q, err := s.Desk.Ask(ctx, s.org(r), o.ID, o.Name, who, body.Text)
	if err != nil {
		s.deskFail(w, err)
		return
	}
	if q.Status == desk.StatusEscalated {
		s.deskTellStaff(ctx, m, o, q)
	}
	writeJSON(w, http.StatusOK, askedView(q, o.Name))
}

func (s *server) deskMine(w http.ResponseWriter, r *http.Request) {
	m := s.deskModel(r)
	who, ok := s.deskPerson(r, m)
	if !ok {
		writeJSON(w, http.StatusOK, []deskAsked{})
		return
	}
	qs, err := s.Desk.Mine(r.Context(), s.org(r), who.ID)
	if err != nil {
		s.deskFail(w, err)
		return
	}
	out := make([]deskAsked, 0, len(qs))
	for _, q := range qs {
		name := q.OfficeID
		if m != nil {
			if o, ok := m.Office(q.OfficeID); ok {
				name = o.Name
			}
		}
		out = append(out, askedView(q, name))
	}
	writeJSON(w, http.StatusOK, out)
}

// deskTellStaff sends the live «a question waits» frame to the people who answer for the department (the responsibles,
// or the direction when it has none). Their list is read again by the screen; nothing of the question travels.
func (s *server) deskTellStaff(ctx context.Context, m *offices.Model, o offices.Office, q desk.Question) {
	if s.Rec == nil {
		return
	}
	to := slicesClone(o.Leads)
	if len(to) == 0 {
		return
	}
	s.Rec.Emit(ctx, application.Action{Type: "desk.escalated", Entity: "desk_question", EntityID: q.ID, SkipAudit: true, Audience: to,
		Payload: map[string]any{"office_id": o.ID}})
}

func slicesClone(in []string) []string { return append([]string(nil), in...) }

// ---- the department ----

type deskSettingsView struct {
	desk.Settings
	OfficeName string `json:"office_name"`
	// Folder is where the department drops what it publishes (the default folder; "" until the desk is first turned on).
	Folder string `json:"folder"`
	// CanManage: the viewer may change the settings; CanAnswer: the viewer works the questions.
	CanManage bool `json:"can_manage"`
	CanAnswer bool `json:"can_answer"`
	Waiting   int  `json:"waiting"`
}

func (s *server) deskGet(w http.ResponseWriter, r *http.Request) {
	m, o, ok := s.deskOffice(w, r, false)
	if !ok {
		return
	}
	st, err := s.Desk.Settings(r.Context(), s.org(r), o.ID)
	if err != nil {
		s.deskFail(w, err)
		return
	}
	v := s.viewer(r)
	view := deskSettingsView{Settings: st, OfficeName: o.Name, CanManage: m.CanManage(v, o.ID), CanAnswer: deskStaff(m, v, o)}
	if view.CanAnswer {
		if qs, err := s.Desk.ForOffice(r.Context(), s.org(r), o.ID, desk.StatusEscalated); err == nil {
			view.Waiting = len(qs)
		}
	}
	if st.Enabled && s.DeskLibrary != nil {
		view.Folder, _ = s.DeskLibrary.EnsureFolder(s.deskOrgCtx(r), s.org(r), o.ID, o.Name)
	}
	writeJSON(w, http.StatusOK, view)
}

func (s *server) deskPut(w http.ResponseWriter, r *http.Request) {
	m, o, ok := s.deskOffice(w, r, true)
	if !ok {
		return
	}
	var in desk.SettingsInput
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	// the agent that answers works for the department, and is not somebody's personal agent
	agentOK := func(id string) bool {
		if m.Agent(id).OwnerKind == offices.OwnerPerson {
			return false
		}
		return m.WorksFor(id, o.ID)
	}
	st, err := s.Desk.SetSettings(s.deskOrgCtx(r), s.org(r), o.ID, o.Name, application.ActorFrom(r.Context(), "user"), in, agentOK)
	if err != nil {
		s.deskFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, st)
}

// deskQuestion is a question as the DEPARTMENT sees it (with who asked).
type deskQuestion struct {
	desk.Question
	AgentName string `json:"agent_name,omitempty"`
}

func (s *server) deskQuestions(w http.ResponseWriter, r *http.Request) {
	m, o, ok := s.deskOffice(w, r, false)
	if !ok {
		return
	}
	if !deskStaff(m, s.viewer(r), o) {
		codeErr(w, http.StatusNotFound, "not_found", "not found") // the direction of a private department reads nothing inside
		return
	}
	qs, err := s.Desk.ForOffice(r.Context(), s.org(r), o.ID, r.URL.Query().Get("status"))
	if err != nil {
		s.deskFail(w, err)
		return
	}
	names := map[string]string{}
	if agents, err := s.Store.ListAgents(r.Context(), s.org(r)); err == nil {
		for _, a := range agents {
			names[a.ID] = a.Name
		}
	}
	out := make([]deskQuestion, 0, len(qs))
	for _, q := range qs {
		if q.Cites == nil {
			q.Cites = []string{}
		}
		out = append(out, deskQuestion{Question: q, AgentName: names[q.AgentID]})
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) deskStaffOffice(w http.ResponseWriter, r *http.Request, needManage bool) (offices.Office, desk.Person, bool) {
	m, o, ok := s.deskOffice(w, r, needManage)
	if !ok {
		return o, desk.Person{}, false
	}
	if !deskStaff(m, s.viewer(r), o) {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return o, desk.Person{}, false
	}
	who, isPerson := s.deskPerson(r, m)
	if !isPerson {
		codeErr(w, http.StatusForbidden, "forbidden", "only a person can do this")
		return o, desk.Person{}, false
	}
	return o, who, true
}

func (s *server) deskAnswer(w http.ResponseWriter, r *http.Request) {
	o, who, ok := s.deskStaffOffice(w, r, false)
	if !ok {
		return
	}
	var body struct {
		Text string `json:"text"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	q, err := s.Desk.HumanAnswer(s.deskOrgCtx(r), s.org(r), o.ID, who, chi.URLParam(r, "qid"), body.Text)
	if err != nil {
		s.deskFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, q)
}

func (s *server) deskWrong(w http.ResponseWriter, r *http.Request) {
	o, who, ok := s.deskStaffOffice(w, r, true)
	if !ok {
		return
	}
	var body struct {
		Note     string `json:"note"`
		MakeCase bool   `json:"make_case"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	ctx, org := s.deskOrgCtx(r), s.org(r)
	q, err := s.Desk.MarkWrong(ctx, org, o.ID, who, chi.URLParam(r, "qid"), body.Note)
	if err != nil {
		s.deskFail(w, err)
		return
	}
	// optionally the wrong answer becomes a case of the agent's employee test (the same hook as «not useful» feedback)
	if body.MakeCase && s.EmployeeTests != nil && q.CaseID == "" && q.AgentID != "" {
		in := employeetest.CaseInput{Title: clipRunes(q.Text, 60), Prompt: q.Text, Must: q.WrongNote, MustNot: clipRunes(q.Answer, 600)}
		if c, err := s.EmployeeTests.SaveCase(ctx, who.ID, q.AgentID, "", in); err == nil {
			if q2, err := s.Desk.SetCase(ctx, org, q, c.ID); err == nil {
				q = q2
			}
		} else if !errors.Is(err, domain.ErrConflict) { // a full test (10 cases) just does not take one more
			s.employeeTestFail(w, err)
			return
		}
	}
	writeJSON(w, http.StatusOK, q)
}

func clipRunes(s string, n int) string {
	if r := []rune(s); len(r) > n {
		return string(r[:n])
	}
	return s
}

// nyDesk: the questions passed to a person that wait for the viewer: the responsibles of the department (and the
// direction when the department has none and it may look inside). The list links to the department's «Ventanilla» tab.
func (s *server) nyDesk(r *http.Request, v nyViewer) needsyou.Source {
	if s.Desk == nil || !v.person {
		return needsyou.Source{}
	}
	return needsyou.Source{Kind: needsyou.KindDesk, Collect: func(ctx context.Context, _ bool) ([]needsyou.Item, error) {
		m := s.deskModel(r)
		if m == nil {
			return nil, nil
		}
		waiting, err := s.Desk.Waiting(ctx, s.org(r))
		if err != nil {
			return nil, err
		}
		viewer := offices.Viewer{UserID: v.uid, Admin: v.role == string(auth.RoleOwner) || v.role == string(auth.RoleAdmin) || !s.AuthEnabled}
		var out []needsyou.Item
		for _, q := range waiting {
			o, ok := m.Office(q.OfficeID)
			if !ok || !(m.IsWorkLead(v.uid, o.ID) || len(o.Leads) == 0 && deskStaff(m, viewer, o)) {
				continue
			}
			it := needsyou.Item{ID: q.ID, Title: clipRunes(q.Text, 140), Detail: "De " + cmp.Or(q.AskerName, "—"), CreatedAt: q.CreatedAt,
				OfficeID: o.ID, OfficeName: o.Name, Target: "/offices/" + url.PathEscape(o.ID) + "?tab=desk"}
			if o.General {
				it.OfficeID, it.OfficeName = "", ""
			}
			out = append(out, it)
		}
		return out, nil
	}}
}
