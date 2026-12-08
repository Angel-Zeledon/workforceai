package api

import (
	"net/http"


	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

// ONE place that answers "may this person change this setting of this agent, and in which direction"
// (docs/superpowers/specs/2026-12-07-puesto-agente-configuracion-design.md, P11). The owner's rule:
//   - the direction (owner and administrators) edits everything the department does not fix (not the ceiling, which
//     the specialty and the position define, nor the house rules);
//   - the leader of the agent's department edits instructions, tone, skills, folders, connections, position, offices
//     and responsible; the autonomy level and the monthly spend only DOWN (never raise, never remove);
//   - an employee never.
//
// GET /agents/{id}/config (editable_by_you, lower_only), the single-agent write routes and POST /agents/bulk all ask
// here, so the screen and the server cannot disagree.

// The settings, as the configuration screen names them.
const (
	setInstructions = "instructions"
	setTone         = "tone"
	setCreativity   = "creativity"
	setLevel        = "autonomy_level"
	setSpendCap     = "spend_cap"
	setSkills       = "skills"
	setFolders      = "folders"
	setConnections  = "connections"
	setPosition     = "position"
	setOffices      = "offices"
	setResponsible  = "responsible"
	// setPermissionExceptions: "never ask" and the like. They raise autonomy and expire; a leader proposes, an independent
	// reviewer accepts.
	setPermissionExceptions = "permission_exceptions"
)

// Stable codes the screen turns into a sentence (frontend/src/lib/errors.ts).
const (
	codeAgentEditForbidden = "agent_edit_forbidden" // not the direction nor the leader of the agent's department
	codeLowerOnly          = "lower_only"           // a leader tried to raise (or remove) the level or the spend cap
)

// cfgAudience is what the person asking is for the agent, and what follows from it.
type cfgAudience struct {
	level     string // direction | leader
	direction bool
}

// can reports whether the audience edits a setting (the matrix of the owner decision).
func (a cfgAudience) can(setting string) bool {
	if a.direction {
		return setting != "autonomy_ceiling" && setting != "house_rules" // the specialty and the company rules are set elsewhere
	}
	switch setting {
	case setInstructions, setTone, setCreativity, setLevel, setSpendCap, setSkills, setFolders, setConnections, setPosition, setOffices, setResponsible, setPermissionExceptions:
		return true
	}
	return false
}

// lowerOnly: the person may only lower the setting (a department leader on the autonomy level and the spend cap).
func (a cfgAudience) lowerOnly(setting string) bool {
	return !a.direction && (setting == setLevel || setting == setSpendCap)
}

// proposeOnly: what the person edits is a proposal that an independent reviewer accepts (a leader on the exceptions).
func (a cfgAudience) proposeOnly(setting string) bool {
	return !a.direction && setting == setPermissionExceptions
}

// audienceFor decides who the person is for an agent whose office is officeID. leaderOK is false for roles that
// cannot lead (a viewer), whatever the offices model says.
func audienceFor(v offices.Viewer, leaderOK bool, m *offices.Model, officeID string) (cfgAudience, bool) {
	switch {
	case v.Admin:
		return cfgAudience{level: "direction", direction: true}, true
	case leaderOK && m != nil && officeID != offices.GeneralID && m.IsLead(v.UserID, officeID):
		return cfgAudience{level: "leader"}, true
	}
	return cfgAudience{}, false
}

// leaderRole: without authentication everybody is the direction; with it only a plain member leads.
func (s *server) leaderRole(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && p.Role == auth.RoleMember
}

// cfgAudienceOf decides who the person is for the agent: (audience, status). status 0 = allowed, else the HTTP status.
func (s *server) cfgAudienceOf(r *http.Request, agentID string) (cfgAudience, *offices.Model, offices.EffectiveAccess, int) {
	v := s.viewer(r)
	var m *offices.Model
	if s.Offices != nil {
		var err error
		if m, err = s.Offices.ModelFor(r.Context(), s.org(r), v.UserID); err != nil {
			return cfgAudience{}, nil, offices.EffectiveAccess{}, http.StatusInternalServerError
		}
	}
	if m == nil {
		if v.Admin {
			return cfgAudience{level: "direction", direction: true}, nil, offices.EffectiveAccess{OfficeID: offices.GeneralID}, 0
		}
		return cfgAudience{}, nil, offices.EffectiveAccess{}, http.StatusForbidden
	}
	// a private department hides its agents from whoever neither is in it nor administers it (direction, leader): they see
	// its configuration, never its content (ContentSealed)
	if !m.CanSeeAgent(v, agentID) || !m.Rights(v, agentID).See {
		return cfgAudience{}, nil, offices.EffectiveAccess{}, http.StatusNotFound
	}
	ea := m.Agent(agentID)
	if aud, ok := audienceFor(v, s.leaderRole(r), m, ea.OfficeID); ok {
		return aud, m, ea, 0
	}
	return cfgAudience{}, m, ea, http.StatusForbidden
}

// agentRights is what every single-agent write route asks first: it answers (and writes the refusal for) a person who
// may not change the setting of this agent. 404 = the agent does not exist for them; 403 = they are not its
// direction nor its department leader.
func (s *server) agentRights(w http.ResponseWriter, r *http.Request, agentID, setting string) (cfgAudience, bool) {
	aud, _, _, status := s.cfgAudienceOf(r, agentID)
	switch status {
	case 0:
		if aud.can(setting) {
			return aud, true
		}
	case http.StatusNotFound:
		s.fail(w, notFound("agent", agentID))
		return aud, false
	case http.StatusInternalServerError:
		s.fail(w, domain.ErrConflict)
		return aud, false
	}
	codeErr(w, http.StatusForbidden, codeAgentEditForbidden, "only the direction and the leader of the agent's department change this")
	return aud, false
}

func refuseLowerOnly(w http.ResponseWriter) {
	codeErr(w, http.StatusForbidden, codeLowerOnly, "a department leader can only lower the autonomy level and the monthly spend of an agent")
}

// ---- the direction of a change (shared by the routes and by the bulk change) ----

var autonomyRank = map[string]int{"suggest": 1, "approve_each": 2, "rules": 3, "autonomous": 4}

// levelRaises: moving an agent from autonomy `cur` to autonomy `to` gives it more freedom.
func levelRaises(cur, to string) bool { return autonomyRank[to] > autonomyRank[cur] }

// capRaises: setting the monthly cap to usd, when it is cur now, raises or removes it. ceiling is the lowest limit
// above the agent's cap (department, company or position; 0 = none): where there is no cap yet, a cap above that limit
// is no cap at all.
func capRaises(cur, usd, ceiling float64) bool {
	return usd <= 0 || cur > 0 && usd > cur || cur <= 0 && ceiling > 0 && usd > ceiling
}

// agentCap is the explicit monthly cap of an agent (0 = none).
func (s *server) agentCap(r *http.Request, agentID string) float64 {
	caps, err := s.Store.ListBudgetCaps(r.Context(), s.org(r))
	if err != nil {
		return 0
	}
	for _, c := range caps {
		if c.Scope == domain.ScopeAgent && c.ScopeID == agentID {
			return c.CapUSD
		}
	}
	return 0
}

// leaderLevelOK checks the direction of a level change for a leader (writes the refusal when it raises).
func (s *server) leaderLevelOK(w http.ResponseWriter, r *http.Request, agentID, plain string) bool {
	a, err := s.Queries.Agent(r.Context(), agentID)
	if err != nil {
		s.fail(w, err)
		return false
	}
	if levelRaises(a.Autonomy, application.AutonomyOfLevel(plain)) {
		refuseLowerOnly(w)
		return false
	}
	return true
}

