package postgres

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/offices"
)

// Lead delegation (migration 842): off when there is no row, saved per organization, isolated by tenant.
func TestPGLeadDelegation(t *testing.T) {
	st := testStore(t).Store
	seedOrg(t, st, "org-a")
	seedOrg(t, st, "org-b")
	o, ctx := &OfficesStore{S: st}, context.Background()
	if d, err := o.GetDelegation(ctx, "org-a"); err != nil || d != (offices.Delegation{}) {
		t.Fatalf("no row = %+v, %v", d, err)
	}
	if err := o.PutDelegation(ctx, "org-a", offices.Delegation{LeadsInvite: true}); err != nil {
		t.Fatal(err)
	}
	if err := o.PutDelegation(ctx, "org-a", offices.Delegation{LeadsInvite: true, LeadsHire: true}); err != nil {
		t.Fatal(err)
	}
	if d, _ := o.GetDelegation(ctx, "org-a"); !d.LeadsInvite || !d.LeadsHire {
		t.Fatalf("org-a = %+v", d)
	}
	if d, _ := o.GetDelegation(ctx, "org-b"); d != (offices.Delegation{}) {
		t.Fatalf("another organization sees %+v", d)
	}
}
