package main

import (
	"aiworkforce/backend/internal/feedback"
	"aiworkforce/backend/internal/infrastructure/postgres"
)

// feedbackStore keeps the thumbs of usefulness on the answers of the agents: in Postgres when there is one (migration
// 910), in memory otherwise.
func feedbackStore(pg *postgres.Store) feedback.Store {
	if pg != nil {
		return &postgres.FeedbackStore{S: pg}
	}
	return feedback.NewMemStore()
}
