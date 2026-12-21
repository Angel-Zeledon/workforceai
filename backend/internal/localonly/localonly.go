// Package localonly keeps what must never reach a model outside the company: an administrator marks a folder, the mark goes down
// to its subfolders and travels with the content. Whatever reads a marked file (a chat, a request) is marked too and stays on a
// local model until it ends, and so do the files it writes. It protects from the moment the folder is marked: it cannot take back
// what an external model saw before, nor stop a person with access from downloading a file.
//
// Everything fails closed: a mark that cannot be read counts as set, and content whose reader cannot be marked is not read.
package localonly

import (
	"context"
	"errors"
	"log/slog"
	"slices"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
)

// Kinds of mark besides the kinds of application.Work.
const (
	kindFolder  = "folder"
	kindFile    = application.WorkFile
	kindOutside = "outside" // a work asked from an application outside this one ("<kind>:<id>")
)

// Codes of a refused read (drive.Error).
const (
	CodeNotAllowed = "local_only_not_allowed"
	CodeOutside    = "local_only_outside"
)

const (
	msgNotAllowed = "Este documento solo se puede usar con el modelo local y tu cuenta no lo tiene. Pídeselo al administrador."
	msgOutside    = "Este documento está protegido: solo se puede usar dentro de la aplicación, no desde otra conectada."
)

// Key names a mark.
type Key struct{ Kind, ID string }

// Store keeps the marks of each organization.
type Store interface {
	// Any reports whether some of the keys is marked.
	Any(ctx context.Context, org string, keys ...Key) (bool, error)
	// IDs lists what is marked of one kind, at most limit (0 = all).
	IDs(ctx context.Context, org, kind string, limit int) ([]string, error)
	// Put marks a key; added = it was not marked.
	Put(ctx context.Context, org string, k Key, by string, at time.Time) (added bool, err error)
	Delete(ctx context.Context, org string, k Key) error
}

// Drive is what the marks need of the drive (*drive.Service).
type Drive interface {
	FolderByID(ctx context.Context, id string) (drive.Folder, error)
	GetFile(ctx context.Context, id string) (drive.File, error)
}

// Service answers what is marked and marks what reads it.
type Service struct {
	Store Store
	Drive Drive
	// HasLocalModel reports whether the account behind ctx may use some local model (nil = yes).
	HasLocalModel func(ctx context.Context) bool
	// OnFolder is told when a folder is marked or unmarked: the search index drops what an external provider computed.
	OnFolder func(ctx context.Context, org string, f drive.Folder, on bool)
	Audit    func(ctx context.Context, org, actor, action, entityID string, details map[string]any)
}

var (
	_ application.LocalOnly = (*Service)(nil)
	_ drive.ContentGuard    = (*Service)(nil)
)

// ---- folders and files ----

// SetFolder marks or unmarks a folder. Who may do it is decided by the caller (an administrator account).
func (s *Service) SetFolder(ctx context.Context, org, folderID string, on bool, by string) error {
	ctx = application.WithOrg(ctx, org)
	f, err := s.Drive.FolderByID(ctx, folderID)
	if err != nil {
		return err
	}
	k := Key{kindFolder, folderID}
	if on {
		_, err = s.Store.Put(ctx, org, k, by, time.Now().UTC())
	} else {
		err = s.Store.Delete(ctx, org, k)
	}
	if err != nil {
		return err
	}
	if s.Audit != nil {
		s.Audit(ctx, org, by, "folder.local_only", folderID, map[string]any{"path": f.Path, "on": on})
	}
	if s.OnFolder != nil {
		s.OnFolder(ctx, org, f, on)
	}
	return nil
}

// Paths are the marked folders, by path. A folder in the trash protects nothing: what it held is in the trash too.
func (s *Service) Paths(ctx context.Context, org string) ([]string, error) {
	ctx = application.WithOrg(ctx, org)
	ids, err := s.Store.IDs(ctx, org, kindFolder, 0)
	if err != nil {
		return nil, err
	}
	out := []string{}
	for _, id := range ids {
		f, err := s.Drive.FolderByID(ctx, id)
		if errors.Is(err, domain.ErrNotFound) {
			continue
		}
		if err != nil {
			return nil, err
		}
		out = append(out, f.Path)
	}
	return out, nil
}

func under(paths []string, p string) bool {
	return slices.ContainsFunc(paths, func(m string) bool { return drive.IsUnder(p, m) })
}

func (s *Service) fileMarked(ctx context.Context, org string, f drive.File) (bool, error) {
	paths, err := s.Paths(ctx, org)
	if err != nil {
		return true, err
	}
	if under(paths, f.Path) {
		return true, nil
	}
	return s.Store.Any(ctx, org, Key{kindFile, f.ID})
}

// FileMarked reports whether a file is protected: by itself or by a folder above it.
func (s *Service) FileMarked(ctx context.Context, org string, f drive.File) bool {
	m, err := s.fileMarked(ctx, org, f)
	return m || err != nil
}

// ---- work ----

// Marked implements application.LocalOnly.
func (s *Service) Marked(ctx context.Context, org string, ws ...application.Work) bool {
	keys := make([]Key, 0, len(ws))
	for _, w := range ws {
		keys = append(keys, Key{w.Kind, w.ID})
	}
	if len(keys) == 0 {
		return false
	}
	if yes, err := s.Store.Any(ctx, org, keys...); yes || err != nil {
		return true
	}
	for _, w := range ws {
		if w.Kind != application.WorkFile {
			continue
		}
		f, err := s.Drive.GetFile(application.WithOrg(ctx, org), w.ID)
		if errors.Is(err, domain.ErrNotFound) {
			continue // not written yet
		}
		if err != nil || s.FileMarked(ctx, org, f) {
			return true
		}
	}
	return false
}

// Local reports whether the model calls of ctx must stay inside the company. When nobody said which work a call belongs to, it
// may carry anything: it stays inside as soon as the company protects something.
func (s *Service) Local(ctx context.Context, org string) bool {
	if ws := application.WorksFrom(ctx); len(ws) > 0 {
		return s.Marked(ctx, org, ws...)
	}
	for _, kind := range []string{kindFolder, kindFile} {
		if ids, err := s.Store.IDs(ctx, org, kind, 1); err != nil || len(ids) > 0 {
			return true
		}
	}
	return false
}

// Follow implements application.LocalOnly.
func (s *Service) Follow(ctx context.Context, org string, w application.Work) (bool, error) {
	if s.outside(ctx, org) {
		if _, err := s.Store.Put(ctx, org, Key{kindOutside, w.Kind + ":" + w.ID}, "", time.Now().UTC()); err != nil {
			return false, err
		}
	}
	if !s.Marked(ctx, org, application.WorksFrom(ctx)...) {
		return false, nil
	}
	return s.Store.Put(ctx, org, Key{w.Kind, w.ID}, "", time.Now().UTC())
}

// Release implements application.LocalOnly.
func (s *Service) Release(ctx context.Context, org string, w application.Work) error {
	return s.Store.Delete(ctx, org, Key{w.Kind, w.ID})
}

// outside reports whether ctx, or some work it acts for, was asked from outside this application.
func (s *Service) outside(ctx context.Context, org string) bool {
	if application.OutsideFrom(ctx) {
		return true
	}
	keys := []Key{}
	for _, w := range application.WorksFrom(ctx) {
		keys = append(keys, Key{kindOutside, w.Kind + ":" + w.ID})
	}
	if len(keys) == 0 {
		return false
	}
	yes, err := s.Store.Any(ctx, org, keys...)
	return yes || err != nil
}

// ---- the drive asks before content leaves it (drive.ContentGuard) ----

// Admit lets the work of ctx take protected content: it marks it first, or says why it may not.
func (s *Service) Admit(ctx context.Context, org string) error {
	if s.outside(ctx, org) {
		return &drive.Error{Code: CodeOutside, Kind: domain.ErrForbidden, Msg: msgOutside}
	}
	reader := false
	for _, w := range application.WorksFrom(ctx) {
		reader = reader || w.Kind != application.WorkFile // a file read on its own (the index, OCR) has nobody to mark
	}
	if !reader {
		return nil
	}
	if s.HasLocalModel != nil && !s.HasLocalModel(ctx) {
		return &drive.Error{Code: CodeNotAllowed, Kind: domain.ErrForbidden, Msg: msgNotAllowed}
	}
	for _, w := range application.WorksFrom(ctx) {
		if w.Kind == application.WorkFile {
			continue
		}
		if _, err := s.Store.Put(ctx, org, Key{w.Kind, w.ID}, "", time.Now().UTC()); err != nil {
			slog.Error("a protected file could not be read: its reader could not be marked", "org", org, "err", err)
			return err
		}
	}
	return nil
}

// Read implements drive.ContentGuard.
func (s *Service) Read(ctx context.Context, org string, f drive.File) error {
	if len(application.WorksFrom(ctx)) == 0 && !application.OutsideFrom(ctx) {
		return nil // a person opening a file; a model call that follows without a known work stays inside (Local)
	}
	if !s.FileMarked(ctx, org, f) {
		return nil
	}
	return s.Admit(ctx, org)
}

// Wrote implements drive.ContentGuard: what marked work writes is protected, wherever it is saved.
func (s *Service) Wrote(ctx context.Context, org, fileID string) error {
	ws := application.WorksFrom(ctx)
	if len(ws) == 0 || !s.Marked(ctx, org, ws...) {
		return nil
	}
	_, err := s.Store.Put(ctx, org, Key{kindFile, fileID}, "", time.Now().UTC())
	return err
}

// MoveFile implements drive.ContentGuard: a file that leaves a protected folder takes the protection with it.
func (s *Service) MoveFile(ctx context.Context, org string, f drive.File, to string) error {
	return s.moved(ctx, org, Key{kindFile, f.ID}, f.Path, to)
}

// MoveFolder implements drive.ContentGuard.
func (s *Service) MoveFolder(ctx context.Context, org string, f drive.Folder, to string) error {
	return s.moved(ctx, org, Key{kindFolder, f.ID}, f.Path, to)
}

func (s *Service) moved(ctx context.Context, org string, k Key, from, to string) error {
	paths, err := s.Paths(ctx, org)
	if err != nil {
		return err
	}
	if !under(paths, from) || under(paths, to) && !drive.IsUnder(to, from) {
		return nil
	}
	_, err = s.Store.Put(ctx, org, k, "", time.Now().UTC())
	return err
}

// Protected implements drive.ContentGuard: which of the files are protected (all of them when it cannot be told).
func (s *Service) Protected(ctx context.Context, org string, files []drive.FileKey) []bool {
	out := make([]bool, len(files))
	paths, err := s.Paths(ctx, org)
	for i, f := range files {
		if err != nil || under(paths, f.Path) {
			out[i] = true
			continue
		}
		yes, e := s.Store.Any(ctx, org, Key{kindFile, f.ID})
		out[i] = yes || e != nil
	}
	return out
}

// Closed implements drive.ContentGuard: whether ctx must not even be shown what is protected. A person is (nil work); work that
// nobody asked to open a protected file is not, unless it is marked already.
func (s *Service) Closed(ctx context.Context, org string) bool {
	if s.outside(ctx, org) {
		return true
	}
	ws := application.WorksFrom(ctx)
	return len(ws) > 0 && !s.Marked(ctx, org, ws...)
}
