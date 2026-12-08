package houserules

import (
	"context"
	"fmt"

	"aiworkforce/backend/internal/offices"
)

// ArchiveInto keeps the instructions of department `from` (about to disappear in a merge) as an archived version in
// the history of department `to`: the history gets one version with the old text under a heading that says where it
// comes from, and right after it a version that puts the destination's own text back, so what its agents follow does
// not change. Only the direction does it (the caller checked). Returns whether there was anything to archive.
func (s *Service) ArchiveInto(ctx context.Context, org string, v offices.Viewer, from, fromName, to string) (bool, error) {
	if !v.Admin {
		return false, fmt.Errorf("only the direction archives instructions")
	}
	old, ok, err := s.Store.Latest(ctx, org, ScopeOffice, from)
	if err != nil || !ok || normalize(old.Body) == "" {
		return false, err
	}
	cur, hasCur, err := s.Store.Latest(ctx, org, ScopeOffice, to)
	if err != nil {
		return false, err
	}
	name := ""
	if m, err := s.Offices.Model(ctx, org); err == nil {
		if p, ok := m.Person(v.UserID); ok {
			name = p.Name
		}
	}
	now := s.now()
	arch, err := s.Store.Append(ctx, org, Version{ID: newID(), Scope: ScopeOffice, Ref: to,
		Body: "[Archivado al fusionar: instrucciones de " + fromName + "]\n\n" + old.Body, AuthorID: v.UserID, AuthorName: name, CreatedAt: now})
	if err != nil {
		return false, err
	}
	back := ""
	restored := 0
	if hasCur {
		back, restored = cur.Body, cur.Version
	}
	_ = arch
	_, err = s.Store.Append(ctx, org, Version{ID: newID(), Scope: ScopeOffice, Ref: to, Body: back, AuthorID: v.UserID, AuthorName: name,
		RestoredFrom: restored, CreatedAt: now})
	return err == nil, err
}
