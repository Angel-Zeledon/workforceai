package main

import (
	"context"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/offices"
)

// wireModelAccess tells the model policy whose department rules a call follows (application.ModelPolicyService.AccessFor).
// It is installed before the resumed requests run: until the departments are known, a company with rules gets no answers.
// placements is the org chart (person -> department); nil without one.
func wireModelAccess(mp *application.ModelPolicyService, svc *offices.Service, placements func(ctx context.Context, org string) (map[string]string, error)) {
	if mp == nil || svc == nil {
		return
	}
	mp.OfficeTree = api.OfficeTree(svc)
	mp.PersonOffices = func(ctx context.Context, org, user string) ([]string, error) {
		m, err := svc.Model(ctx, org)
		if err != nil {
			return nil, err
		}
		if placements != nil {
			place, err := placements(ctx, org)
			if err != nil {
				return nil, err
			}
			known := map[string]bool{}
			for _, o := range m.Offices() {
				known[o.ID] = true
			}
			// a department without an office of its own follows the nearest one above that has it
			for d, i := place[user], 0; d != "" && i < 64; d, i = m.ParentOf(d), i+1 {
				if known[d] {
					return []string{d}, nil
				}
			}
		}
		return m.MemberOfficesOf(user), nil
	}
	mp.AgentOffice = func(ctx context.Context, org, agentID string) (string, error) {
		m, err := svc.Model(ctx, org)
		if err != nil {
			return "", err
		}
		return m.Agent(agentID).OfficeID, nil
	}
}
