package auth

import "testing"

// The Finanzas permissions are read only: direction (owner, administrator) holds them; members and viewers do not,
// and none of them is a way to change a plan or a contract.
func TestFinancePermissionsAreReadOnlyAndForDirection(t *testing.T) {
	for _, p := range []Permission{PermBillingRead, PermContractRead} {
		for role, want := range map[Role]bool{RoleOwner: true, RoleAdmin: true, RoleMember: false, RoleViewer: false} {
			if got := role.Has(p); got != want {
				t.Errorf("%s has %s = %v, want %v", role, p, got, want)
			}
		}
	}
	for _, p := range FinancePermissions {
		if p == PermBillingManage || p == PermOrgManage {
			t.Fatalf("Finanzas must not carry %s", p)
		}
	}
	if RoleAdmin.Has(PermBillingManage) {
		t.Fatal("an administrator reads the contract but does not change the plan")
	}
}
