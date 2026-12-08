package positions

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"unicode/utf8"

	"aiworkforce/backend/internal/domain"
)

// Reorganisations (spec 2026-12-07, P9): when a department is merged into another, its positions go with it. Only the
// direction does this (the same rule as merging: administrators, or the open demo); the caller (internal/reorg)
// decides everything else and calls here once the person has seen the preview.

// TransferMove is one position that changes department.
type TransferMove struct {
	ID        string   `json:"id"`
	Name      string   `json:"name"`
	NewName   string   `json:"new_name"` // differs from Name when the destination already has a position with that name
	Occupants []string `json:"occupants"`
	// LibraryRewritten counts the folders of its library that pointed inside the old department's folder.
	LibraryRewritten int `json:"library_rewritten"`
}

// TransferPlan is what a transfer moves (or moved).
type TransferPlan struct {
	Moves []TransferMove `json:"moves"`
	// Seated are the assignments the agents hold after the transfer (the agent, the position, the new department).
	Seated  []Assignment `json:"seated"`
	Renamed int          `json:"renamed"`
}

// TransferOptions of Transfer. Folder is the name of the folder that receives the files of the old department inside
// the destination's folder («De Ventas»): the library paths of the moved positions are rewritten to it.
type TransferOptions struct {
	Folder string
	DryRun bool
}

func cutName(s string) string {
	for utf8.RuneCountInString(s) > MaxName {
		r := []rune(s)
		s = strings.TrimSpace(string(r[:len(r)-1]))
	}
	return s
}

// uniqueName is base when nobody uses it, else base followed by the old department's name (and a number if needed).
func uniqueName(base, suffix string, taken map[string]bool) string {
	name := cutName(base)
	if !taken[strings.ToLower(name)] {
		return name
	}
	cand := cutName(fmt.Sprintf("%s (%s)", base, suffix))
	for n := 2; taken[strings.ToLower(cand)]; n++ {
		cand = cutName(fmt.Sprintf("%s (%s) %d", base, suffix, n))
	}
	return cand
}

// rewritePath puts a path that lies inside root under prefix instead, keeping the rest as it was.
func rewritePath(p, root, prefix string) string {
	t, r := strings.TrimRight(p, "/"), strings.TrimRight(root, "/")
	if len(t) < len(r) {
		return p
	}
	return prefix + t[len(r):]
}

// Transfer moves every position of department from to department to, with whoever holds them: the superior links
// between them stay, a name already used in the destination gets the old department's name after it, the folders of
// their libraries that lay inside the old department's folder now point into opt.Folder inside the destination's, and
// the agents that held them keep holding them. With DryRun nothing is written.
func (s *Service) Transfer(ctx context.Context, a Actor, from, to string, opt TransferOptions) (TransferPlan, error) {
	org := s.org(ctx)
	defer s.lock(org)()
	if err := person(a); err != nil {
		return TransferPlan{}, err
	}
	if !a.Open && !a.Admin {
		return TransferPlan{}, forbidden("forbidden", "only the direction merges departments")
	}
	if from == to {
		return TransferPlan{}, invalid("same_department", "choose two different departments")
	}
	m, src, err := s.office(ctx, org, a, from)
	if err != nil {
		return TransferPlan{}, err
	}
	if _, _, err = s.office(ctx, org, a, to); err != nil {
		return TransferPlan{}, err
	}
	mine, _, err := s.positionsOf(ctx, org, m, from)
	if err != nil {
		return TransferPlan{}, err
	}
	there, _, err := s.positionsOf(ctx, org, m, to)
	if err != nil {
		return TransferPlan{}, err
	}
	if len(mine)+len(there) > MaxPositionsPerOffice {
		return TransferPlan{}, invalid("too_many", "the two departments together would have more than %d positions", MaxPositionsPerOffice)
	}
	bFrom, err := s.bounds(ctx, org, from)
	if err != nil {
		return TransferPlan{}, err
	}
	bTo, err := s.bounds(ctx, org, to)
	if err != nil {
		return TransferPlan{}, err
	}
	prefix := ""
	if bTo.Office != "" && strings.TrimSpace(opt.Folder) != "" {
		prefix = strings.TrimRight(bTo.Office, "/") + "/" + strings.TrimSpace(opt.Folder)
	}
	taken := map[string]bool{}
	for _, p := range there {
		taken[strings.ToLower(p.Name)] = true
	}
	// who holds each position, as stored (an agent about to move still counts: the caller moves them next)
	assigns, err := s.cfg.Store.ListAssignments(ctx, org)
	if err != nil {
		return TransferPlan{}, err
	}
	holders := map[string][]string{}
	for _, x := range assigns {
		holders[x.PositionID] = append(holders[x.PositionID], x.AgentID)
	}
	plan := TransferPlan{Moves: []TransferMove{}, Seated: []Assignment{}}
	moved := make([]Position, 0, len(mine))
	for _, p := range mine {
		np := p
		np.Name = uniqueName(p.Name, src.Name, taken)
		taken[strings.ToLower(np.Name)] = true
		np.UpdatedBy, np.UpdatedAt = a.ID, s.now()
		mv := TransferMove{ID: p.ID, Name: p.Name, NewName: np.Name, Occupants: holders[p.ID]}
		if mv.Occupants == nil {
			mv.Occupants = []string{}
		}
		if np.Name != p.Name {
			plan.Renamed++
		}
		np.Library = make([]Folder, 0, len(p.Library))
		for _, f := range p.Library {
			if prefix != "" && bFrom.Office != "" && under(f.Path, bFrom.Office) {
				f.Path = rewritePath(f.Path, bFrom.Office, prefix)
				mv.LibraryRewritten++
			}
			np.Library = append(np.Library, f)
		}
		np.OfficeID = to
		moved = append(moved, np)
		plan.Moves = append(plan.Moves, mv)
		for _, ag := range mv.Occupants {
			plan.Seated = append(plan.Seated, Assignment{AgentID: ag, PositionID: p.ID, OfficeID: to, AssignedBy: a.ID, AssignedAt: s.now()})
		}
	}
	if opt.DryRun || len(moved) == 0 {
		return plan, nil
	}
	if err := s.cfg.Store.TransferPositions(ctx, org, to, moved); err != nil {
		if errors.Is(err, domain.ErrConflict) {
			return TransferPlan{}, conflict("name_taken", "the destination already has a position with one of those names")
		}
		return TransferPlan{}, err
	}
	s.audit(ctx, org, a, "positions.transferred", to, map[string]any{"from": from, "to": to, "positions": len(moved), "renamed": plan.Renamed, "agents": len(plan.Seated)})
	return plan, nil
}

// Reseat gives the agents back the positions a transfer moved: an agent that was still in the old department for a
// moment may have lost its assignment (an agent outside the department of its position holds nothing). Call it once
// the agents are in the new department. It writes only what is missing.
func (s *Service) Reseat(ctx context.Context, seated []Assignment) error {
	org := s.org(ctx)
	defer s.lock(org)()
	for _, x := range seated {
		cur, err := s.cfg.Store.AssignmentOf(ctx, org, x.AgentID)
		if err == nil && cur.PositionID == x.PositionID && cur.OfficeID == x.OfficeID {
			continue
		}
		if err != nil && !errors.Is(err, domain.ErrNotFound) {
			return err
		}
		if err := s.cfg.Store.SetAssignment(ctx, org, x); err != nil && !errors.Is(err, domain.ErrNotFound) {
			return err
		}
	}
	return nil
}
