package api

import (
	"fmt"
	"net/http"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/policy"
	"aiworkforce/backend/internal/skills"
)

// POST /agents/{id}/clone {name?, office_id?} (P7): a new agent with the same specialty and the same configuration as
// {id}: instructions, creativity, tone, autonomy level, monthly spend cap, the skills assigned to it and its read-only
// connection grants. It gets a new name (the one given, or the next of its specialty's names) and, being a new agent,
// a new look. It never gets the memory, the conversations or the files of the original, and it does not take the
// original's position (a position has a limited number of places).
//
// Who may: whoever may hire (agents:write, or the responsible of the department when the direction delegated hiring),
// with the same plan and office limits as a hire. The clone goes to the original's department unless office_id names
// another one the person can hire into. What cannot be copied (a skill of another department, a level above what a
// responsible may give, a write grant that needs a second person) is left out and said in "skipped".

type cloneBody struct {
	Name     string `json:"name"`
	OfficeID string `json:"office_id"`
}

type cloneSkip struct {
	What   string `json:"what"` // level | budget | skill | connection | profile
	Item   string `json:"item,omitempty"`
	Reason string `json:"reason"`
}

func (s *server) cloneAgent(w http.ResponseWriter, r *http.Request) {
	var body cloneBody
	if r.ContentLength != 0 {
		if err := s.decode(w, r, &body); err != nil {
			s.fail(w, err)
			return
		}
	}
	ctx, org, srcID := r.Context(), s.org(r), chi.URLParam(r, "id")
	src, err := s.Store.GetAgent(ctx, org, srcID)
	if err != nil {
		s.fail(w, err)
		return
	}
	office := strings.TrimSpace(body.OfficeID)
	if office == "" && s.Offices != nil {
		if m, err := s.Offices.ModelFor(ctx, org, s.viewer(r).UserID); err == nil {
			office = m.Agent(srcID).OfficeID
		}
	}
	if office == offices.GeneralID {
		office = "" // a hire for General names no office
	}
	hb := hireBody{HireInput: application.HireInput{TemplateID: src.Role, Name: strings.TrimSpace(body.Name)}, OfficeID: office}
	if !s.mayHire(r, hb) {
		s.fail(w, fmt.Errorf("%w: only who may hire agents for this department clones agents", domain.ErrForbidden))
		return
	}
	total := 0
	for _, n := range s.hiredByRole(r) {
		total += n
	}
	if total >= maxAgentsPerOrg {
		s.fail(w, fmt.Errorf("%w: the office is full (%d agents)", domain.ErrConflict, maxAgentsPerOrg))
		return
	}
	if t := s.planLimits(ctx, org); policy.AtLimit(total, t.MaxAgents) {
		s.fail(w, &domain.PlanLimitError{Kind: policy.LimitAgents, Limit: t.MaxAgents, Plan: t.ID})
		return
	}

	// what the original has, read before anything is created
	var (
		profile application.ProfileView
		hasProf bool
		direct  []string
	)
	if s.Profiles != nil {
		if p, err := s.Profiles.Get(ctx, srcID); err == nil {
			profile, hasProf = p, true
		}
	}
	var skipped []cloneSkip
	if s.Skills != nil {
		actor := s.skillActor(r)
		target := office
		if target == "" {
			target = offices.GeneralID
		}
		if cur, err := s.Skills.AgentSkills(ctx, srcID); err == nil {
			for _, sk := range cur {
				if sk.Via != skills.ViaAgent {
					continue // the position and the specialty give the others
				}
				if err := s.Skills.CanAssignTo(ctx, actor, target, sk.ID); err != nil {
					skipped = append(skipped, cloneSkip{What: "skill", Item: sk.ID, Reason: skillReason(err)})
					continue
				}
				direct = append(direct, sk.ID)
			}
		}
	}
	hb.Skills = direct

	a, ok := s.hireWithOffice(w, r, hb)
	if !ok {
		return
	}

	// the configuration of the original, on the new agent; what cannot be copied is said, never silently dropped
	if hasProf && s.Profiles != nil {
		tone := profile.Tone
		_, err := s.Profiles.Update(ctx, a.ID, application.ProfileInput{Instructions: profile.Instructions, Creativity: profile.Creativity,
			Skills: profile.Skills, Tone: &tone})
		if err != nil {
			skipped = append(skipped, cloneSkip{What: "profile", Reason: errReason(err)})
		}
	}
	copied := map[string]any{"instructions": hasProf, "skills": len(direct)}
	if s.Permissions != nil {
		if plain := application.PlainLevel(src.Autonomy); plain != "" {
			cur, err := s.Store.GetAgent(ctx, org, a.ID)
			switch {
			case err != nil:
				skipped = append(skipped, cloneSkip{What: "level", Reason: errReason(err)})
			case cur.Autonomy == src.Autonomy:
				copied["level"] = plain
			case !s.has(r, auth.PermAgentsWrite) && bulkOrder[src.Autonomy] > bulkOrder[cur.Autonomy]:
				skipped = append(skipped, cloneSkip{What: "level", Reason: "lead_raise"}) // a responsible only lowers
			default:
				if _, err := s.Permissions.ChooseLevel(ctx, a.ID, plain); err != nil {
					skipped = append(skipped, cloneSkip{What: "level", Reason: errReason(err)})
				} else {
					copied["level"] = plain
				}
			}
		}
	}
	if s.Orch != nil && s.Orch.Budget() != nil {
		if caps, err := s.Store.ListBudgetCaps(ctx, org); err == nil {
			for _, c := range caps {
				if c.Scope == domain.ScopeAgent && c.ScopeID == srcID && c.CapUSD > 0 {
					if err := s.Orch.Budget().SetCap(ctx, domain.ScopeAgent, a.ID, c.CapUSD); err != nil {
						skipped = append(skipped, cloneSkip{What: "budget", Reason: errReason(err)})
					} else {
						copied["monthly_budget_usd"] = c.CapUSD
					}
				}
			}
		}
	}
	grants := 0
	if s.Conns != nil {
		if acc, err := s.Conns.AgentConnections(ctx, org, srcID); err == nil {
			sc, scErr := s.connScope(r)
			for _, x := range acc {
				id := x.Connection.ID
				m, _ := s.Conns.Manifest(x.Connection.Provider)
				write := false
				for _, cp := range x.Grant.Capabilities {
					write = write || m.Capabilities[cp].SideEffects
				}
				switch {
				case x.Grant.Status != connections.GrantActive:
					continue
				case write:
					skipped = append(skipped, cloneSkip{What: "connection", Item: id, Reason: "write_grant"}) // needs its own confirmation
				case scErr != nil || !sc.sees(x.Connection) || !s.manages(r, sc, x.Connection, auth.PermConnectionsGrant):
					skipped = append(skipped, cloneSkip{What: "connection", Item: id, Reason: "no_rights"})
				default:
					if _, err := s.Conns.PutGrant(ctx, org, id, a.ID, connections.GrantInput{Capabilities: x.Grant.Capabilities,
						ResourceScope: x.Grant.ResourceScope, Constraints: x.Grant.Constraints, MaxRisk: x.Grant.MaxRisk, Limits: x.Grant.Limits,
						RedactionProfile: x.Grant.RedactionProfile, ValidUntil: x.Grant.ValidUntil}, s.actor(r)); err != nil {
						skipped = append(skipped, cloneSkip{What: "connection", Item: id, Reason: connReason(err)})
					} else {
						grants++
					}
				}
			}
		}
	}
	copied["connections"] = grants
	if s.Rec != nil {
		details := map[string]any{"from": srcID, "template_id": src.Role, "office_id": office, "copied": copied}
		if len(skipped) > 0 {
			details["skipped"] = len(skipped)
		}
		s.Rec.Audit(ctx, domain.AuditLog{Actor: s.actor(r), Action: "agent.cloned", Entity: "agent", EntityID: a.ID, Details: details})
	}
	if skipped == nil {
		skipped = []cloneSkip{}
	}
	writeJSON(w, http.StatusCreated, map[string]any{"agent": a, "cloned_from": srcID, "copied": copied, "skipped": skipped})
}
