package main

import (
	"context"
	"log/slog"
	"time"

	"aiworkforce/backend/internal/accessreview"
	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/directory"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/governance"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/scim"
)

// wireDirectory connects the directory from the identity provider (internal/directory, migration 1230) and the access
// reviews (internal/accessreview, migration 1231) to SCIM, SSO and the offices. It needs the offices; without them
// nothing is mounted. It returns the hook the federated sign-in calls with the department and manager of the token
// (nil when there is no directory). Without Postgres everything lives in memory (demo).
func wireDirectory(ctx context.Context, log *slog.Logger, deps *api.Deps, pg *postgres.Store, store application.Store, rec *application.Recorder,
	officesSvc *offices.Service, authStore auth.Store, conns *connections.Service, idw *identityWiring) func(context.Context, auth.FederatedIdentity, string) {
	if officesSvc == nil || idw == nil {
		return nil
	}
	audit := func(c context.Context, org, actor, action string, d map[string]any) {
		rec.Audit(application.WithOrg(c, org), domain.AuditLog{Actor: actor, Action: action, Entity: "identity", EntityID: org, Details: d})
	}
	var ds directory.Store = directory.NewMemStore()
	var rs accessreview.Store = accessreview.NewMemStore()
	if pg != nil {
		ds, rs = pg.Directory(), pg.AccessReviews()
	}
	dir := &directory.Service{Store: ds, Offices: officesSvc, Audit: audit,
		Members: func(c context.Context, org string) ([]directory.Member, error) {
			ms, err := authStore.ListMembers(c, org)
			out := make([]directory.Member, 0, len(ms))
			for _, m := range ms {
				out = append(out, directory.Member{UserID: m.UserID, Email: m.Email})
			}
			return out, err
		},
		ExternalIDs: idw.scim.ExternalIDs}
	if pg != nil {
		// a leaver's API tokens stop working at once (the ones they created for the company's own systems)
		tokens := &governance.TokenService{Store: &governance.PgStore{DB: pg, Pool: pg.Pool()}}
		dir.RevokeCredentials = func(c context.Context, org, user string) (int, error) {
			all, err := tokens.Store.List(c, org)
			if err != nil {
				return 0, err
			}
			n := 0
			for _, t := range all {
				if t.CreatedBy == user && t.RevokedAt == nil {
					if err := tokens.Store.Revoke(c, org, t.ID, time.Now().UTC()); err != nil {
						return n, err
					}
					n++
				}
			}
			return n, nil
		}
	}
	if conns != nil {
		// a leaver's own logins to MCP servers and custom APIs are closed at the server and deleted
		prevC := dir.RevokeCredentials
		dir.RevokeCredentials = func(c context.Context, org, user string) (int, error) {
			n := 0
			if prevC != nil {
				var err error
				if n, err = prevC(c, org, user); err != nil {
					return n, err
				}
			}
			k, err := conns.RevokeUser(c, org, user)
			return n + k, err
		}
	}
	if ex := deps.ExtDocs; ex != nil {
		// a leaver's personal accounts (Microsoft 365, Google Drive) are closed at the source and deleted
		prev := dir.RevokeCredentials
		dir.RevokeCredentials = func(c context.Context, org, user string) (int, error) {
			n := 0
			if prev != nil {
				var err error
				if n, err = prev(c, org, user); err != nil {
					return n, err
				}
			}
			k, err := ex.RevokeUser(c, org, user)
			return n + k, err
		}
	}
	idw.scim.SetDirectory(dir)
	idw.scim.SetAccess(scim.OfficeAccess{Offices: officesSvc, Auth: authStore}) // what the custom SCIM groups grant
	idw.sso.SetClaimNames(func(c context.Context, org string) (string, string) {
		s, err := dir.GetSettings(c, org)
		if err != nil {
			return "", ""
		}
		return s.DepartmentClaim, s.ManagerClaim
	})
	deps.Directory = dir

	ar := &accessreview.Service{Store: rs, Offices: officesSvc, Audit: audit}
	if conns != nil {
		ar.Connections = connectorGrants{conns}
	}
	deps.AccessReviews = ar
	if lister, ok := store.(application.OrgLister); ok {
		go func() { // the deadline of the campaigns: revoke or escalate what nobody certified
			t := time.NewTicker(time.Hour)
			defer t.Stop()
			for {
				if ids, err := lister.ListOrgIDs(ctx); err == nil {
					for _, org := range ids {
						if rep, err := ar.Sweep(ctx, org); err != nil {
							log.Warn("access reviews sweep", "org", org, "err", err)
						} else if rep != (accessreview.SweepReport{}) {
							log.Info("access reviews sweep", "org", org, "escalated", rep.Escalated, "revoked", rep.Revoked, "expired", rep.Expired, "closed", rep.Closed)
						}
					}
				}
				select {
				case <-ctx.Done():
					return
				case <-t.C:
				}
			}
		}()
	}
	return func(c context.Context, id auth.FederatedIdentity, userID string) {
		dir.FromFederated(c, id.OrgID, userID, id.Department, id.Manager)
	}
}

// connectorGrants gives the access reviews the connectors each agent holds.
type connectorGrants struct{ c *connections.Service }

func (g connectorGrants) GrantsOf(ctx context.Context, org, agentID string) ([]accessreview.Grant, error) {
	as, err := g.c.AgentConnections(ctx, org, agentID)
	if err != nil {
		return nil, err
	}
	out := make([]accessreview.Grant, 0, len(as))
	for _, a := range as {
		out = append(out, accessreview.Grant{ConnectionID: a.Connection.ID, Name: a.Connection.Label, Capabilities: a.Grant.Capabilities})
	}
	return out, nil
}

func (g connectorGrants) Revoke(ctx context.Context, org, connectionID, agentID, actor string) error {
	return g.c.RevokeGrant(ctx, org, connectionID, agentID, actor)
}
