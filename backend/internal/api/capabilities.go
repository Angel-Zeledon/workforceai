package api

import (
	"errors"
	"net/http"
	"slices"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/capkits"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/roles"
	"aiworkforce/backend/internal/vault"
)

// "Capacidades" (internal/capkits): what each agent starts with (skills, tools, suggested connections of its profession)
// and what the company, a department or the agent itself turned off or locked.
//
//	GET  /capabilities/catalog                    agents:read   curated profiles (?q, ?profession, ?kind); texts in every language
//	POST /capabilities/catalog/{id}/add           connections:manage, or the lead of the office: creates the company's connection
//	GET  /capabilities/company                    agents:read   the company's rules
//	PUT  /capabilities/company                    policy:manage {kind,id,mode: forbid|off|on|default,reason}
//	GET  /offices/{id}/capabilities               the lead of the office (or direction): its rules and what it inherits
//	PUT  /offices/{id}/capabilities               the lead of the office: {kind,id,mode,reason}; never against a lock above
//	GET  /offices/{id}/capabilities/agents        bulk view: what each agent of the office has on/off
//	GET  /agents/{id}/capabilities                agents:read   the kit of the agent with its state
//	PUT  /agents/{id}/capabilities                agents:write  {kind,id,mode: on|off|default}: a draft until the agent is promoted
//
// A choice of an agent is part of its configuration history, so it is a draft until promotion (and the evaluations the
// department requires); a lock of the company or a department applies at once because a stricter control never waits.

func (s *server) mountCapabilities(r chi.Router) {
	if s.Caps == nil {
		return
	}
	read, write := s.can(auth.PermAgentsRead), s.can(auth.PermAgentsWrite)
	r.With(read).Get("/capabilities/catalog", s.capCatalog)
	r.With(read).Post("/capabilities/catalog/{id}/add", s.capAdd)
	r.With(read).Get("/capabilities/company", s.capCompanyGet)
	r.With(s.can(auth.PermPolicyManage)).Put("/capabilities/company", s.capCompanyPut)
	r.With(read).Get("/offices/{id}/capabilities", s.capOfficeGet)
	r.With(read).Put("/offices/{id}/capabilities", s.capOfficePut)
	r.With(read).Get("/offices/{id}/capabilities/agents", s.capOfficeAgents)
	r.With(read).Get("/agents/{id}/capabilities", s.capAgentGet)
	r.With(write).Put("/agents/{id}/capabilities", s.capAgentPut)
}

func capErr(w http.ResponseWriter, err error) bool {
	var le *capkits.ErrLocked
	switch {
	case err == nil:
		return false
	case errors.As(err, &le):
		codeErr(w, http.StatusConflict, "capability_locked", "an office above or the company locked this item: "+le.By)
	case errors.Is(err, capkits.ErrInvalid):
		codeErr(w, http.StatusBadRequest, "capability_invalid", err.Error())
	default:
		return false
	}
	return true
}

type capToolOut struct {
	Name     string `json:"name"`
	Risk     string `json:"risk"`
	Approval string `json:"approval"`
	About    string `json:"about,omitempty"`
}

type capEntryOut struct {
	ID          string       `json:"id"`
	Kind        string       `json:"kind"`
	Name        string       `json:"name"`
	Vendor      string       `json:"vendor"`
	Transport   string       `json:"transport"`
	Concrete    bool         `json:"concrete"`
	Addable     bool         `json:"addable"` // created as a connection from here (mcp); the rest has its own screen
	Professions []string     `json:"professions"`
	What        string       `json:"what"`
	Data        string       `json:"data"`
	Tools       []capToolOut `json:"tools"`
}

func capEntry(e capkits.Entry, loc string) capEntryOut {
	t := e.I18n[loc]
	out := capEntryOut{ID: e.ID, Kind: e.Kind, Name: e.NameIn(loc), Vendor: e.Vendor, Transport: e.Transport, Concrete: e.Concrete(),
		Addable: e.Transport == "mcp", Professions: e.Professions, What: t.What, Data: t.Data, Tools: []capToolOut{}}
	for _, tl := range e.Tools {
		out.Tools = append(out.Tools, capToolOut{Name: tl.Name, Risk: tl.Risk, Approval: capkits.Approval(tl.Risk), About: tl.Desc[loc]})
	}
	return out
}

func (s *server) capCatalog(w http.ResponseWriter, r *http.Request) {
	loc := capkits.Loc(r.URL.Query().Get("lang"))
	q := strings.ToLower(strings.TrimSpace(r.URL.Query().Get("q")))
	prof, kind := r.URL.Query().Get("profession"), r.URL.Query().Get("kind")
	out := []capEntryOut{}
	for _, e := range capkits.Catalog() {
		if prof != "" && !slices.Contains(e.Professions, prof) || kind != "" && e.Kind != kind {
			continue
		}
		o := capEntry(e, loc)
		if q != "" && !strings.Contains(strings.ToLower(o.Name+" "+o.Vendor+" "+o.What+" "+o.Data), q) {
			continue
		}
		out = append(out, o)
	}
	professions := []string{}
	for _, k := range capkits.Kits() {
		professions = append(professions, k.Profession)
	}
	writeJSON(w, 200, map[string]any{"entries": out, "professions": professions})
}

func (s *server) capAdd(w http.ResponseWriter, r *http.Request) {
	if s.Conns == nil {
		codeErr(w, http.StatusNotFound, "not_found", "connections are not enabled")
		return
	}
	e, ok := capkits.Get(chi.URLParam(r, "id"))
	if !ok {
		codeErr(w, http.StatusNotFound, "not_found", "unknown profile")
		return
	}
	var body struct {
		Label       string `json:"label"`
		BaseURL     string `json:"base_url"`
		ConnectorID string `json:"connector_id"`
		OfficeID    string `json:"office_id"`
		Secret      string `json:"secret"`
		NoKey       bool   `json:"no_key"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.connErr(w, err)
		return
	}
	sc, err := s.connScope(r)
	if err != nil {
		s.connErr(w, err)
		return
	}
	office := connections.NormOffice(body.OfficeID)
	if !s.officeOK(w, r, sc, office) {
		return
	}
	in, err := capkits.BuildCreateInput(e, capkits.AddInput{Label: body.Label, BaseURL: body.BaseURL, ConnectorID: body.ConnectorID,
		OfficeID: office, Actor: s.actor(r), NoKey: body.NoKey})
	if err != nil {
		if errors.Is(err, capkits.ErrInvalid) {
			codeErr(w, http.StatusBadRequest, "capability_invalid", err.Error())
			return
		}
		s.connErr(w, err)
		return
	}
	if body.Secret != "" {
		sec := vault.SecretFromString(body.Secret)
		defer sec.Zero()
		in.Secret = &sec
	}
	body.Secret = ""
	c, err := s.Conns.Create(r.Context(), s.org(r), in)
	if err != nil {
		s.connErr(w, err)
		return
	}
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "capability.catalog_add", Entity: "connection", EntityID: c.ID,
			Details: map[string]any{"profile": e.ID, "office": office}})
	}
	writeJSON(w, http.StatusCreated, s.connOut(r, sc, c))
}

type capRuleBody struct {
	Kind   string `json:"kind"`
	ID     string `json:"id"`
	Mode   string `json:"mode"`
	Reason string `json:"reason"`
}

func (b capRuleBody) rule() capkits.Rule {
	return capkits.Rule{Ref: capkits.Ref{Kind: b.Kind, ID: b.ID}, Mode: b.Mode, Reason: b.Reason}
}

func (s *server) capRules(w http.ResponseWriter, r *http.Request, scope string) {
	list, err := s.Caps.Rules(r.Context(), s.org(r), scope)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"scope": scope, "rules": list})
}

func (s *server) capSet(w http.ResponseWriter, r *http.Request, scope string) {
	var b capRuleBody
	if err := s.decode(w, r, &b); err != nil {
		return
	}
	var err error
	if b.Mode == "default" {
		err = s.Caps.ClearScope(r.Context(), s.org(r), s.actor(r), scope, b.rule().Ref)
	} else {
		err = s.Caps.SetScope(r.Context(), s.org(r), s.actor(r), scope, b.rule())
	}
	if capErr(w, err) {
		return
	}
	if err != nil {
		s.fail(w, err)
		return
	}
	s.capRules(w, r, scope)
}

func (s *server) capCompanyGet(w http.ResponseWriter, r *http.Request) { s.capRules(w, r, capkits.ScopeCompany) }
func (s *server) capCompanyPut(w http.ResponseWriter, r *http.Request) { s.capSet(w, r, capkits.ScopeCompany) }

func (s *server) capOfficeGet(w http.ResponseWriter, r *http.Request) {
	office := chi.URLParam(r, "id")
	if !s.managesOffice(r, office) {
		s.fail(w, domain.ErrNotFound)
		return
	}
	s.capRules(w, r, capkits.OfficeScope(office))
}

func (s *server) capOfficePut(w http.ResponseWriter, r *http.Request) {
	office := chi.URLParam(r, "id")
	if !s.managesOffice(r, office) {
		s.fail(w, domain.ErrNotFound)
		return
	}
	s.capSet(w, r, capkits.OfficeScope(office))
}

// kitOf finds the kit of an agent by its role.
func kitOf(role string) (capkits.Kit, bool) {
	for _, k := range capkits.Kits() {
		if k.PrimaryRole() == role {
			return k, true
		}
		if p, ok := roles.ProfessionOf(k.Profession); ok && slices.Contains(p.Roles, role) {
			return k, true
		}
	}
	return capkits.Kit{}, false
}

type capItemOut struct {
	Kind      string `json:"kind"`
	ID        string `json:"id"`
	Enabled   bool   `json:"enabled"`
	Forbidden bool   `json:"forbidden"`
	By        string `json:"by,omitempty"`
	Why       string `json:"why,omitempty"`
	Risk      string `json:"risk,omitempty"`
	Name      string `json:"name,omitempty"`
}

func (s *server) capItems(r *http.Request, a domain.Agent) (capkits.Kit, []capkits.Ref, map[string]string) {
	loc := capkits.Loc(r.URL.Query().Get("lang"))
	kit, _ := kitOf(a.Role)
	why := map[string]string{}
	var items []capkits.Ref
	for _, n := range kit.SkillsForRole(a.Role) {
		items = append(items, capkits.Ref{Kind: capkits.KindSkill, ID: n})
		why["skill:"+n] = kit.WhyFor(n, loc)
	}
	tools := slices.Clone(a.Tools)
	for _, t := range kit.Tools {
		if !slices.Contains(tools, t) {
			tools = append(tools, t)
		}
	}
	for _, t := range tools {
		items = append(items, capkits.Ref{Kind: capkits.KindTool, ID: t})
	}
	for _, c := range kit.Connections {
		items = append(items, capkits.Ref{Kind: capkits.KindConnection, ID: c.Catalog})
		why["connection:"+c.Catalog] = c.Why[loc]
	}
	return kit, items, why
}

func (s *server) capAgentGet(w http.ResponseWriter, r *http.Request) {
	org, id := s.org(r), chi.URLParam(r, "id")
	a, err := s.Store.GetAgent(r.Context(), org, id)
	if err != nil {
		s.fail(w, err)
		return
	}
	kit, items, why := s.capItems(r, a)
	states, err := s.Caps.ForAgent(r.Context(), org, id, items)
	if err != nil {
		s.fail(w, err)
		return
	}
	out := []capItemOut{}
	for _, st := range states {
		o := capItemOut{Kind: st.Ref.Kind, ID: st.Ref.ID, Enabled: st.Enabled, Forbidden: st.Forbidden, By: st.By, Why: why[st.Ref.Key()]}
		if st.Ref.Kind == capkits.KindConnection {
			if e, ok := capkits.Get(st.Ref.ID); ok {
				o.Name = e.NameIn(r.URL.Query().Get("lang"))
			}
		}
		out = append(out, o)
	}
	writeJSON(w, 200, map[string]any{"profession": kit.Profession, "items": out})
}

func (s *server) capAgentPut(w http.ResponseWriter, r *http.Request) {
	org, id := s.org(r), chi.URLParam(r, "id")
	if _, err := s.Store.GetAgent(r.Context(), org, id); err != nil {
		s.fail(w, err)
		return
	}
	var b capRuleBody
	if err := s.decode(w, r, &b); err != nil {
		return
	}
	var err error
	if b.Mode == "default" {
		err = s.Caps.ClearScope(r.Context(), org, s.actor(r), capkits.AgentScope(id), b.rule().Ref)
	} else {
		err = s.Caps.SetAgent(r.Context(), org, s.actor(r), id, b.rule().Ref, b.Mode)
	}
	if capErr(w, err) {
		return
	}
	if err != nil {
		s.fail(w, err)
		return
	}
	s.capAgentGet(w, r)
}

func (s *server) capOfficeAgents(w http.ResponseWriter, r *http.Request) {
	office, org := chi.URLParam(r, "id"), s.org(r)
	if !s.managesOffice(r, office) {
		s.fail(w, domain.ErrNotFound)
		return
	}
	m, err := s.Offices.Model(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	all, err := s.Store.ListAgents(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	type row struct {
		AgentID string       `json:"agent_id"`
		Name    string       `json:"name"`
		Role    string       `json:"role"`
		Off     []capItemOut `json:"off"`
		Total   int          `json:"total"`
	}
	rows := []row{}
	for _, a := range all {
		if m.Agent(a.ID).OfficeID != office {
			continue
		}
		_, items, _ := s.capItems(r, a)
		states, err := s.Caps.ForAgent(r.Context(), org, a.ID, items)
		if err != nil {
			s.fail(w, err)
			return
		}
		rw := row{AgentID: a.ID, Name: a.Name, Role: a.Role, Off: []capItemOut{}, Total: len(states)}
		for _, st := range states {
			if !st.Enabled {
				rw.Off = append(rw.Off, capItemOut{Kind: st.Ref.Kind, ID: st.Ref.ID, Forbidden: st.Forbidden, By: st.By})
			}
		}
		rows = append(rows, rw)
	}
	writeJSON(w, 200, map[string]any{"agents": rows})
}
