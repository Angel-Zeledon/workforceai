package offices

import (
	"context"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

// NoOtherApprover (application.SoleApproverPolicy) reports whether nobody but the requester could decide the
// approval: nobody else in its approver chain (they see the work, reach its minimum role) and, when the chain is
// empty (today's rules), no other admin or owner who sees it and reaches the minimum role. A person away with a
// substitute does not count, their substitute does. It fails closed: when anything cannot be read, or the roles are
// unknown, it answers false and the normal rule («el que pide no aprueba») applies.
func (p ApprovalPolicy) NoOtherApprover(ctx context.Context, org string, a domain.Approval) bool {
	if p.Roles == nil {
		return false
	}
	m, err := p.model(ctx, org)
	if err != nil {
		return false
	}
	roles, err := p.roles(ctx, org)
	if err != nil || len(roles) == 0 {
		return false
	}
	if m != nil {
		groups, err := p.chain(ctx, org, m, a)
		if err != nil || len(groups) > 0 {
			return false // somebody else is an approver (any level of the chain)
		}
	}
	need := max(policy.RoleRank("admin"), policy.RoleRank(a.RequiredRole))
	for u, role := range roles {
		if u == "" || u == a.RequestedBy || policy.RoleRank(role) < need {
			continue
		}
		if m != nil && !p.sees(ctx, org, m, Viewer{UserID: u}, a) {
			continue
		}
		return false
	}
	return true
}
