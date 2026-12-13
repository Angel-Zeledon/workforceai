package main

import (
	"context"
	"errors"
	"log/slog"
	"sync"
	"time"

	"aiworkforce/backend/internal/agentid"
	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/controls"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/extagents"
	"aiworkforce/backend/internal/gateway"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/sessiontrace"
	"aiworkforce/backend/internal/slo"
	"aiworkforce/backend/internal/vault"
)

// wireObservability mounts three things that answer «what exactly did that agent do, and was it allowed to»:
//
//   - the identity of every agent (internal/agentid, migration 1270): a short-lived signed credential goes with every call
//     to the company's own MCP or API and to external agents; a paused, killed or retired agent gets none, and what it had
//     is revoked at once;
//   - the trace of one conversation, end to end (internal/sessiontrace);
//   - the SLOs, the error budget and the alerts (internal/slo, migration 1271), and the Prometheus metrics.
//
// Without Postgres everything lives in memory (the demo); with Postgres but without the vault key the identity stays off
// (a signing key must never be stored in the clear).
func wireObservability(ctx context.Context, log *slog.Logger, pg *postgres.Store, store application.Store, rec *application.Recorder, officesSvc *offices.Service,
	ext *extagents.Service, ctl *controls.Service, gw *gateway.Gateway, v *vault.Vault, deps *api.Deps) {
	orgIDs := func(c context.Context) []string {
		if l, ok := store.(application.OrgLister); ok {
			if ids, err := l.ListOrgIDs(c); err == nil {
				return application.WithDefaultOrg(ids, domain.DemoOrgID)
			}
		}
		return []string{domain.DemoOrgID}
	}
	audit := func(c context.Context, org, actor, action, entity, id string, d map[string]any) {
		if rec != nil {
			rec.Audit(application.WithOrg(c, org), domain.AuditLog{Actor: actor, Action: action, Entity: entity, EntityID: id, Details: d})
		}
	}

	// ---- identity ----
	if idsvc := wireAgentIdentity(log, pg, store, officesSvc, ext, ctl, gw, v, orgIDs, audit, deps); idsvc != nil {
		deps.AgentID = idsvc
		go purgeIdentityLoop(ctx, log, idsvc)
	}

	// ---- session trace ----
	if ts, ok := store.(sessiontrace.TraceSource); ok {
		deps.Sessions = &sessiontrace.Builder{Store: store, Traces: ts}
	} else {
		deps.Sessions = &sessiontrace.Builder{Store: store}
	}

	// ---- SLOs ----
	var sst slo.Store = slo.NewMemStore()
	if pg != nil {
		sst = &slo.PG{DB: pg}
	}
	src := slo.StoreSource{Store: store}
	if t, ok := store.(slo.TracesSince); ok {
		src.Traces = t
	}
	svc := slo.New(slo.Config{Store: sst, Source: src, Directory: sloDirectory{offices: officesSvc, store: store}, CacheFor: 30 * time.Second,
		Notify: func(c context.Context, org string, a slo.Alert) {
			audit(c, org, "system:slo", "slo.alert_opened", "slo", a.Scope+":"+a.ScopeID, map[string]any{"kind": a.Kind, "burn": a.Burn, "name": a.Name})
		}})
	deps.SLO = svc
	go evaluateSLOLoop(ctx, log, svc, orgIDs)
}

func wireAgentIdentity(log *slog.Logger, pg *postgres.Store, store application.Store, officesSvc *offices.Service, ext *extagents.Service, ctl *controls.Service,
	gw *gateway.Gateway, v *vault.Vault, orgIDs func(context.Context) []string, audit func(context.Context, string, string, string, string, string, map[string]any),
	deps *api.Deps) *agentid.Service {
	var st agentid.Store = agentid.NewMemStore()
	var sealer agentid.Sealer
	if pg != nil {
		if !v.Enabled() {
			log.Warn("CONNECTIONS_KEK not set: the identity of the agents (signed credentials) is off, a signing key is never stored in the clear")
			return nil
		}
		st = &agentid.PG{DB: pg, OrgIDs: orgIDs}
		sealer = v
	}
	dir := &identityDirectory{store: store, offices: officesSvc, ext: ext, ctl: ctl, cache: map[string]cachedFacts{},
		version: func(c context.Context, org, id string) int {
			if deps.History == nil {
				return 0
			}
			if last, ok, err := deps.History.Store.Last(c, org, id); err == nil && ok {
				return last.Version
			}
			return 0
		}}
	svc := agentid.New(agentid.Config{Store: st, Sealer: sealer, Directory: dir, Audit: audit})

	if gw != nil {
		gw.Identity = func(c context.Context, org, agentID, onBehalfOf, audience string) (string, error) {
			cr, err := svc.Issue(c, org, agentid.IssueRequest{Kind: agentid.KindInternal, Agent: agentID, Audience: audience, OnBehalfOf: onBehalfOf})
			return cr.Token, err
		}
	}
	if ext != nil {
		ext.BindIdentity(func(c context.Context, org string, a extagents.Agent, call extagents.Call) (string, error) {
			if call.CallerKind != "agent" || call.Caller == "" { // a person called directly: there is no agent to identify
				return "", nil
			}
			cr, err := svc.Issue(c, org, agentid.IssueRequest{Kind: agentid.KindInternal, Agent: call.Caller, Audience: "extagent:" + a.ID, OnBehalfOf: call.OnBehalfOf})
			return cr.Token, err
		}, func(c context.Context, org string, a extagents.Agent, why string) {
			svc.RevokeQuietly(c, org, agentid.KindExternal, a.ID, why)
		})
	}
	if ctl != nil {
		prevPause, prevKill := ctl.Hooks.OnAgentPause, ctl.Hooks.OnKillSwitch
		ctl.Hooks.OnAgentPause = func(c context.Context, org, agentID, drain string) {
			svc.RevokeQuietly(c, org, agentid.KindInternal, agentID, "paused")
			if prevPause != nil {
				prevPause(c, org, agentID, drain)
			}
		}
		ctl.Hooks.OnKillSwitch = func(c context.Context, org, level, actor string) {
			if as, err := store.ListAgents(c, org); err == nil {
				for _, a := range as {
					svc.RevokeQuietly(c, org, agentid.KindInternal, a.ID, "kill_switch")
				}
			}
			if prevKill != nil {
				prevKill(c, org, level, actor)
			}
		}
	}
	return svc
}

// identityDirectory tells the identity service what is true of an agent right now. What changes slowly (owner, department,
// version) is kept for half a minute; whether the agent works is read every time.
type identityDirectory struct {
	store   application.Store
	offices *offices.Service
	ext     *extagents.Service
	ctl     *controls.Service
	version func(ctx context.Context, org, id string) int

	mu    sync.Mutex
	cache map[string]cachedFacts
}

type cachedFacts struct {
	at time.Time
	f  agentid.Facts
}

func (d *identityDirectory) Facts(ctx context.Context, org, kind, id string) (agentid.Facts, error) {
	if kind == agentid.KindExternal {
		return d.external(ctx, org, id)
	}
	// whether it works: live, never cached, fail closed
	inactive := ""
	if d.ctl != nil {
		if vd := d.ctl.Check(ctx, org, id, false); !vd.Allowed {
			inactive = "unavailable"
			switch vd.Code {
			case controls.CodeKillSwitch:
				inactive = "killed"
			case controls.CodeAgentPaused:
				inactive = "paused"
			}
		} else if ac, err := d.ctl.Agent(ctx, org, id); err == nil && ac.Control == controls.AgentPaused {
			inactive = "paused"
		}
	}
	a, err := d.store.GetAgent(ctx, org, id) // a retired agent is gone: not found
	if err != nil {
		if errors.Is(err, domain.ErrNotFound) {
			return agentid.Facts{}, agentid.ErrNotFound
		}
		return agentid.Facts{}, err
	}
	key := org + "|" + id
	d.mu.Lock()
	c, ok := d.cache[key]
	d.mu.Unlock()
	if !ok || time.Since(c.at) > 30*time.Second {
		f := agentid.Facts{ID: id, Kind: agentid.KindInternal, Name: a.Name, Purpose: firstNonEmpty(a.Description, a.Title, a.Role)}
		f.Permissions = append(f.Permissions, a.Permissions...)
		for _, t := range a.Tools {
			f.Permissions = append(f.Permissions, "tool:"+t)
		}
		if a.Autonomy != "" {
			f.Permissions = append(f.Permissions, "autonomy:"+a.Autonomy)
		}
		if d.offices != nil {
			if m, err := d.offices.Model(ctx, org); err == nil {
				ea := m.Agent(id)
				f.OfficeID, f.OwnerID = ea.OfficeID, ea.OwnerID
				if o, ok := m.Office(ea.OfficeID); ok {
					f.OfficeName = o.Name
					if ea.OwnerKind != offices.OwnerPerson && len(o.Leads) > 0 {
						f.OwnerID = o.Leads[0]
					}
				}
				if p, ok := m.Person(f.OwnerID); ok {
					f.OwnerName = p.Name
				}
			}
		}
		if d.version != nil {
			f.Version = d.version(ctx, org, id)
		}
		c = cachedFacts{at: time.Now(), f: f}
		d.mu.Lock()
		d.cache[key] = c
		d.mu.Unlock()
	}
	f := c.f
	f.Inactive = inactive
	return f, nil
}

func (d *identityDirectory) external(ctx context.Context, org, id string) (agentid.Facts, error) {
	if d.ext == nil {
		return agentid.Facts{}, agentid.ErrNotFound
	}
	a, err := d.ext.Get(ctx, org, id)
	if err != nil {
		return agentid.Facts{}, agentid.ErrNotFound
	}
	f := agentid.Facts{ID: a.ID, Kind: agentid.KindExternal, Name: a.Name, OfficeID: a.OfficeID, OwnerID: a.OwnerID, OwnerName: a.OwnerName, Purpose: a.Purpose}
	f.Permissions = append(f.Permissions, "platform:"+a.Platform)
	for _, x := range a.Data {
		f.Permissions = append(f.Permissions, "data:"+x)
	}
	for _, x := range a.Actions {
		f.Permissions = append(f.Permissions, "action:"+x)
	}
	if d.offices != nil {
		if m, err := d.offices.Model(ctx, org); err == nil {
			if o, ok := m.Office(a.OfficeID); ok {
				f.OfficeName = o.Name
			}
		}
	}
	switch {
	case a.Killed:
		f.Inactive = "killed"
	case a.Paused:
		f.Inactive = "paused"
	case a.Status != "approved":
		f.Inactive = "not_approved"
	}
	return f, nil
}

// sloDirectory gives the SLOs the departments (with their parents) and the agents (with where they work).
type sloDirectory struct {
	offices *offices.Service
	store   application.Store
}

func (d sloDirectory) Departments(ctx context.Context, org string) (map[string]slo.Dept, error) {
	out := map[string]slo.Dept{}
	if d.offices == nil {
		return out, nil
	}
	m, err := d.offices.Model(ctx, org)
	if err != nil {
		return nil, err
	}
	parent := map[string]string{}
	for _, dp := range m.Departments() {
		parent[dp.ID] = dp.ParentID
	}
	for _, o := range m.Offices() {
		out[o.ID] = slo.Dept{Name: o.Name, ParentID: parent[o.ID]}
	}
	return out, nil
}

func (d sloDirectory) Agents(ctx context.Context, org string) (map[string]slo.AgentRef, error) {
	as, err := d.store.ListAgents(ctx, org)
	if err != nil {
		return nil, err
	}
	var m *offices.Model
	if d.offices != nil {
		if m, err = d.offices.Model(ctx, org); err != nil {
			return nil, err
		}
	}
	out := map[string]slo.AgentRef{}
	for _, a := range as {
		ref := slo.AgentRef{Name: a.Name}
		if m != nil {
			ref.OfficeID = m.Agent(a.ID).OfficeID
		}
		out[a.ID] = ref
	}
	return out, nil
}

// evaluateSLOLoop opens and closes the SLO alerts every five minutes, organization by organization.
func evaluateSLOLoop(ctx context.Context, log *slog.Logger, svc *slo.Service, orgIDs func(context.Context) []string) {
	tick := time.NewTicker(5 * time.Minute)
	defer tick.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
		}
		for _, org := range orgIDs(ctx) {
			if _, err := svc.Evaluate(ctx, org); err != nil {
				log.Warn("slo evaluation", "org", org, "err", err)
			}
		}
	}
}

// purgeIdentityLoop deletes the records of credentials that expired a day ago.
func purgeIdentityLoop(ctx context.Context, log *slog.Logger, svc *agentid.Service) {
	tick := time.NewTicker(time.Hour)
	defer tick.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
		}
		if n, err := svc.Purge(ctx); err != nil {
			log.Warn("identity purge", "err", err)
		} else if n > 0 {
			log.Info("expired credentials purged", "count", n)
		}
	}
}
