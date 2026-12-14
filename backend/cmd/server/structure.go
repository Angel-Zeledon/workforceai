package main

import (
	"context"
	"errors"
	"log/slog"
	"slices"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/membership"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/orgchart"
	"aiworkforce/backend/internal/projectteams"
	"aiworkforce/backend/internal/sharedsvc"
)

// wireStructure installs what goes beyond the department tree (docs/auditoria-negocio/estructura-y-personas.md #6, #7, #8):
// kinds of person with a sponsor and an end date (migration 1310), secondary departments (1311), cross-department project
// teams (1312) and shared services (1313). It runs right after the offices (it feeds their model) and before the
// resumed work, so the approvals already know who may decide what. The gate that closes an ended access is installed on
// the auth service by the caller (gate). A timer closes behind the end dates (sessions, offices, teams) every minute.
func wireStructure(ctx context.Context, log *slog.Logger, pg *postgres.Store, store application.Store, authStore auth.Store, chart *orgchart.Service,
	rec *application.Recorder, osvc *offices.Service, orch *application.Orchestrator, deps *api.Deps, policySvc *application.PolicyService) {
	if osvc == nil || authStore == nil {
		return
	}
	var (
		ms membership.Store   = membership.NewMemStore()
		ts projectteams.Store = projectteams.NewMemStore()
		ss sharedsvc.Store    = sharedsvc.NewMemStore()
	)
	if pg != nil {
		ms, ts, ss = &membership.PgStore{DB: pg}, &projectteams.PgStore{DB: pg}, &sharedsvc.PgStore{DB: pg}
	}
	audit := func(entity string) func(ctx context.Context, org, actor, action, id string, d map[string]any) {
		return func(c context.Context, org, actor, action, id string, d map[string]any) {
			rec.Audit(application.WithOrg(c, org), domain.AuditLog{Actor: actor, Action: action, Entity: entity, EntityID: id, Details: d})
		}
	}
	role := func(c context.Context, org, user string) (string, error) {
		m, err := authStore.GetMembership(c, org, user)
		if errors.Is(err, auth.ErrNotFound) {
			return "", nil
		}
		return string(m.Role), err
	}
	pending := offices.ApprovalPolicy{Svc: osvc}
	mem := &membership.Service{Store: ms, Hooks: membership.Hooks{
		Role: role,
		OfficeExists: func(c context.Context, org, office string) bool {
			m, err := osvc.Model(c, org)
			if err != nil {
				return false
			}
			_, ok := m.Office(office)
			return ok
		},
		MakeViewer: func(c context.Context, org, user string) error {
			return authStore.SetMemberRole(c, org, user, auth.RoleViewer)
		},
		DemoteLeads: osvc.DemoteLeads,
		AddToOffice: func(c context.Context, org, user, office, r string) error {
			return osvc.Join(c, org, "", office, user, r)
		},
		RemoveFromOffice: osvc.Leave,
		PendingFor: func(c context.Context, org, user string) []string {
			aps, err := store.ListApprovals(application.WithOrg(c, org), org, string(domain.ApprovalPending))
			if err != nil {
				return nil
			}
			var out []string
			for _, ap := range aps {
				if slices.Contains(pending.Approvers(c, org, ap), user) {
					out = append(out, ap.ID)
				}
			}
			return out
		},
		Audit: audit("member"),
	}}
	teams := &projectteams.Service{Store: ts, Hooks: projectteams.Hooks{
		Kind: mem.KindOf,
		IsMember: func(c context.Context, org, user string) bool {
			r, err := role(c, org, user)
			return err == nil && r != ""
		},
		IsAdmin: func(c context.Context, org, user string) bool {
			r, err := role(c, org, user)
			return err == nil && (r == string(auth.RoleOwner) || r == string(auth.RoleAdmin))
		},
		CanLendAgent: func(c context.Context, org, user, agentID string) bool {
			m, err := osvc.Model(c, org)
			if err != nil {
				return false
			}
			v := offices.Viewer{UserID: user}
			if r, err := role(c, org, user); err == nil {
				v.Admin = r == string(auth.RoleOwner) || r == string(auth.RoleAdmin)
			}
			return m.CanAdministerAgent(v, agentID)
		},
		Changed: osvc.Invalidate,
		Audit:   audit("project_team"),
	}}
	mem.Hooks.Offboard = func(c context.Context, org, user string) error {
		if _, err := osvc.DropMemberships(c, org, user); err != nil {
			return err
		}
		if _, err := teams.RemoveUserEverywhere(c, org, user); err != nil {
			return err
		}
		return authStore.RevokeOrgUserTokens(c, org, user, time.Now().UTC())
	}
	mem.Hooks.Notify = func(c context.Context, org, to, subject, kind string, n int) {
		audit("member")(c, org, "system", "member.sponsor_notice", subject, map[string]any{"sponsor": to, "kind": kind, "n": n})
	}
	shared := &sharedsvc.Registry{Store: ss, Audit: audit("office")}

	// the offices model reads the kinds (an ended access is dropped, a guest sees only what was shared) and the teams
	osvc.SetStructure(func(c context.Context, org string) (map[string]offices.ProfileInfo, error) {
		ps, err := mem.List(c, org)
		out := make(map[string]offices.ProfileInfo, len(ps))
		for _, p := range ps {
			out[p.UserID] = offices.ProfileInfo{Kind: p.Kind, EndsAt: p.EndsAt}
		}
		return out, err
	}, func(c context.Context, org string) ([]offices.TeamUse, error) {
		us, err := teams.TeamUse(c, org)
		out := make([]offices.TeamUse, 0, len(us))
		for _, u := range us {
			out = append(out, offices.TeamUse{AgentID: u.AgentID, UserID: u.UserID, Until: u.Until})
		}
		return out, err
	})
	orch.SetKindPolicy(mem)                                      // a guest decides no approval; a contractor none about money
	wireAccessRequester(policySvc, authStore, chart, mem.KindOf) // who asks, for the RBAC + ABAC access rules

	deps.Membership, deps.Teams, deps.Shared = mem, teams, shared
	if chart != nil {
		primaryOf := func(c context.Context, org, user string) string {
			ps, err := chart.Store.ListPlacements(c, org)
			if err != nil {
				return ""
			}
			for _, p := range ps {
				if p.UserID == user {
					return p.DepartmentID
				}
			}
			return ""
		}
		deps.PrimaryOffice = primaryOf
		// when a sponsor leaves, the people they answered for go to the leader of their department (then the ones above)
		mem.Hooks.LeadersOf = func(c context.Context, org, person, leaver string) []string {
			m, err := osvc.Model(c, org)
			if err != nil {
				return nil
			}
			var out []string
			for _, dept := range []string{primaryOf(c, org, person), primaryOf(c, org, leaver)} {
				for d, depth := dept, 0; d != "" && depth < 32; d, depth = m.ParentOf(d), depth+1 {
					out = append(out, m.NamedLeaders(d)...)
				}
			}
			return out
		}
	}

	lister, ok := store.(application.OrgLister)
	if !ok {
		return
	}
	go func() {
		t := time.NewTicker(time.Minute)
		defer t.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-t.C:
				ids, err := lister.ListOrgIDs(ctx)
				if err != nil {
					continue
				}
				for _, id := range ids {
					if _, err := mem.Sweep(ctx, id); err != nil {
						log.Warn("end dates: sweep of people failed", "org", id, "err", err)
					}
					if _, err := teams.Sweep(ctx, id); err != nil {
						log.Warn("end dates: sweep of project teams failed", "org", id, "err", err)
					}
				}
			}
		}
	}()
}

// sharedServiceRebill maps the work request of every request to a shared service to the department that asked for it:
// what the work cost is charged there («Imputación»), not to the service. It reads the services and the requests when
// asked (they are wired after the chargeback), and gives nothing while either is off.
func sharedServiceRebill(deps *api.Deps) func(ctx context.Context, org string) map[string]string {
	return func(ctx context.Context, org string) map[string]string {
		if deps.Shared == nil || deps.Xreq == nil {
			return nil
		}
		services, err := deps.Shared.List(ctx, org)
		if err != nil || len(services) == 0 {
			return nil
		}
		reqs, err := deps.Xreq.Store.ListRequests(ctx, org)
		if err != nil {
			return nil
		}
		out := map[string]string{}
		for _, q := range reqs {
			if q.WorkRequestID == "" {
				continue
			}
			for _, sv := range services {
				if sv.OfficeID == q.ToOffice {
					out[q.WorkRequestID] = q.FromOffice
				}
			}
		}
		return out
	}
}
