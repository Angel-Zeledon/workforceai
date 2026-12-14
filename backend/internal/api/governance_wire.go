package api

import (
	"cmp"
	"context"
	"net/http"
	"slices"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/compliance"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/governance"
	"aiworkforce/backend/internal/legalhold"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/publicapi"
	"aiworkforce/backend/internal/webhooks"
)

// GovernanceDeps are the collaborators of the governance endpoints (internal/governance). Optional: when
// Deps.Governance is nil nothing is mounted. See docs/architecture/governance.md.
type GovernanceDeps struct {
	Tokens    *governance.TokenService
	Admin     governance.AdminStore
	Reports   governance.ReportStore
	Retention governance.RetentionStore
	Purger    *governance.Purger
	Webhooks  *webhooks.Service
	Audit     governance.AuditSource // nil when the audit trail is not configured
	// OnLimitChange (optional) runs after a department limit changed.
	OnLimitChange func()
	// LimitGuard and AfterLimit (optional) keep the budget split of the department tree (internal/branch).
	LimitGuard func(ctx context.Context, org, dept string, usd float64) error
	AfterLimit func(ctx context.Context, org, dept, actor string)
	// PeriodStart (optional) is the start of the budget period (month or fiscal year); nil = the calendar month.
	PeriodStart func(ctx context.Context, org string) time.Time
	// Holds, Compliance and Delegates (optional, Postgres only): legal holds, the compliance search and export, and
	// the administrators the owner allowed to use them.
	Holds      *legalhold.Service
	Compliance *compliance.Service
	Delegates  governance.DelegateStore
	// Directory (optional) resolves the real departments (offices): spend, reports and budgets group by them.
	Directory governance.Directory
	// ExternalApprovals (optional) lets the company's own system decide approvals through the public API (scope
	// approvals:decide; internal/extapproval).
	ExternalApprovals governance.ExternalApprovals
}

// governanceHandler adapts the router to the governance package (tenancy, permissions, audit).
func (s *server) governanceHandler() *governance.Handler {
	g := s.Governance
	h := &governance.Handler{
		Tokens: g.Tokens, Admin: g.Admin, Reports: g.Reports, Retention: g.Retention, Purger: g.Purger, Webhooks: g.Webhooks, Audit: g.Audit, OnLimitChange: g.OnLimitChange, LimitGuard: g.LimitGuard, AfterLimit: g.AfterLimit, PeriodStart: g.PeriodStart, Directory: g.Directory,
		Holds: g.Holds, Compliance: g.Compliance, Delegates: g.Delegates, Approvals: g.ExternalApprovals, PublicExtra: s.publicRoutes,
		PublicAuthExtra: s.publicAuthExtra, PublicIntercept: s.publicIntercept,
		Env: governance.Env{
			Org:    s.org,
			Actor:  func(r *http.Request) string { return application.ActorFrom(r.Context(), "user") },
			Decode: s.decode,
			Fail:   s.fail,
			Audit: func(ctx context.Context, org, actor, action, entity, id string, details map[string]any) {
				if s.Rec != nil {
					s.Rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: entity, EntityID: id, Details: details})
				}
			},
			Admin:          s.requireRole(auth.RoleAdmin),
			Owner:          s.requireRole(auth.RoleOwner),
			Platform:       s.requireFunction(auth.FuncPlatform),
			Finance:        s.requireFunction(auth.FuncFinance),
			Legal:          s.requireFunction(auth.FuncCompliance, auth.FuncBusiness), // what an administrator could do before
			AfterDelegates: s.mirrorDelegates,
			GuardQuery:     s.guardPrivateSearch,
			Metrics:        s.can(auth.PermMetricsRead),
			AuditRead:      s.can(auth.PermAuditRead),
			// The compliance search and export: the owner (compliance:export) and the administrators the owner allowed.
			Compliance:    s.complianceGuard(),
			CanCompliance: s.canCompliance,
			WithOrg: func(ctx context.Context, org, actor string) context.Context {
				return application.WithActor(application.WithOrg(ctx, org), actor)
			},
			SeesAllPeople: func(r *http.Request) bool {
				if !s.AuthEnabled {
					return true
				}
				p, ok := auth.PrincipalFrom(r.Context())
				return ok && p.Role.Rank() >= auth.RoleAdmin.Rank() && p.HasAnyFunction(auth.FuncBusiness, auth.FuncFinance)
			},
			// usage by name only when the company recorded its legal basis (compliance function; usage-detail)
			PersonDetail: func(r *http.Request) bool { return s.Outcomes == nil || s.usageDetail(r).Enabled },
			Person:       func(r *http.Request) string { return application.PersonFrom(r.Context()) },
		},
		Leads: func(r *http.Request) []string {
			if g.Directory == nil {
				return nil
			}
			return g.Directory.LeadOf(r.Context(), s.org(r), s.viewer(r).UserID)
		},
		Policies: func(ctx context.Context, org string) (map[string]any, error) {
			out := map[string]any{}
			if s.OrgConfig != nil {
				if v, err := s.OrgConfig.Rules(ctx); err == nil {
					out["approval_rules"] = v
				}
			}
			if s.ModelPolicy != nil {
				if v, err := s.ModelPolicy.Get(ctx); err == nil {
					out["model_policy"] = v
				}
			}
			return out, nil
		},
	}
	return h
}

// canCompliance reports whether the caller may search and export for the legal department: the owner always, an
// administrator only with the function Cumplimiento (it replaces the old per-person delegation).
func (s *server) canCompliance(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	if !ok {
		return false
	}
	return p.Can(auth.PermComplianceExport)
}

func (s *server) complianceGuard() func(http.Handler) http.Handler {
	if !s.AuthEnabled {
		return passthrough
	}
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if !s.canCompliance(r) {
				codeErr(w, http.StatusForbidden, "forbidden", "the compliance search and export are for the owner, or an administrator with the function Cumplimiento")
				return
			}
			next.ServeHTTP(w, r)
		})
	}
}

// mountGovernance registers /governance/* (admin console, reports, retention, tokens, webhooks).
func (s *server) mountGovernance(r chi.Router) {
	if s.Governance == nil {
		return
	}
	s.governanceHandler().Mount(r)
}

// mountPublicAPI registers the token-authenticated API at /api/public/v1. It sits outside the user-session
// group on purpose: bearer tokens are not JWTs and carry their own scopes and organization.
func (s *server) mountPublicAPI(r chi.Router) {
	if s.Governance == nil || s.Governance.Tokens == nil {
		return
	}
	r.Mount("/api/public/v1", s.governanceHandler().PublicRouter(publicBackend{s}))
	r.Handle("/api/public/openapi.json", publicapi.SpecHandler()) // the OpenAPI 3.1 description (public: it holds no data)
	s.mountPublicOAuth(r)                                         // the token endpoint of the OAuth flow of the apps (public)
}

// publicRoutes adds every extra route of the public API: observability and the routes that run as a person.
func (s *server) publicRoutes(r chi.Router, need func(scope string) func(http.Handler) http.Handler) {
	s.publicObservability(r, need)
	s.publicAsUser(r, need)
}

// publicBackend serves the public API with the same services as the web app, under the organization bound to
// the context by the token middleware.
type publicBackend struct{ s *server }

func (b publicBackend) org(ctx context.Context) string {
	return application.OrgFrom(ctx, b.s.Cfg.OrgID)
}

// scope (D3) is the work rule of the public API. A token is the organization's: it records who created it, not a
// person it acts for, so no department's membership comes with it. It reads like an administrator outside every
// private department: the work of their agents is left out (their activity blanked, their requests and reports gone)
// and the rest, requests still being planned included, stays. An unreadable offices model fails closed.
func (b publicBackend) scope(ctx context.Context) *workScope {
	ws := &workScope{s: b.s, ctx: ctx, org: b.org(ctx), loaded: true, v: offices.Viewer{Admin: true},
		agents: map[string][]string{}, seen: map[string]bool{}}
	if b.s.Offices == nil || !b.s.AuthEnabled {
		return ws
	}
	m, err := b.s.Offices.Model(ctx, ws.org)
	switch {
	case err != nil:
		ws.err = err
	case m.Restricted():
		ws.m = m
	}
	return ws
}

func (b publicBackend) Agents(ctx context.Context) (any, error) {
	v, err := b.s.Queries.Agents(ctx)
	if err != nil {
		return nil, err
	}
	ws := b.scope(ctx)
	for i := range v {
		v[i] = ws.liveAgent(v[i])
	}
	return list(v), ws.err
}
func (b publicBackend) Requests(ctx context.Context) (any, error) {
	v, err := b.s.Store.ListRequests(ctx, b.org(ctx))
	if err != nil {
		return nil, err
	}
	ws := b.scope(ctx)
	if err := ws.indexAll(); err != nil {
		return nil, err
	}
	v = slices.DeleteFunc(v, func(x domain.Request) bool { return !ws.request(x.ID) })
	return list(v), ws.err
}
func (b publicBackend) Request(ctx context.Context, id string) (any, error) {
	d, err := b.s.Queries.RequestDetail(ctx, id)
	if err != nil {
		return nil, err
	}
	ws := b.scope(ctx)
	if ws.index(d.Tasks); !ws.request(d.ID) {
		return nil, cmp.Or(ws.err, notFound("request", d.ID))
	}
	d.Tasks = list(d.Tasks)
	return d, nil
}
func (b publicBackend) Submit(ctx context.Context, text string, capUSD float64) (string, error) {
	return b.s.Orch.Submit(application.WithBudgetCap(ctx, capUSD), text)
}
func (b publicBackend) Reports(ctx context.Context) (any, error) {
	v, err := b.s.Store.ListReports(ctx, b.org(ctx))
	if err != nil {
		return nil, err
	}
	ws := b.scope(ctx)
	if err := ws.indexAll(); err != nil {
		return nil, err
	}
	v = slices.DeleteFunc(v, func(x domain.Report) bool { return !ws.request(x.RequestID) })
	return list(v), ws.err
}
func (b publicBackend) Report(ctx context.Context, id string) (any, error) {
	v, err := b.s.Store.GetReport(ctx, b.org(ctx), id)
	if err != nil {
		return nil, err
	}
	if ws := b.scope(ctx); !ws.request(v.RequestID) {
		return nil, cmp.Or(ws.err, notFound("report", v.ID))
	}
	return v, nil
}

// mirrorDelegates keeps the old compliance delegation (PUT /governance/compliance/delegates, owner only) and the function
// Cumplimiento in step: the people named gain it, the ones no longer named lose it (administrators only).
func (s *server) mirrorDelegates(r *http.Request, ids []string) {
	p, ok := auth.PrincipalFrom(r.Context())
	if !ok || s.Auth == nil {
		return
	}
	ms, err := s.Auth.ListMembers(r.Context(), p)
	if err != nil {
		return
	}
	for _, m := range ms {
		if m.Role != auth.RoleAdmin {
			continue
		}
		has := slices.Contains(m.Functions, auth.FuncCompliance)
		want := slices.Contains(ids, m.UserID)
		if has == want {
			continue
		}
		next := slices.DeleteFunc(slices.Clone(m.Functions), func(f auth.Function) bool { return f == auth.FuncCompliance })
		if want {
			next = append(next, auth.FuncCompliance)
		}
		_, _ = s.Auth.SetMemberFunctions(r.Context(), p, m.UserID, next)
	}
}
