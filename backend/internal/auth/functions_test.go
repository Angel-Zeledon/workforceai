package auth

import (
	"context"
	"errors"
	"testing"
)

func TestFunctionGatesForAdministrators(t *testing.T) {
	cases := []struct {
		name string
		p    Principal
		perm Permission
		want bool
	}{
		{"owner keeps everything", Principal{Role: RoleOwner, Functions: []Function{}}, PermBillingManage, true},
		{"admin not narrowed yet keeps what it had", Principal{Role: RoleAdmin}, PermMembersInvite, true},
		{"admin not set cannot bill (only the owner could)", Principal{Role: RoleAdmin}, PermBillingManage, false},
		{"admin not set cannot export for compliance", Principal{Role: RoleAdmin}, PermComplianceExport, false},
		{"admin not set still decides approvals", Principal{Role: RoleAdmin}, PermApprovalsDecide, true},
		{"admin not set still reads the audit log", Principal{Role: RoleAdmin}, PermAuditRead, true},
		{"TI invites people", Principal{Role: RoleAdmin, Functions: []Function{FuncPlatform}}, PermMembersInvite, true},
		{"TI does not decide business approvals", Principal{Role: RoleAdmin, Functions: []Function{FuncPlatform}}, PermApprovalsDecide, false},
		{"TI does not read the audit log", Principal{Role: RoleAdmin, Functions: []Function{FuncPlatform}}, PermAuditRead, false},
		{"TI does not export for compliance", Principal{Role: RoleAdmin, Functions: []Function{FuncPlatform}}, PermComplianceExport, false},
		{"business decides approvals", Principal{Role: RoleAdmin, Functions: []Function{FuncBusiness}}, PermApprovalsDecide, true},
		{"business does not invite", Principal{Role: RoleAdmin, Functions: []Function{FuncBusiness}}, PermMembersInvite, false},
		{"compliance reads audit and exports", Principal{Role: RoleAdmin, Functions: []Function{FuncCompliance}}, PermComplianceExport, true},
		{"compliance does not touch billing", Principal{Role: RoleAdmin, Functions: []Function{FuncCompliance}}, PermBillingManage, false},
		{"finance sets budgets and billing", Principal{Role: RoleAdmin, Functions: []Function{FuncFinance}}, PermBudgetsManage, true},
		{"finance bills", Principal{Role: RoleAdmin, Functions: []Function{FuncFinance}}, PermBillingManage, true},
		{"finance does not manage people", Principal{Role: RoleAdmin, Functions: []Function{FuncFinance}}, PermMembersManage, false},
		{"admin with none holds only the ungated", Principal{Role: RoleAdmin, Functions: []Function{}}, PermAgentsWrite, true},
		{"admin with none cannot invite", Principal{Role: RoleAdmin, Functions: []Function{}}, PermMembersInvite, false},
		{"a member never holds an admin permission", Principal{Role: RoleMember, Functions: []Function{FuncPlatform}}, PermMembersInvite, false},
	}
	for _, c := range cases {
		if got := c.p.Can(c.perm); got != c.want {
			t.Errorf("%s: Can(%s) = %v, want %v", c.name, c.perm, got, c.want)
		}
	}
	if (Principal{Role: RoleAdmin, Functions: []Function{FuncPlatform}}).HasFunction(FuncBusiness) {
		t.Error("a TI administrator must not count as direction of the business")
	}
	if !(Principal{Role: RoleOwner}).SeesAllDepartments() || (Principal{Role: RoleMember}).SeesAllDepartments() {
		t.Error("only the owner and business administrators see every department")
	}
}

func TestSetMemberFunctionsRules(t *testing.T) {
	e := newEnv(t)
	ctx := context.Background()
	owner := e.register(t, "owner@acme.test", "Acme")
	adm1 := e.addUserTo(t, owner, "ti@acme.test", RoleAdmin)
	adm2 := e.addUserTo(t, owner, "fin@acme.test", RoleAdmin)
	mem := e.addUserTo(t, owner, "emp@acme.test", RoleMember)
	op := Principal{UserID: owner.User.ID, OrgID: owner.OrgID, Role: RoleOwner}
	a1 := Principal{UserID: adm1, OrgID: owner.OrgID, Role: RoleAdmin}

	m, err := e.svc.SetMemberFunctions(ctx, op, adm1, []Function{FuncPlatform, FuncPlatform})
	if err != nil || len(m.Functions) != 1 || m.Functions[0] != FuncPlatform {
		t.Fatalf("owner gives TI: %v %v", m.Functions, err)
	}
	// the change reaches the next request: the principal carries it
	sess, err := e.svc.Login(ctx, LoginInput{Email: "ti@acme.test", Password: goodPW, OrgID: owner.OrgID}, ClientMeta{})
	if err != nil {
		t.Fatal(err)
	}
	p, err := e.svc.Authenticate(ctx, sess.AccessToken)
	if err != nil || !p.HasFunction(FuncPlatform) || p.HasFunction(FuncCompliance) {
		t.Fatalf("principal functions: %v %v", p.Functions, err)
	}
	if _, err := e.svc.SetMemberFunctions(ctx, op, adm1, []Function{"magic"}); err == nil {
		t.Error("an unknown function was accepted")
	}
	if _, err := e.svc.SetMemberFunctions(ctx, op, mem, []Function{FuncPlatform}); err == nil {
		t.Error("a plain member was given functions")
	}
	if _, err := e.svc.SetMemberFunctions(ctx, a1, adm1, []Function{FuncPlatform, FuncFinance}); !errors.Is(err, ErrForbidden) {
		t.Errorf("an administrator changed their own functions: %v", err)
	}
	// TI may hand out only what TI holds
	if _, err := e.svc.SetMemberFunctions(ctx, a1, adm2, []Function{FuncFinance}); !errors.Is(err, ErrForbidden) {
		t.Errorf("TI gave a function it does not hold: %v", err)
	}
	if _, err := e.svc.SetMemberFunctions(ctx, a1, adm2, []Function{FuncPlatform}); err != nil {
		// the target still holds the rest (not narrowed yet) that TI cannot take away
		if !errors.Is(err, ErrForbidden) {
			t.Fatal(err)
		}
	}
	// a role change starts from the default again
	if err := e.svc.ChangeMemberRole(ctx, op, adm1, RoleMember); err != nil {
		t.Fatal(err)
	}
	if err := e.svc.ChangeMemberRole(ctx, op, adm1, RoleAdmin); err != nil {
		t.Fatal(err)
	}
	ms, _ := e.svc.ListMembers(ctx, op)
	for _, x := range ms {
		if x.UserID == adm1 && len(x.Functions) != len(DefaultAdminFunctions) {
			t.Errorf("a promoted administrator starts with business and platform: %v", x.Functions)
		}
		if x.UserID == mem && len(x.Functions) != 0 {
			t.Errorf("a member lists functions: %v", x.Functions)
		}
	}
}
