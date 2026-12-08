package api

import (
	"errors"
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/overrides"
	"aiworkforce/backend/internal/roles"
)

// «Volver al valor del puesto» (spec 2026-12-07, P6): DELETE /agents/{id}/overrides/{setting} removes the own value of a
// setting (autonomy_level or tone) and gives the agent what it inherits: the value of its position, else of its
// department, else the company's and its specialty's. It is for the people who configure the agent (the direction and
// the leader of its department); a leader may only lower the level, so going back to an inherited level above the
// current one is refused. The level never passes the ceiling. The change is audited (agent.override_removed).
func (s *server) mountOverrides(r chi.Router) {
	if s.Overrides == nil {
		return
	}
	r.With(s.can(auth.PermAgentsRead)).Delete("/agents/{id}/overrides/{setting}", s.removeOverride)
}

// ownSettings lists which settings of the agent are its own (nil store: none).
func (s *server) ownSettings(r *http.Request, agentID string) map[string]bool {
	if s.Overrides == nil {
		return map[string]bool{}
	}
	set, err := s.Overrides.Of(r.Context(), s.org(r), agentID)
	if err != nil {
		return map[string]bool{}
	}
	return set
}

func (s *server) removeOverride(w http.ResponseWriter, r *http.Request) {
	id, setting := chi.URLParam(r, "id"), chi.URLParam(r, "setting")
	ctx := r.Context()
	a, err := s.Queries.Agent(ctx, id)
	if err != nil {
		s.fail(w, err)
		return
	}
	aud, _, ea, status := s.cfgAudienceOf(r, id)
	switch status {
	case 0:
	case http.StatusNotFound:
		s.fail(w, notFound("agent", id))
		return
	case http.StatusForbidden:
		codeErr(w, http.StatusForbidden, "forbidden", "only the direction and the leader of the department configure an agent")
		return
	default:
		s.fail(w, errors.New("could not read the offices"))
		return
	}
	if !overrides.Valid(setting) {
		codeErr(w, http.StatusBadRequest, "setting_invalid", "this setting has no value of its own to remove")
		return
	}
	org := s.org(r)
	ictx := overrides.WithInherited(ctx)
	var value string
	switch setting {
	case overrides.SettingLevel:
		target := ""
		if s.Positions != nil {
			if l, err := s.Positions.PositionLimits(ctx, org, id); err == nil {
				target = l.DefaultLevel
			}
		}
		if target == "" && s.DeptDefaults != nil {
			target = s.DeptDefaults.LevelBelowPosition(ctx, org, ea.OfficeID, a)
		}
		if target == "" {
			codeErr(w, http.StatusConflict, "no_inherited_value", "there is no inherited value to go back to")
			return
		}
		ceiling := roles.AutonomyCeiling(a.Role)
		if s.Positions != nil {
			if c, err := application.PositionLimitsFunc(s.Positions.PositionLimits).EffectiveCeiling(ctx, org, a); err == nil {
				ceiling = c
			}
		}
		if roles.AutonomyRank(target) > roles.AutonomyRank(ceiling) {
			target = ceiling
		}
		if !aud.direction && roles.AutonomyRank(target) > roles.AutonomyRank(a.Autonomy) {
			codeErr(w, http.StatusForbidden, "limits_only_down", "a leader can only lower the level of an agent")
			return
		}
		if s.Permissions == nil || s.Permissions.SetLevel == nil {
			codeErr(w, http.StatusConflict, "unavailable", "the level cannot be changed now")
			return
		}
		if target != a.Autonomy {
			if err := s.Permissions.SetLevel(ictx, id, target, s.actor(r)); err != nil {
				s.fail(w, err)
				return
			}
		}
		value = target
	case overrides.SettingTone:
		target := ""
		if s.Positions != nil {
			if pv, err := s.Positions.Agent(ctx, s.positionActor(r), id); err == nil && pv.Position != nil {
				target = pv.Position.DefaultTone
			}
		}
		if err := s.OrgConfig.SetAgentTone(ictx, id, target); err != nil {
			s.fail(w, err)
			return
		}
		value = target
	}
	if err := s.Overrides.Clear(ctx, org, id, setting); err != nil {
		s.fail(w, err)
		return
	}
	s.Rec.Audit(ctx, domain.AuditLog{Actor: s.actor(r), Action: "agent.override_removed", Entity: "agent", EntityID: id,
		Details: map[string]any{"setting": setting, "value": value}})
	writeJSON(w, http.StatusOK, map[string]any{"agent_id": id, "setting": setting, "value": value})
}
