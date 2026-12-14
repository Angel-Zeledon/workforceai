package drive

import (
	"context"
	"strings"
)

// The folder of a department's practice mode («modo práctica») holds fictional sample files. They must never be found by an
// agent working on real requests, nor by the memory built from the drive: only a practice request (marked by the server,
// domain.Request.Practice) may search them. Browsing the folder or opening a file by its path is unchanged.

// PracticeFolders are the names of the practice folder in every language (the test of internal/deptstart keeps them in step).
var PracticeFolders = []string{"Práctica (datos de ejemplo)", "Practice (sample data)", "Prática (dados de exemplo)"}

// InPracticeFolder reports whether a drive path is inside a practice folder.
func InPracticeFolder(path string) bool {
	for _, f := range PracticeFolders {
		if strings.Contains(path, "/"+f+"/") || strings.HasSuffix(path, "/"+f) {
			return true
		}
	}
	return false
}

// practiceWork reports whether the work of ctx is a practice request (false when the drive has no way to tell).
func (s *Service) practiceWork(ctx context.Context) bool {
	return s.cfg.IsPractice != nil && s.cfg.IsPractice(ctx)
}

// withoutPractice drops the hits inside a practice folder unless the work is practice.
func (s *Service) withoutPractice(ctx context.Context, hits []Hit) []Hit {
	if s.practiceWork(ctx) {
		return hits
	}
	out := hits[:0:0]
	for _, h := range hits {
		if !InPracticeFolder(h.Path) {
			out = append(out, h)
		}
	}
	return out
}

func (s *Service) chunksWithoutPractice(ctx context.Context, hits []ChunkHit) []ChunkHit {
	if s.practiceWork(ctx) {
		return hits
	}
	out := hits[:0:0]
	for _, h := range hits {
		if !InPracticeFolder(h.Path) {
			out = append(out, h)
		}
	}
	return out
}
