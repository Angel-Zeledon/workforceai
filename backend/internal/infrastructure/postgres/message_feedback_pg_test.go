package postgres

import (
	"context"
	"errors"
	"os"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/feedback"
)

// Integration test of migration 910 (see store_rls_test.go: TEST_DATABASE_URL). Not run without a database.

func TestFeedbackStoreVotesRLSAndDown(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &FeedbackStore{S: env.Store}
	now := time.Now().UTC().Truncate(time.Millisecond)
	v := feedback.Vote{ID: "fb_1", MessageID: "m1", ConversationID: "agent:sales", AgentID: "sales", OfficeID: "general", UserID: "u1",
		Value: feedback.Down, Reason: feedback.ReasonIncomplete, Comment: "faltó", Prompt: "¿precio?", CreatedAt: now, UpdatedAt: now}
	if _, err := st.Put(ctx, "org-a", v); err != nil {
		t.Fatal(err)
	}
	if err := st.SetCase(ctx, "org-a", "fb_1", "etc_1"); err != nil {
		t.Fatal(err)
	}
	// the same person votes again on the same message: one row, same id, the case link survives an identical down vote
	v2 := v
	v2.ID = "fb_other"
	v2.Comment = "faltó más"
	got, err := st.Put(ctx, "org-a", v2)
	if err != nil || got.ID != "fb_1" || got.CaseID != "etc_1" || got.Comment != "faltó más" {
		t.Fatalf("upsert: %+v %v", got, err)
	}
	v2.Value, v2.Reason = feedback.Up, ""
	if got, _ = st.Put(ctx, "org-a", v2); got.Value != feedback.Up || got.CaseID != "" {
		t.Fatalf("changing to up: %+v", got)
	}
	if mine, _ := st.Mine(ctx, "org-a", "u1", "agent:sales"); len(mine) != 1 {
		t.Fatalf("mine: %+v", mine)
	}
	if _, err := st.Get(ctx, "org-b", "fb_1"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another organization reads the vote: %v", err)
	}
	if l, _ := st.Since(ctx, "org-b", now.Add(-time.Hour)); len(l) != 0 {
		t.Fatalf("another organization lists votes: %+v", l)
	}
	if l, _ := st.Since(ctx, "org-a", now.Add(-time.Hour)); len(l) != 1 {
		t.Fatalf("since: %+v", l)
	}
	if err := st.Delete(ctx, "org-a", "u1", "m1"); err != nil {
		t.Fatal(err)
	}
	if l, _ := st.Since(ctx, "org-a", now.Add(-time.Hour)); len(l) != 0 {
		t.Fatalf("after delete: %+v", l)
	}
	down, err := os.ReadFile("../../../migrations/down/910_message_feedback_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := env.owner(t).Exec(ctx, string(down)); err != nil {
		t.Fatalf("down: %v", err)
	}
}
