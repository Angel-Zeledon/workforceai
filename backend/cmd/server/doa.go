package main

import (
	"context"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/extapproval"
	"aiworkforce/backend/internal/governance"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/scim"
)

// positionHolders returns, for the position approver of the delegation-of-authority matrix, the people who answer for
// the agents that hold the position (the responsible of each agent). Nobody holds it, or none has a responsible: empty,
// and the approval goes on to the next level of its chain.
func positionHolders(pg *postgres.Store, svc *offices.Service) func(ctx context.Context, org, positionID string) ([]string, error) {
	if pg == nil || svc == nil {
		return nil
	}
	st := &postgres.PositionsStore{S: pg}
	return func(ctx context.Context, org, positionID string) ([]string, error) {
		as, err := st.ListAssignments(ctx, org)
		if err != nil {
			return nil, err
		}
		m, err := svc.Model(ctx, org)
		if err != nil {
			return nil, err
		}
		var out []string
		for _, a := range as {
			if a.PositionID != positionID {
				continue
			}
			if r := m.ResponsibleOf(a.AgentID); r.UserID != "" && !r.Missing {
				out = append(out, r.UserID)
			}
		}
		return out, nil
	}
}

// externalApprovals is the decision of approvals by the company's own system (public API, scope approvals:decide).
func externalApprovals(appr *application.Approvals, store application.Store, authStore auth.Store, sc *scim.Service, pg *postgres.Store, sealer extapproval.Sealer) governance.ExternalApprovals {
	if appr == nil || store == nil || authStore == nil {
		return nil
	}
	svc := &extapproval.Service{Approvals: appr, Store: store,
		Org: func(ctx context.Context) string { return application.OrgFrom(ctx, domain.DemoOrgID) },
		Members: func(ctx context.Context, org string) ([]extapproval.Member, error) {
			ms, err := authStore.ListMembers(ctx, org)
			out := make([]extapproval.Member, 0, len(ms))
			for _, m := range ms {
				out = append(out, extapproval.Member{UserID: m.UserID, Email: m.Email, Role: m.Role})
			}
			return out, err
		}}
	if pg != nil { // idempotent, signed callbacks (migration 1323); the demo keeps them in memory
		svc.Ledger, svc.Signing = &extapproval.PG{DB: pg}, &extapproval.Signing{Store: &extapproval.PG{DB: pg}, Sealer: sealer}
	} else {
		svc.Ledger, svc.Signing = extapproval.NewMemLedger(), &extapproval.Signing{Store: extapproval.NewMemSigning(), Sealer: sealer}
	}
	if sc != nil {
		svc.Scim = func(ctx context.Context, org, id string) (string, error) {
			v, err := sc.Get(ctx, org, id)
			if err != nil || !v.Active {
				return "", err // a deprovisioned person cannot decide anything
			}
			return v.UserID, nil
		}
	}
	return svc
}
