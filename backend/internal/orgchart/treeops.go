package orgchart

import (
	"context"
	"fmt"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
)

// The operations of the tree that must be ATOMIC against the whole tree of an organization: moving a branch, closing
// one (soft delete) and restoring it. Two people moving branches at the same moment must never leave a loop, so the
// store checks and writes in one step (Postgres: one transaction under an advisory lock of the organization; memory:
// its mutex). Nothing here deletes a row: a closed department keeps its id and everything keyed to it.

// RecoveryPeriod is how long a closed branch can be restored.
const RecoveryPeriod = 30 * 24 * time.Hour

// Reasons a branch was closed.
const (
	ReasonArchived = "archived"
	ReasonMerged   = "merged"
)

// ArchivedDepartment is a closed department.
type ArchivedDepartment struct {
	Department
	ArchivedAt   time.Time `json:"archived_at"`
	ArchivedBy   string    `json:"archived_by"`
	Batch        string    `json:"batch"`
	Reason       string    `json:"reason"`
	MergedInto   string    `json:"merged_into,omitempty"`
	RecoverUntil time.Time `json:"recover_until"`
	// Root: it is the department that was closed on purpose (the rest of its batch hung from it).
	Root bool `json:"root"`
}

// ArchiveInput is what closing a branch records.
type ArchiveInput struct {
	By         string
	Reason     string
	MergedInto string
	Batch      string
	At         time.Time
}

// TreeStore is the atomic part of the store. Both stores implement it; the Service falls back to read-then-write when
// a store does not.
type TreeStore interface {
	// MoveChecked sets the parent of id to newParent ("" = top level) after validating, against the live tree as it is
	// right now: the parent exists and is alive, no loop, depth, the name among the new siblings.
	MoveChecked(ctx context.Context, org, id, newParent string, now time.Time) (before, after Department, err error)
	// ArchiveBranch closes the live department root and every live department under it, as one batch. It returns the
	// ids closed (root first).
	ArchiveBranch(ctx context.Context, org, root string, in ArchiveInput) ([]string, error)
	// RestoreBranch brings back the batch of the closed department root. The root goes to its old parent, or to
	// newParent when setParent is true ("" = top level). It returns the ids restored.
	RestoreBranch(ctx context.Context, org, root string, setParent bool, newParent string, now time.Time) ([]string, error)
	ListArchived(ctx context.Context, org string) ([]ArchivedDepartment, error)
	// PurgeBatch permanently closes a closed batch whose recovery period has ended: it is no longer listed nor restorable.
	// Nothing is physically deleted. It returns the ids (none when the batch is unknown, already purged or still recoverable).
	PurgeBatch(ctx context.Context, org, batch string, now time.Time) ([]string, error)
}

func conflictf(f string, a ...any) error {
	return fmt.Errorf("%w: "+f, append([]any{domain.ErrConflict}, a...)...)
}

// PlanMove validates moving id under newParent against the live tree and returns the department as it was and as it
// will be.
func PlanMove(live []Department, id, newParent string, now time.Time) (before, after Department, err error) {
	found := -1
	for i, d := range live {
		if d.ID == id {
			found = i
		}
	}
	if found < 0 {
		return before, after, fmt.Errorf("%w: office %s", domain.ErrNotFound, id)
	}
	before = live[found]
	if newParent != "" {
		ok := false
		for _, d := range live {
			if d.ID == newParent {
				ok = true
			}
		}
		if !ok {
			return before, after, fmt.Errorf("%w: office %s", domain.ErrNotFound, newParent)
		}
	}
	after = before
	after.ParentID, after.UpdatedAt = newParent, now
	if before.ParentID == newParent {
		return before, before, nil
	}
	if WouldCycle(live, id, newParent) {
		return before, after, invalid("a department cannot move under itself or under one of its own (it would be a cycle)")
	}
	next := make([]Department, len(live))
	copy(next, live)
	next[found] = after
	if err := ValidateDepartments(next); err != nil {
		return before, after, invalid("%v", err)
	}
	return before, after, nil
}

// PlanArchive says which live departments a closure of root takes (root first, then the rest in id order).
func PlanArchive(live []Department, root string) ([]string, error) {
	found := false
	for _, d := range live {
		if d.ID == root {
			found = true
		}
	}
	if !found {
		return nil, fmt.Errorf("%w: office %s", domain.ErrNotFound, root)
	}
	in := Descendants(live, root)
	out := []string{root}
	var rest []string
	for id := range in {
		if id != root {
			rest = append(rest, id)
		}
	}
	sort.Strings(rest)
	return append(out, rest...), nil
}

// PlanRestore validates bringing back the batch of the closed department root: it returns the parent the root goes to
// and the departments of the batch. The root's old parent must be alive (a branch cannot hang from a closed one);
// otherwise the caller says where to put it. The names must not collide with live siblings and the depth must hold.
func PlanRestore(live []Department, closed []ArchivedDepartment, root string, setParent bool, newParent string, now time.Time) (string, []Department, error) {
	var rootRow *ArchivedDepartment
	for i := range closed {
		if closed[i].ID == root {
			rootRow = &closed[i]
		}
	}
	if rootRow == nil {
		return "", nil, fmt.Errorf("%w: closed office %s", domain.ErrNotFound, root)
	}
	if !rootRow.Root {
		return "", nil, conflictf("this department was closed together with %q: restore that one", rootOf(closed, rootRow.Batch))
	}
	if !rootRow.RecoverUntil.IsZero() && now.After(rootRow.RecoverUntil) {
		return "", nil, conflictf("the recovery period of this department is over")
	}
	parent := rootRow.ParentID
	if setParent {
		parent = strings.TrimSpace(newParent)
	}
	if parent != "" {
		ok := false
		for _, d := range live {
			if d.ID == parent {
				ok = true
			}
		}
		if !ok {
			return "", nil, conflictf("the department above it is closed or does not exist: choose where to restore it")
		}
	}
	var batch []Department
	for _, c := range closed {
		if c.Batch == rootRow.Batch {
			d := c.Department
			if d.ID == root {
				d.ParentID = parent
			}
			d.UpdatedAt = now
			batch = append(batch, d)
		}
	}
	if err := ValidateDepartments(append(append([]Department{}, live...), batch...)); err != nil {
		return "", nil, conflictf("it cannot come back there: %v", err)
	}
	return parent, batch, nil
}

func rootOf(closed []ArchivedDepartment, batch string) string {
	for _, c := range closed {
		if c.Batch == batch && c.Root {
			return c.Name
		}
	}
	return ""
}

// ---- memory store ----

type archivedRow struct {
	Department
	at           time.Time
	by, batch    string
	reason, into string
	until        time.Time
	root         bool
	purged       bool
}

func (s *MemoryStore) MoveChecked(_ context.Context, org, id, newParent string, now time.Time) (Department, Department, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	live := sorted(sub(s.deps, org))
	before, after, err := PlanMove(live, id, newParent, now)
	if err != nil {
		return before, after, err
	}
	sub(s.deps, org)[id] = after
	return before, after, nil
}

func (s *MemoryStore) ArchiveBranch(_ context.Context, org, root string, in ArchiveInput) ([]string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	live := sorted(sub(s.deps, org))
	ids, err := PlanArchive(live, root)
	if err != nil {
		return nil, err
	}
	if s.closed == nil {
		s.closed = map[string]map[string]archivedRow{}
	}
	for _, id := range ids {
		d := sub(s.deps, org)[id]
		sub(s.closed, org)[id] = archivedRow{Department: d, at: in.At, by: in.By, batch: in.Batch, reason: in.Reason, into: in.MergedInto,
			until: in.At.Add(RecoveryPeriod), root: id == root}
		delete(sub(s.deps, org), id)
	}
	return ids, nil
}

func (s *MemoryStore) archived(org string) []ArchivedDepartment {
	if s.closed == nil {
		return nil
	}
	rows := sorted(sub(s.closed, org))
	out := make([]ArchivedDepartment, 0, len(rows))
	for _, r := range rows {
		if r.purged {
			continue
		}
		out = append(out, ArchivedDepartment{Department: r.Department, ArchivedAt: r.at, ArchivedBy: r.by, Batch: r.batch, Reason: r.reason,
			MergedInto: r.into, RecoverUntil: r.until, Root: r.root})
	}
	return out
}

func (s *MemoryStore) RestoreBranch(_ context.Context, org, root string, setParent bool, newParent string, now time.Time) ([]string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	live := sorted(sub(s.deps, org))
	_, batch, err := PlanRestore(live, s.archived(org), root, setParent, newParent, now)
	if err != nil {
		return nil, err
	}
	ids := make([]string, 0, len(batch))
	for _, d := range batch {
		sub(s.deps, org)[d.ID] = d
		delete(sub(s.closed, org), d.ID)
		ids = append(ids, d.ID)
	}
	return ids, nil
}

func (s *MemoryStore) ListArchived(_ context.Context, org string) ([]ArchivedDepartment, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.archived(org), nil
}

func (s *MemoryStore) PurgeBatch(_ context.Context, org, batch string, now time.Time) ([]string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	var ids []string
	for id, r := range sub(s.closed, org) {
		if r.batch == batch && !r.purged && now.After(r.until) {
			ids = append(ids, id)
		}
	}
	for _, id := range ids {
		r := sub(s.closed, org)[id]
		r.purged = true
		sub(s.closed, org)[id] = r
	}
	sort.Strings(ids)
	return ids, nil
}

var _ TreeStore = (*MemoryStore)(nil)
