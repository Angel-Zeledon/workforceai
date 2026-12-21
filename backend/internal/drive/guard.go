package drive

import "context"

// Folders whose content only reaches a local model (internal/localonly). The drive is where content leaves from, so it is where
// it is asked: every byte goes through Service.Open and every list of files through onlyOpen or admitFiles below.

// FileKey names a file in a list.
type FileKey struct{ ID, Path string }

// ContentGuard decides who takes the content of protected folders (internal/localonly.Service).
type ContentGuard interface {
	// Read is asked before the content of f is given to ctx: an error means it is not.
	Read(ctx context.Context, org string, f File) error
	// Admit is Read when the protected files are already known.
	Admit(ctx context.Context, org string) error
	// Protected tells which of the files are.
	Protected(ctx context.Context, org string, files []FileKey) []bool
	// Closed reports whether ctx must not be shown protected files it did not ask for.
	Closed(ctx context.Context, org string) bool
	// Wrote is told BEFORE ctx saves a file: an error means it is not saved.
	Wrote(ctx context.Context, org, fileID string) error
	// MoveFile and MoveFolder are told BEFORE a move: an error means it does not happen.
	MoveFile(ctx context.Context, org string, f File, to string) error
	MoveFolder(ctx context.Context, org string, f Folder, to string) error
}

// SetGuard installs the guard (nil = nothing is protected).
func (s *Service) SetGuard(g ContentGuard) { s.guard = g }

func dropProtected[T any](s *Service, ctx context.Context, org string, items []T, key func(T) FileKey) []T {
	keys := make([]FileKey, len(items))
	for i, x := range items {
		keys[i] = key(x)
	}
	out := items[:0:0]
	for i, p := range s.guard.Protected(ctx, org, keys) {
		if !p {
			out = append(out, items[i])
		}
	}
	return out
}

// onlyOpen leaves out the protected files when ctx must not be shown them.
func onlyOpen[T any](s *Service, ctx context.Context, items []T, key func(T) FileKey) []T {
	org := s.org(ctx)
	if s.guard == nil || len(items) == 0 || !s.guard.Closed(ctx, org) {
		return items
	}
	return dropProtected(s, ctx, org, items, key)
}

// admitFiles is for what an agent asked to see: when there are protected files its work is marked and it sees them all; when it
// may not take them they are left out.
func admitFiles[T any](s *Service, ctx context.Context, items []T, key func(T) FileKey) []T {
	org := s.org(ctx)
	if s.guard == nil || len(items) == 0 {
		return items
	}
	open := dropProtected(s, ctx, org, items, key)
	if len(open) == len(items) || s.guard.Admit(ctx, org) == nil {
		return items
	}
	return open
}

func hitKey(h Hit) FileKey        { return FileKey{h.FileID, h.Path} }
func chunkKey(h ChunkHit) FileKey { return FileKey{h.FileID, h.Path} }
func fileKey(f File) FileKey      { return FileKey{f.ID, f.Path} }
func folderKey(f Folder) FileKey  { return FileKey{Path: parentPath(f.Path)} } // its name belongs to the folder that holds it
