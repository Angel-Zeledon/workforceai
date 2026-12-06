package api

import (
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/offices"
)

// GET /me/home: which home a person gets (docs/superpowers/specs/2026-12-06-vista-simple-y-ensenale-una-vez-design.md).
// "simple" is a ChatGPT-like page with one agent for whoever is not an admin and works with one agent: their own
// personal agent, or the only agent (besides the assistant) they may use. Everyone else keeps the full office. It is
// presentation only: what each person may see and use is enforced where it always was.
type homeView struct {
	View    string `json:"view"`     // simple | full
	AgentID string `json:"agent_id"` // the agent of the simple home ("" in full)
}

func (s *server) mountHome(r chi.Router) { r.Get("/me/home", s.getHome) }

func (s *server) getHome(w http.ResponseWriter, r *http.Request) {
	full := homeView{View: "full"}
	v := s.viewer(r)
	if v.Admin || v.UserID == "" {
		writeJSON(w, http.StatusOK, full)
		return
	}
	agents, err := s.Store.ListAgents(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	m, _, err := s.agentModel(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	assistant, own, usable := "", []string{}, []string{}
	for _, a := range agents {
		if a.Role == "assistant" {
			assistant = a.ID
			continue
		}
		if m == nil { // an open organization: every agent is everyone's
			usable = append(usable, a.ID)
			continue
		}
		if !m.Rights(v, a.ID).Use {
			continue
		}
		usable = append(usable, a.ID)
		if ea := m.Agent(a.ID); ea.OwnerKind == offices.OwnerPerson && ea.OwnerID == v.UserID {
			own = append(own, a.ID)
		}
	}
	switch {
	case len(own) == 1:
		writeJSON(w, http.StatusOK, homeView{View: "simple", AgentID: own[0]})
	case len(own) == 0 && len(usable) == 1:
		writeJSON(w, http.StatusOK, homeView{View: "simple", AgentID: usable[0]})
	case len(own) == 0 && len(usable) == 0 && assistant != "":
		writeJSON(w, http.StatusOK, homeView{View: "simple", AgentID: assistant})
	default:
		writeJSON(w, http.StatusOK, full)
	}
}
