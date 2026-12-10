package postgres

import (
	"context"
	"time"

	"aiworkforce/backend/internal/application"
)

// TracesByRequest returns the runtime calls of every task of a request, oldest first (the session trace).
func (s *Store) TracesByRequest(ctx context.Context, orgID, requestID string) ([]application.Trace, error) {
	return many(ctx, s, orgID, scanTrace, `SELECT data FROM agent_traces WHERE org_id=$1 AND request_id=$2 ORDER BY created_at, id LIMIT 500`, orgID, requestID)
}

// TracesSince returns the runtime calls of every agent since a moment, newest first (the error categories of the SLOs).
func (s *Store) TracesSince(ctx context.Context, orgID string, since time.Time, limit int) ([]application.Trace, error) {
	return many(ctx, s, orgID, scanTrace, `SELECT data FROM agent_traces WHERE org_id=$1 AND created_at >= $2 ORDER BY created_at DESC, id DESC LIMIT $3`, orgID, since, limit)
}
