package orgchart

import (
	"context"
	"strings"

	"github.com/google/uuid"
)

// Closing and restoring branches (soft delete). See treeops.go.

// ArchiveBranch closes the department and everything under it as one batch (nothing is deleted: the rows, their ids and
// whatever hangs from the ids stay, and the branch can be restored for RecoveryPeriod). The caller has already checked
// that the branch is empty of agents and people and not under a legal hold. It returns the ids closed.
func (s *Service) ArchiveBranch(ctx context.Context, id, reason, mergedInto string) ([]string, error) {
	ts, ok := s.Store.(TreeStore)
	if !ok {
		return nil, invalid("this store cannot close a branch")
	}
	org := s.org(ctx)
	if reason == "" {
		reason = ReasonArchived
	}
	batch := "batch_" + strings.ReplaceAll(uuid.NewString(), "-", "")[:12]
	ids, err := ts.ArchiveBranch(ctx, org, id, ArchiveInput{By: s.actor(ctx), Reason: reason, MergedInto: mergedInto, Batch: batch, At: s.now()})
	if err != nil {
		return nil, err
	}
	s.invalidate(org)
	s.audit(ctx, "department.archived", "department", id, map[string]any{"batch": batch, "departments": ids, "reason": reason, "merged_into": mergedInto,
		"recover_until": s.now().Add(RecoveryPeriod)})
	return ids, nil
}

// RestoreBranch brings back a closed branch. newParent is used only when setParent is true; otherwise the root returns
// under its old parent, which must be alive.
func (s *Service) RestoreBranch(ctx context.Context, id string, setParent bool, newParent string) ([]string, error) {
	ts, ok := s.Store.(TreeStore)
	if !ok {
		return nil, invalid("this store cannot restore a branch")
	}
	org := s.org(ctx)
	ids, err := ts.RestoreBranch(ctx, org, id, setParent, strings.TrimSpace(newParent), s.now())
	if err != nil {
		return nil, err
	}
	s.invalidate(org)
	s.audit(ctx, "department.restored", "department", id, map[string]any{"departments": ids, "parent_id": strings.TrimSpace(newParent), "set_parent": setParent})
	return ids, nil
}

// Archived lists the closed departments (empty when the store keeps none).
func (s *Service) Archived(ctx context.Context) ([]ArchivedDepartment, error) {
	ts, ok := s.Store.(TreeStore)
	if !ok {
		return []ArchivedDepartment{}, nil
	}
	out, err := ts.ListArchived(ctx, s.org(ctx))
	if out == nil {
		out = []ArchivedDepartment{}
	}
	return out, err
}

// PurgeBatch permanently closes a closed branch whose recovery period has ended (the caller has checked it is not under a
// legal hold). Nothing is physically deleted.
func (s *Service) PurgeBatch(ctx context.Context, batch string) ([]string, error) {
	ts, ok := s.Store.(TreeStore)
	if !ok {
		return nil, nil
	}
	org := s.org(ctx)
	ids, err := ts.PurgeBatch(ctx, org, batch, s.now())
	if err != nil {
		return nil, err
	}
	if len(ids) > 0 {
		s.audit(ctx, "department.purged", "department", ids[0], map[string]any{"batch": batch, "departments": ids})
	}
	return ids, nil
}
