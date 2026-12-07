package postgres

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/agentcatalog"
	"aiworkforce/backend/internal/domain"
)

// Integration test of migration 900 (see store_rls_test.go: TEST_DATABASE_URL). Not run without a database.

func TestAgentCatalogStoreRLSAndOneLiveEntryPerAgent(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &AgentCatalogStore{S: env.Store}
	now := time.Now().UTC().Truncate(time.Millisecond)
	e := agentcatalog.Entry{ID: "cat_1", SourceAgentID: "sales", SourceRole: "sales", Name: "Marco", Title: "Ventas", Summary: "Propuestas", OfficeID: "general",
		Status: agentcatalog.StatusPending, Fingerprint: "fp", TestRunID: "etr_1", TestScore: 100, TestPassed: 3, TestTotal: 3, TestAt: now,
		ProposedBy: "ana", ProposedAt: now, UpdatedAt: now, Uses: []agentcatalog.Usage{}}
	if err := st.Put(ctx, "org-a", e); err != nil {
		t.Fatal(err)
	}
	e.Status, e.DecidedBy, e.DecidedAt = agentcatalog.StatusPublished, "beto", now
	e.Uses = []agentcatalog.Usage{{OfficeID: "ventas", AgentID: "sales_2", By: "beto", At: now}}
	if err := st.Put(ctx, "org-a", e); err != nil {
		t.Fatalf("upsert: %v", err)
	}
	got, err := st.Get(ctx, "org-a", "cat_1")
	if err != nil || got.Status != agentcatalog.StatusPublished || got.DecidedBy != "beto" || len(got.Uses) != 1 || got.Uses[0].AgentID != "sales_2" || got.Fingerprint != "fp" || got.TestPassed != 3 {
		t.Fatalf("get: %+v %v", got, err)
	}
	if _, err := st.Get(ctx, "org-b", "cat_1"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another organization must not see the entry: %v", err)
	}
	if l, _ := st.List(ctx, "org-b"); len(l) != 0 {
		t.Fatalf("another organization lists entries: %+v", l)
	}
	// a second live entry of the same agent is refused; a withdrawn one frees the agent
	dup := e
	dup.ID, dup.Status = "cat_2", agentcatalog.StatusPending
	if err := st.Put(ctx, "org-a", dup); err == nil {
		t.Fatal("two live entries of one agent must be refused")
	}
	e.Status = agentcatalog.StatusWithdrawn
	if err := st.Put(ctx, "org-a", e); err != nil {
		t.Fatal(err)
	}
	if err := st.Put(ctx, "org-a", dup); err != nil {
		t.Fatalf("after withdrawing: %v", err)
	}
	if l, _ := st.List(ctx, "org-a"); len(l) != 2 {
		t.Fatalf("list: %+v", l)
	}
}
