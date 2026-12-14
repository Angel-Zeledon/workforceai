package postgres

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/agentbuilder"
	"aiworkforce/backend/internal/domain"
)

// Integration test of migration 1610 (see store_rls_test.go: TEST_DATABASE_URL). Not run without a database.

func TestAgentBuilderStoreRLSAndClaim(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &AgentBuilderStore{S: env.Store}
	now := time.Now().UTC().Truncate(time.Millisecond)
	d := agentbuilder.Draft{ID: "agd_1", OfficeID: "legal", Origin: "import:custom_gpt", Status: agentbuilder.StatusProposed,
		Spec:      agentbuilder.Spec{Name: "Revisor", Purpose: "Revisa", Instructions: "Lee.", Tools: []agentbuilder.ToolRef{{ConnectionID: "c1", Capability: "files.read"}}},
		Knowledge: []agentbuilder.KnowledgeItem{{Name: "guia.pdf"}},
		Proposed:  []agentbuilder.ProposedConnection{{Name: "pay", Method: "POST", Risk: "WRITE", Status: "needs_admin_approval"}},
		Unmapped:  []agentbuilder.Unmapped{{Code: "model_ignored", Field: "model"}}, Findings: []agentbuilder.Finding{{Code: "external_url", Severity: "warn", Field: "instructions"}},
		CreatedBy: "luis", CreatedAt: now, UpdatedAt: now, ProposedBy: "luis", ProposedAt: &now}
	if err := st.Put(ctx, "org-a", d); err != nil {
		t.Fatal(err)
	}
	got, err := st.Get(ctx, "org-a", "agd_1")
	if err != nil || got.Spec.Name != "Revisor" || len(got.Spec.Tools) != 1 || len(got.Proposed) != 1 || got.Proposed[0].Status != "needs_admin_approval" ||
		len(got.Knowledge) != 1 || len(got.Findings) != 1 || got.ProposedAt == nil {
		t.Fatalf("get: %+v %v", got, err)
	}
	if _, err := st.Get(ctx, "org-b", "agd_1"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another organization must not see the draft: %v", err)
	}
	if l, _ := st.List(ctx, "org-b", ""); len(l) != 0 {
		t.Fatalf("another organization lists drafts: %+v", l)
	}
	// the claim is a compare-and-swap: only the first one wins
	claim := got
	claim.Status = agentbuilder.StatusCreating
	if err := st.Transition(ctx, "org-a", claim, agentbuilder.StatusProposed); err != nil {
		t.Fatal(err)
	}
	if err := st.Transition(ctx, "org-a", claim, agentbuilder.StatusProposed); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("a second claim must lose: %v", err)
	}
	if err := st.Transition(ctx, "org-a", agentbuilder.Draft{ID: "nope"}, agentbuilder.StatusProposed); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("missing draft: %v", err)
	}
	if l, _ := st.List(ctx, "org-a", "legal"); len(l) != 1 {
		t.Fatalf("list: %+v", l)
	}
}
