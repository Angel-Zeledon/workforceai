package memory

import (
	"context"
	"errors"
	"time"
)

// What happens with the notes an agent wrote when it is retired («dar de baja», P8). The documents that came from its
// finished work (task outputs, reports) are the department's knowledge and stay where they are; the notes are the
// agent's own memory: they can be handed to another agent or removed.

// AgentNoteStore is implemented by the document stores that can move or remove the notes of one agent.
type AgentNoteStore interface {
	// ReassignAgentNotes gives the (not removed) notes of `from` to `to` and returns how many moved.
	ReassignAgentNotes(ctx context.Context, org, from, to string) (int, error)
	// SuppressAgentNotes removes (suppresses) the notes of the agent and returns how many were removed.
	SuppressAgentNotes(ctx context.Context, org, agentID, by string, at time.Time) (int, error)
}

var errNoNoteStore = errors.New("memory: the document store cannot move or remove notes")

// HandOverNotes gives the notes of `from` to the agent `to` (audited).
func (s *Service) HandOverNotes(ctx context.Context, org, from, to, actor string) (int, error) {
	ns, ok := s.cfg.Docs.(AgentNoteStore)
	if !ok {
		return 0, errNoNoteStore
	}
	n, err := ns.ReassignAgentNotes(ctx, org, from, to)
	if err == nil && s.cfg.Audit != nil {
		s.cfg.Audit(ctx, org, actor, "memory.handed_over", from, map[string]any{"from": from, "to": to, "notes": n})
	}
	return n, err
}

// ForgetNotes removes the notes of an agent (audited). The caller must have checked that no legal hold covers them.
func (s *Service) ForgetNotes(ctx context.Context, org, agentID, actor string) (int, error) {
	ns, ok := s.cfg.Docs.(AgentNoteStore)
	if !ok {
		return 0, errNoNoteStore
	}
	n, err := ns.SuppressAgentNotes(ctx, org, agentID, actor, s.cfg.Now().UTC())
	if err == nil && s.cfg.Audit != nil {
		s.cfg.Audit(ctx, org, actor, "memory.notes_deleted", agentID, map[string]any{"agent_id": agentID, "notes": n})
	}
	return n, err
}
