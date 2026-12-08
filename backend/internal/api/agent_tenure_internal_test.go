package api

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/tenure"
)

// A temporary helper stops counting toward the plan and the office cap once its time is over (and not before).
func TestEndedHelpersDoNotCountTowardThePlan(t *testing.T) {
	now := time.Date(2026, 12, 7, 9, 0, 0, 0, time.UTC)
	svc := tenure.New(tenure.Config{Store: tenure.NewMemStore(), OrgID: "org1", Now: func() time.Time { return now }})
	ctx := context.Background()
	if _, err := svc.Set(ctx, "ana", "h1", 2, ""); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.Set(ctx, "ana", "h2", 30, ""); err != nil {
		t.Fatal(err)
	}
	s := &server{Deps: Deps{Tenure: svc}}
	agents := []domain.Agent{{ID: "a"}, {ID: "b"}, {ID: "h1"}, {ID: "h2"}}
	if n := s.countedAgents(ctx, agents); n != 4 {
		t.Fatalf("while they work every agent counts: %d", n)
	}
	now = now.AddDate(0, 0, 2) // h1's last day was yesterday
	if n := s.countedAgents(ctx, agents); n != 3 {
		t.Fatalf("an ended helper must not count: %d", n)
	}
	if n := (&server{}).countedAgents(ctx, agents); n != 4 {
		t.Fatalf("without the service everything counts: %d", n)
	}
}
