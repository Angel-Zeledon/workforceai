package api

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"slices"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/agenthistory"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/catalog"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/skills"
)

// P7 (docs/superpowers/specs/2026-12-07-puesto-agente-configuracion-design.md): change several agents at once and
// clone an agent.
//
//	POST /agents/bulk         {agent_ids, changes, dry_run}: the same change on many agents. dry_run (the default when
//	                          it is missing) only says what would happen; dry_run=false applies it.
//	POST /agents/{id}/clone   a new agent with the same specialty, instructions, tone, level, skills and connection
//	                          grants. Memory, conversations and files are never copied.
//
// Nothing here has rules of its own: every change goes through the service the single-agent route uses (tone: the
// organization config, level: the approval permissions, spend: the budget, skills, connection grants), so ceilings,
// controls and visibility rules apply as they do there. What is new is only who may do it and how it is said:
//   - the direction (agents:write) changes any agent it sees;
//   - the responsible of a department changes the agents of THEIR department: tone, skills and grants of their own
//     connections freely, the autonomy level and the monthly spend only DOWN (owner decision 2026-12-07);
//   - an agent of a private department the person is not in answers "not found", like everywhere else; an agent of a
//     department the person cannot manage is refused with a reason, agent by agent, never the whole call.
//
// Every applied agent leaves one audit entry (agent.bulk_changed) next to those of the services, and one version of its
// history.

const (
	maxBulkAgents = 100
	maxBulkItems  = 30
)

// bulk change fields, as the answer names them.
const (
	bulkTone     = "tone"
	bulkLevel    = "level"
	bulkBudget   = "budget"
	bulkSkillAdd = "skill_add"
	bulkSkillDel = "skill_remove"
	bulkConnAdd  = "connection_add"
	bulkConnDel  = "connection_remove"
	bulkAll      = "all"
)

// states of one change and of one agent.
const (
	bulkChange  = "change"  // it changes (dry run) / it changed
	bulkSame    = "same"    // already as asked
	bulkRefused = "refused" // not allowed or not possible, with a reason
	bulkPartial = "partial" // an agent: some changes go ahead, some are refused
)

type bulkGrantIn struct {
	ConnectionID string `json:"connection_id"`
	// Capabilities empty = every read-only capability the connection holds.
	Capabilities []string `json:"capabilities"`
}

type bulkChanges struct {
	Tone              *string       `json:"tone"`
	Level             *string       `json:"level"` // plain level: ask_all | important | alone | suggest
	MonthlyBudgetUSD  *float64      `json:"monthly_budget_usd"`
	SkillsAdd         []string      `json:"skills_add"`
	SkillsRemove      []string      `json:"skills_remove"`
	ConnectionsAdd    []bulkGrantIn `json:"connections_add"`
	ConnectionsRemove []string      `json:"connections_remove"`
}

func (c bulkChanges) empty() bool {
	return c.Tone == nil && c.Level == nil && c.MonthlyBudgetUSD == nil && len(c.SkillsAdd) == 0 && len(c.SkillsRemove) == 0 &&
		len(c.ConnectionsAdd) == 0 && len(c.ConnectionsRemove) == 0
}

type bulkBody struct {
	AgentIDs []string    `json:"agent_ids"`
	Changes  bulkChanges `json:"changes"`
	// DryRun missing = true: nothing is applied unless the caller says so.
	DryRun *bool `json:"dry_run"`
}

// bulkItem is one change on one agent. Reason is a stable code the screen turns into a sentence.
type bulkItem struct {
	Field  string `json:"field"`
	Item   string `json:"item,omitempty"` // the skill or the connection
	Status string `json:"status"`
	Reason string `json:"reason,omitempty"`
}

type bulkAgent struct {
	ID         string     `json:"id"`
	Name       string     `json:"name"`
	OfficeID   string     `json:"office_id"`
	OfficeName string     `json:"office_name"`
	Status     string     `json:"status"`
	Changes    []bulkItem `json:"changes"`
}

type bulkSummary struct {
	Total   int `json:"total"`
	Change  int `json:"change"`
	Same    int `json:"same"`
	Refused int `json:"refused"`
	Partial int `json:"partial"`
}

func (s *server) mountAgentBulk(r chi.Router) {
	read := s.can(auth.PermAgentsRead)
	r.With(read).Post("/agents/bulk", s.bulkAgents)
	r.With(read, s.structAgent).Post("/agents/{id}/clone", s.cloneAgent)
}

var bulkOrder = map[string]int{"suggest": 1, "approve_each": 2, "rules": 3, "autonomous": 4}

// bulkRun carries what one call needs, loaded once.
type bulkRun struct {
	s      *server
	r      *http.Request
	ctx    context.Context
	org    string
	dry    bool
	ch     bulkChanges
	model  *offices.Model
	viewer offices.Viewer
	admin  bool // agents:write: the direction
	member bool // a plain member (the only role whose responsible may act)
	user   string
	caps   map[string]float64
	tones  map[string]string
	sc     connScope
	scOK   bool
	office map[string]string // office id -> name
}

func (s *server) bulkAgents(w http.ResponseWriter, r *http.Request) {
	var body bulkBody
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	if err := validBulk(body); err != nil {
		s.fail(w, err)
		return
	}
	ctx := r.Context()
	run := &bulkRun{s: s, r: r, ctx: ctx, org: s.org(r), dry: body.DryRun == nil || *body.DryRun, ch: body.Changes,
		admin: s.has(r, auth.PermAgentsWrite), user: s.actor(r), office: map[string]string{}}
	if p, ok := auth.PrincipalFrom(ctx); ok {
		run.member = p.Role == auth.RoleMember
	}
	run.viewer = s.viewer(r)
	if s.Offices != nil {
		m, err := s.Offices.ModelFor(ctx, run.org, run.viewer.UserID)
		if err != nil {
			s.fail(w, err)
			return
		}
		run.model = m
		for _, o := range m.Offices() {
			run.office[o.ID] = o.Name
		}
	}
	all, err := s.Store.ListAgents(ctx, run.org)
	if err != nil {
		s.fail(w, err)
		return
	}
	byID := map[string]domain.Agent{}
	for _, a := range all {
		byID[a.ID] = a
	}
	if run.ch.MonthlyBudgetUSD != nil {
		run.caps = map[string]float64{}
		if cs, err := s.Store.ListBudgetCaps(ctx, run.org); err == nil {
			for _, c := range cs {
				if c.Scope == domain.ScopeAgent {
					run.caps[c.ScopeID] = c.CapUSD
				}
			}
		}
	}
	if run.ch.Tone != nil && s.OrgConfig != nil {
		run.tones, _ = s.OrgConfig.Store.ListAgentTones(ctx, run.org)
	}
	if len(run.ch.ConnectionsAdd) > 0 || len(run.ch.ConnectionsRemove) > 0 {
		run.sc, err = s.connScope(r)
		run.scOK = err == nil
	}

	out := make([]bulkAgent, 0, len(body.AgentIDs))
	sum := bulkSummary{}
	seen := map[string]bool{}
	for _, id := range body.AgentIDs {
		id = strings.TrimSpace(id)
		if id == "" || seen[id] {
			continue
		}
		seen[id] = true
		ba := run.agent(byID, id)
		out = append(out, ba)
		sum.Total++
		switch ba.Status {
		case bulkChange:
			sum.Change++
		case bulkSame:
			sum.Same++
		case bulkRefused:
			sum.Refused++
		case bulkPartial:
			sum.Partial++
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"dry_run": run.dry, "agents": out, "summary": sum})
}

func validBulk(b bulkBody) error {
	ids := 0
	for _, id := range b.AgentIDs {
		if strings.TrimSpace(id) != "" {
			ids++
		}
	}
	switch {
	case ids == 0:
		return fmt.Errorf("%w: choose at least one agent", domain.ErrInvalid)
	case len(b.AgentIDs) > maxBulkAgents:
		return fmt.Errorf("%w: at most %d agents at once", domain.ErrInvalid, maxBulkAgents)
	case b.Changes.empty():
		return fmt.Errorf("%w: choose what to change", domain.ErrInvalid)
	case len(b.Changes.SkillsAdd) > maxBulkItems || len(b.Changes.SkillsRemove) > maxBulkItems ||
		len(b.Changes.ConnectionsAdd) > maxBulkItems || len(b.Changes.ConnectionsRemove) > maxBulkItems:
		return fmt.Errorf("%w: at most %d skills or connections at once", domain.ErrInvalid, maxBulkItems)
	}
	if t := b.Changes.Tone; t != nil {
		if _, ok := catalog.NormalizeTone(*t); !ok || strings.TrimSpace(*t) == "" {
			return fmt.Errorf("%w: unknown tone", domain.ErrInvalid)
		}
	}
	if l := b.Changes.Level; l != nil && application.AutonomyOfLevel(*l) == "" {
		return fmt.Errorf("%w: unknown level", domain.ErrInvalid)
	}
	if m := b.Changes.MonthlyBudgetUSD; m != nil && (*m < 0 || *m > 1e6 || *m != *m) {
		return fmt.Errorf("%w: the monthly cap must be between 0 and 1000000", domain.ErrInvalid)
	}
	for _, g := range b.Changes.ConnectionsAdd {
		if strings.TrimSpace(g.ConnectionID) == "" {
			return fmt.Errorf("%w: a connection is missing", domain.ErrInvalid)
		}
	}
	return nil
}

// agent decides and (when not a dry run) applies every change on one agent.
func (b *bulkRun) agent(byID map[string]domain.Agent, id string) bulkAgent {
	a, ok := byID[id]
	if !ok || !b.sees(id) {
		return bulkAgent{ID: id, Status: bulkRefused, Changes: []bulkItem{{Field: bulkAll, Status: bulkRefused, Reason: "not_found"}}}
	}
	office := offices.GeneralID
	if b.model != nil {
		office = b.model.Agent(id).OfficeID
	}
	ba := bulkAgent{ID: id, Name: a.Name, OfficeID: office, OfficeName: b.office[office]}
	lead := !b.admin && b.member && b.model != nil && office != offices.GeneralID && b.model.IsLead(b.viewer.UserID, office)
	if !b.admin && !lead {
		ba.Status = bulkRefused
		ba.Changes = []bulkItem{{Field: bulkAll, Status: bulkRefused, Reason: "no_rights"}}
		b.audit(ba)
		return ba
	}
	if !b.dry && b.s.History != nil {
		b.s.History.EnsureBaseline(b.ctx, b.org, id)
	}
	c := b.ch
	if c.Tone != nil {
		ba.Changes = append(ba.Changes, b.tone(a, *c.Tone))
	}
	if c.Level != nil {
		ba.Changes = append(ba.Changes, b.level(a, lead, *c.Level))
	}
	if c.MonthlyBudgetUSD != nil {
		ba.Changes = append(ba.Changes, b.budget(a, lead, *c.MonthlyBudgetUSD))
	}
	if len(c.SkillsAdd) > 0 || len(c.SkillsRemove) > 0 {
		ba.Changes = append(ba.Changes, b.skills(a, office)...)
	}
	for _, g := range c.ConnectionsAdd {
		ba.Changes = append(ba.Changes, b.connAdd(a, g))
	}
	for _, cid := range c.ConnectionsRemove {
		ba.Changes = append(ba.Changes, b.connDel(a, cid))
	}
	ba.Status = agentStatus(ba.Changes)
	if !b.dry {
		b.audit(ba)
		if b.s.History != nil && slices.ContainsFunc(ba.Changes, func(x bulkItem) bool { return x.Status == bulkChange }) {
			cause := agenthistory.Cause{Actor: b.user, Source: "POST /agents/bulk"}
			if _, _, err := b.s.History.Record(context.WithoutCancel(b.ctx), b.org, id, cause); err != nil && !errors.Is(err, domain.ErrNotFound) {
				b.s.Log.Warn("agent history: record", "agent", id, "route", "bulk", "err", err)
			}
		}
	}
	return ba
}

func agentStatus(items []bulkItem) string {
	var ch, same, ref int
	for _, it := range items {
		switch it.Status {
		case bulkChange:
			ch++
		case bulkSame:
			same++
		default:
			ref++
		}
	}
	switch {
	case ch > 0 && ref > 0:
		return bulkPartial
	case ch > 0:
		return bulkChange
	case ref > 0:
		return bulkRefused
	}
	return bulkSame
}

// sees: the agent exists for this person (a private department's agent answers like a missing one).
func (b *bulkRun) sees(id string) bool {
	if !b.s.AuthEnabled || b.model == nil {
		return true
	}
	return b.model.CanSeeAgent(b.viewer, id)
}

// audit leaves the one entry of the agent: what was asked and what became of it.
func (b *bulkRun) audit(a bulkAgent) {
	if b.dry || b.s.Rec == nil {
		return
	}
	done, refused := []string{}, []string{}
	for _, it := range a.Changes {
		label := it.Field
		if it.Item != "" {
			label += ":" + it.Item
		}
		switch it.Status {
		case bulkChange:
			done = append(done, label)
		case bulkRefused:
			refused = append(refused, label+"="+it.Reason)
		}
	}
	b.s.Rec.Audit(b.ctx, domain.AuditLog{Actor: b.user, Action: "agent.bulk_changed", Entity: "agent", EntityID: a.ID,
		Details: map[string]any{"status": a.Status, "changed": done, "refused": refused}})
}

func item(field, item, status, reason string) bulkItem {
	return bulkItem{Field: field, Item: item, Status: status, Reason: reason}
}

// errReason turns what a service answered into a stable reason.
func errReason(err error) string {
	switch {
	case errors.Is(err, domain.ErrForbidden):
		return "no_rights"
	case errors.Is(err, domain.ErrNotFound):
		return "not_found"
	case errors.Is(err, domain.ErrConflict):
		return "blocked"
	}
	return "failed"
}

// ---- tone ----

func (b *bulkRun) tone(a domain.Agent, tone string) bulkItem {
	if b.s.OrgConfig == nil {
		return item(bulkTone, "", bulkRefused, "not_available")
	}
	want, _ := catalog.NormalizeTone(tone)
	cur, _ := catalog.NormalizeTone(b.tones[a.ID])
	if cur == want {
		return item(bulkTone, "", bulkSame, "")
	}
	if !b.dry {
		if err := b.s.OrgConfig.SetAgentTone(b.ctx, a.ID, want); err != nil {
			return item(bulkTone, "", bulkRefused, errReason(err))
		}
	}
	return item(bulkTone, "", bulkChange, "")
}

// ---- level ----

func (b *bulkRun) level(a domain.Agent, lead bool, plain string) bulkItem {
	if b.s.Permissions == nil {
		return item(bulkLevel, "", bulkRefused, "not_available")
	}
	v, err := b.s.Permissions.View(b.ctx, a.ID)
	if err != nil {
		return item(bulkLevel, "", bulkRefused, errReason(err))
	}
	if v.Level == plain && v.Factory {
		return item(bulkLevel, "", bulkSame, "")
	}
	if !v.CanEdit {
		return item(bulkLevel, "", bulkRefused, "no_rights")
	}
	for _, o := range v.Options {
		if o.Level != plain || o.Allowed {
			continue
		}
		reason := "blocked"
		if o.Reason == "role_ceiling" {
			reason = "ceiling" // the position or the specialty does not allow so much
		}
		return item(bulkLevel, "", bulkRefused, reason)
	}
	if lead && bulkOrder[application.AutonomyOfLevel(plain)] > bulkOrder[a.Autonomy] {
		return item(bulkLevel, "", bulkRefused, "lead_raise") // a responsible only lowers
	}
	if !b.dry {
		if _, err := b.s.Permissions.ChooseLevel(b.ctx, a.ID, plain); err != nil {
			return item(bulkLevel, "", bulkRefused, errReason(err))
		}
	}
	return item(bulkLevel, "", bulkChange, "")
}

// ---- monthly spend ----

func (b *bulkRun) budget(a domain.Agent, lead bool, usd float64) bulkItem {
	if b.s.Orch == nil || b.s.Orch.Budget() == nil {
		return item(bulkBudget, "", bulkRefused, "not_available")
	}
	cur := b.caps[a.ID]
	if cur == usd {
		return item(bulkBudget, "", bulkSame, "")
	}
	if lead {
		ceiling := b.s.Orch.Budget().AgentCeiling(b.ctx, a.ID)
		switch {
		case usd == 0, cur > 0 && usd > cur, cur == 0 && ceiling > 0 && usd > ceiling:
			return item(bulkBudget, "", bulkRefused, "lead_raise") // a responsible only lowers
		}
	}
	if !b.dry {
		if err := b.s.Orch.Budget().SetCap(b.ctx, domain.ScopeAgent, a.ID, usd); err != nil {
			return item(bulkBudget, "", bulkRefused, errReason(err))
		}
	}
	return item(bulkBudget, "", bulkChange, "")
}

// ---- skills ----

func (b *bulkRun) skills(a domain.Agent, office string) []bulkItem {
	var out []bulkItem
	add, del := dedupeIDs(b.ch.SkillsAdd), dedupeIDs(b.ch.SkillsRemove)
	if b.s.Skills == nil {
		for _, id := range add {
			out = append(out, item(bulkSkillAdd, id, bulkRefused, "not_available"))
		}
		for _, id := range del {
			out = append(out, item(bulkSkillDel, id, bulkRefused, "not_available"))
		}
		return out
	}
	actor := b.s.skillActor(b.r)
	have := map[string]string{} // skill -> how the agent has it
	cur, err := b.s.Skills.AgentSkills(b.ctx, a.ID)
	if err != nil {
		for _, id := range add {
			out = append(out, item(bulkSkillAdd, id, bulkRefused, errReason(err)))
		}
		for _, id := range del {
			out = append(out, item(bulkSkillDel, id, bulkRefused, errReason(err)))
		}
		return out
	}
	for _, sk := range cur {
		have[sk.ID] = sk.Via
	}
	for _, id := range add {
		if _, ok := have[id]; ok {
			out = append(out, item(bulkSkillAdd, id, bulkSame, ""))
			continue
		}
		if err := b.s.Skills.CanAssignTo(b.ctx, actor, office, id); err != nil {
			out = append(out, item(bulkSkillAdd, id, bulkRefused, skillReason(err)))
			continue
		}
		if !b.dry {
			if err := b.s.Skills.Assign(b.ctx, actor, a.ID, id); err != nil {
				out = append(out, item(bulkSkillAdd, id, bulkRefused, skillReason(err)))
				continue
			}
		}
		out = append(out, item(bulkSkillAdd, id, bulkChange, ""))
	}
	for _, id := range del {
		via, ok := have[id]
		switch {
		case !ok:
			out = append(out, item(bulkSkillDel, id, bulkSame, ""))
		case via != skills.ViaAgent:
			out = append(out, item(bulkSkillDel, id, bulkRefused, "inherited")) // it comes from the position or the specialty
		default:
			if !b.dry {
				if err := b.s.Skills.Unassign(b.ctx, actor, a.ID, id); err != nil {
					out = append(out, item(bulkSkillDel, id, bulkRefused, skillReason(err)))
					continue
				}
			}
			out = append(out, item(bulkSkillDel, id, bulkChange, ""))
		}
	}
	return out
}

func skillReason(err error) string {
	switch skills.CodeOf(err) {
	case "other_department":
		return "other_department"
	}
	if errors.Is(err, domain.ErrNotFound) {
		return "unknown_item"
	}
	return errReason(err)
}

func dedupeIDs(in []string) []string {
	var out []string
	for _, id := range in {
		if id = strings.TrimSpace(id); id != "" && !slices.Contains(out, id) {
			out = append(out, id)
		}
	}
	return out
}

// ---- connection grants ----

// conn finds a connection the person sees and may manage with perm (the direction, or the responsible of the
// connection's department); otherwise the reason it is refused.
func (b *bulkRun) conn(field, id string, perm auth.Permission) (connections.Connection, *bulkItem) {
	fail := func(reason string) (connections.Connection, *bulkItem) {
		it := item(field, id, bulkRefused, reason)
		return connections.Connection{}, &it
	}
	if b.s.Conns == nil {
		return fail("not_available")
	}
	c, err := b.s.Conns.Store.GetConnection(b.ctx, b.org, id)
	if err != nil || !b.scOK || !b.sc.sees(c) {
		return fail("unknown_item")
	}
	if !b.s.manages(b.r, b.sc, c, perm) {
		return fail("no_rights")
	}
	return c, nil
}

func (b *bulkRun) connAdd(a domain.Agent, in bulkGrantIn) bulkItem {
	id := strings.TrimSpace(in.ConnectionID)
	c, bad := b.conn(bulkConnAdd, id, auth.PermConnectionsGrant)
	if bad != nil {
		return *bad
	}
	if c.Status == connections.StatusRevoked {
		return item(bulkConnAdd, id, bulkRefused, "unavailable")
	}
	if !b.s.Conns.AgentFits(b.ctx, b.org, c, a.ID) {
		return item(bulkConnAdd, id, bulkRefused, "other_department")
	}
	m, _ := b.s.Conns.Manifest(c.Provider)
	caps := dedupeIDs(in.Capabilities)
	if len(caps) == 0 { // every read-only capability the connection holds
		for _, cp := range c.GrantedCapabilities {
			if !m.Capabilities[cp].SideEffects && !connections.IsForbiddenCapability(cp) {
				caps = append(caps, cp)
			}
		}
		if len(caps) == 0 {
			return item(bulkConnAdd, id, bulkRefused, "no_read_capability")
		}
	}
	for _, cp := range caps {
		if m.Capabilities[cp].SideEffects {
			return item(bulkConnAdd, id, bulkRefused, "write_grant") // writes are granted one by one, with a confirmation
		}
		if !slices.Contains(c.GrantedCapabilities, cp) {
			return item(bulkConnAdd, id, bulkRefused, "scope_missing")
		}
	}
	if g, err := b.s.Conns.Store.GetGrant(b.ctx, b.org, id, a.ID); err == nil && g.Status == connections.GrantActive && sameSet(g.Capabilities, caps) {
		return item(bulkConnAdd, id, bulkSame, "")
	}
	if !b.dry {
		if _, err := b.s.Conns.PutGrant(b.ctx, b.org, id, a.ID, connections.GrantInput{Capabilities: caps}, b.user); err != nil {
			return item(bulkConnAdd, id, bulkRefused, connReason(err))
		}
	}
	return item(bulkConnAdd, id, bulkChange, "")
}

func (b *bulkRun) connDel(a domain.Agent, id string) bulkItem {
	id = strings.TrimSpace(id)
	if _, bad := b.conn(bulkConnDel, id, auth.PermConnectionsRevoke); bad != nil {
		return *bad
	}
	g, err := b.s.Conns.Store.GetGrant(b.ctx, b.org, id, a.ID)
	if err != nil || g.Status == connections.GrantRevoked {
		return item(bulkConnDel, id, bulkSame, "")
	}
	if !b.dry {
		if err := b.s.Conns.RevokeGrant(b.ctx, b.org, id, a.ID, b.user); err != nil {
			return item(bulkConnDel, id, bulkRefused, connReason(err))
		}
	}
	return item(bulkConnDel, id, bulkChange, "")
}

func connReason(err error) string {
	switch {
	case errors.Is(err, connections.ErrOfficeUnknown):
		return "failed"
	case errors.Is(err, connections.ErrNotFound):
		return "unknown_item"
	}
	if strings.Contains(err.Error(), "other") && strings.Contains(err.Error(), "office") {
		return "other_department"
	}
	return errReason(err)
}

func sameSet(a, b []string) bool {
	if len(a) != len(b) {
		return false
	}
	for _, x := range a {
		if !slices.Contains(b, x) {
			return false
		}
	}
	return true
}
