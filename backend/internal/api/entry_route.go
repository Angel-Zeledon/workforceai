package api

import (
	"errors"
	"net/http"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
)

// The single entry of the employee chat (docs: CLAUDE.md «Empleado»; internal/application/entry_route.go has the
// decision). One box; the server picks, among the agents THIS person may already use, who answers.
//
//	POST /me/entry/route {text, pinned?, current?, choice?}
//	  -> {action: send|ask|none, agent?, reason?, options?, agents}
//
// send: write the message to agent:<agent> (POST /messages, which checks the right to use that agent again).
// ask:  options (2-3 agents) to put on buttons; the screen repeats the call with choice = the one picked.
// none: nobody of this person covers it; the screen offers «Pedir a otro departamento» or the help desk.
// agents is the person's list (the pin menu). Nothing here widens a right: the candidates are the agents the person
// can use (the same list as /me/home), a pinned or chosen agent outside it is ignored or refused, and a retired
// agent is never offered.

func (s *server) mountEntry(r chi.Router) {
	r.With(s.can(auth.PermAgentsRead)).Post("/me/entry/route", s.entryRoute)
	r.With(s.can(auth.PermAgentsRead)).Get("/me/entry/agents", s.entryAgents)
}

type entryAgentView struct {
	ID         string `json:"id"`
	Name       string `json:"name"`
	Role       string `json:"role"`
	Title      string `json:"title"`
	Department string `json:"department"`
}

type entryReply struct {
	Action  string           `json:"action"`
	Agent   string           `json:"agent"`
	Reason  string           `json:"reason"`
	Options []string         `json:"options"`
	Agents  []entryAgentView `json:"agents"`
}

// entryCandidates are the agents the person may use right now, in the order they see them (own first), without the
// retired ones.
func (s *server) entryCandidates(r *http.Request) ([]application.EntryAgent, []entryAgentView, error) {
	agents, err := s.Store.ListAgents(r.Context(), s.org(r))
	if err != nil {
		return nil, nil, err
	}
	m, _, err := s.agentModel(r)
	if err != nil {
		return nil, nil, err
	}
	byID := map[string]domain.Agent{}
	for _, a := range agents {
		byID[a.ID] = a
	}
	var in []application.EntryAgent
	views := []entryAgentView{}
	for _, id := range personAgentIDs(agents, m, s.viewer(r)) {
		a, ok := byID[id]
		if !ok || s.agentRetired(r.Context(), id) {
			continue
		}
		dep := ""
		if a.Department != nil {
			dep = *a.Department
		}
		in = append(in, application.EntryAgent{ID: a.ID, Name: a.Name, Role: a.Role, Title: a.Title, Department: dep})
		views = append(views, entryAgentView{ID: a.ID, Name: a.Name, Role: a.Role, Title: a.Title, Department: dep})
	}
	return in, views, nil
}

func (s *server) entryAgents(w http.ResponseWriter, r *http.Request) {
	_, views, err := s.entryCandidates(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"agents": views})
}

func (s *server) entryRoute(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Text    string `json:"text"`
		Pinned  string `json:"pinned"`
		Current string `json:"current"`
		Choice  string `json:"choice"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	text := application.SanitizeChatText(body.Text)
	if strings.TrimSpace(text) == "" {
		s.fail(w, errInvalid("text is required"))
		return
	}
	cands, views, err := s.entryCandidates(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	d, err := application.RouteEntry(application.EntryInput{Text: text, Agents: cands, Pinned: body.Pinned, Current: body.Current, Choice: body.Choice})
	if errors.Is(err, application.ErrEntryChoice) {
		s.fail(w, errAgentNotUsable)
		return
	}
	if err != nil {
		s.fail(w, err)
		return
	}
	out := entryReply{Action: d.Action, Agent: d.Agent, Reason: d.Reason, Options: d.Options, Agents: views}
	if out.Options == nil {
		out.Options = []string{}
	}
	writeJSON(w, http.StatusOK, out)
}
