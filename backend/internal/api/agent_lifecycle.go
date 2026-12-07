package api

import (
	"context"
	"fmt"
	"net/http"
	"sort"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/policy"
)

// Retiring and rehiring an agent («dar de baja» / «recontratar», P8). The direction, and the leader of the agent's
// office for the agents of their department, retire an agent deciding three things: its memory (archive / hand to
// another agent of the department / delete), its files (they always stay in the department: nothing to decide) and
// its pending work (cancel / reassign). A retired agent stops working, leaves the office, the chats and the pickers,
// frees its position and no longer counts toward the plan; «Dados de baja» lists it and «Recontratar» brings it back
// with its configuration and, if it was archived, its memory.
//
//	GET  /agents/retired                 the retired agents the viewer manages
//	GET  /agents/{id}/retire-preview     what the dialog needs: open tasks, who can take the memory and the work
//	POST /agents/{id}/retire             {note, memory:{choice,to}, tasks:{choice,to}}
//	POST /agents/{id}/rehire
func (s *server) mountAgentLifecycle(r chi.Router) {
	if s.Offices == nil {
		return
	}
	if _, ok := s.Store.(application.AgentRetirer); !ok {
		return
	}
	read := s.can(auth.PermAgentsRead)
	r.With(read).Get("/agents/retired", s.listRetiredAgents)
	r.With(read).Get("/agents/{id}/retire-preview", s.retirePreview)
	r.With(read).Post("/agents/{id}/retire", s.retireAgent)
	r.With(read).Post("/agents/{id}/rehire", s.rehireAgent)
}

func (s *server) retirer() application.AgentRetirer {
	rt, _ := s.Store.(application.AgentRetirer)
	return rt
}

// memoryDeletionBlocked says whether a legal hold covers the memory of the agent, so deleting it must be skipped (the
// memory is archived instead and the answer says so).
//
// TODO(legalhold): the legal-hold package is not in main yet. When it lands, ask it here whether a hold covers the
// agent (or its department) and return true; this is the only place that has to change.
func (s *server) memoryDeletionBlocked(_ context.Context, _, _ string) (bool, error) {
	return false, nil
}

// retireTarget is "who may do this to this agent" for the three routes: the agent's office, 404 for whoever may not
// even see it and 403 for whoever sees it but does not manage its office.
func (s *server) retireTarget(r *http.Request, id string) (*offices.Model, offices.Viewer, string, error) {
	v := s.viewer(r)
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		return nil, v, "", err
	}
	if s.AuthEnabled && !m.Rights(v, id).See {
		return nil, v, "", fmt.Errorf("%w: agent %s", domain.ErrNotFound, id)
	}
	office := m.Agent(id).OfficeID
	if !m.CanManage(v, office) {
		return nil, v, "", fmt.Errorf("%w: only the direction or the leader of the agent's department retires or rehires it", domain.ErrForbidden)
	}
	return m, v, office, nil
}

type retireChoice struct {
	Choice string `json:"choice"`
	To     string `json:"to"`
}

type retireBody struct {
	Note   string       `json:"note"`
	Memory retireChoice `json:"memory"`
	Tasks  retireChoice `json:"tasks"`
}

type retireCandidate struct {
	ID    string `json:"id"`
	Name  string `json:"name"`
	Title string `json:"title"`
}

// candidates are the other active agents of the same department.
func (s *server) retireCandidates(ctx context.Context, m *offices.Model, id, office string) ([]retireCandidate, error) {
	all, err := s.Store.ListAgents(ctx, s.orgOf(ctx))
	if err != nil {
		return nil, err
	}
	out := []retireCandidate{}
	for _, a := range all {
		if a.ID != id && m.Agent(a.ID).OfficeID == office {
			out = append(out, retireCandidate{ID: a.ID, Name: a.Name, Title: a.Title})
		}
	}
	return out, nil
}

func (s *server) orgOf(ctx context.Context) string { return application.OrgFrom(ctx, s.Cfg.OrgID) }

func (s *server) retirePreview(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	m, _, office, err := s.retireTarget(r, id)
	if err != nil {
		s.fail(w, err)
		return
	}
	a, err := s.Store.GetAgent(r.Context(), s.org(r), id)
	if err != nil {
		s.fail(w, err)
		return
	}
	cands, err := s.retireCandidates(r.Context(), m, id, office)
	if err != nil {
		s.fail(w, err)
		return
	}
	open := 0
	if ts, err := s.Store.ListTasks(r.Context(), s.org(r), id, ""); err == nil {
		for _, t := range ts {
			switch t.Status {
			case domain.TaskPending, domain.TaskRunning, domain.TaskAwaitingApproval, domain.TaskNeedsInput:
				open++
			}
		}
	}
	position := ""
	if s.Positions != nil {
		if p, ok, err := s.Positions.PositionOf(r.Context(), s.org(r), id); err == nil && ok {
			position = p.Name
		}
	}
	officeName := ""
	if o, ok := m.Office(office); ok {
		officeName = o.Name
	}
	writeJSON(w, 200, map[string]any{"agent_id": id, "name": a.Name, "office_id": office, "office_name": officeName,
		"open_tasks": open, "candidates": cands, "position": position})
}

func (s *server) retireAgent(w http.ResponseWriter, r *http.Request) {
	id, org := chi.URLParam(r, "id"), s.org(r)
	var in retireBody
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	m, _, office, err := s.retireTarget(r, id)
	if err != nil {
		s.fail(w, err)
		return
	}
	ctx := r.Context()
	agent, err := s.Store.GetAgent(ctx, org, id) // a retired or unknown agent: not found
	if err != nil {
		s.fail(w, err)
		return
	}
	if s.Orch == nil {
		s.fail(w, fmt.Errorf("%w: the work cannot be settled right now", domain.ErrConflict))
		return
	}
	// the three decisions
	if in.Memory.Choice == "" {
		in.Memory.Choice = application.RetireMemoryArchive
	}
	if in.Tasks.Choice == "" {
		in.Tasks.Choice = application.RetireTasksCancel
	}
	switch in.Memory.Choice {
	case application.RetireMemoryArchive, application.RetireMemoryDelete:
		in.Memory.To = ""
	case application.RetireMemoryHandover:
	default:
		s.fail(w, fmt.Errorf("%w: memory must be archive, handover or delete", domain.ErrInvalid))
		return
	}
	switch in.Tasks.Choice {
	case application.RetireTasksCancel:
		in.Tasks.To = ""
	case application.RetireTasksReassign:
	default:
		s.fail(w, fmt.Errorf("%w: tasks must be cancel or reassign", domain.ErrInvalid))
		return
	}
	cands, err := s.retireCandidates(ctx, m, id, office)
	if err != nil {
		s.fail(w, err)
		return
	}
	takes := func(to string) bool {
		for _, c := range cands {
			if c.ID == to {
				return true
			}
		}
		return false
	}
	if in.Memory.Choice == application.RetireMemoryHandover && !takes(in.Memory.To) {
		s.fail(w, fmt.Errorf("%w: the memory passes to another agent of the same department", domain.ErrInvalid))
		return
	}
	if in.Tasks.Choice == application.RetireTasksReassign && !takes(in.Tasks.To) {
		s.fail(w, fmt.Errorf("%w: the pending work passes to another agent of the same department", domain.ErrInvalid))
		return
	}

	actor := s.actor(r)
	rec := application.Retirement{AgentID: id, RetiredBy: actor, RetiredAt: time.Now().UTC(), Reason: strings.TrimSpace(in.Note),
		Memory: in.Memory.Choice, MemoryTo: in.Memory.To, Tasks: in.Tasks.Choice, TasksTo: in.Tasks.To, OfficeID: office}

	// its memory
	notes := 0
	switch in.Memory.Choice {
	case application.RetireMemoryHandover:
		if s.Memory != nil {
			if notes, err = s.Memory.HandOverNotes(ctx, org, id, in.Memory.To, actor); err != nil {
				s.fail(w, err)
				return
			}
		}
	case application.RetireMemoryDelete:
		blocked, err := s.memoryDeletionBlocked(ctx, org, id)
		if err != nil {
			s.fail(w, err)
			return
		}
		if blocked { // a legal hold covers it: nothing is deleted, the memory is archived
			rec.Memory, rec.MemorySkipped = application.RetireMemoryArchive, true
		} else if s.Memory != nil {
			if notes, err = s.Memory.ForgetNotes(ctx, org, id, actor); err != nil {
				s.fail(w, err)
				return
			}
		}
	}

	// its position place is freed (before the agent disappears: the positions service looks it up)
	if s.Positions != nil {
		if p, ok, err := s.Positions.PositionOf(ctx, org, id); err == nil && ok {
			rec.PositionID = p.ID
			if err := s.Positions.Unassign(ctx, s.positionActor(r), id); err != nil {
				s.positionFail(w, err)
				return
			}
		}
	}

	// its pending work
	c, mv, err := s.Orch.RetireTasks(ctx, id, in.Tasks.Choice, in.Tasks.To)
	if err != nil {
		s.fail(w, err)
		return
	}
	rec.TasksCancelled, rec.TasksMoved = c, mv

	if err := s.retirer().RetireAgent(ctx, org, rec); err != nil {
		s.fail(w, err)
		return
	}
	// anything that slipped in between is settled the same way now that nothing new can arrive
	if c2, m2, err := s.Orch.RetireTasks(ctx, id, in.Tasks.Choice, in.Tasks.To); err == nil && c2+m2 > 0 {
		rec.TasksCancelled += c2
		rec.TasksMoved += m2
	}
	s.Offices.Invalidate(org)
	if s.Rec != nil {
		s.Rec.Audit(ctx, domain.AuditLog{Actor: actor, Action: "agent.retired", Entity: "agent", EntityID: id,
			Details: map[string]any{"name": agent.Name, "office": office, "reason": rec.Reason, "memory": rec.Memory, "memory_to": rec.MemoryTo,
				"memory_skipped": rec.MemorySkipped, "notes": notes, "tasks": rec.Tasks, "tasks_to": rec.TasksTo,
				"tasks_cancelled": rec.TasksCancelled, "tasks_moved": rec.TasksMoved, "position": rec.PositionID}})
	}
	writeJSON(w, 200, s.retiredView(ctx, m, application.RetiredAgent{Agent: agent, Retirement: rec}, true))
}

type retiredView struct {
	ID             string    `json:"id"`
	Name           string    `json:"name"`
	Role           string    `json:"role"`
	Title          string    `json:"title"`
	OfficeID       string    `json:"office_id"`
	OfficeName     string    `json:"office_name"`
	RetiredAt      time.Time `json:"retired_at"`
	RetiredByName  string    `json:"retired_by_name"`
	Note           string    `json:"note"`
	Memory         string    `json:"memory"`
	MemoryToName   string    `json:"memory_to_name"`
	MemorySkipped  bool      `json:"memory_skipped"`
	Tasks          string    `json:"tasks"`
	TasksCancelled int       `json:"tasks_cancelled"`
	TasksMoved     int       `json:"tasks_moved"`
	CanRehire      bool      `json:"can_rehire"`
}

func (s *server) retiredView(ctx context.Context, m *offices.Model, x application.RetiredAgent, can bool) retiredView {
	office := x.Retirement.OfficeID
	if office == "" {
		office = m.Agent(x.Agent.ID).OfficeID
	}
	v := retiredView{ID: x.Agent.ID, Name: x.Agent.Name, Role: x.Agent.Role, Title: x.Agent.Title, OfficeID: office,
		RetiredAt: x.Retirement.RetiredAt, Note: x.Retirement.Reason, Memory: x.Retirement.Memory, MemorySkipped: x.Retirement.MemorySkipped,
		Tasks: x.Retirement.Tasks, TasksCancelled: x.Retirement.TasksCancelled, TasksMoved: x.Retirement.TasksMoved, CanRehire: can}
	if o, ok := m.Office(office); ok {
		v.OfficeName = o.Name
	}
	if p, ok := m.Person(x.Retirement.RetiredBy); ok {
		v.RetiredByName = p.Name
	}
	if x.Retirement.MemoryTo != "" {
		if a, err := s.Store.GetAgent(ctx, s.orgOf(ctx), x.Retirement.MemoryTo); err == nil {
			v.MemoryToName = a.Name
		}
	}
	return v
}

func (s *server) listRetiredAgents(w http.ResponseWriter, r *http.Request) {
	v := s.viewer(r)
	m, err := s.Offices.Model(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	rows, err := s.retirer().ListRetiredAgents(r.Context(), s.org(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	out := []retiredView{}
	for _, x := range rows {
		office := x.Retirement.OfficeID
		if office == "" {
			office = m.Agent(x.Agent.ID).OfficeID
		}
		if !m.CanManage(v, office) {
			continue // a private department's retired agents are not even listed to outsiders
		}
		out = append(out, s.retiredView(r.Context(), m, x, true))
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].RetiredAt.After(out[j].RetiredAt) })
	writeJSON(w, 200, map[string]any{"agents": out})
}

func (s *server) rehireAgent(w http.ResponseWriter, r *http.Request) {
	id, org := chi.URLParam(r, "id"), s.org(r)
	ctx, v := r.Context(), s.viewer(r)
	x, err := s.retirer().GetRetiredAgent(ctx, org, id)
	if err != nil {
		s.fail(w, err)
		return
	}
	// a retired agent is no longer in the model: its department is the one recorded when it was retired
	m, err := s.Offices.Model(ctx, org)
	if err != nil {
		s.fail(w, err)
		return
	}
	office := x.Retirement.OfficeID
	if office == "" {
		office = m.Agent(id).OfficeID
	}
	if !m.CanManage(v, office) {
		if s.AuthEnabled && !m.CanEnter(v, office) {
			s.fail(w, fmt.Errorf("%w: agent %s", domain.ErrNotFound, id)) // a private department: not even found
			return
		}
		s.fail(w, fmt.Errorf("%w: only the direction or the leader of the agent's department retires or rehires it", domain.ErrForbidden))
		return
	}
	// it counts toward the plan again
	if all, err := s.Store.ListAgents(ctx, org); err == nil {
		if t := s.planLimits(ctx, org); policy.AtLimit(len(all), t.MaxAgents) {
			s.fail(w, &domain.PlanLimitError{Kind: policy.LimitAgents, Limit: t.MaxAgents, Plan: t.ID})
			return
		}
	}
	if err := s.retirer().ReinstateAgent(ctx, org, id); err != nil {
		s.fail(w, err)
		return
	}
	s.Offices.Invalidate(org) // the office model sees the agent again
	// its position again, when it still exists and the department still allows it
	positionBack := false
	if s.Positions != nil && x.Retirement.PositionID != "" {
		positionBack = s.Positions.Assign(ctx, s.positionActor(r), id, x.Retirement.PositionID) == nil
	}
	if s.Rec != nil {
		s.Rec.Audit(ctx, domain.AuditLog{Actor: s.actor(r), Action: "agent.rehired", Entity: "agent", EntityID: id,
			Details: map[string]any{"name": x.Agent.Name, "office": office, "memory": x.Retirement.Memory, "position_back": positionBack}})
	}
	a, err := s.Store.GetAgent(ctx, org, id)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"agent": a, "memory_kept": x.Retirement.Memory == application.RetireMemoryArchive, "position_back": positionBack})
}

// errAgentRetired is the answer to chatting with, or giving work to, an agent that was retired.
var errAgentRetired = fmt.Errorf("%w: this agent was retired; rehire it from «Dados de baja» first", domain.ErrConflict)

// agentRetired says whether the agent was retired (it is then no longer listed by the stores).
func (s *server) agentRetired(ctx context.Context, id string) bool {
	rt := s.retirer()
	if rt == nil || id == "" {
		return false
	}
	_, err := rt.GetRetiredAgent(ctx, s.orgOf(ctx), id)
	return err == nil
}
