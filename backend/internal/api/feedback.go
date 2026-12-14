package api

import (
	"cmp"
	"net/http"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/employeetest"
	"aiworkforce/backend/internal/feedback"
	"aiworkforce/backend/internal/offices"
)

// Thumb of usefulness on the answers of an agent (internal/feedback):
//
//	PUT    /conversations/{id}/messages/{mid}/feedback   {"value":"up|down","reason","comment"}  the person's own vote
//	DELETE /conversations/{id}/messages/{mid}/feedback   removes it (204, also when there was none)
//	GET    /conversations/{id}/feedback                  the person's own votes in that conversation
//	GET    /agents/{id}/feedback                         utility of an agent, last 30 days: its office's lead and direction
//	POST   /agents/{id}/feedback/{vote}/case             turns a down vote into a case of the employee test (the lead)
//	GET    /feedback/departments                         utility per department: the lead's offices, direction sees all
//
// A person votes only on what they read: the conversation guard and the same message read as the chat (a private
// office's agents and another person's thread answer 404). Counts and the most common reasons go to the lead of the
// agent's office and to direction; the free comments (and the conversion into a case) only to whoever may also see
// that office's work, so a private office's comments never reach an admin outside it.

func (s *server) mountFeedback(r chi.Router) {
	if s.Feedback == nil {
		return
	}
	read := s.can(auth.PermConversationsRead)
	r.With(read).Put("/conversations/{id}/messages/{mid}/feedback", s.putFeedback)
	r.With(read).Delete("/conversations/{id}/messages/{mid}/feedback", s.deleteFeedback)
	r.With(read).Get("/conversations/{id}/feedback", s.myFeedback)
	r.With(s.can(auth.PermAgentsRead), s.workAgent).Get("/agents/{id}/feedback", s.agentFeedback)
	r.With(s.can(auth.PermAgentsRead), s.workAgent).Post("/agents/{id}/feedback/{vote}/case", s.feedbackToCase)
	r.With(read).Get("/feedback/departments", s.feedbackDepartments)
}

func (s *server) feedbackPerson(r *http.Request) string {
	return cmp.Or(application.PersonFrom(r.Context()), "user")
}

// feedbackMessages reads the conversation as the chat does for this person (404 when hidden).
func (s *server) feedbackMessages(w http.ResponseWriter, r *http.Request) (string, []domain.Message, bool) {
	id := chi.URLParam(r, "id")
	if ok, err := s.work(r).conversationID(id, true); err != nil || !ok {
		s.fail(w, cmp.Or(err, notFound("conversation", id)))
		return "", nil, false
	}
	msgs, _, err := s.Queries.ChatMessages(s.work(r).context().Context(), id, "", 0)
	if err != nil {
		s.fail(w, err)
		return "", nil, false
	}
	return id, msgs, true
}

func (s *server) feedbackOffice(r *http.Request, agentID string) string {
	if s.Offices != nil {
		if m, err := s.Offices.Model(r.Context(), s.org(r)); err == nil {
			return cmp.Or(m.Agent(agentID).OfficeID, offices.GeneralID)
		}
	}
	return offices.GeneralID
}

func (s *server) putFeedback(w http.ResponseWriter, r *http.Request) {
	var in feedback.Input
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	in, err := feedback.Clean(in)
	if err != nil {
		codeErr(w, http.StatusBadRequest, "invalid", "value must be up or down, with a known reason")
		return
	}
	conv, msgs, ok := s.feedbackMessages(w, r)
	if !ok {
		return
	}
	var msg, question *domain.Message
	mid := chi.URLParam(r, "mid")
	for i := range msgs {
		if msgs[i].ID == mid {
			msg = &msgs[i]
		}
	}
	if msg == nil {
		s.fail(w, notFound("message", mid))
		return
	}
	if msg.From == "" || msg.From == "user" || msg.From == "system" {
		codeErr(w, http.StatusBadRequest, "not_an_answer", "only the answers of an agent can be rated")
		return
	}
	if _, err := s.Store.GetAgent(r.Context(), s.org(r), msg.From); err != nil {
		codeErr(w, http.StatusBadRequest, "not_an_answer", "only the answers of an agent can be rated")
		return
	}
	now := time.Now().UTC()
	v := feedback.Vote{ID: feedback.NewID(), MessageID: msg.ID, ConversationID: conv, AgentID: msg.From, OfficeID: s.feedbackOffice(r, msg.From),
		UserID: s.feedbackPerson(r), Value: in.Value, Reason: in.Reason, Comment: in.Comment, CreatedAt: now, UpdatedAt: now}
	if in.Value == feedback.Down && in.Reason != "" && msg.ReplyTo != nil {
		for i := range msgs {
			if msgs[i].ID == *msg.ReplyTo {
				question = &msgs[i]
			}
		}
		if question != nil {
			v.Prompt = feedback.Clip(question.Text)
		}
	}
	out, err := s.Feedback.Put(r.Context(), s.org(r), v)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, out)
}

func (s *server) deleteFeedback(w http.ResponseWriter, r *http.Request) {
	if _, _, ok := s.feedbackMessages(w, r); !ok {
		return
	}
	if err := s.Feedback.Delete(r.Context(), s.org(r), s.feedbackPerson(r), chi.URLParam(r, "mid")); err != nil {
		s.fail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) myFeedback(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	if ok, err := s.work(r).conversationID(id, true); err != nil || !ok {
		s.fail(w, cmp.Or(err, notFound("conversation", id)))
		return
	}
	votes, err := s.Feedback.Mine(r.Context(), s.org(r), s.feedbackPerson(r), id)
	if err != nil {
		s.fail(w, err)
		return
	}
	type mine struct {
		MessageID string `json:"message_id"`
		Value     string `json:"value"`
		Reason    string `json:"reason,omitempty"`
		Comment   string `json:"comment,omitempty"`
	}
	out := make([]mine, 0, len(votes))
	for _, v := range votes {
		out = append(out, mine{v.MessageID, v.Value, v.Reason, v.Comment})
	}
	writeJSON(w, http.StatusOK, map[string]any{"votes": out})
}

// feedbackRights says what the person may see of the feedback of an agent: manage (counts and reasons: admins and
// the lead of its office) and comments (also the free text: whoever sees that office's work).
func (s *server) feedbackRights(r *http.Request, agentID string) (manage, comments bool, err error) {
	m, v, err := s.agentModel(r)
	if err != nil {
		return false, false, err
	}
	if m == nil {
		ok := !s.AuthEnabled || s.has(r, auth.PermAgentsWrite)
		return ok, ok, nil
	}
	office := m.Agent(agentID).OfficeID
	manage = v.Admin || m.IsLead(v.UserID, office)
	return manage, manage && m.CanSeeWork(v, agentID), nil
}

type feedbackItem struct {
	ID          string    `json:"id"`
	Reason      string    `json:"reason"`
	Comment     string    `json:"comment"`
	CreatedAt   time.Time `json:"created_at"`
	CaseID      string    `json:"case_id,omitempty"`
	Convertible bool      `json:"convertible"`
}

func (s *server) recentVotes(r *http.Request) ([]feedback.Vote, error) {
	return s.Feedback.Since(r.Context(), s.org(r), time.Now().UTC().AddDate(0, 0, -feedback.WindowDays))
}

func (s *server) agentFeedback(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	manage, comments, err := s.feedbackRights(r, id)
	if err != nil {
		s.fail(w, err)
		return
	}
	if !manage {
		codeErr(w, http.StatusForbidden, "forbidden", "only admins and the person responsible for the agent's office see its feedback")
		return
	}
	all, err := s.recentVotes(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	var mine []feedback.Vote
	for _, v := range all {
		if v.AgentID == id {
			mine = append(mine, v)
		}
	}
	items := []feedbackItem{}
	if comments {
		for _, v := range mine {
			if v.Value == feedback.Down && (v.Reason != "" || v.Comment != "") {
				items = append(items, feedbackItem{ID: v.ID, Reason: v.Reason, Comment: v.Comment, CreatedAt: v.UpdatedAt, CaseID: v.CaseID,
					Convertible: v.Prompt != "" && v.CaseID == "" && s.EmployeeTests != nil})
			}
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"agent_id": id, "window_days": feedback.WindowDays, "utility": feedback.Aggregate(mine),
		"can_see_comments": comments, "items": items})
}

var caseReason = map[string]map[string]string{
	"es": {feedback.ReasonIncorrect: "La respuesta no era correcta.", feedback.ReasonIncomplete: "La respuesta estaba incompleta.",
		feedback.ReasonInstructions: "No siguió las instrucciones.", feedback.ReasonOther: "Una persona la valoró como poco útil."},
	"en": {feedback.ReasonIncorrect: "The answer was not correct.", feedback.ReasonIncomplete: "The answer was incomplete.",
		feedback.ReasonInstructions: "It did not follow the instructions.", feedback.ReasonOther: "A person rated it as not useful."},
	"pt": {feedback.ReasonIncorrect: "A resposta não estava correta.", feedback.ReasonIncomplete: "A resposta estava incompleta.",
		feedback.ReasonInstructions: "Não seguiu as instruções.", feedback.ReasonOther: "Uma pessoa a avaliou como pouco útil."},
}

func (s *server) feedbackToCase(w http.ResponseWriter, r *http.Request) {
	if s.EmployeeTests == nil {
		codeErr(w, http.StatusNotFound, "not_found", "the employee test is not available")
		return
	}
	id := chi.URLParam(r, "id")
	manage, comments, err := s.feedbackRights(r, id)
	if err != nil {
		s.fail(w, err)
		return
	}
	if !manage || !comments {
		codeErr(w, http.StatusForbidden, "forbidden", "only the person responsible for the agent's office can turn feedback into a test case")
		return
	}
	v, err := s.Feedback.Get(r.Context(), s.org(r), chi.URLParam(r, "vote"))
	if err != nil || v.AgentID != id {
		s.fail(w, cmp.Or(err, notFound("feedback", chi.URLParam(r, "vote"))))
		return
	}
	if v.Value != feedback.Down || v.Prompt == "" {
		codeErr(w, http.StatusBadRequest, "not_convertible", "only a down vote with a reason that kept its question can become a case")
		return
	}
	if v.CaseID != "" {
		codeErr(w, http.StatusConflict, "already_converted", "this feedback is already a test case")
		return
	}
	lang := s.orgLocaleCode(r.Context())
	mustNot := cmp.Or(strings.TrimSpace(v.Comment), caseReason[lang][v.Reason])
	title := feedback.Clip(v.Prompt)
	if rs := []rune(title); len(rs) > 60 {
		title = string(rs[:60])
	}
	c, err := s.EmployeeTests.SaveCase(r.Context(), s.actor(r), id, "", employeetest.CaseInput{Title: title, Prompt: v.Prompt, MustNot: mustNot})
	if err != nil {
		s.employeeTestFail(w, err)
		return
	}
	if err := s.Feedback.SetCase(r.Context(), s.org(r), v.ID, c.ID); err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, c)
}

// feedbackByOffice is the utility of each office over the last 30 days (the offices without votes are absent).
func (s *server) feedbackByOffice(r *http.Request) (map[string]feedback.Utility, error) {
	all, err := s.recentVotes(r)
	if err != nil {
		return nil, err
	}
	group := map[string][]feedback.Vote{}
	for _, v := range all {
		o := cmp.Or(v.OfficeID, offices.GeneralID)
		group[o] = append(group[o], v)
	}
	out := make(map[string]feedback.Utility, len(group))
	for o, vs := range group {
		out[o] = feedback.Aggregate(vs)
	}
	return out, nil
}

func (s *server) feedbackDepartments(w http.ResponseWriter, r *http.Request) {
	type row struct {
		OfficeID string `json:"office_id"`
		Name     string `json:"name"`
		feedback.Utility
	}
	out := []row{}
	if s.Offices != nil {
		m, err := s.Offices.Model(r.Context(), s.org(r))
		if err != nil {
			s.fail(w, err)
			return
		}
		by, err := s.feedbackByOffice(r)
		if err != nil {
			s.fail(w, err)
			return
		}
		v := s.viewer(r)
		for _, o := range m.Offices() {
			if v.Admin || m.IsLead(v.UserID, o.ID) {
				u, ok := by[o.ID]
				if !ok {
					u = feedback.Aggregate(nil)
				}
				out = append(out, row{o.ID, o.Name, u})
			}
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"window_days": feedback.WindowDays, "departments": out})
}
