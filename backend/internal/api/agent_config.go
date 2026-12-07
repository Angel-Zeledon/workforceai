package api

import (
	"errors"
	"net/http"
	"slices"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/overrides"
	"aiworkforce/backend/internal/roles"
	"aiworkforce/backend/internal/skills"
)

// One screen "Configurar agente" (docs/superpowers/specs/2026-12-07-puesto-agente-configuracion-design.md, P3).
// GET /agents/{id}/config is read-only: it gathers what lives in about eight routes (profile, tone, permissions,
// budget, folders, connections, skills, position, offices, responsible, house rules) and answers, for every setting,
// its value, WHERE it comes from (empresa, departamento, puesto, especialidad, agente), whether it is inherited and
// whether the person asking may change it. Changing a setting keeps going through its own route.
//
// Who sees the screen (owner decision 2026-12-07): the direction (owner and administrators) and the leader of the
// agent's department. Anybody else, an employee, gets 403; an agent the person does not see (a private department
// they are not in) answers 404. Who edits what: the direction everything but the ceiling (the specialty defines it);
// the leader the instructions and the tone, and the autonomy level and the spend cap only DOWN (lower_only).

// Where a setting comes from, from the most general to the most concrete.
const (
	srcCompany   = "empresa"
	srcDept      = "departamento"
	srcPosition  = "puesto"
	srcSpecialty = "especialidad"
	srcAgent     = "agente"
)

// cfgSetting is one setting of the screen.
type cfgSetting struct {
	Value any `json:"value"`
	// Source is where the value in force comes from; SourceName names it when it has a name (the department, the
	// position, the specialty).
	Source     string `json:"source"`
	SourceName string `json:"source_name,omitempty"`
	// Inherited is true when the agent has no value of its own: it follows its source.
	Inherited     bool `json:"inherited"`
	EditableByYou bool `json:"editable_by_you"`
	// LowerOnly: the person may only lower it (a department leader on the autonomy level and the spend cap).
	LowerOnly bool `json:"lower_only,omitempty"`
	// CanReset: the value is the agent's own and there is an inherited one to go back to («Volver al valor del puesto»).
	CanReset bool `json:"can_reset,omitempty"`
	// ResetTo names where «Volver» goes back to (puesto, departamento, empresa, especialidad).
	ResetTo string `json:"reset_to,omitempty"`
}

// cfgItem is one entry of a list setting (a skill, a folder, a connection): it has its own origin.
type cfgItem struct {
	ID            string `json:"id,omitempty"`
	Name          string `json:"name"`
	Access        string `json:"access,omitempty"`
	Source        string `json:"source"`
	SourceName    string `json:"source_name,omitempty"`
	Inherited     bool   `json:"inherited"`
	EditableByYou bool   `json:"editable_by_you"`
}

type agentConfigView struct {
	AgentID string `json:"agent_id"`
	Name    string `json:"name"`
	// Specialty is the title of the factory template (read only).
	Specialty string `json:"specialty"`
	OfficeID  string `json:"office_id"`
	// ViewerLevel is "direction" or "leader": what the person asking is for this agent.
	ViewerLevel string `json:"viewer_level"`
	Settings    struct {
		Instructions         cfgSetting  `json:"instructions"`
		Tone                 cfgSetting  `json:"tone"`
		Creativity           cfgSetting  `json:"creativity"`
		AutonomyLevel        *cfgSetting `json:"autonomy_level,omitempty"`
		AutonomyCeiling      *cfgSetting `json:"autonomy_ceiling,omitempty"`
		PermissionExceptions *cfgSetting `json:"permission_exceptions,omitempty"`
		SpendCap             *cfgSetting `json:"spend_cap,omitempty"`
		Skills               *cfgSetting `json:"skills,omitempty"`
		Folders              *cfgSetting `json:"folders,omitempty"`
		Connections          *cfgSetting `json:"connections,omitempty"`
		Position             *cfgSetting `json:"position,omitempty"`
		Offices              cfgSetting  `json:"offices"`
		Responsible          cfgSetting  `json:"responsible"`
		HouseRules           *cfgSetting `json:"house_rules,omitempty"`
	} `json:"settings"`
}

func (s *server) mountAgentConfig(r chi.Router) {
	r.With(s.can(auth.PermAgentsRead)).Get("/agents/{id}/config", s.agentConfig)
}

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
	case "instructions", "tone", "creativity", "autonomy_level", "spend_cap", "skills", "folders", "connections", "position", "offices", "responsible":
		return true
	}
	return false
}

func (a cfgAudience) lowerOnly(setting string) bool {
	return !a.direction && (setting == "autonomy_level" || setting == "spend_cap")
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
	// an agent of a private department the person is not in does not exist for them, whatever their role
	if !m.CanSeeWork(v, agentID) || !m.Rights(v, agentID).See {
		return cfgAudience{}, nil, offices.EffectiveAccess{}, http.StatusNotFound
	}
	ea := m.Agent(agentID)
	switch {
	case v.Admin:
		return cfgAudience{level: "direction", direction: true}, m, ea, 0
	case ea.OfficeID != offices.GeneralID && m.IsLead(v.UserID, ea.OfficeID):
		return cfgAudience{level: "leader"}, m, ea, 0
	}
	return cfgAudience{}, m, ea, http.StatusForbidden
}

func (s *server) agentConfig(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	ctx := r.Context()
	a, err := s.Queries.Agent(ctx, id)
	if err != nil {
		s.fail(w, err)
		return
	}
	aud, m, ea, status := s.cfgAudienceOf(r, id)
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

	deptName := ""
	if m != nil {
		if o, ok := m.Office(ea.OfficeID); ok && !o.General {
			deptName = o.Name
		}
	}
	// what a setting that the department decides (not the agent) names as its origin
	deptSrc, deptSrcName := srcCompany, ""
	if deptName != "" {
		deptSrc, deptSrcName = srcDept, deptName
	}
	mk := func(name string, value any, source, sourceName string, inherited bool) cfgSetting {
		return cfgSetting{Value: value, Source: source, SourceName: sourceName, Inherited: inherited,
			EditableByYou: aud.can(name), LowerOnly: aud.lowerOnly(name)}
	}
	specialtyName := a.Title
	if specialtyName == "" {
		specialtyName = a.Role
	}

	out := agentConfigView{AgentID: a.ID, Name: a.Name, Specialty: specialtyName, OfficeID: ea.OfficeID, ViewerLevel: aud.level}
	st := &out.Settings

	var org application.OrgSettings
	if s.OrgConfig != nil {
		org, _ = s.OrgConfig.Settings(ctx)
	}

	// identity: profile and tone
	var profile application.ProfileView
	if s.Profiles != nil {
		if profile, err = s.Profiles.Get(ctx, id); err != nil {
			s.fail(w, err)
			return
		}
	}
	own := profile.Version > 0
	st.Instructions = mk("instructions", profile.Instructions, srcAgent, "", false)
	if strings.TrimSpace(profile.Instructions) == "" {
		st.Instructions.Source, st.Instructions.SourceName, st.Instructions.Inherited = srcSpecialty, specialtyName, true
	}
	creativity := profile.Creativity
	if creativity == "" {
		creativity = application.CreativityMedium
	}
	st.Creativity = mk("creativity", creativity, srcAgent, "", false)
	if !own {
		st.Creativity.Source, st.Creativity.SourceName, st.Creativity.Inherited = srcSpecialty, specialtyName, true
	}
	ovr := s.ownSettings(r, id)
	posName, posTone := "", ""
	if s.Positions != nil {
		if pv, err := s.Positions.Agent(ctx, s.positionActor(r), id); err == nil && pv.Position != nil {
			posName, posTone = pv.Position.Name, pv.Position.DefaultTone
		}
	}
	// the tone: "agente" only when it is a real own value (marked, or one set by hand before values were tracked that
	// is not what the position hands down); otherwise it is the position's or the company's
	tone := cfgFirst(profile.Tone, org.AgentTones[id])
	switch {
	case tone != "" && (ovr[overrides.SettingTone] || tone != posTone):
		st.Tone = mk("tone", tone, srcAgent, "", false)
		if ovr[overrides.SettingTone] {
			st.Tone.CanReset = true
			st.Tone.ResetTo = srcCompany
			if posTone != "" {
				st.Tone.ResetTo = srcPosition
			}
		}
	case tone != "":
		st.Tone = mk("tone", tone, srcPosition, posName, true)
	case posTone != "":
		st.Tone = mk("tone", posTone, srcPosition, posName, true)
	default:
		st.Tone = mk("tone", cfgFirst(org.Tone, "neutral"), srcCompany, "", true)
	}

	// how far it decides: level, ceiling, exceptions
	if s.Permissions != nil {
		if pv, err := s.Permissions.View(ctx, id); err == nil {
			level := mk("autonomy_level", map[string]any{"level": pv.Level, "ceiling": pv.Ceiling}, srcAgent, "", false)
			// "agente" only for a real own value: marked as such, or set by hand before values were tracked (it is
			// not what the position, the department or the company hand down). Otherwise it follows its origin.
			inhSrc, inhName, inhLevel := s.inheritedLevelOf(r, a, ea.OfficeID, deptName, posName, org, specialtyName)
			isOwn := ovr[overrides.SettingLevel] || (inhLevel != "" && a.Autonomy != inhLevel && pv.Factory)
			if isOwn {
				if ovr[overrides.SettingLevel] && inhLevel != "" {
					level.CanReset, level.ResetTo = true, inhSrc
				}
			} else {
				level.Source, level.SourceName, level.Inherited = inhSrc, inhName, true
			}
			st.AutonomyLevel = &level
			// The ceiling is the strictest of the limits that apply. Today only the specialty sets one; when a position
			// (P4) sets its own, the stricter of both goes here with the position as its source.
			ceil := mk("autonomy_ceiling", pv.Ceiling, srcSpecialty, specialtyName, true)
			if pv.Ceiling == "" {
				ceil.Value = roles.AutonomyCeiling(a.Role)
			}
			st.AutonomyCeiling = &ceil
			exc := []map[string]any{}
			for _, c := range pv.Categories {
				if c.Exception != nil {
					exc = append(exc, map[string]any{"category": c.Category, "mode": c.Exception.Mode})
				}
			}
			ex := mk("permission_exceptions", exc, srcAgent, "", false)
			if len(exc) == 0 {
				ex.Source, ex.SourceName, ex.Inherited = level.Source, level.SourceName, true
			}
			st.PermissionExceptions = &ex
		}
	}

	// spend cap: its own, else the department's limit, else the company default
	if s.Orch != nil && s.Orch.Budget() != nil {
		if bs, err := s.Orch.Budget().Status(ctx); err == nil {
			explicit := false
			if caps, err := s.Store.ListBudgetCaps(ctx, s.org(r)); err == nil {
				for _, c := range caps {
					if c.Scope == domain.ScopeAgent && c.ScopeID == id {
						explicit = true
					}
				}
			}
			var capUSD, spent float64
			for _, ab := range bs.Agents {
				if ab.AgentID == id {
					capUSD, spent = ab.CapUSD, ab.SpentUSD
				}
			}
			deptLimit := 0.0
			for _, d := range bs.Departments {
				if deptName != "" && strings.EqualFold(strings.TrimSpace(d.Department), deptName) {
					deptLimit = d.LimitUSD
				}
			}
			// the strictest cap wins: the agent's own, the one of its department's rules and the one of its position
			ruleCap, posCap := 0.0, 0.0
			if s.DeptDefaults != nil {
				ruleCap, _ = s.DeptDefaults.SpendCap(ctx, s.org(r), id)
			}
			if s.Positions != nil {
				if l, err := s.Positions.PositionLimits(ctx, s.org(r), id); err == nil {
					posCap = l.SpendCapUSD
				}
			}
			value := map[string]any{"monthly_usd": capUSD, "spent_usd": spent, "department_limit_usd": deptLimit,
				"department_rule_usd": ruleCap, "position_usd": posCap}
			sp := mk("spend_cap", value, srcAgent, "", false)
			switch {
			case explicit && (capUSD > 0 || (ruleCap == 0 && posCap == 0)) && (ruleCap == 0 || capUSD <= ruleCap) && (posCap == 0 || capUSD <= posCap):
			case ruleCap > 0 && (posCap == 0 || ruleCap <= posCap):
				sp.Source, sp.SourceName, sp.Inherited = srcDept, deptName, true
			case posCap > 0:
				sp.Source, sp.SourceName, sp.Inherited = srcPosition, posName, true
			case explicit:
			case deptLimit > 0:
				sp.Source, sp.SourceName, sp.Inherited = srcDept, deptName, true
			default:
				sp.Source, sp.Inherited = srcCompany, true
			}
			st.SpendCap = &sp
		}
	}

	// what it knows: skills (each with its origin), folders, connections
	if s.Skills != nil {
		if l, err := s.Skills.AgentSkills(ctx, id); err == nil {
			items := make([]cfgItem, 0, len(l))
			for _, sk := range l {
				it := cfgItem{ID: sk.ID, Name: sk.Name}
				switch sk.Via {
				case skills.ViaPosition:
					it.Source, it.SourceName, it.Inherited = srcPosition, sk.PositionName, true
				case skills.ViaRole:
					it.Source, it.SourceName, it.Inherited = srcSpecialty, specialtyName, true
				default:
					it.Source, it.Inherited, it.EditableByYou = srcAgent, false, aud.can("skills")
				}
				items = append(items, it)
			}
			sk := cfgListSetting(items, aud.can("skills"))
			st.Skills = &sk
		}
	}
	if s.Drive != nil {
		if es, err := s.agentFolders().AgentAccess(ctx, id); err == nil {
			es = driveVisible(s, r, es, accessEntryPath)
			items := make([]cfgItem, 0, len(es))
			for _, e := range es {
				it := cfgItem{ID: e.GrantID, Name: e.Path, Access: e.Level}
				switch {
				case e.Fixed:
					it.Source, it.Inherited = srcAgent, false // its own desk
				case e.Source == "position":
					it.Source, it.SourceName, it.Inherited = srcPosition, e.Position, true
				case e.Source == "manual":
					it.Source, it.EditableByYou = srcAgent, aud.can("folders")
				default:
					it.Source, it.SourceName, it.Inherited = deptSrc, deptSrcName, true
				}
				items = append(items, it)
			}
			f := cfgListSetting(items, aud.can("folders"))
			st.Folders = &f
		}
	}
	if s.Conns != nil {
		if grants, err := s.Conns.AgentConnections(ctx, s.org(r), id); err == nil {
			sc, scErr := s.connScope(r)
			items := []cfgItem{}
			for _, g := range grants {
				if scErr != nil || !sc.sees(g.Connection) {
					continue
				}
				label := cfgFirst(g.Grant.Alias, g.Connection.Label, g.Connection.Provider)
				items = append(items, cfgItem{ID: g.Connection.ID, Name: label,
					Source: srcAgent, EditableByYou: aud.can("connections")})
			}
			c := cfgListSetting(items, aud.can("connections"))
			st.Connections = &c
		}
	}

	// where it works
	if s.Positions != nil {
		if pv, err := s.Positions.Agent(ctx, s.positionActor(r), id); err == nil {
			var val any
			if pv.Position != nil {
				val = map[string]any{"id": pv.Position.ID, "name": pv.Position.Name}
			}
			p := mk("position", val, srcAgent, "", pv.Position == nil)
			st.Position = &p
		}
	}
	officeVal := map[string]any{"base_office": map[string]any{"id": ea.OfficeID, "name": cfgOfficeName(m, ea.OfficeID)}, "offices": []any{}}
	if s.Offices != nil {
		if ov, err := s.Offices.AgentOffices(ctx, s.org(r), s.viewer(r), id); err == nil {
			officeVal = map[string]any{"base_office": ov.BaseOffice, "offices": list(ov.Offices), "enabled": ov.Enabled}
		}
	}
	st.Offices = mk("offices", officeVal, srcAgent, "", false)
	st.Responsible = s.cfgResponsible(m, ea, mk, deptName)

	// house rules of the company: the agent obeys them whatever it is told
	rules := map[string]any{"approval_amount_usd": org.Rules.ApprovalAmountUSD, "always_approve": list(org.Rules.AlwaysApprove)}
	hr := mk("house_rules", rules, srcCompany, "", true)
	st.HouseRules = &hr

	writeJSON(w, http.StatusOK, out)
}

func (s *server) cfgResponsible(m *offices.Model, ea offices.EffectiveAccess, mk func(string, any, string, string, bool) cfgSetting, deptName string) cfgSetting {
	if ea.OwnerKind == offices.OwnerPerson && !ea.Departed {
		name := ea.OwnerID
		if m != nil {
			if p, ok := m.Person(ea.OwnerID); ok && p.Name != "" {
				name = p.Name
			}
		}
		return mk("responsible", map[string]any{"kind": "person", "id": ea.OwnerID, "name": name}, srcAgent, "", false)
	}
	names := []string{}
	if m != nil {
		if o, ok := m.Office(ea.OfficeID); ok {
			for _, id := range o.Leads {
				if p, ok := m.Person(id); ok && p.Name != "" {
					names = append(names, p.Name)
				}
			}
		}
	}
	if deptName != "" {
		return mk("responsible", map[string]any{"kind": "office", "id": ea.OfficeID, "name": strings.Join(names, ", ")}, srcDept, deptName, true)
	}
	return mk("responsible", map[string]any{"kind": "office", "id": ea.OfficeID, "name": strings.Join(names, ", ")}, srcCompany, "", true)
}

// cfgListSetting wraps the items of a list setting. Its own source is the most concrete one among the items, and it
// is inherited only when every item is.
func cfgListSetting(items []cfgItem, editable bool) cfgSetting {
	rank := map[string]int{srcCompany: 0, srcDept: 1, srcPosition: 2, srcSpecialty: 3, srcAgent: 4}
	out := cfgSetting{Value: items, Source: srcSpecialty, Inherited: true, EditableByYou: editable}
	best := -1
	for _, it := range items {
		if rank[it.Source] > best {
			best, out.Source, out.SourceName = rank[it.Source], it.Source, it.SourceName
		}
		if !it.Inherited {
			out.Inherited = false
		}
	}
	if len(items) == 0 {
		out.Source, out.Inherited = srcAgent, false
	}
	if out.Source == srcAgent {
		out.SourceName = ""
	}
	return out
}

// inheritedLevelOf is the level an agent inherits and where it comes from: its position's starting level, else its
// department's, else the company's, else the one of its specialty.
func (s *server) inheritedLevelOf(r *http.Request, a domain.Agent, officeID, deptName, posName string, org application.OrgSettings, specialtyName string) (src, name, level string) {
	ctx, o := r.Context(), s.org(r)
	if s.Positions != nil {
		if l, err := s.Positions.PositionLimits(ctx, o, a.ID); err == nil && l.DefaultLevel != "" {
			return srcPosition, posName, l.DefaultLevel
		}
	}
	if s.DeptDefaults != nil && deptName != "" {
		if d, err := s.DeptDefaults.ForAgent(ctx, o, a.ID); err == nil && d.DefaultLevel != "" {
			return srcDept, deptName, d.DefaultLevel
		}
	}
	if dl := cfgDefaultLevel(org); dl != "" {
		return srcCompany, "", application.AutonomyOfLevel(dl)
	}
	if t, ok := roles.Get(a.Role); ok {
		return srcSpecialty, specialtyName, t.Autonomy.Default
	}
	return srcSpecialty, specialtyName, ""
}

func cfgDefaultLevel(org application.OrgSettings) string {
	if org.Rules.Permissions == nil {
		return ""
	}
	return application.PlainLevel(org.Rules.Permissions.DefaultLevel)
}

func cfgFirst(vals ...string) string {
	if i := slices.IndexFunc(vals, func(v string) bool { return strings.TrimSpace(v) != "" }); i >= 0 {
		return vals[i]
	}
	return ""
}

func cfgOfficeName(m *offices.Model, id string) string {
	if m != nil {
		if o, ok := m.Office(id); ok {
			return o.Name
		}
	}
	return "General"
}
