package memory

import (
	"context"
	"slices"
	"time"

	"aiworkforce/backend/internal/application"
)

// TracesByRequest returns the runtime calls of every task of a request, oldest first (the session trace).
func (s *Store) TracesByRequest(_ context.Context, _, requestID string) ([]application.Trace, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := []application.Trace{}
	for _, t := range s.v2.traces {
		if t.RequestID == requestID {
			out = append(out, t)
		}
	}
	slices.SortStableFunc(out, func(a, b application.Trace) int { return a.CreatedAt.Compare(b.CreatedAt) })
	return out, nil
}

// TracesSince returns the runtime calls of every agent since a moment, newest first (the error categories of the SLOs).
func (s *Store) TracesSince(_ context.Context, _ string, since time.Time, limit int) ([]application.Trace, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := []application.Trace{}
	for i := len(s.v2.traces) - 1; i >= 0 && len(out) < limit; i-- {
		if t := s.v2.traces[i]; !t.CreatedAt.Before(since) {
			out = append(out, t)
		}
	}
	return out, nil
}
