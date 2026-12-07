package api

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"slices"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/agentchange"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/needsyou"
	"aiworkforce/backend/internal/offices"
)

// "Pedir un cambio a mi agente" (internal/agentchange): an employee describes what they would like different in their
// agent; it lands in "Te necesitan" of the agent's responsible (else the leaders of its department, else the direction)
// who opens the agent's configuration and answers done or declined with a short note the employee reads.
//
//	POST /agent-changes             {agent_id, text}   the employee asks (202 with the request); needs to be able to use the agent
//	GET  /agent-changes/mine        my requests with the answers and how many answers I have not read
//	PUT  /agent-changes/mine/seen   I read the answers
//	POST /agent-changes/{id}/done   {note}  the answerer made the change (or something close)
//	POST /agent-changes/{id}/decline {note} it will not be done; the note says why (required)
//
// The request changes nothing by itself: the agent's configuration keeps its own permissions and audit.

func (s *server) mountAgentChange(r chi.Router) {
	if s.AgentChange == nil || s.Offices == nil {
		return
	}
	read := s.can(auth.PermAgentsRead) // every role holds it; each handler checks who may do what
	r.With(read).Post("/agent-changes", s.agentChangeAsk)
	r.With(read).Get("/agent-changes/mine", s.agentChangeMine)
	r.With(read).Put("/agent-changes/mine/seen", s.agentChangeSeen)
	r.With(read).Post("/agent-changes/{id}/done", s.agentChangeDecide(true))
	r.With(read).Post("/agent-changes/{id}/decline", s.agentChangeDecide(false))
}

func (s *server) agentChangeFail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, agentchange.ErrInvalid):
		codeErr(w, http.StatusBadRequest, "invalid", err.Error())
	case errors.Is(err, agentchange.ErrNotFound):
		codeErr(w, http.StatusNotFound, "not_found", "not found")
	default:
		s.fail(w, err)
	}
}

func (s *server) agentChangeAudit(r *http.Request, action string, q agentchange.Request, extra map[string]any) {
	if s.Rec == nil {
		return
	}
	d := map[string]any{"request_id": q.ID, "agent_id": q.AgentID, "office_id": q.OfficeID, "person": q.Person}
	for k, v := range extra {
		d[k] = v
	}
	s.Rec.Audit(application.WithOrg(r.Context(), s.org(r)), domain.AuditLog{Actor: application.ActorFrom(r.Context(), "user"), Action: action,
		Entity: "agent", EntityID: q.AgentID, Details: d})
}

// agentChangeAnswerers is who answers a request: the agent's responsible when somebody was named, else the leaders of
// its department (General's are the direction), else the direction. The person who asked never answers their own.
func agentChangeAnswerers(m *offices.Model, q agentchange.Request) (users []string, direction bool) {
	if st := m.ResponsibleOf(q.AgentID); !st.Missing && !st.Implicit && st.UserID != q.Person {
		return []string{st.UserID}, false
	}
	// nobody was named (or they left): the leaders of the department, all of them (the first one is only the default)
	if o, ok := m.Office(m.Agent(q.AgentID).OfficeID); ok {
		for _, l := range o.Leads {
			if l != q.Person {
				users = append(users, l)
			}
		}
	}
	return users, len(users) == 0
}

// agentChangeMayAnswer: the answerers, and the direction (never for their own request, and never for the agent of a
// private department they are not in).
func agentChangeMayAnswer(m *offices.Model, v offices.Viewer, q agentchange.Request) bool {
	if v.UserID == "" || v.UserID == q.Person {
		return false
	}
	users, _ := agentChangeAnswerers(m, q)
	return slices.Contains(users, v.UserID) || v.Admin && m.CanSeeWork(v, q.AgentID)
}

func (s *server) agentChangeAsk(w http.ResponseWriter, r *http.Request) {
	org, person := s.org(r), application.PersonFrom(r.Context())
	if person == "" {
		codeErr(w, http.StatusForbidden, "forbidden", "only a person can ask for a change")
		return
	}
	var body struct {
		AgentID string `json:"agent_id"`
		Text    string `json:"text"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	m, err := s.Offices.Model(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	// the agent must be one the person works with: any other (a private department's included) does not exist for them
	if !knownAgent(m, body.AgentID) || !m.Rights(s.viewer(r), body.AgentID).Use {
		codeErr(w, http.StatusNotFound, "not_found", "not found")
		return
	}
	q, err := s.AgentChange.Ask(r.Context(), org, person, body.AgentID, m.Agent(body.AgentID).OfficeID, body.Text)
	if err != nil {
		s.agentChangeFail(w, err)
		return
	}
	s.agentChangeAudit(r, "agent_change.requested", q, nil)
	writeJSON(w, http.StatusAccepted, q)
}

// agentChangeView is a request as the employee reads it: the answerer is a name, never an identifier.
type agentChangeView struct {
	ID         string  `json:"id"`
	AgentID    string  `json:"agent_id"`
	AgentName  string  `json:"agent_name"`
	Text       string  `json:"text"`
	Status     string  `json:"status"`
	Note       string  `json:"note,omitempty"`
	AnsweredBy string  `json:"answered_by,omitempty"`
	Seen       bool    `json:"seen"`
	CreatedAt  string  `json:"created_at"`
	ResolvedAt *string `json:"resolved_at,omitempty"`
}

func (s *server) agentChangeMine(w http.ResponseWriter, r *http.Request) {
	org, person := s.org(r), application.PersonFrom(r.Context())
	out := []agentChangeView{}
	unseen := 0
	if person != "" {
		rows, err := s.AgentChange.Store.List(r.Context(), org, "", person)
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
		for i := len(rows) - 1; i >= 0 && len(out) < 30; i-- { // the newest first
			q := rows[i]
			v := agentChangeView{ID: q.ID, AgentID: q.AgentID, AgentName: names[q.AgentID], Text: q.Text, Status: q.Status, Note: q.Note,
				Seen: q.Seen || q.Status == agentchange.Pending, CreatedAt: q.CreatedAt.UTC().Format("2006-01-02T15:04:05Z")}
			if q.ResolvedAt != nil {
				ra := q.ResolvedAt.UTC().Format("2006-01-02T15:04:05Z")
				v.ResolvedAt = &ra
			}
			if p, ok := m.Person(q.ResolvedBy); ok {
				v.AnsweredBy = p.Name
			}
			if !v.Seen {
				unseen++
			}
			out = append(out, v)
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"requests": out, "unseen": unseen})
}

func (s *server) agentChangeSeen(w http.ResponseWriter, r *http.Request) {
	person := application.PersonFrom(r.Context())
	n := 0
	if person != "" {
		var err error
		if n, err = s.AgentChange.Store.MarkSeen(r.Context(), s.org(r), person); err != nil {
			s.fail(w, err)
			return
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"marked": n})
}

func (s *server) agentChangeDecide(done bool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		org, id := s.org(r), chi.URLParam(r, "id")
		var body struct {
			Note string `json:"note"`
		}
		if err := s.decode(w, r, &body); err != nil {
			s.fail(w, err)
			return
		}
		q, err := s.AgentChange.Store.Get(r.Context(), org, id)
		if err != nil {
			s.agentChangeFail(w, err)
			return
		}
		m, err := s.Offices.Model(r.Context(), org)
		if err != nil {
			s.fail(w, err)
			return
		}
		v := s.viewer(r)
		if !agentChangeMayAnswer(m, v, q) {
			// a request nobody here may see (a private department's, somebody else's) does not exist for them
			if v.UserID != q.Person || !m.CanSeeWork(v, q.AgentID) {
				codeErr(w, http.StatusNotFound, "not_found", "not found")
				return
			}
			codeErr(w, http.StatusForbidden, "forbidden", "forbidden")
			return
		}
		out, err := s.AgentChange.Resolve(r.Context(), org, id, done, body.Note, application.ActorFrom(r.Context(), "user"))
		if err != nil {
			s.agentChangeFail(w, err)
			return
		}
		s.agentChangeAudit(r, "agent_change."+out.Status, out, map[string]any{"has_note": out.Note != ""})
		writeJSON(w, http.StatusOK, out)
	}
}

// nyAgentChange: the pending requests for a change in an agent that the person answers (the agent's responsible; when
// there is none, the leaders of its department; when there are none, the direction). The item opens the agent's
// configuration, where the change is made; the answer is given from the list.
func (s *server) nyAgentChange(r *http.Request) needsyou.Source {
	if s.AgentChange == nil || s.Offices == nil {
		return needsyou.Source{}
	}
	return needsyou.Source{Kind: needsyou.KindAgentChange, Collect: func(ctx context.Context, full bool) ([]needsyou.Item, error) {
		pend, err := s.AgentChange.Store.List(ctx, s.org(r), agentchange.Pending, "")
		if err != nil || len(pend) == 0 {
			return nil, err
		}
		m, err := s.Offices.Model(ctx, s.org(r))
		if err != nil {
			return nil, err
		}
		v := s.viewer(r)
		var out []needsyou.Item
		for _, q := range pend {
			users, direction := agentChangeAnswerers(m, q)
			listed := slices.Contains(users, v.UserID) || direction && v.Admin
			if !listed || v.UserID == q.Person || !m.CanSeeWork(v, q.AgentID) {
				continue
			}
			it := needsyou.Item{ID: q.ID, CreatedAt: q.CreatedAt, AgentID: q.AgentID, OfficeID: m.Agent(q.AgentID).OfficeID,
				Target: "/agents/" + url.PathEscape(q.AgentID)}
			if full {
				name, agent := q.Person, q.AgentID
				if p, ok := m.Person(q.Person); ok && p.Name != "" {
					name = p.Name
				}
				for _, a := range m.Agents() {
					if a.ID == q.AgentID {
						agent = a.Name
					}
				}
				if o, ok := m.Office(it.OfficeID); ok {
					it.OfficeName = o.Name
				}
				it.AgentName = agent
				it.Title = fmt.Sprintf("%s pide un cambio en %s", name, agent)
				it.Detail = q.Text
				it.Params = map[string]string{"person_name": name}
			}
			out = append(out, it)
		}
		return out, nil
	}}
}
