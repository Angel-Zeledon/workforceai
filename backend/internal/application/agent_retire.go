package application

import (
	"context"
	"fmt"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Retiring an agent («dar de baja», P8). A retired agent stops working and disappears: the stores leave it out of
// ListAgents and GetAgent (so the office, the 3D scene, the chats, the pickers, the router and the plan's agent count
// never see it) and never overwrite its state. Only the retirement code reads it back, through AgentRetirer.

// What happens with the memory and the pending work of a retired agent.
const (
	RetireMemoryArchive  = "archive"  // kept as it is, comes back when the agent is rehired
	RetireMemoryHandover = "handover" // its notes pass to another agent of the department
	RetireMemoryDelete   = "delete"   // its notes are removed (unless a legal hold covers them)
	RetireTasksCancel    = "cancel"
	RetireTasksReassign  = "reassign"
)

// Retirement is the record of a retirement: who, when and what was decided.
type Retirement struct {
	AgentID   string    `json:"agent_id"`
	RetiredBy string    `json:"retired_by"`
	RetiredAt time.Time `json:"retired_at"`
	Reason    string    `json:"reason"`
	Memory    string    `json:"memory"`    // archive | handover | delete
	MemoryTo  string    `json:"memory_to"` // the agent that received the notes (handover)
	// MemorySkipped: deletion was asked for but a legal hold covered the memory, so it was archived instead.
	MemorySkipped  bool   `json:"memory_skipped"`
	Tasks          string `json:"tasks"`    // cancel | reassign
	TasksTo        string `json:"tasks_to"` // the agent that received the pending tasks (reassign)
	TasksCancelled int    `json:"tasks_cancelled"`
	TasksMoved     int    `json:"tasks_moved"`
	// PositionID is the position the agent held (freed on retirement; the rehire tries to give it back).
	PositionID string `json:"position_id"`
	OfficeID   string `json:"office_id"`
}

// RetiredAgent is a retired agent with its record.
type RetiredAgent struct {
	Agent      domain.Agent
	Retirement Retirement
}

// AgentRetirer is implemented by the memory and the Postgres stores.
type AgentRetirer interface {
	// RetireAgent marks the agent retired (state) and stores the record. Not found when it does not exist (or is
	// already retired).
	RetireAgent(ctx context.Context, orgID string, r Retirement) error
	// ReinstateAgent brings a retired agent back (idle) and drops its record.
	ReinstateAgent(ctx context.Context, orgID, agentID string) error
	ListRetiredAgents(ctx context.Context, orgID string) ([]RetiredAgent, error)
	GetRetiredAgent(ctx context.Context, orgID, agentID string) (RetiredAgent, error)
}

// RetireTasks settles the open work of an agent that is being retired: every task it still has is cancelled, or the
// pending ones move to `to` (a task that is already running cannot move, so it is cancelled). Returns how many were
// cancelled and how many moved. Human-only; the caller (the lifecycle API) audits the whole retirement.
func (o *Orchestrator) RetireTasks(ctx context.Context, agentID, mode, to string) (cancelled, moved int, err error) {
	org := o.org(ctx)
	actor := ActorFrom(ctx, "user")
	if isAgentPrincipal(actor, "") {
		return 0, 0, fmt.Errorf("%w: only people retire an agent", domain.ErrForbidden)
	}
	if mode == RetireTasksReassign {
		if a, e := o.store.GetAgent(ctx, org, to); e != nil || a.ID == agentID {
			return 0, 0, fmt.Errorf("%w: the agent that takes the work is unknown", domain.ErrInvalid)
		}
	}
	tasks, err := o.store.ListTasks(ctx, org, agentID, "")
	if err != nil {
		return 0, 0, err
	}
	for _, t := range tasks {
		if !openTaskStatus(t.Status) {
			continue
		}
		if mode == RetireTasksReassign && t.Status == domain.TaskPending {
			if _, e := o.Reassign(ctx, t.ID, to); e == nil {
				moved++
				continue
			}
		}
		o.dropHold(ctx, org, t.ID)
		o.cancelTask(ctx, t, actor, "agent_retired", "el agente fue dado de baja", "the agent was retired")
		cancelled++
	}
	return cancelled, moved, nil
}
