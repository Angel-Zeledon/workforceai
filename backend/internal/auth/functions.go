package auth

import (
	"context"
	"errors"
	"net/http"
	"slices"
)

// Function is a part of the governance of the company that can be given to an administrator on its own, without
// making them an administrator of everything (owner decision 2026-12-07, CLAUDE.md "Dirección"). The owner holds all
// of them. An administrator holds the ones they were given.
type Function string

const (
	// FuncBusiness (Dirección de negocio) sees every department (figures for the private ones), the direction panel
	// and the adoption, and decides what the rules send to direction.
	FuncBusiness Function = "business"
	// FuncPlatform (Administración de la plataforma, TI) runs people, invitations, SSO/SCIM, connections, security
	// settings and API tokens. It decides no business action and reads no department's content.
	FuncPlatform Function = "platform"
	// FuncCompliance (Cumplimiento) holds legal holds, the compliance search and export, the audit log and the review
	// of the AI inventory, and is the one that asks for exceptional access to a private department.
	FuncCompliance Function = "compliance"
	// FuncFinance (Finanzas) runs the contract, plan and billing, the budgets and caps, and the spend reports.
	FuncFinance Function = "finance"
)

// DefaultAdminFunctions are what an administrator holds until the owner changes it (least privilege, owner decision
// 2026-12-07): the business and the platform, exactly what an administrator could do before. Compliance and finance
// are given on purpose.
var DefaultAdminFunctions = []Function{FuncBusiness, FuncPlatform}

// AllFunctions lists the functions in the order the screens show them.
var AllFunctions = []Function{FuncBusiness, FuncPlatform, FuncCompliance, FuncFinance}

// Valid reports whether f is a known function.
func (f Function) Valid() bool { return slices.Contains(AllFunctions, f) }

// NormalizeFunctions drops duplicates, keeps the order of AllFunctions and rejects unknown names.
func NormalizeFunctions(in []Function) ([]Function, error) {
	for _, f := range in {
		if !f.Valid() {
			return nil, errors.New("unknown function")
		}
	}
	out := []Function{}
	for _, f := range AllFunctions {
		if slices.Contains(in, f) {
			out = append(out, f)
		}
	}
	return out, nil
}

// functionGate says which functions open a permission for an ADMINISTRATOR (any one of them is enough). The owner
// passes every gate. A permission that is not here is held by the role alone: a TI administrator cannot decide an
// approval, a finance administrator cannot invite people.
var functionGate = map[Permission][]Function{
	// platform: people, connections, security
	PermMembersInvite:         {FuncPlatform},
	PermMembersManage:         {FuncPlatform},
	PermConnectionsManage:     {FuncPlatform},
	PermConnectionsGrant:      {FuncPlatform},
	PermConnectionsGrantWrite: {FuncPlatform},
	PermConnectionsRevoke:     {FuncPlatform},
	PermConnectionsUsageRead:  {FuncPlatform, FuncFinance},
	PermControlsPause:         {FuncPlatform},
	PermControlsKillSwitch:    {FuncPlatform},
	// company settings: the platform's and the business's
	PermOrgManage: {FuncPlatform, FuncBusiness},
	// business: what the rules send to direction
	PermApprovalsDecide: {FuncBusiness},
	// compliance
	PermAuditRead:        {FuncCompliance, FuncBusiness},
	PermComplianceExport: {FuncCompliance},
	// finance (the owner had it alone: an administrator gets it only on purpose)
	PermBillingManage: {FuncFinance},
	PermBudgetsManage: {FuncFinance},
	// reading the plan, the consumption and the Corporativo contract: finance and the business direction, never
	// an administrator who only runs the platform
	PermBillingRead:  {FuncFinance, FuncBusiness},
	PermContractRead: {FuncFinance, FuncBusiness},
}

// GatedBy returns the functions that open perm for an administrator (nil when the role alone decides).
func GatedBy(perm Permission) []Function { return functionGate[perm] }

// roleCan reports whether a person with this role and these functions holds perm. functions == nil means "not set
// yet": an administrator holds DefaultAdminFunctions. A non-nil empty slice is an administrator with none.
func roleCan(role Role, functions []Function, perm Permission) bool {
	if !role.Has(perm) {
		return false
	}
	gate, gated := functionGate[perm]
	if !gated || role != RoleAdmin {
		return true
	}
	if functions == nil {
		functions = DefaultAdminFunctions
	}
	for _, f := range gate {
		if slices.Contains(functions, f) {
			return true
		}
	}
	return false
}

// EffectiveFunctions are the functions a membership holds: all for the owner, the assigned ones for an
// administrator (all while the owner has not narrowed them), none for anybody else.
func EffectiveFunctions(role Role, set []Function) []Function {
	switch role {
	case RoleOwner:
		return slices.Clone(AllFunctions)
	case RoleAdmin:
		if set == nil {
			return slices.Clone(DefaultAdminFunctions)
		}
		return slices.Clone(set)
	}
	return []Function{}
}

// Can reports whether the membership holds perm (role and function).
func (m Membership) Can(perm Permission) bool { return roleCan(m.Role, m.Functions, perm) }

// HasFunction reports whether the principal holds f: the owner always, an administrator when it was given to them.
func (p Principal) HasFunction(f Function) bool {
	switch p.Role {
	case RoleOwner:
		return true
	case RoleAdmin:
		if p.Functions == nil {
			return slices.Contains(DefaultAdminFunctions, f)
		}
		return slices.Contains(p.Functions, f)
	}
	return false
}

// HasAnyFunction reports whether the principal holds at least one of fs.
func (p Principal) HasAnyFunction(fs ...Function) bool {
	for _, f := range fs {
		if p.HasFunction(f) {
			return true
		}
	}
	return false
}

// SeesAllDepartments reports whether the principal is direction of the business: the owner, or an administrator with
// that function. Only they enter every department and see the direction panel.
func (p Principal) SeesAllDepartments() bool { return p.HasFunction(FuncBusiness) }

// RequireFunction allows the request only for a principal holding at least one of fs (the owner always). Must run
// after Authenticator; fails closed (401) without a principal.
func RequireFunction(fs ...Function) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			p, ok := PrincipalFrom(r.Context())
			if !ok {
				unauthorized(w, "authentication required", "")
				return
			}
			if !p.HasAnyFunction(fs...) {
				writeError(w, http.StatusForbidden, "forbidden", "insufficient function")
				return
			}
			next.ServeHTTP(w, r)
		})
	}
}

// SetMemberFunctions gives an administrator their functions. Rules (checked here, never by the screen): the actor
// holds members:manage; the target is an administrator (the owner has them all, a member or viewer has none);
// nobody changes their own; an administrator only hands out functions they hold themselves and cannot take away one
// they do not hold; the owner hands out any.
func (s *Service) SetMemberFunctions(ctx context.Context, actor Principal, targetUserID string, fns []Function) (Member, error) {
	am, err := s.authorize(ctx, actor, PermMembersManage)
	if err != nil {
		return Member{}, err
	}
	norm, err := NormalizeFunctions(fns)
	if err != nil {
		return Member{}, &ValidationError{Fields: map[string]string{"functions": "unknown function"}}
	}
	tm, err := s.store.GetMembership(ctx, actor.OrgID, targetUserID)
	if err != nil {
		return Member{}, err
	}
	if tm.Role != RoleAdmin {
		return Member{}, &ValidationError{Fields: map[string]string{"user": "only administrators are given functions"}}
	}
	if targetUserID == actor.UserID {
		return Member{}, ErrForbidden
	}
	if am.Role != RoleOwner {
		held := EffectiveFunctions(am.Role, am.Functions)
		for _, f := range norm {
			if !slices.Contains(held, f) {
				return Member{}, ErrForbidden
			}
		}
		for _, f := range EffectiveFunctions(tm.Role, tm.Functions) {
			if !slices.Contains(norm, f) && !slices.Contains(held, f) {
				return Member{}, ErrForbidden
			}
		}
	}
	if err := s.store.SetMemberFunctions(ctx, actor.OrgID, targetUserID, norm); err != nil {
		return Member{}, err
	}
	u, err := s.store.UserByID(ctx, targetUserID)
	if err != nil {
		return Member{}, err
	}
	return Member{UserID: u.ID, Email: u.Email, Name: u.Name, Role: tm.Role, CreatedAt: tm.CreatedAt, Functions: norm}, nil
}

// FunctionHolders lists the members of the organization that hold any of the functions (the owner holds all of them).
// It is for notices addressed by function (for instance, asking IT and compliance to review a request), so it needs no
// permission of its own: the caller decides what to do with the list.
func (s *Service) FunctionHolders(ctx context.Context, org string, fns ...Function) ([]Member, error) {
	ms, err := s.store.ListMembers(ctx, org)
	if err != nil {
		return nil, err
	}
	var out []Member
	for _, m := range ms {
		for _, f := range fns {
			if slices.Contains(m.Functions, f) {
				out = append(out, m)
				break
			}
		}
	}
	return out, nil
}

// MemberLabel is how a member is named in a notice: their name, or their e-mail ("" when they are not a member).
func (s *Service) MemberLabel(ctx context.Context, org, userID string) string {
	ms, err := s.store.ListMembers(ctx, org)
	if err != nil {
		return ""
	}
	for _, m := range ms {
		if m.UserID == userID {
			if m.Name != "" {
				return m.Name
			}
			return m.Email
		}
	}
	return ""
}
