package application

import (
	"context"
	"fmt"
	"strings"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/roles"
)

// HireInput adds an agent from a role template. Name and Locale are optional:
// the name comes from the template's name pool, the locale from the org settings.
type HireInput struct {
	TemplateID string `json:"template_id"`
	Name       string `json:"name"`
	Locale     string `json:"locale"`
}

// HireFromTemplate creates an agent from a builtin role template. It grants no
// connection and starts at the template's default autonomy (approve_each for
// every new profession); raising it stays a separate, audited decision.
func (o *Orchestrator) HireFromTemplate(ctx context.Context, in HireInput) (domain.Agent, error) {
	return o.HireWithSetup(ctx, in, nil)
}

// HireWithSetup is HireFromTemplate plus a setup step that runs right after the agent is created and before anybody
// is told (office, position, skills, access: design 2026-11-23 §3). If setup fails, the agent is removed again, no
// audit entry and no event are written, and the error is returned: the hire is all or nothing. setup undoes what it
// applied itself before returning an error.
func (o *Orchestrator) HireWithSetup(ctx context.Context, in HireInput, setup func(ctx context.Context, a domain.Agent) error) (domain.Agent, error) {
	t, ok := roles.Get(strings.TrimSpace(in.TemplateID))
	if !ok {
		return domain.Agent{}, fmt.Errorf("%w: unknown role template %q", domain.ErrNotFound, in.TemplateID)
	}
	w, ok := o.store.(AgentWriter)
	if !ok {
		return domain.Agent{}, fmt.Errorf("%w: this store cannot add agents", domain.ErrInvalid)
	}
	name := strings.TrimSpace(in.Name)
	if len([]rune(name)) > 60 {
		return domain.Agent{}, fmt.Errorf("%w: name is too long", domain.ErrInvalid)
	}
	loc := in.Locale
	if loc == "" {
		loc = o.loadStyle(ctx).Locale
	}
	loc = roles.Locale(loc)
	existing, err := o.store.ListAgents(ctx, o.org(ctx))
	if err != nil {
		return domain.Agent{}, err
	}
	ids, names := map[string]bool{}, map[string]bool{}
	for _, a := range existing {
		ids[a.ID], names[strings.ToLower(a.Name)] = true, true
	}
	// a retired agent keeps its id (it can be rehired with its history), so its id is taken too
	if r, ok := o.store.(AgentRetirer); ok {
		if gone, err := r.ListRetiredAgents(ctx, o.org(ctx)); err == nil {
			for _, g := range gone {
				ids[g.Agent.ID] = true
			}
		}
	}
	id := t.ID
	for n := 2; ids[id]; n++ {
		id = fmt.Sprintf("%s_%d", t.ID, n)
	}
	if name == "" {
		name = pickName(t, loc, names)
	}
	a := roles.Instantiate(t, loc, id, name)
	if err := w.CreateAgent(ctx, o.org(ctx), a); err != nil {
		return domain.Agent{}, err
	}
	if setup != nil {
		if err := setup(ctx, a); err != nil {
			if d, ok := o.store.(AgentDeleter); ok {
				if derr := d.DeleteAgent(ctx, o.org(ctx), a.ID); derr != nil {
					return domain.Agent{}, fmt.Errorf("%w (and the new agent %s could not be removed: %v)", err, a.ID, derr)
				}
			}
			return domain.Agent{}, err
		}
	}
	if o.onHire != nil {
		o.onHire(ctx, a)
	}
	o.rec.Audit(ctx, domain.AuditLog{Actor: ActorFrom(ctx, "user"), Action: "agent.created_from_template", Entity: "agent", EntityID: a.ID,
		Details: map[string]any{"template_id": t.ID, "template_version": t.Version, "risk_tier": t.RiskTier, "autonomy": a.Autonomy, "tools": a.Tools}})
	text := map[string]string{"es": "Nuevo agente: ", "en": "New agent: "}[loc] + a.Name + " (" + a.Title + ")"
	o.rec.Emit(ctx, Action{Type: domain.EvAgentCreated, AgentID: a.ID, Entity: "agent", EntityID: a.ID, SkipAudit: true,
		Payload: map[string]any{"agent": a, "template_id": t.ID}, Text: text})
	return a, nil
}

// pickName returns the first name of the pool not already used in the office.
func pickName(t roles.Template, loc string, used map[string]bool) string {
	pool := append(append([]string{}, t.Display.NamePool[loc]...), t.Display.NamePool[map[string]string{"es": "en", "en": "es"}[loc]]...)
	for _, n := range pool {
		if !used[strings.ToLower(n)] {
			return n
		}
	}
	base := t.Text(loc).Title
	if len(pool) > 0 {
		base = pool[0]
	}
	for n := 2; ; n++ {
		if c := fmt.Sprintf("%s %d", base, n); !used[strings.ToLower(c)] {
			return c
		}
	}
}

// profileOf returns the routing profile of each agent's role template, so the
// runtime routes and plans with data instead of a fixed list of roles.
func profileOf(role, loc string) (topic string, keywords, related []string, area string) {
	if p, ok := roles.ProfileOf(role, loc); ok {
		return p.Topic, p.Keywords, p.Related, p.Area
	}
	return "", nil, nil, ""
}

// NewPlanAgent is the planner's view of an agent, with its role profile.
func NewPlanAgent(a domain.Agent, loc string) PlanAgent {
	p := PlanAgent{ID: a.ID, Role: a.Role, Title: a.Title, Responsibilities: a.Responsibilities}
	p.Topic, p.Keywords, _, p.Area = profileOf(a.Role, loc)
	return p
}

func chatAgent(a domain.Agent, loc string) ChatAgent {
	return ChatAgent{ID: a.ID, Role: a.Role, Title: a.Title, Name: a.Name, Persona: a.Persona, Area: areaOf(a.Role, loc)}
}

func areaOf(role, loc string) string {
	_, _, _, area := profileOf(role, loc)
	return area
}

// HireForRole adds the agent of a role the way a new organization gets it (E1, docs/architecture/equipos-oficinas.md §4):
// with the seed identity (fixed id and name, e.g. "legal" / Elena Castro) when the role has one and that id is free,
// otherwise exactly like HireFromTemplate. Same guarantees: no connection is granted and autonomy starts at the
// template's default.
func (o *Orchestrator) HireForRole(ctx context.Context, role, loc string) (domain.Agent, error) {
	return o.HireForRoleNamed(ctx, role, loc, "")
}

// HireForRoleNamed is HireForRole keeping a given name when no agent of the organization has it (an office template,
// F3, brings the names its people had). A taken or empty name falls back to HireForRole. The guarantees are the same:
// no connection, the role's default autonomy under its ceiling, audited.
func (o *Orchestrator) HireForRoleNamed(ctx context.Context, role, loc, name string) (domain.Agent, error) {
	if name = strings.TrimSpace(name); name != "" && len([]rune(name)) <= 60 {
		existing, err := o.store.ListAgents(ctx, o.org(ctx))
		if err != nil {
			return domain.Agent{}, err
		}
		free := true
		for _, x := range existing {
			if strings.EqualFold(x.Name, name) {
				free = false
				break
			}
		}
		if free {
			return o.HireFromTemplate(ctx, HireInput{TemplateID: role, Name: name, Locale: loc})
		}
	}
	return o.hireForRole(ctx, role, loc)
}

func (o *Orchestrator) hireForRole(ctx context.Context, role, loc string) (domain.Agent, error) {
	if loc == "" {
		loc = o.loadStyle(ctx).Locale
	}
	loc = roles.Locale(loc)
	seeds := roles.SeedAgentsFor([]string{role}, loc)
	if len(seeds) == 0 {
		return o.HireFromTemplate(ctx, HireInput{TemplateID: role, Locale: loc})
	}
	a := seeds[0]
	w, ok := o.store.(AgentWriter)
	if !ok {
		return domain.Agent{}, fmt.Errorf("%w: this store cannot add agents", domain.ErrInvalid)
	}
	existing, err := o.store.ListAgents(ctx, o.org(ctx))
	if err != nil {
		return domain.Agent{}, err
	}
	for _, x := range existing {
		if x.ID == a.ID || strings.EqualFold(x.Name, a.Name) {
			return o.HireFromTemplate(ctx, HireInput{TemplateID: role, Locale: loc})
		}
	}
	if err := w.CreateAgent(ctx, o.org(ctx), a); err != nil {
		return domain.Agent{}, err
	}
	t, _ := roles.Get(role)
	if o.onHire != nil {
		o.onHire(ctx, a)
	}
	o.rec.Audit(ctx, domain.AuditLog{Actor: ActorFrom(ctx, "user"), Action: "agent.created_from_template", Entity: "agent", EntityID: a.ID,
		Details: map[string]any{"template_id": t.ID, "template_version": t.Version, "risk_tier": t.RiskTier, "autonomy": a.Autonomy, "tools": a.Tools, "via": "profession"}})
	text := map[string]string{"es": "Nuevo agente: ", "en": "New agent: "}[loc] + a.Name + " (" + a.Title + ")"
	o.rec.Emit(ctx, Action{Type: domain.EvAgentCreated, AgentID: a.ID, Entity: "agent", EntityID: a.ID, SkipAudit: true,
		Payload: map[string]any{"agent": a, "template_id": t.ID}, Text: text})
	return a, nil
}
