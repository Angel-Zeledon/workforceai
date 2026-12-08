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
	// an administrator changes the plan only with Finanzas, and one who only runs the platform does not even read
	// the contract (functions.go)
	if roleCan(RoleAdmin, []Function{FuncBusiness, FuncPlatform}, PermBillingManage) {
		t.Fatal("an administrator without Finanzas changes the plan")
	}
	if !roleCan(RoleAdmin, []Function{FuncFinance}, PermBillingManage) {
		t.Fatal("Finanzas does not change the plan")
	}
	for _, p := range []Permission{PermBillingRead, PermContractRead} {
		if roleCan(RoleAdmin, []Function{FuncPlatform}, p) {
			t.Fatalf("an IT-only administrator holds %s", p)
		}
		if !roleCan(RoleAdmin, []Function{FuncBusiness}, p) || !roleCan(RoleAdmin, []Function{FuncFinance}, p) {
			t.Fatalf("direction or Finanzas lacks %s", p)
		}
	}
}
