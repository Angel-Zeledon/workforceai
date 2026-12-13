package main

import (
	"context"
	"errors"
	"strings"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/orgchart"
	"aiworkforce/backend/internal/policy"
)

// deptPath returns the path root..id of a department ("" or unknown = nil).
func deptPath(byID map[string]orgchart.Department, id string) []string {
	var rev []string
	seen := map[string]bool{}
	for id != "" && !seen[id] {
		d, ok := byID[id]
		if !ok {
			break
		}
		seen[id] = true
		rev = append(rev, d.ID)
		id = d.ParentID
	}
	out := make([]string, 0, len(rev))
	for i := len(rev) - 1; i >= 0; i-- {
		out = append(out, rev[i])
	}
	return out
}

// wireAccessRequester tells the access rules (RBAC + ABAC) who is asking, from what the server knows: the platform role
// and the functions of the membership, the kind of person, whether they head a department, and the department of the
// person and of the agent as a path down the tree (so "this branch" works). Whatever cannot be read is an error, never
// a guess: the rules then treat the person as unreadable and fail towards supervision.
func wireAccessRequester(p *application.PolicyService, authStore auth.Store, chart *orgchart.Service, kindOf func(ctx context.Context, org, user string) (string, error)) {
	if p == nil || authStore == nil {
		return
	}
	p.SetRequesterResolver(func(ctx context.Context, org, user string, agent domain.Agent) (policy.Requester, error) {
		r := policy.Requester{ID: user}
		var byID map[string]orgchart.Department
		var deps []orgchart.Department
		if chart != nil && chart.Store != nil {
			ds, err := chart.Store.ListDepartments(ctx, org)
			if err != nil {
				return policy.Requester{}, err
			}
			deps = ds
			byID = make(map[string]orgchart.Department, len(ds))
			for _, d := range ds {
				byID[d.ID] = d
			}
			if agent.Department != nil {
				for _, d := range ds {
					if strings.EqualFold(strings.TrimSpace(d.Name), strings.TrimSpace(*agent.Department)) || d.ID == *agent.Department {
						r.AgentDeptPath = deptPath(byID, d.ID)
						break
					}
				}
			}
		}
		if user == "" {
			return r, nil
		}
		m, err := authStore.GetMembership(ctx, org, user)
		if err != nil && !errors.Is(err, auth.ErrNotFound) {
			return policy.Requester{}, err
		}
		if err == nil {
			r.Roles = []string{string(m.Role)}
			for _, f := range auth.EffectiveFunctions(m.Role, m.Functions) {
				r.Functions = append(r.Functions, string(f))
			}
		}
		for _, d := range deps {
			if d.Head.ID == user {
				r.Roles = append(r.Roles, "lead")
				break
			}
		}
		if kindOf != nil {
			k, err := kindOf(ctx, org, user)
			if err != nil {
				return policy.Requester{}, err
			}
			r.Kind = k
		}
		if chart != nil && chart.Store != nil {
			ps, err := chart.Store.ListPlacements(ctx, org)
			if err != nil {
				return policy.Requester{}, err
			}
			for _, pl := range ps {
				if pl.UserID == user {
					r.DeptPath = deptPath(byID, pl.DepartmentID)
					break
				}
			}
		}
		return r, nil
	})
}
