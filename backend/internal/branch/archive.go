package branch

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/orgchart"
)

// Soft delete of a branch. Closing a department closes everything under it as one batch; nothing is deleted: the rows,
// the ids and whatever hangs from them (files, memory, conversations, audit) stay and the branch can be restored for
// orgchart.RecoveryPeriod. Because the closed departments disappear from the tree, their agents and people would be
// left without an office: a branch with agents or placed people is refused (move or merge them first, which is audited
// and keeps each office's memory and files apart), and so is one under a legal hold. A department is closed by whoever
// manages the department ABOVE it (or the direction), never by its own leader.

// ArchivePreview is what closing a branch takes with it.
type ArchivePreview struct {
	Token        string    `json:"token"`
	Office       Ref       `json:"office"`
	Departments  []Ref     `json:"departments"` // the branch, root first
	Agents       int       `json:"agents"`
	Placed       int       `json:"placed"`  // people placed in the departments of the branch in the org chart
	Members      int       `json:"members"` // people with access to its offices (their access comes back with the branch)
	Pending      int       `json:"pending_approvals"`
	RecoverUntil time.Time `json:"recover_until"`
	Blockers     []Issue   `json:"blockers"`
}

func (s *Service) heldBranch(ctx context.Context, org string, t Tree, id string) bool {
	if s.cfg.Holds == nil {
		return false
	}
	ids := append(append([]string{}, t.Chain(id)...), t.Branch(id)...)
	return s.cfg.Holds.Covers(ctx, org, ids...)
}

func (s *Service) archiveAuthority(m *offices.Model, a Actor, id string) error {
	if a.Open || a.Admin {
		return nil
	}
	parent := m.DepartmentParent(id)
	if parent == "" || !m.CanManage(a.viewer(), parent) {
		return forbidden("not_your_branch", "only the leader of the department above it, or the direction, closes a department")
	}
	return nil
}

func (s *Service) archivePreview(ctx context.Context, org string, m *offices.Model, a Actor, id string) (ArchivePreview, error) {
	var p ArchivePreview
	o, err := visibleOffice(m, a.viewer(), id)
	if err != nil || o.General {
		return p, notFound("department")
	}
	if err := s.archiveAuthority(m, a, id); err != nil {
		return p, err
	}
	t := treeOf(m)
	branch := t.Branch(id)
	in := set(branch)
	p.Office = Ref{ID: id, Name: o.Name, Path: o.Path}
	for _, b := range branch {
		p.Departments = append(p.Departments, Ref{ID: b, Name: s.nameOf(m, b), Path: s.pathOf(m, b)})
		if bo, ok := m.Office(b); ok {
			p.Members += len(bo.Members)
		}
	}
	p.Agents = len(s.agentsIn(m, in))
	if s.cfg.Placements != nil {
		by, err := s.cfg.Placements(ctx, org)
		if err != nil {
			return p, err
		}
		for b := range in {
			p.Placed += by[b]
		}
	}
	if s.cfg.Work != nil {
		by, err := s.cfg.Work.PendingApprovals(ctx, org)
		if err != nil {
			return p, err
		}
		for b := range in {
			p.Pending += by[b]
		}
	}
	p.RecoverUntil = s.now().Add(orgchart.RecoveryPeriod)
	if p.Agents > 0 {
		p.Blockers = append(p.Blockers, Issue{Code: "has_agents", USD: float64(p.Agents)})
	}
	if p.Placed > 0 {
		p.Blockers = append(p.Blockers, Issue{Code: "has_people", USD: float64(p.Placed)})
	}
	if p.Pending > 0 {
		p.Blockers = append(p.Blockers, Issue{Code: "has_pending_approvals", USD: float64(p.Pending)})
	}
	if s.heldBranch(ctx, org, t, id) {
		p.Blockers = append(p.Blockers, Issue{Code: "legal_hold"})
	}
	p.Token = archiveToken(p)
	return p, nil
}

func archiveToken(p ArchivePreview) string {
	p.Token, p.RecoverUntil = "", time.Time{}
	b, _ := json.Marshal(p)
	h := sha256.Sum256(b)
	return hex.EncodeToString(h[:16])
}

// PreviewArchive says what closing the branch takes with it and what stops it. It closes nothing.
func (s *Service) PreviewArchive(ctx context.Context, a Actor, id string) (ArchivePreview, error) {
	if err := person(a); err != nil {
		return ArchivePreview{}, err
	}
	org := s.org(ctx)
	ctx = application.WithOrg(ctx, org)
	m, err := s.cfg.Offices.Fresh(ctx, org)
	if err != nil {
		return ArchivePreview{}, err
	}
	return s.archivePreview(ctx, org, m, a, id)
}

// Archive closes the branch after the person confirmed the preview.
func (s *Service) Archive(ctx context.Context, a Actor, id, token string) (ArchivePreview, error) {
	if err := person(a); err != nil {
		return ArchivePreview{}, err
	}
	org := s.org(ctx)
	ctx = application.WithOrg(ctx, org)
	s.mu.Lock()
	defer s.mu.Unlock()
	m, err := s.cfg.Offices.Fresh(ctx, org)
	if err != nil {
		return ArchivePreview{}, err
	}
	p, err := s.archivePreview(ctx, org, m, a, id)
	if err != nil {
		return p, err
	}
	if strings.TrimSpace(token) == "" {
		return p, invalid("confirmation_required", "review what closing the department takes with it and confirm it")
	}
	if token != p.Token {
		e := conflict("tree_changed", "the departments changed since the preview")
		e.Details = p
		return p, e
	}
	if len(p.Blockers) > 0 {
		e := conflict("blocked", "the department cannot be closed yet")
		e.Details = p
		return p, e
	}
	cctx := application.WithActor(ctx, a.UserID)
	ids, err := s.cfg.Chart.ArchiveBranch(cctx, id, orgchart.ReasonArchived, "")
	if err != nil {
		return p, err
	}
	s.cfg.Offices.AuditMove(ctx, org, a.viewer(), id, m.DepartmentParent(id), "")
	for _, d := range ids {
		_ = s.cfg.Store.DropShares(ctx, org, d) // the shares named departments that are gone; the ceilings stay for the restore
	}
	s.audit(ctx, org, a, "branch.archived", id, map[string]any{"departments": len(ids), "members": p.Members, "recover_until": p.RecoverUntil})
	return p, nil
}

// ClosedBranch is a closed department listed for restoring.
type ClosedBranch struct {
	ID           string    `json:"id"`
	Name         string    `json:"name"`
	ParentID     string    `json:"parent_id"` // where it hung from
	ParentName   string    `json:"parent_name"`
	ParentClosed bool      `json:"parent_closed"` // it cannot go back there: choose another place
	Departments  int       `json:"departments"`
	Reason       string    `json:"reason"`
	MergedInto   Ref       `json:"merged_into,omitempty"`
	ArchivedAt   time.Time `json:"archived_at"`
	ArchivedBy   string    `json:"archived_by"`
	RecoverUntil time.Time `json:"recover_until"`
	CanRestore   bool      `json:"can_restore"`
}

// Closed lists the branches that were closed and can be restored by the actor (the direction sees all; a leader the ones
// that hung under the departments they manage).
func (s *Service) Closed(ctx context.Context, a Actor) ([]ClosedBranch, error) {
	org := s.org(ctx)
	ctx = application.WithOrg(ctx, org)
	m, err := s.cfg.Offices.Model(ctx, org)
	if err != nil {
		return nil, err
	}
	rows, err := s.cfg.Chart.Archived(ctx)
	if err != nil {
		return nil, err
	}
	count := map[string]int{}
	names := map[string]string{}
	for _, r := range rows {
		count[r.Batch]++
		names[r.ID] = r.Name
	}
	out := []ClosedBranch{}
	for _, r := range rows {
		if !r.Root {
			continue
		}
		_, parentLive := m.Office(r.ParentID)
		if !a.Open && !a.Admin && (r.ParentID == "" || !parentLive || !m.CanManage(a.viewer(), r.ParentID)) {
			continue
		}
		c := ClosedBranch{ID: r.ID, Name: r.Name, ParentID: r.ParentID, Departments: count[r.Batch], Reason: r.Reason, ArchivedAt: r.ArchivedAt,
			ArchivedBy: r.ArchivedBy, RecoverUntil: r.RecoverUntil, ParentClosed: r.ParentID != "" && !parentLive,
			CanRestore: s.now().Before(r.RecoverUntil)}
		if r.ParentID != "" {
			c.ParentName = s.nameOf(m, r.ParentID)
			if !parentLive {
				c.ParentName = names[r.ParentID]
			}
		}
		if r.MergedInto != "" {
			c.MergedInto = Ref{ID: r.MergedInto, Name: s.nameOf(m, r.MergedInto)}
		}
		out = append(out, c)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ArchivedAt.After(out[j].ArchivedAt) })
	return out, nil
}

// Restore brings back a closed branch. Without a parent it goes back under the one it had, which must be alive: when it
// was closed too, the caller says where to put it (parent "" with setParent = the top level, which only the direction
// does). A leader restores only under a department they manage.
func (s *Service) Restore(ctx context.Context, a Actor, id string, setParent bool, parent string) ([]string, error) {
	if err := person(a); err != nil {
		return nil, err
	}
	org := s.org(ctx)
	ctx = application.WithOrg(ctx, org)
	s.mu.Lock()
	defer s.mu.Unlock()
	m, err := s.cfg.Offices.Fresh(ctx, org)
	if err != nil {
		return nil, err
	}
	rows, err := s.cfg.Chart.Archived(ctx)
	if err != nil {
		return nil, err
	}
	var root *orgchart.ArchivedDepartment
	for i := range rows {
		if rows[i].ID == id {
			root = &rows[i]
		}
	}
	if root == nil {
		return nil, notFound("closed department")
	}
	target := root.ParentID
	if setParent {
		target = strings.TrimSpace(parent)
		if target == offices.GeneralID {
			target = ""
		}
	}
	if !a.Open && !a.Admin {
		if target == "" || !m.CanManage(a.viewer(), target) {
			return nil, forbidden("not_your_branch", "only the leader of the department it goes under, or the direction, restores a department")
		}
	}
	if target != "" {
		if _, ok := m.Office(target); !ok {
			return nil, conflict("parent_closed", "the department above it is closed or does not exist: choose where to restore it")
		}
	}
	cctx := application.WithActor(ctx, a.UserID)
	ids, err := s.cfg.Chart.RestoreBranch(cctx, id, setParent, target)
	if err != nil {
		return nil, err
	}
	s.cfg.Offices.AuditMove(ctx, org, a.viewer(), id, "", target)
	s.audit(ctx, org, a, "branch.restored", id, map[string]any{"departments": len(ids), "parent": target})
	return ids, nil
}
