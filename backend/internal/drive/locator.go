package drive

import (
	"context"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/fileplace"
)

// fileLocator lets the citation check (internal/application) read the place a citation names. It is only ever asked
// about files the task really read, so the permission of the agent was already applied; it adds nothing to that.
type fileLocator struct{ s *Service }

// NewFileLocator adapts the drive to application.FileLocator.
func NewFileLocator(s *Service) application.FileLocator { return fileLocator{s} }

func (l fileLocator) LocateInFile(ctx context.Context, org, fileID string, version int, a fileplace.Anchor) (application.FileLocation, error) {
	ctx = application.WithOrg(ctx, org)
	f, err := l.s.GetFile(ctx, fileID)
	if err != nil {
		return application.FileLocation{}, err
	}
	g, err := l.s.LocateFull(ctx, f, version, a, "")
	if err != nil {
		return application.FileLocation{}, err
	}
	return application.FileLocation{Found: g.Found, Reason: g.Reason, Text: g.Text, FromOCR: g.FromOCR}, nil
}
