package gateway

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/connections"
)

func TestRecipientHistoryOf(t *testing.T) {
	now := time.Now().UTC()
	holds := []connections.Hold{
		{ID: "1", ApprovalID: "a1", Recipients: []string{"Laura@Acme.com", "laura@acme.com"}, CreatedAt: now.Add(-72 * time.Hour)}, // twice in one send counts once
		{ID: "2", ApprovalID: "a2", Recipients: []string{"laura@acme.com", "x@y.com"}, CreatedAt: now.Add(-240 * time.Hour)},
		{ID: "3", ApprovalID: "a3", Recipients: []string{"laura@acme.com"}, CreatedAt: now.Add(-time.Hour)}, // not visible
		{ID: "4", ApprovalID: "", Recipients: []string{"laura@acme.com"}, CreatedAt: now},                  // no human approval
	}
	allowed := func(id string) bool { return id != "a3" }
	got := RecipientHistoryOf(holds, allowed, []string{"LAURA@acme.com", "nuevo@acme.com", "laura@acme.com", " "})
	if len(got) != 2 {
		t.Fatalf("got %+v, want 2 distinct addresses", got)
	}
	if got[0].Address != "laura@acme.com" || got[0].ApprovedCount != 2 || got[0].LastAt == nil || !got[0].LastAt.Equal(now.Add(-72*time.Hour)) {
		t.Fatalf("known recipient = %+v", got[0])
	}
	if got[1].Address != "nuevo@acme.com" || got[1].ApprovedCount != 0 || got[1].LastAt != nil {
		t.Fatalf("new recipient = %+v, want zero history", got[1])
	}
}

func TestMemStoreRecentApprovedHoldsCapsAndFilters(t *testing.T) {
	st := connections.NewMemStore()
	ctx, now := context.Background(), time.Now().UTC()
	put := func(id, org, appr, status string, ago time.Duration) {
		_ = st.PutHold(ctx, connections.Hold{ID: id, OrgID: org, ApprovalID: appr, Status: status, CreatedAt: now.Add(-ago)})
	}
	put("a", "o1", "x", connections.HoldSent, time.Hour)
	put("b", "o1", "x", connections.HoldHeld, 2*time.Hour)
	put("c", "o1", "x", connections.HoldCancelled, 3*time.Hour)
	put("d", "o1", "", connections.HoldSent, 4*time.Hour)
	put("e", "o2", "x", connections.HoldSent, 5*time.Hour)
	put("f", "o1", "x", connections.HoldSent, 500*time.Hour)
	got, _ := st.ListRecentApprovedHolds(ctx, "o1", now.Add(-48*time.Hour), 10)
	if len(got) != 2 || got[0].ID != "a" || got[1].ID != "b" {
		t.Fatalf("got %+v, want a then b", got)
	}
	if got, _ = st.ListRecentApprovedHolds(ctx, "o1", now.Add(-48*time.Hour), 1); len(got) != 1 || got[0].ID != "a" {
		t.Fatalf("limit: %+v", got)
	}
}
