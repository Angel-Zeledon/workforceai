package skills

import (
	"context"
	"embed"
	"errors"
	"io/fs"
	"sort"
	"strings"
	"sync"
	"sync/atomic"

	"aiworkforce/backend/internal/domain"
)

// The starter skills ship as data (builtin/<lang>/<name>/SKILL.md plus their
// resource files), in Spanish and English, in the same format as an imported
// skill. They are created, active, the first time an organization uses the
// library; role templates (default_skills) decide which agents get which.
//
//go:embed all:builtin
var builtinFS embed.FS

// Starters returns the starter packages of a language ("es" default, "en").
func Starters(lang string) ([]Package, error) {
	switch l := strings.ToLower(lang); {
	case strings.HasPrefix(l, "en"):
		lang = "en"
	case strings.HasPrefix(l, "pt"):
		lang = "pt"
	default:
		lang = "es"
	}
	root := "builtin/" + lang
	// Portuguese ships only some skills: each one it lacks comes from the Spanish folder.
	names := map[string]string{}
	if lang == "pt" {
		if es, err := fs.ReadDir(builtinFS, "builtin/es"); err == nil {
			for _, e := range es {
				if e.IsDir() {
					names[e.Name()] = "builtin/es"
				}
			}
		}
	}
	entries, err := fs.ReadDir(builtinFS, root)
	if err != nil && lang != "pt" {
		return nil, err
	}
	for _, e := range entries {
		if e.IsDir() {
			names[e.Name()] = root
		}
	}
	var out []Package
	for name, base := range names {
		dir := base + "/" + name
		raw, err := fs.ReadFile(builtinFS, dir+"/SKILL.md")
		if err != nil {
			return nil, err
		}
		var files []File
		err = fs.WalkDir(builtinFS, dir, func(p string, d fs.DirEntry, err error) error {
			if err != nil || d.IsDir() || p == dir+"/SKILL.md" {
				return err
			}
			b, err := fs.ReadFile(builtinFS, p)
			if err != nil {
				return err
			}
			files = append(files, File{Path: strings.TrimPrefix(p, dir+"/"), Content: string(b)})
			return nil
		})
		if err != nil {
			return nil, err
		}
		pkg, err := Build(string(raw), files)
		if err != nil {
			return nil, err
		}
		out = append(out, pkg)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Front.Name < out[j].Front.Name })
	return out, nil
}

// StarterNames are the names of the starter skills.
func StarterNames() []string {
	ps, _ := Starters("es")
	var out []string
	for _, p := range ps {
		out = append(out, p.Front.Name)
	}
	return out
}

// Ensure creates the starter skills of an organization once per process: all of them the first time it uses the
// library and, for an organization seeded by an earlier release, only the starters it never had (no row by that
// name, deleted ones included), so new starters reach every organization while a starter it deleted, or a skill of
// its own under the same name, is left alone. Failures are logged and retried on the next call.
//
// A call made while the starters are being created waits for them (or for its own context), so nobody reads a half
// made library. The creation runs on its own (it is not cut by the request that started it) and in parallel, since a
// new organization gets more than a hundred skills. Warm starts it in the background.
func (s *Service) Ensure(ctx context.Context, org string) {
	st := &seedRun{done: make(chan struct{})}
	if v, loaded := s.seeded.LoadOrStore(org, st); loaded {
		select {
		case <-v.(*seedRun).done:
		case <-ctx.Done():
		}
		return
	}
	defer close(st.done)
	if !s.seedStarters(withOrg(context.WithoutCancel(ctx), org), org) {
		s.seeded.Delete(org) // try again on the next call
	}
}

// Warm starts creating the starters of an organization without waiting (its first request after signing up).
func (s *Service) Warm(ctx context.Context, org string) {
	if _, ok := s.seeded.Load(org); ok {
		return
	}
	go s.Ensure(context.WithoutCancel(ctx), org)
}

// seedRun is one creation of the starters of an organization; done is closed when it ends.
type seedRun struct{ done chan struct{} }

// markSeeded records the starters of an organization as done without creating them (tests, an organization that must
// stay empty).
func (s *Service) markSeeded(org string) {
	st := &seedRun{done: make(chan struct{})}
	close(st.done)
	s.seeded.Store(org, st)
}

// starterWorkers is how many starters are created at once.
const starterWorkers = 6

// seedStarters creates the starters the organization lacks. It reports false when something failed and is worth trying
// again.
func (s *Service) seedStarters(ctx context.Context, org string) bool {
	n, err := s.cfg.Store.CountSkills(ctx, org)
	if err != nil {
		s.cfg.Log.Warn("skills: count", "org", org, "err", err)
		return false
	}
	seeded := n > 0
	lang := "es"
	if s.cfg.Locale != nil {
		lang = s.cfg.Locale(ctx)
	}
	pkgs, err := Starters(lang)
	if err != nil {
		s.cfg.Log.Error("skills: starters", "err", err)
		return true // a broken build: trying again does not help
	}
	sys := Actor{ID: "system", System: true, Admin: true}
	var failed atomic.Bool
	jobs := make(chan Package)
	var wg sync.WaitGroup
	for range min(starterWorkers, len(pkgs)) {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for p := range jobs {
				if seeded {
					if _, err := s.cfg.Store.SkillByName(ctx, org, p.Front.Name); !errors.Is(err, domain.ErrNotFound) {
						if err != nil { // the store failed: try again on the next call
							failed.Store(true)
							s.cfg.Log.Warn("skills: starter lookup", "name", p.Front.Name, "err", err)
						}
						continue // it has (or had) a skill by this name
					}
				}
				if _, err := s.createFrom(ctx, sys, p, SourceCreated, StatusActive, "Starter skill", true, ""); err != nil && CodeOf(err) != "name_taken" {
					s.cfg.Log.Warn("skills: starter not created", "name", p.Front.Name, "err", err)
					failed.Store(true) // e.g. read-only mode: try again later
				}
			}
		}()
	}
	for _, p := range pkgs {
		jobs <- p
	}
	close(jobs)
	wg.Wait()
	return !failed.Load()
}
