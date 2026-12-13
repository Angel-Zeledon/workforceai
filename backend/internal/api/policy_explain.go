package api

import (
	"fmt"
	"net/http"
	"strings"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// POST /policy/explain: why would this call be allowed, sent to approval or denied? Cumplimiento and the business
// direction use it to answer an auditor. It runs the same decision the orchestrator runs (the server resolves the
// person: role, functions, kind, department), reports every access rule (matched or not, and why) and records
// nothing about the call. The body names a person, an agent and the call; "read" asks about a READ call.
type explainBody struct {
	UserID  string         `json:"user_id"`
	AgentID string         `json:"agent_id"`
	Tool    string         `json:"tool"`
	Action  string         `json:"action"`
	Args    map[string]any `json:"args"`
	Risk    string         `json:"risk"`
	Read    bool           `json:"read"`
}

func (s *server) postPolicyExplain(w http.ResponseWriter, r *http.Request) {
	var b explainBody
	if err := s.decode(w, r, &b); err != nil {
		s.fail(w, err)
		return
	}
	if s.OrgConfig == nil || s.OrgConfig.Policy == nil {
		s.fail(w, fmt.Errorf("%w: las reglas de acceso no están disponibles en este momento", domain.ErrInvalid))
		return
	}
	if strings.TrimSpace(b.AgentID) == "" || strings.TrimSpace(b.Tool) == "" || strings.TrimSpace(b.Action) == "" {
		s.fail(w, fmt.Errorf("%w: indica el agente, la herramienta y la acción", domain.ErrInvalid))
		return
	}
	org := s.org(r)
	agent, err := s.Store.GetAgent(r.Context(), org, b.AgentID)
	if err != nil {
		s.fail(w, err)
		return
	}
	ex := s.OrgConfig.Policy.Explain(r.Context(), application.PolicyInput{Agent: agent, Tool: b.Tool, Action: b.Action, Args: b.Args,
		Risk: b.Risk, RequestedBy: strings.TrimSpace(b.UserID)}, b.Read)
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: application.ActorFrom(r.Context(), "user"), Action: "policy.explained", Entity: "agent", EntityID: agent.ID,
			Details: map[string]any{"tool": b.Tool, "action": b.Action, "on_behalf_of": b.UserID, "effect": ex.Verdict.Effect, "rule_id": ex.Verdict.RuleID}})
	}
	writeJSON(w, http.StatusOK, ex)
}
