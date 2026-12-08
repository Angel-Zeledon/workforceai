package api

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/agentcatalog"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/tenure"
)

// "Catálogo de agentes de la empresa" (internal/agentcatalog):
//
//	GET  /agent-catalog                  agents:read   the catalog + what the caller may do (proposals of others are hidden)
//	GET  /agent-catalog/{id}             agents:read
//	POST /agents/{id}/catalog-proposal   leader of the agent's office or admin: {"summary"}; the quality gate applies
//	POST /agent-catalog/{id}/approve     owner/admin, never the proposer: {"note"}
//	POST /agent-catalog/{id}/reject      owner/admin: {"note"}
//	POST /agent-catalog/{id}/withdraw    owner/admin or the proposer: takes it out of the catalog
//	POST /agent-catalog/{id}/resubmit    who may propose it: sends it back to review (after a change or a rejection)
//	POST /agent-catalog/{id}/use         the same right as hiring: agents:write, or leading the target office when the direction delegated hiring: {"office_id","name"}
//
// Using an entry hires a new agent of the same role in the target office through the normal hiring path (plan and
// office limits included). Nothing of the source agent travels: no memory, files or conversations.

func (s *server) mountAgentCatalog(r chi.Router) {
	if s.AgentCatalog == nil {
		return
	}
	read := s.can(auth.PermAgentsRead)
	r.With(read).Get("/agent-catalog", s.catalogList)
	r.With(read).Get("/agent-catalog/{id}", s.catalogGet)
	r.With(read, s.workAgent).Post("/agents/{id}/catalog-proposal", s.catalogPropose)
	r.With(read).Post("/agent-catalog/{id}/approve", s.catalogDecide)
	r.With(read).Post("/agent-catalog/{id}/reject", s.catalogDecide)
	r.With(read).Post("/agent-catalog/{id}/withdraw", s.catalogWithdraw)
	r.With(read).Post("/agent-catalog/{id}/resubmit", s.catalogResubmit)
	r.With(read).Post("/agent-catalog/{id}/use", s.catalogUse)
}

func (s *server) catalogFail(w http.ResponseWriter, err error) {
	code := agentcatalog.CodeOf(err)
	if code == "" {
		s.fail(w, err)
		return
	}
	status := http.StatusConflict
	switch {
	case isKind(err, domain.ErrForbidden):
		status = http.StatusForbidden
	case isKind(err, domain.ErrNotFound):
		status = http.StatusNotFound
	}
	writeJSON(w, status, map[string]string{"code": code, "error": err.Error()})
}

func isKind(err, kind error) bool { return errors.Is(err, kind) }

type catalogUse struct {
	OfficeID   string `json:"office_id"`
	OfficeName string `json:"office_name"`
	AgentID    string `json:"agent_id"`
	At         string `json:"at"`
}

type catalogItem struct {
	agentcatalog.View
	OfficeName     string       `json:"office_name"`
	Owners         []personRef  `json:"owners"` // who leads the department it comes from
	ProposedByName string       `json:"proposed_by_name"`
	DecidedByName  string       `json:"decided_by_name"`
	UsedBy         []catalogUse `json:"used_by"`
	// What the caller may do with this entry.
	CanReview   bool `json:"can_review"`   // admin and not the proposer, while it waits
	CanWithdraw bool `json:"can_withdraw"` // admin or whoever proposed it
	CanResubmit bool `json:"can_resubmit"`
	CanUse      bool `json:"can_use"`
}

type catalogOffice struct {
	ID   string `json:"id"`
	Name string `json:"name"`
}

type catalogAgent struct {
	AgentID    string `json:"agent_id"`
	Name       string `json:"name"`
	Title      string `json:"title"`
	OfficeID   string `json:"office_id"`
	OfficeName string `json:"office_name"`
	Listed     bool   `json:"listed"` // already proposed or published
}

func (s *server) catalogViewer(r *http.Request) (offices.Viewer, string) {
	v := s.viewer(r)
	return v, s.actor(r)
}

func (s *server) catalogModel(r *http.Request) *offices.Model {
	if s.Offices == nil {
		return nil
	}
	m, err := s.Offices.Fresh(r.Context(), s.org(r))
	if err != nil {
		return nil
	}
	return m
}

// catalogOfficeOf is the office an agent belongs to ("" General when the offices service is off).
func catalogOfficeOf(m *offices.Model, agentID string) string {
	if m == nil {
		return offices.GeneralID
	}
	return m.Agent(agentID).OfficeID
}

func catalogOfficeName(m *offices.Model, id string) string {
	if m != nil {
		if o, ok := m.Office(id); ok {
			return o.Name
		}
	}
	if id == offices.GeneralID || id == "" {
		return "General"
	}
	return id
}

// canProposeAgent: admins, and whoever leads the office of the agent (General is led by admins only).
func (s *server) canProposeAgent(v offices.Viewer, m *offices.Model, agentID string) bool {
	if v.Admin {
		return true
	}
	return m != nil && m.CanManage(v, catalogOfficeOf(m, agentID))
}

// hireOffices are the departments the caller may hire into: where mayHire lets them (agents:write, or leading it when
// the direction delegated hiring) and they manage it.
func (s *server) hireOffices(r *http.Request, m *offices.Model, v offices.Viewer) []catalogOffice {
	out := []catalogOffice{}
	if m == nil {
		return out
	}
	for _, o := range m.Offices() {
		if visibleOffice(m, v, o) && m.CanManage(v, o.ID) && s.mayHire(r, hireBody{OfficeID: o.ID}) {
			out = append(out, catalogOffice{ID: o.ID, Name: o.Name})
		}
	}
	return out
}

func (s *server) catalogEnrich(r *http.Request, m *offices.Model, v offices.Viewer, actor string, e agentcatalog.View) catalogItem {
	person := func(id string) string {
		if m != nil {
			if p, ok := m.Person(id); ok {
				return p.Name
			}
		}
		return ""
	}
	it := catalogItem{View: e, OfficeName: catalogOfficeName(m, e.OfficeID), Owners: []personRef{}, UsedBy: []catalogUse{},
		ProposedByName: person(e.ProposedBy), DecidedByName: person(e.DecidedBy)}
	if m != nil {
		if o, ok := m.Office(e.OfficeID); ok {
			it.Owners = s.people(m, o.Leads)
		}
	}
	for _, u := range e.Uses {
		it.UsedBy = append(it.UsedBy, catalogUse{OfficeID: u.OfficeID, OfficeName: catalogOfficeName(m, u.OfficeID), AgentID: u.AgentID, At: u.At.UTC().Format("2006-01-02T15:04:05Z")})
	}
	it.CanReview = v.Admin && e.Status == agentcatalog.StatusPending && e.ProposedBy != actor
	it.CanWithdraw = (v.Admin || e.ProposedBy == actor) && (e.Status == agentcatalog.StatusPublished || e.Status == agentcatalog.StatusInReview || e.Status == agentcatalog.StatusPending)
	it.CanResubmit = s.canProposeAgent(v, m, e.SourceAgentID) && (e.Status == agentcatalog.StatusInReview || e.Status == agentcatalog.StatusRejected || e.Status == agentcatalog.StatusWithdrawn)
	it.CanUse = e.Status == agentcatalog.StatusPublished && len(s.hireOffices(r, m, v)) > 0
	return it
}

// catalogVisible: everybody sees what is published (or in review); the rest only the direction and its proposer.
func catalogVisible(v offices.Viewer, actor string, e agentcatalog.View) bool {
	if e.Status == agentcatalog.StatusPublished || e.Status == agentcatalog.StatusInReview {
		return true
	}
	return v.Admin || e.ProposedBy == actor
}

func (s *server) catalogList(w http.ResponseWriter, r *http.Request) {
	all, err := s.AgentCatalog.List(r.Context())
	if err != nil {
		s.catalogFail(w, err)
		return
	}
	m := s.catalogModel(r)
	v, actor := s.catalogViewer(r)
	items := []catalogItem{}
	listed := map[string]bool{}
	for _, e := range all {
		if e.Status == agentcatalog.StatusPending || e.Status == agentcatalog.StatusPublished {
			listed[e.SourceAgentID] = true
		}
		if catalogVisible(v, actor, e) {
			items = append(items, s.catalogEnrich(r, m, v, actor, e))
		}
	}
	offs, agents := s.hireOffices(r, m, v), []catalogAgent{}
	if m != nil {
		for _, a := range m.Agents() {
			if m.Rights(v, a.ID).See && s.canProposeAgent(v, m, a.ID) {
				oid := catalogOfficeOf(m, a.ID)
				agents = append(agents, catalogAgent{AgentID: a.ID, Name: a.Name, Title: a.Title, OfficeID: oid, OfficeName: catalogOfficeName(m, oid), Listed: listed[a.ID]})
			}
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"items": items, "can_review": v.Admin, "offices": offs, "proposable": agents,
		"min_cases": 3})
}

func (s *server) catalogGet(w http.ResponseWriter, r *http.Request) {
	e, err := s.AgentCatalog.Get(r.Context(), chi.URLParam(r, "id"))
	v, actor := s.catalogViewer(r)
	if err == nil && !catalogVisible(v, actor, e) {
		err = domain.ErrNotFound
	}
	if err != nil {
		s.catalogFail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, s.catalogEnrich(r, s.catalogModel(r), v, actor, e))
}

type catalogBody struct {
	Summary  string `json:"summary"`
	Note     string `json:"note"`
	OfficeID string `json:"office_id"`
	Name     string `json:"name"`
}

func (s *server) catalogPropose(w http.ResponseWriter, r *http.Request) {
	var in catalogBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	id := chi.URLParam(r, "id")
	m := s.catalogModel(r)
	v, actor := s.catalogViewer(r)
	if !s.canProposeAgent(v, m, id) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the direction or the person who leads the agent's department can propose it")
		return
	}
	e, err := s.AgentCatalog.Propose(r.Context(), actor, id, catalogOfficeOf(m, id), in.Summary)
	if err != nil {
		s.catalogFail(w, err)
		return
	}
	v2, _ := s.AgentCatalog.Get(r.Context(), e.ID)
	writeJSON(w, http.StatusCreated, s.catalogEnrich(r, m, v, actor, v2))
}

func (s *server) catalogDecide(w http.ResponseWriter, r *http.Request) {
	var in catalogBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	v, actor := s.catalogViewer(r)
	if !v.Admin {
		codeErr(w, http.StatusForbidden, "forbidden", "only the direction approves or rejects what goes into the catalog")
		return
	}
	id := chi.URLParam(r, "id")
	var err error
	if strings.HasSuffix(r.URL.Path, "/approve") {
		_, err = s.AgentCatalog.Approve(r.Context(), actor, id, in.Note)
	} else {
		_, err = s.AgentCatalog.Reject(r.Context(), actor, id, in.Note)
	}
	s.catalogRespond(w, r, id, err, http.StatusOK)
}

func (s *server) catalogWithdraw(w http.ResponseWriter, r *http.Request) {
	var in catalogBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	v, actor := s.catalogViewer(r)
	id := chi.URLParam(r, "id")
	cur, err := s.AgentCatalog.Get(r.Context(), id)
	if err == nil && !(v.Admin || cur.ProposedBy == actor) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the direction or who proposed it can take it out of the catalog")
		return
	}
	if err == nil {
		_, err = s.AgentCatalog.Withdraw(r.Context(), actor, id, in.Note)
	}
	s.catalogRespond(w, r, id, err, http.StatusOK)
}

func (s *server) catalogResubmit(w http.ResponseWriter, r *http.Request) {
	var in catalogBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	v, actor := s.catalogViewer(r)
	id := chi.URLParam(r, "id")
	cur, err := s.AgentCatalog.Get(r.Context(), id)
	if err == nil && !s.canProposeAgent(v, s.catalogModel(r), cur.SourceAgentID) {
		codeErr(w, http.StatusForbidden, "forbidden", "only the direction or the person who leads the agent's department can send it again")
		return
	}
	if err == nil {
		_, err = s.AgentCatalog.Resubmit(r.Context(), actor, id, in.Summary)
	}
	s.catalogRespond(w, r, id, err, http.StatusOK)
}

func (s *server) catalogRespond(w http.ResponseWriter, r *http.Request, id string, err error, status int) {
	if err != nil {
		s.catalogFail(w, err)
		return
	}
	e, err := s.AgentCatalog.Get(r.Context(), id)
	if err != nil {
		s.catalogFail(w, err)
		return
	}
	v, actor := s.catalogViewer(r)
	writeJSON(w, status, s.catalogEnrich(r, s.catalogModel(r), v, actor, e))
}

// catalogUse hires a new agent of the entry's role in the department asked for. It is the normal hiring path: the
// caller must lead the department (or be an admin) and the plan and office limits apply.
func (s *server) catalogUse(w http.ResponseWriter, r *http.Request) {
	var in catalogBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	e, err := s.AgentCatalog.CheckUsable(r.Context(), chi.URLParam(r, "id"))
	if err != nil {
		s.catalogFail(w, err)
		return
	}
	office := strings.TrimSpace(in.OfficeID)
	if office == "" {
		s.fail(w, fmt.Errorf("%w: office_id is required", domain.ErrInvalid))
		return
	}
	if !s.mayHire(r, hireBody{OfficeID: office}) {
		codeErr(w, http.StatusForbidden, "forbidden", "only an administrator, or the leader of that department when hiring was delegated, can use it")
		return
	}
	total := s.hiredTotal(r) // the helpers whose time is over do not count
	if room, reason := s.agentRoom(r, total); room <= 0 {
		if reason == "plan_limit" {
			s.fail(w, &domain.PlanLimitError{Kind: "agents", Limit: total, Plan: s.planLimits(r.Context(), s.org(r)).ID})
		} else {
			s.fail(w, fmt.Errorf("%w: the office is full (%d agents)", domain.ErrConflict, maxAgentsPerOrg))
		}
		return
	}
	body := hireBody{HireInput: application.HireInput{TemplateID: e.SourceRole, Name: strings.TrimSpace(in.Name)}, OfficeID: office}
	// It is a COPY: a new agent of the same specialty with its starting configuration, without the memory, files or
	// conversations of the original, and without following its later changes. It remembers where it came from; if that
	// cannot be written the hire is undone (nothing is left half done).
	if s.Tenure != nil {
		from := tenure.Origin{CatalogID: e.ID, SourceAgentID: e.SourceAgentID, SourceName: e.Name, SourceOfficeID: e.OfficeID,
			SourceOfficeName: catalogOfficeName(s.catalogModel(r), e.OfficeID)}
		body.last = func(ctx context.Context, ag domain.Agent) error {
			from.AgentID = ag.ID
			return s.Tenure.RecordOrigin(ctx, s.actor(r), from)
		}
	}
	a, ok := s.hireWithOffice(w, r, body)
	if !ok {
		return
	}
	if err := s.AgentCatalog.RecordUse(r.Context(), s.actor(r), e.ID, office, a.ID); err != nil {
		s.Log.Warn("agent catalog: the use was not recorded", "err", err)
	}
	writeJSON(w, http.StatusCreated, map[string]any{"agent": a, "catalog_id": e.ID, "office_id": office})
}
