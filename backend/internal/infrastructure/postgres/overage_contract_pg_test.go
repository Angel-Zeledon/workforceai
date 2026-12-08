package postgres

import (
	"context"
	"os"
	"testing"
)

// Migration 1031: the requests for an extra amount accept the scope 'contract'; the down migration removes them and
// restores the old constraint.
func TestPGOverageContractScope(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	owner := env.owner(t)
	ins := `INSERT INTO budget_overage_requests (id, org_id, scope, scope_id, period_start) VALUES ($1,'org-a',$2,'org-a', now())`
	if _, err := owner.Exec(ctx, ins, "o1", "contract"); err != nil {
		t.Fatalf("scope contract must be accepted: %v", err)
	}
	if _, err := owner.Exec(ctx, ins, "o2", "nope"); err == nil {
		t.Fatal("an unknown scope must be refused")
	}
	down, err := os.ReadFile("../../../migrations/down/1031_overage_contract_scope_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := owner.Exec(ctx, string(down)); err != nil {
		t.Fatalf("down: %v", err)
	}
	if _, err := owner.Exec(ctx, ins, "o3", "contract"); err == nil {
		t.Fatal("after the down migration the scope contract is refused again")
	}
	up, err := migrationsFS.ReadFile("migrations/1031_overage_contract_scope.sql")
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ {
		if _, err := owner.Exec(ctx, string(up)); err != nil {
			t.Fatalf("up %d: %v", i, err)
		}
	}
}
