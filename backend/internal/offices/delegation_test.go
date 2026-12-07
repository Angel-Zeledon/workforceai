package offices

import (
	"context"
	"errors"
	"slices"
	"testing"

	"aiworkforce/backend/internal/domain"
)

func TestDelegationOffByDefaultAndAudited(t *testing.T) {
	f := newFix(t)
	ctx := context.Background()
	if _, err := f.svc.Enable(ctx, org, admin, "d-legal", Open); err != nil {
		t.Fatal(err)
	}
	if d, err := f.svc.Delegation(ctx, org); err != nil || d != (Delegation{}) {
		t.Fatalf("default = %+v, %v", d, err)
	}
	// ana leads Legal, but nothing is delegated
	if f.svc.LeadMayInvite(ctx, org, "u-ana", "d-legal") || f.svc.LeadMayHire(ctx, org, "u-ana", "d-legal") {
		t.Fatal("nothing delegated yet")
	}
	// a responsible cannot give herself the rights
	if _, err := f.svc.SetDelegation(ctx, org, ana, Delegation{LeadsInvite: true, LeadsHire: true}); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("a responsible changing the delegation: %v", err)
	}
	f.audits = nil
	if _, err := f.svc.SetDelegation(ctx, org, admin, Delegation{LeadsInvite: true}); err != nil {
		t.Fatal(err)
	}
	if !slices.Contains(f.audits, "delegation.changed") {
		t.Fatalf("not audited: %v", f.audits)
	}
	if !f.svc.LeadMayInvite(ctx, org, "u-ana", "d-legal") || f.svc.LeadMayHire(ctx, org, "u-ana", "d-legal") {
		t.Fatal("only invitations were delegated")
	}
	// the department she does not lead, a person who does not lead, and General never qualify
	if f.svc.LeadMayInvite(ctx, org, "u-ana", "d-sales") || f.svc.LeadMayInvite(ctx, org, "u-luis", "d-legal") || f.svc.LeadMayInvite(ctx, org, "u-ana", GeneralID) {
		t.Fatal("a delegation reaches only the departments the person leads")
	}
}
