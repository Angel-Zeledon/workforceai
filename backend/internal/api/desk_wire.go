package api

import (
	"context"
	"errors"
	"slices"
	"strings"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/desk"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
)

// The two doors of the desk to the rest of the system (internal/desk defines the ports; these are the real ones).

// NewDeskLibrary reads the published documents of a department from the drive. It lists only inside the office's own
// folder and only under what the department published, so nothing else of the drive can be returned by construction.
func NewDeskLibrary(d *drive.Service) desk.Library { return &deskLibrary{d: d} }

type deskLibrary struct{ d *drive.Service }

const (
	deskMaxDocs   = 60
	deskMaxDepth  = 5
	deskTextLimit = 4 * drive.MaxReadChars // enough for a long policy; the passages are cut afterwards
)

func (l *deskLibrary) officeRoot(ctx context.Context, org, office string) (string, error) {
	f, err := l.d.OfficeFolder(application.WithOrg(ctx, org), office)
	if err != nil {
		return "", err
	}
	return f.Path, nil
}

func (l *deskLibrary) EnsureFolder(ctx context.Context, org, office, displayName string) (string, error) {
	f, err := l.d.EnsureOfficeFolder(application.WithOrg(ctx, org), office, displayName, []string{desk.PublishedFolder})
	if err != nil {
		return "", err
	}
	return drive.JoinPath(append(mustSegs(f.Path), desk.PublishedFolder)...), nil
}

func mustSegs(p string) []string {
	segs, _ := drive.Segments(p)
	return segs
}

func (l *deskLibrary) CheckPath(ctx context.Context, org, office, p string) (string, error) {
	ctx = application.WithOrg(ctx, org)
	root, err := l.officeRoot(ctx, org, office)
	if err != nil {
		return "", desk.ErrInvalid
	}
	c, err := drive.CleanPath(p)
	if err != nil || strings.EqualFold(c, root) || !drive.IsUnder(strings.ToLower(c), strings.ToLower(root)) {
		return "", desk.ErrInvalid // only inside the department's own folder, never the whole folder
	}
	if _, err := l.d.FolderByPath(ctx, c); err == nil {
		return c, nil
	}
	if _, err := l.d.FileByPath(ctx, c); err == nil {
		return c, nil
	}
	return "", desk.ErrInvalid
}

func (l *deskLibrary) Published(ctx context.Context, org, office string, paths []string) ([]desk.Doc, error) {
	ctx = application.WithOrg(ctx, org)
	root, err := l.officeRoot(ctx, org, office)
	if errors.Is(err, domain.ErrNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	roots := append([]string{drive.JoinPath(append(mustSegs(root), desk.PublishedFolder)...)}, paths...)
	var docs []desk.Doc
	seen := map[string]bool{}
	for _, p := range roots {
		c, err := drive.CleanPath(p)
		if err != nil || !drive.IsUnder(strings.ToLower(c), strings.ToLower(root)) || strings.EqualFold(c, root) {
			continue // a path outside the office folder (an old setting) is never read
		}
		l.collect(ctx, c, 0, seen, &docs)
	}
	return docs, nil
}

// collect adds the readable files under p (a folder, or a file).
func (l *deskLibrary) collect(ctx context.Context, p string, depth int, seen map[string]bool, out *[]desk.Doc) {
	if len(*out) >= deskMaxDocs || depth > deskMaxDepth {
		return
	}
	if ls, err := l.d.List(ctx, p); err == nil && ls.Folder.ID != "" {
		files := slices.Clone(ls.Files)
		slices.SortFunc(files, func(a, b drive.File) int { return strings.Compare(a.Name, b.Name) })
		for _, f := range files {
			l.read(ctx, f, seen, out)
		}
		for _, sub := range ls.Folders {
			l.collect(ctx, sub.Path, depth+1, seen, out)
		}
		return
	}
	if f, err := l.d.FileByPath(ctx, p); err == nil {
		l.read(ctx, f, seen, out)
	}
}

func (l *deskLibrary) read(ctx context.Context, f drive.File, seen map[string]bool, out *[]desk.Doc) {
	if f.DeletedAt != nil || seen[f.ID] || len(*out) >= deskMaxDocs {
		return
	}
	seen[f.ID] = true
	var b strings.Builder
	for off := 0; off < deskTextLimit; {
		res, err := l.d.ReadText(ctx, f, 0, off, drive.MaxReadChars)
		if err != nil || !res.Info.Extracted {
			break
		}
		b.WriteString(res.Text)
		if !res.More || res.Returned == 0 {
			break
		}
		off = res.NextStart
	}
	if t := strings.TrimSpace(b.String()); t != "" {
		*out = append(*out, desk.Doc{Name: f.Name, Path: f.Path, Text: t})
	}
}

// NewDeskAnswerer asks the department's agent through the orchestrator (the same guards and budget as a chat reply).
func NewDeskAnswerer(o *application.Orchestrator) desk.Answerer { return deskAnswerer{o: o} }

type deskAnswerer struct{ o *application.Orchestrator }

func (a deskAnswerer) Answer(ctx context.Context, org string, in desk.AnswerInput) (desk.AnswerOutput, error) {
	ps := make([]application.DeskPassage, len(in.Passages))
	for i, p := range in.Passages {
		ps[i] = application.DeskPassage{Doc: p.Doc, Text: p.Text}
	}
	res, err := a.o.DeskReply(application.WithOrg(ctx, org), application.DeskQuestion{AgentID: in.AgentID, Department: in.OfficeName, Question: in.Question, Passages: ps})
	if err != nil {
		return desk.AnswerOutput{}, desk.ErrUnavailable
	}
	return desk.AnswerOutput{Text: res.Text, Cites: res.Cites, Escalate: res.Escalate}, nil
}
