package drive

import (
	"context"
	"fmt"
	"strings"

	"aiworkforce/backend/internal/objstore"
	"aiworkforce/backend/internal/officedoc"
)

// Tracked changes of a Word file, for the viewer: list them, accept or reject them from the app (a new version, so
// "Undo" is the restore of the previous one, like every other edit).

func (s *Service) wordBytes(ctx context.Context, f File, version int) ([]byte, error) {
	if !strings.HasSuffix(strings.ToLower(f.Name), ".docx") {
		return nil, invalid("unsupported_type", "tracked changes exist only in Word (.docx) files")
	}
	rc, _, err := s.Open(ctx, f, version)
	if err != nil {
		return nil, err
	}
	defer rc.Close()
	return objstore.ReadAllBounded(rc, s.cfg.Limits.MaxFileBytes)
}

// DocxChanges lists the tracked changes and comments of a version of a .docx file.
func (s *Service) DocxChanges(ctx context.Context, f File, version int) ([]officedoc.Change, error) {
	data, err := s.wordBytes(ctx, f, version)
	if err != nil {
		return nil, err
	}
	ch, err := officedoc.ListChanges(data)
	if err != nil {
		return nil, invalid("content_mismatch", "the document could not be read safely")
	}
	return ch, nil
}

// ResolveDocxChanges accepts or rejects the tracked changes (ids empty: all) of the current version and saves the
// result as a new version. It returns the new file and how many changes were resolved.
func (s *Service) ResolveDocxChanges(ctx context.Context, by Principal, f File, accept bool, ids []int, expected *int) (File, int, error) {
	data, err := s.wordBytes(ctx, f, f.CurrentVersion)
	if err != nil {
		return File{}, 0, err
	}
	out, n, rerr := officedoc.ResolveChanges(data, accept, ids)
	if rerr != nil {
		return File{}, 0, invalid("content_mismatch", "the document could not be read safely")
	}
	if n == 0 {
		return f, 0, nil
	}
	exp := f.CurrentVersion
	if expected != nil {
		exp = *expected
	}
	verb := "Aceptados"
	if !accept {
		verb = "Rechazados"
	}
	res, err := s.NewVersion(ctx, by, f.ID, out, fmt.Sprintf("%s %d cambio(s) controlados", verb, n), &exp, "tracked_changes")
	if err != nil {
		return File{}, 0, err
	}
	return res.File, n, nil
}
