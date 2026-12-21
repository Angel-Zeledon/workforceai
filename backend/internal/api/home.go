package api

import (
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

// personAgentIDs are the agents a person may use, own first, then the department's: the assistant only when there is
// nobody else to talk to. It is the one list both the home and the single entry (entry_route.go) work from.
func personAgentIDs(agents []domain.Agent, m *offices.Model, v offices.Viewer) []string {
	assistant, own, others := "", []string{}, []string{}
	for _, a := range agents {
		if a.Role == "assistant" {
			assistant = a.ID
			continue
		}
		if m == nil { // an open organization: every agent is everyone's
			others = append(others, a.ID)
			continue
		}
		if !m.Rights(v, a.ID).Use {
			continue
		}
		if ea := m.Agent(a.ID); ea.OwnerKind == offices.OwnerPerson && ea.OwnerID == v.UserID {
			own = append(own, a.ID)
		} else {
			others = append(others, a.ID)
		}
	}
	ids := append(own, others...)
	if len(ids) == 0 && assistant != "" {
		ids = []string{assistant}
	}
	return ids
}

// GET /me/home: which home a person gets (docs/superpowers/specs/2026-12-06-vista-simple-y-ensenale-una-vez-design.md,
// "Tres niveles"). It is presentation only: what each person may see and use is enforced where it always was.
//
//	level "person"     an employee: a ChatGPT-like chat with their agent, or their agents (a list to switch between).
//	level "department" the lead of a department: lands on their department (office_ids).
//	level "direction"  the owner and the administrators with Dirección de negocio: every department.
//	level "administration" an administrator without it (TI, Cumplimiento, Finanzas): lands in Administración.
//
// view keeps the old contract so a frontend that predates levels still works: "simple" exactly when level is "person"
// and there is an agent to talk to, "full" otherwise (the old frontend sends leads to the office, as before).
type homeView struct {
	View      string   `json:"view"`       // simple | full (legacy; derived from level)
	Level     string   `json:"level"`      // person | department | direction
	AgentID   string   `json:"agent_id"`   // the first of agent_ids ("" without one)
	AgentIDs  []string `json:"agent_ids"`  // person: own agents first, then the department's they may use
	OfficeIDs []string `json:"office_ids"` // department: the offices they lead
	// ModelScope: local_only (nothing they write reaches a model outside the company) | may_use_external.
	ModelScope string `json:"model_scope"`
}

func (s *server) mountHome(r chi.Router) { r.Get("/me/home", s.getHome) }

func (s *server) getHome(w http.ResponseWriter, r *http.Request) {
	answer := func(h homeView) {
		h.ModelScope = application.ScopeMayExternal
		if s.ModelPolicy != nil {
			h.ModelScope = s.ModelPolicy.ModelScope(r.Context())
		}
		writeJSON(w, http.StatusOK, h)
	}
	direction := homeView{View: "full", Level: "direction", AgentIDs: []string{}, OfficeIDs: []string{}}
	if s.AuthEnabled {
		// an administrator without Dirección de negocio (TI, compliance, finance) lands in Administración, not in the
		// direction of the business: they see no department
		if p, ok := auth.PrincipalFrom(r.Context()); ok && p.Role == auth.RoleAdmin && !p.HasFunction(auth.FuncBusiness) {
			answer(homeView{View: "full", Level: "administration", AgentIDs: []string{}, OfficeIDs: []string{}})
			return
		}
	}
	v := s.viewer(r)
	if v.Admin || v.UserID == "" { // an admin who also leads a department is direction: they see all of them
		answer(direction)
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
	if m != nil {
		leads := []string{}
		for _, o := range m.Offices() {
			if o.ID != offices.GeneralID && m.IsLead(v.UserID, o.ID) {
				leads = append(leads, o.ID)
			}
		}
		if len(leads) > 0 {
			answer(homeView{View: "full", Level: "department", AgentIDs: []string{}, OfficeIDs: leads})
			return
		}
	}
	ids := personAgentIDs(agents, m, v)
	h := homeView{View: "full", Level: "person", AgentIDs: ids, OfficeIDs: []string{}}
	if len(ids) > 0 {
		h.View, h.AgentID = "simple", ids[0]
	}
	answer(h)
}
