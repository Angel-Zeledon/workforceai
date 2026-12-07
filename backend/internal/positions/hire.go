package positions

import (
	"context"
	"errors"

	"aiworkforce/backend/internal/domain"
)

// Check validates, before anything is created, a position for an agent about to be hired in officeID: the actor
// manages that department's positions, the position belongs to it and it has a free place. It returns the position
// (its skills are what the hire suggests, its suggested specialty what the hire starts from). The place is checked
// again, under the lock, when the agent is seated (AssignNew): two hires racing for the last place cannot both win.
func (s *Service) Check(ctx context.Context, a Actor, officeID, positionID string) (Position, error) {
	p, err := s.Peek(ctx, a, officeID, positionID)
	if err != nil || p.Capacity <= 0 {
		return p, err
	}
	org := s.org(ctx)
	m, err := s.model(ctx, org)
	if err != nil {
		return Position{}, err
	}
	all, _, err := s.positionsOf(ctx, org, m, officeID)
	if err != nil {
		return Position{}, err
	}
	if cur := find(all, p.ID); cur.ID != "" {
		p.Occupants = cur.Occupants
		if full(cur, "") {
			return Position{}, fullErr(cur)
		}
	}
	return p, nil
}

// Peek is Check without the free place: the position as a hire would start from it (suggestions, the wizard's
// preview). Same permission rules.
func (s *Service) Peek(ctx context.Context, a Actor, officeID, positionID string) (Position, error) {
	org := s.org(ctx)
	if _, _, err := s.manage(ctx, org, a, officeID); err != nil {
		return Position{}, err
	}
	p, err := s.cfg.Store.GetPosition(ctx, org, positionID)
	if errors.Is(err, domain.ErrNotFound) {
		return Position{}, notFound("position not found")
	}
	if err != nil {
		return Position{}, err
	}
	if p.OfficeID != officeID {
		return Position{}, invalid("position_other_office", "an agent can only hold a position of its own department")
	}
	return p, nil
}
