package governance

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/compliance"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/legalhold"
	"aiworkforce/backend/internal/webhooks"
)

// Env adapts the host router: tenancy, permissions, JSON decoding and the audit trail. The package never
// reads the organization from a request body or a query string.
type Env struct {
	Org    func(r *http.Request) string
	Actor  func(r *http.Request) string
	Decode func(w http.ResponseWriter, r *http.Request, dst any) error
	Fail   func(w http.ResponseWriter, err error)
	// Audit writes one audit entry (metadata only) for org.
	Audit func(ctx context.Context, org, actor, action, entity, entityID string, details map[string]any)
	// Guards. Admin: owner or admin. Owner: owner only. Metrics: may read cost. AuditRead: may read the audit trail.
	Admin, Owner, Metrics, AuditRead func(http.Handler) http.Handler
	// Platform (TI: API tokens, webhooks), Finance (department limits) and Legal (legal holds, compliance) are the guards
	// of the functions of direction; nil falls back to Admin.
	Platform, Finance, Legal func(http.Handler) http.Handler
	// GuardQuery (optional) may refuse a compliance search or export (a private department needs an exceptional access).
	GuardQuery func(r *http.Request, q compliance.Query) (compliance.Query, error)
	// AfterDelegates (optional) runs after the compliance delegates changed: the old delegation is now the function
	// Cumplimiento, so the host mirrors it there.
	AfterDelegates func(r *http.Request, userIDs []string)
	// Compliance guards the search and the export of the legal department: the owner, and the administrators the
	// owner allowed. nil = owner only. CanCompliance tells the screen whether the caller has it.
	Compliance    func(http.Handler) http.Handler
	CanCompliance func(r *http.Request) bool
	// WithOrg binds an organization and an actor to a context (public API requests).
	WithOrg func(ctx context.Context, org, actor string) context.Context
	// SeesAllPeople (E0, optional) reports whether the caller may see the costs of every person
	// (by=person); otherwise the report keeps the caller's own row only. nil = everybody may.
	SeesAllPeople func(r *http.Request) bool
	// PersonDetail (optional) reports whether the company recorded the legal basis for usage by name: without it the
	// by=person report keeps each person's own row only, whoever asks. nil = allowed.
	PersonDetail func(r *http.Request) bool
	// Person (E0, optional) is the caller's person id (the key of their own by=person row).
	Person func(r *http.Request) string
}

// Handler serves the administration endpoints (Mount) and the public API (PublicRouter).
type Handler struct {
	Env       Env
	Tokens    *TokenService
	Admin     AdminStore
	Reports   ReportStore
	Retention RetentionStore
	Purger    *Purger
	Webhooks  *webhooks.Service // optional
	Audit     AuditSource       // optional
	// Policies returns the read-only policy overview shown in the console (approval rules, model policy...).
	Policies func(ctx context.Context, org string) (map[string]any, error)
	Now      func() time.Time
	// OnLimitChange (optional) is called after a department limit changed (wakes the calls paused on it).
	OnLimitChange func()
	// LimitGuard (optional) refuses a limit that breaks the allocation of the department tree (a department never gets
	// more than the one above it allows, nor less than what is allocated under it); AfterLimit (optional) runs after it
	// was written, to carry a change of a department that splits its budget down to its children.
	LimitGuard func(ctx context.Context, org, dept string, usd float64) error
	AfterLimit func(ctx context.Context, org, dept, actor string)
	// PeriodStart (optional) is the start of the budget period of the organization (month or fiscal year) the spend of
	// the departments counts from; nil = the calendar month.
	PeriodStart func(ctx context.Context, org string) time.Time
	// Holds (optional) are the legal holds; Compliance (optional) the search and export; Delegates (optional) the
	// administrators the owner allowed to use them.
	Holds      *legalhold.Service
	Compliance *compliance.Service
	Delegates  DelegateStore
	// Directory (optional) resolves the real departments (offices) and where each agent works. Without it the
	// console falls back to the old free-text tag.
	Directory Directory
	// Leads (optional) lists the departments the caller leads (the leader sees the budget of their office).
	Leads func(r *http.Request) []string
	// Approvals (optional) lets the company's own system decide an approval through the public API (scope
	// approvals:decide). Without it the two routes are not mounted.
	Approvals ExternalApprovals
	// PublicExtra (optional) adds routes to the token-authenticated public API without the governance package knowing
	// them (the introspection of agent credentials, the metrics). need(scope) is the scope guard of the API: the route
	// runs only for a token that holds the scope, and the organization of the request is the one of the token.
	PublicExtra func(r chi.Router, need func(scope string) func(http.Handler) http.Handler)
	// PublicAuthExtra (optional) authenticates the bearers the token service does not know (the keys and OAuth tokens of
	// the apps of internal/publicapi). handled=false: not one of theirs, the token service decides.
	PublicAuthExtra func(ctx context.Context, bearer string) (org string, t APIToken, handled bool, err error)
	// PublicIntercept (optional) may answer an authenticated request itself (a sandbox key answers with sample data and never
	// reaches the organization's data). true = answered.
	PublicIntercept func(w http.ResponseWriter, r *http.Request, org string, t APIToken) bool
}

// reports is the ledger the console reads: by department it follows the real office of each agent.
func (h *Handler) reports() ReportStore {
	if h.Directory != nil {
		return DeptReports{Inner: h.Reports, Dir: h.Directory}
	}
	return h.Reports
}

func (h *Handler) now() time.Time {
	if h.Now != nil {
		return h.Now().UTC()
	}
	return time.Now().UTC()
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func (h *Handler) fail(w http.ResponseWriter, err error) {
	status := 0
	switch {
	case errors.Is(err, ErrInvalid), errors.Is(err, webhooks.ErrInvalid), errors.Is(err, domain.ErrInvalid):
		status = http.StatusBadRequest
	case errors.Is(err, ErrNotFound), errors.Is(err, webhooks.ErrNotFound), errors.Is(err, domain.ErrNotFound):
		status = http.StatusNotFound
	case errors.Is(err, domain.ErrConflict):
		status = http.StatusConflict
	case errors.Is(err, ErrTokenLimit), errors.Is(err, webhooks.ErrLimit):
		status = http.StatusConflict
	case errors.Is(err, webhooks.ErrNoEncryption):
		status = http.StatusServiceUnavailable
	case errors.Is(err, ErrTooLarge):
		status = http.StatusRequestEntityTooLarge
	}
	if status == 0 {
		h.Env.Fail(w, err)
		return
	}
	writeJSON(w, status, map[string]string{"error": err.Error()})
}

func (h *Handler) audit(r *http.Request, action, entity, id string, details map[string]any) {
	if h.Env.Audit != nil {
		h.Env.Audit(r.Context(), h.Env.Org(r), h.Env.Actor(r), action, entity, id, details)
	}
}

// Mount registers the console endpoints under /governance.
func (h *Handler) Mount(r chi.Router) {
	e := h.Env
	for _, g := range []*func(http.Handler) http.Handler{&e.Platform, &e.Finance, &e.Legal} {
		if *g == nil {
			*g = e.Admin
		}
	}
	h.Env = e
	r.Route("/governance", func(r chi.Router) {
		r.With(e.Admin).Get("/overview", h.overview)
		r.With(e.Admin).Get("/policies", h.policies)
		r.Get("/departments/mine", h.myDepartments)
		r.With(e.Finance).Put("/departments/limit", h.putDepartmentLimit)
		r.With(e.Metrics).Get("/reports/usage", h.usageReport)
		if h.Audit != nil {
			r.With(e.AuditRead).Get("/audit/export", h.auditExport)
		}
		r.With(e.Admin).Get("/retention", h.getRetention)
		r.With(e.Owner).Put("/retention", h.putRetention)
		r.With(e.Admin).Post("/retention/preview", h.previewRetention)
		r.With(e.Owner).Post("/retention/run", h.runRetention)
		h.mountLegal(r)
		r.With(e.Platform).Get("/tokens", h.listTokens)
		r.With(e.Platform).Post("/tokens", h.createToken)
		r.With(e.Platform).Delete("/tokens/{id}", h.revokeToken)
		if h.Webhooks != nil {
			r.With(e.Platform).Get("/webhooks", h.listWebhooks)
			r.With(e.Platform).Post("/webhooks", h.createWebhook)
			r.With(e.Platform).Delete("/webhooks/{id}", h.deleteWebhook)
			r.With(e.Platform).Put("/webhooks/{id}/active", h.setWebhookActive)
			r.With(e.Platform).Post("/webhooks/{id}/test", h.testWebhook)
			r.With(e.Platform).Get("/webhooks/{id}/deliveries", h.webhookDeliveries)
		}
	})
}

// ---- overview, departments, limits ----

func monthStart(now time.Time) time.Time {
	return time.Date(now.Year(), now.Month(), 1, 0, 0, 0, 0, time.UTC)
}

// periodStart is where the spend of the budget period counts from.
func (h *Handler) periodStart(ctx context.Context, org string) time.Time {
	if h.PeriodStart != nil {
		return h.PeriodStart(ctx, org)
	}
	return monthStart(h.now())
}

func (h *Handler) overview(w http.ResponseWriter, r *http.Request) {
	org := h.Env.Org(r)
	agents, err := h.Admin.AgentSpend(r.Context(), org, h.periodStart(r.Context(), org))
	if err != nil {
		h.fail(w, err)
		return
	}
	depts, err := h.departments(r.Context(), org, agents)
	if err != nil {
		h.fail(w, err)
		return
	}
	pol, err := h.Retention.GetPolicy(r.Context(), org)
	if err != nil {
		h.fail(w, err)
		return
	}
	toks, err := h.Tokens.Store.List(r.Context(), org)
	if err != nil {
		h.fail(w, err)
		return
	}
	active := 0
	for _, t := range toks {
		if t.Active(h.now()) {
			active++
		}
	}
	hooks := 0
	if h.Webhooks != nil {
		if eps, err := h.Webhooks.Store.ListEndpoints(r.Context(), org); err == nil {
			hooks = len(eps)
		}
	}
	writeJSON(w, 200, map[string]any{
		"month_start": h.periodStart(r.Context(), org), "agents": agents, "departments": depts, "retention": pol,
		"tokens_active": active, "webhooks": hooks,
	})
}

func (h *Handler) policies(w http.ResponseWriter, r *http.Request) {
	org := h.Env.Org(r)
	out := map[string]any{}
	if h.Policies != nil {
		p, err := h.Policies(r.Context(), org)
		if err != nil {
			h.fail(w, err)
			return
		}
		for k, v := range p {
			out[k] = v
		}
	}
	pol, err := h.Retention.GetPolicy(r.Context(), org)
	if err != nil {
		h.fail(w, err)
		return
	}
	out["retention"] = pol
	out["scopes"] = AllScopes
	out["webhook_events"] = webhooks.AllEvents
	writeJSON(w, 200, out)
}

// departments builds the department table: every office with its spend of the month, its budget and its agents.
// agents come straight from the store; their Department is rewritten to the id of their real department.
func (h *Handler) departments(ctx context.Context, org string, agents []AgentSpend) ([]DepartmentSpend, error) {
	limits, err := h.Admin.DepartmentLimits(ctx, org)
	if err != nil {
		return nil, err
	}
	if h.Directory == nil {
		return Overview(agents, limits), nil
	}
	depts, err := h.Directory.Departments(ctx, org)
	if err != nil {
		return nil, err
	}
	placed := make([]AgentSpend, 0, len(agents))
	for _, a := range agents {
		if d, ok := h.Directory.DepartmentOf(ctx, org, a.ID, a.Department); ok {
			a.Department = d.ID
			placed = append(placed, a)
		}
	}
	return OverviewOffices(depts, placed, limits), nil
}

// myDepartments is what a department leader sees: the budget of the offices they lead (the direction sees all).
// Read only: the budget is edited by owner and admins.
func (h *Handler) myDepartments(w http.ResponseWriter, r *http.Request) {
	org := h.Env.Org(r)
	all := h.Env.SeesAllPeople == nil || h.Env.SeesAllPeople(r)
	var mine []string
	if !all && h.Leads != nil {
		mine = h.Leads(r)
	}
	if !all && len(mine) == 0 {
		writeJSON(w, http.StatusForbidden, map[string]string{"error": "forbidden"})
		return
	}
	agents, err := h.Admin.AgentSpend(r.Context(), org, h.periodStart(r.Context(), org))
	if err != nil {
		h.fail(w, err)
		return
	}
	all2, err := h.departments(r.Context(), org, agents)
	if err != nil {
		h.fail(w, err)
		return
	}
	out := []DepartmentSpend{}
	for _, d := range all2 {
		if all || slices.Contains(mine, d.ID) {
			out = append(out, d)
		}
	}
	writeJSON(w, 200, map[string]any{"month_start": h.periodStart(r.Context(), org), "departments": out, "can_edit": all})
}

func (h *Handler) putDepartmentLimit(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Department string  `json:"department"`
		MonthlyUSD float64 `json:"monthly_usd"` // 0 removes the limit
	}
	if err := h.Env.Decode(w, r, &body); err != nil {
		h.fail(w, err)
		return
	}
	d, err := NormalizeDepartment(body.Department)
	if err != nil || d == "" {
		h.fail(w, fmt.Errorf("%w: office is required", ErrInvalid))
		return
	}
	if h.Directory != nil { // the budget belongs to a real office, identified by its id
		known, err := h.Directory.Departments(r.Context(), h.Env.Org(r))
		if err != nil {
			h.fail(w, err)
			return
		}
		if !slices.ContainsFunc(known, func(x DeptRef) bool { return x.ID == d }) {
			h.fail(w, fmt.Errorf("%w: office does not exist", ErrNotFound))
			return
		}
	}
	if body.MonthlyUSD < 0 || body.MonthlyUSD > 1e9 || body.MonthlyUSD != body.MonthlyUSD {
		h.fail(w, fmt.Errorf("%w: monthly_usd must be between 0 and 1e9", ErrInvalid))
		return
	}
	if h.LimitGuard != nil {
		if err := h.LimitGuard(r.Context(), h.Env.Org(r), d, body.MonthlyUSD); err != nil {
			h.fail(w, err)
			return
		}
	}
	if err := h.Admin.SetDepartmentLimit(r.Context(), h.Env.Org(r), d, body.MonthlyUSD, h.Env.Actor(r)); err != nil {
		h.fail(w, err)
		return
	}
	if h.AfterLimit != nil {
		h.AfterLimit(r.Context(), h.Env.Org(r), d, h.Env.Actor(r))
	}
	if h.OnLimitChange != nil {
		h.OnLimitChange()
	}
	h.audit(r, "governance.department_limit_set", "department", d, map[string]any{"monthly_usd": body.MonthlyUSD})
	writeJSON(w, 200, map[string]any{"department": d, "monthly_usd": body.MonthlyUSD})
}

// ---- reports ----

func parseWhen(v string) (*time.Time, error) {
	if v == "" {
		return nil, nil
	}
	for _, layout := range []string{time.RFC3339Nano, "2006-01-02"} {
		if t, err := time.Parse(layout, v); err == nil {
			t = t.UTC()
			return &t, nil
		}
	}
	return nil, fmt.Errorf("%w: %q is not an RFC 3339 timestamp or a YYYY-MM-DD date", ErrInvalid, v)
}

// buildUsage parses by/from/to. A plain date in "to" includes that whole day.
func (h *Handler) buildUsage(r *http.Request) (UsageReport, error) {
	q := r.URL.Query()
	from, err := parseWhen(q.Get("from"))
	if err != nil {
		return UsageReport{}, err
	}
	to, err := parseWhen(q.Get("to"))
	if err != nil {
		return UsageReport{}, err
	}
	if to != nil && len(q.Get("to")) == len("2006-01-02") {
		t := to.AddDate(0, 0, 1)
		to = &t
	}
	by := q.Get("by")
	if by == "" {
		by = ByAgent
	}
	return BuildUsageReport(r.Context(), h.reports(), h.Env.Org(r), by, from, to, h.now())
}

func (h *Handler) usageReport(w http.ResponseWriter, r *http.Request) {
	rep, err := h.buildUsage(r)
	if err != nil {
		h.fail(w, err)
		return
	}
	if rep.By == ByPerson && (h.Env.SeesAllPeople != nil && !h.Env.SeesAllPeople(r) || h.Env.PersonDetail != nil && !h.Env.PersonDetail(r)) {
		me := ""
		if h.Env.Person != nil {
			me = h.Env.Person(r)
		}
		rep.OnlyPerson(me) // each person sees their own costs; owners and admins see everybody's
	}
	if strings.EqualFold(r.URL.Query().Get("format"), "csv") {
		w.Header().Set("Content-Type", "text/csv; charset=utf-8")
		w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="usage-by-%s-%s.csv"`, rep.By, h.now().Format("20060102")))
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		if err := rep.WriteCSV(w); err == nil {
			h.audit(r, "governance.usage_exported", "usage", rep.By, map[string]any{"rows": len(rep.Rows)})
		}
		return
	}
	writeJSON(w, 200, rep)
}

// ---- audit export ----

func (h *Handler) auditExport(w http.ResponseWriter, r *http.Request) {
	v := r.URL.Query()
	q := domain.AuditQuery{Actor: v.Get("actor"), Action: v.Get("type"), Entity: v.Get("entity"), RequestID: v.Get("request_id")}
	var err error
	if q.From, err = parseWhen(v.Get("from")); err != nil {
		h.fail(w, err)
		return
	}
	if q.To, err = parseWhen(v.Get("to")); err != nil {
		h.fail(w, err)
		return
	}
	if q.To != nil && len(v.Get("to")) == len("2006-01-02") {
		t := q.To.AddDate(0, 0, 1)
		q.To = &t
	}
	if q.From != nil && q.To != nil && !q.From.Before(*q.To) {
		h.fail(w, fmt.Errorf("%w: from must be before to", ErrInvalid))
		return
	}
	_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(15 * time.Minute))
	started := false
	err = ExportAudit(r.Context(), h.Audit, h.Env.Org(r), q, v.Get("format"), h.now(), w, func(x AuditExport) {
		started = true
		hd := w.Header()
		hd.Set("Content-Type", x.ContentType)
		hd.Set("Content-Disposition", fmt.Sprintf(`attachment; filename="%s"`, x.Filename))
		hd.Set("Cache-Control", "no-store")
		hd.Set("X-Content-Type-Options", "nosniff")
		names := make([]string, 0, len(x.Headers))
		for k, val := range x.Headers {
			hd.Set(k, val)
			names = append(names, k)
		}
		hd.Set("Access-Control-Expose-Headers", strings.Join(names, ", ")) // lets the console read the verification
	})
	if err != nil {
		if !started {
			h.fail(w, err)
		}
		return
	}
}

// ---- retention ----

func (h *Handler) getRetention(w http.ResponseWriter, r *http.Request) {
	pol, err := h.Retention.GetPolicy(r.Context(), h.Env.Org(r))
	if err != nil {
		h.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"policy": pol, "min_days": map[string]int{"chats": MinChatsDays, "files": MinFilesDays, "audit": MinAuditDays}, "max_days": MaxDays,
		"audit_purge_supported": false})
}

func (h *Handler) putRetention(w http.ResponseWriter, r *http.Request) {
	var body RetentionPolicy
	if err := h.Env.Decode(w, r, &body); err != nil {
		h.fail(w, err)
		return
	}
	if err := body.Validate(); err != nil {
		h.fail(w, err)
		return
	}
	org := h.Env.Org(r)
	if h.Purger != nil && h.Purger.Protected[org] && body.Enabled {
		h.fail(w, fmt.Errorf("%w: the shared demo organization cannot have a retention policy", ErrInvalid))
		return
	}
	body.LastRunAt, body.LastResult = nil, nil
	if err := h.Retention.PutPolicy(r.Context(), org, body, h.Env.Actor(r)); err != nil {
		h.fail(w, err)
		return
	}
	h.audit(r, "retention.policy_set", "org", org, map[string]any{"enabled": body.Enabled, "chats_days": body.ChatsDays, "files_days": body.FilesDays, "audit_days": body.AuditDays})
	pol, _ := h.Retention.GetPolicy(r.Context(), org)
	writeJSON(w, 200, map[string]any{"policy": pol})
}

func (h *Handler) previewRetention(w http.ResponseWriter, r *http.Request) {
	org := h.Env.Org(r)
	pol, err := h.Retention.GetPolicy(r.Context(), org)
	if err != nil {
		h.fail(w, err)
		return
	}
	res, err := h.Purger.Preview(r.Context(), org, pol)
	if err != nil {
		h.fail(w, err)
		return
	}
	writeJSON(w, 200, res)
}

func (h *Handler) runRetention(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Confirm bool `json:"confirm"`
	}
	if err := h.Env.Decode(w, r, &body); err != nil || !body.Confirm {
		h.fail(w, fmt.Errorf("%w: confirm must be true", ErrInvalid))
		return
	}
	org := h.Env.Org(r)
	pol, err := h.Retention.GetPolicy(r.Context(), org)
	if err != nil {
		h.fail(w, err)
		return
	}
	if !pol.Enabled {
		h.fail(w, fmt.Errorf("%w: the policy is switched off", ErrInvalid))
		return
	}
	res, err := h.Purger.RunNow(r.Context(), org, pol)
	if err != nil {
		h.fail(w, err)
		return
	}
	writeJSON(w, 200, res)
}

// ---- tokens ----

func (h *Handler) listTokens(w http.ResponseWriter, r *http.Request) {
	ts, err := h.Tokens.Store.List(r.Context(), h.Env.Org(r))
	if err != nil {
		h.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"items": ts, "scopes": AllScopes})
}

func (h *Handler) createToken(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Name          string   `json:"name"`
		Scopes        []string `json:"scopes"`
		ExpiresInDays int      `json:"expires_in_days"`
	}
	if err := h.Env.Decode(w, r, &body); err != nil {
		h.fail(w, err)
		return
	}
	t, plain, err := h.Tokens.Create(r.Context(), h.Env.Org(r), h.Env.Actor(r), body.Name, body.Scopes, body.ExpiresInDays)
	if err != nil {
		h.fail(w, err)
		return
	}
	h.audit(r, "api_token.created", "api_token", t.ID, map[string]any{"name": t.Name, "scopes": t.Scopes, "expires_in_days": body.ExpiresInDays})
	w.Header().Set("Cache-Control", "no-store")
	writeJSON(w, http.StatusCreated, map[string]any{"token": plain, "item": t, "note": "shown once"})
}

func (h *Handler) revokeToken(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	if err := h.Tokens.Store.Revoke(r.Context(), h.Env.Org(r), id, h.now()); err != nil {
		h.fail(w, err)
		return
	}
	h.audit(r, "api_token.revoked", "api_token", id, nil)
	writeJSON(w, 200, map[string]string{"status": "revoked"})
}

// ---- webhooks ----

func (h *Handler) listWebhooks(w http.ResponseWriter, r *http.Request) {
	eps, err := h.Webhooks.Store.ListEndpoints(r.Context(), h.Env.Org(r))
	if err != nil {
		h.fail(w, err)
		return
	}
	if eps == nil {
		eps = []webhooks.Endpoint{}
	}
	writeJSON(w, 200, map[string]any{"items": eps, "events": webhooks.AllEvents})
}

func (h *Handler) createWebhook(w http.ResponseWriter, r *http.Request) {
	var body struct {
		URL         string   `json:"url"`
		Description string   `json:"description"`
		Events      []string `json:"events"`
	}
	if err := h.Env.Decode(w, r, &body); err != nil {
		h.fail(w, err)
		return
	}
	ep, secret, err := h.Webhooks.CreateEndpoint(r.Context(), h.Env.Org(r), h.Env.Actor(r), body.URL, body.Description, body.Events)
	if err != nil {
		h.fail(w, err)
		return
	}
	h.audit(r, "webhook.created", "webhook", ep.ID, map[string]any{"events": ep.Events, "host": hostOf(ep.URL)})
	w.Header().Set("Cache-Control", "no-store")
	writeJSON(w, http.StatusCreated, map[string]any{"item": ep, "secret": secret, "note": "shown once"})
}

func hostOf(raw string) string {
	raw = strings.TrimPrefix(strings.TrimPrefix(raw, "https://"), "http://")
	if i := strings.IndexAny(raw, "/?#"); i >= 0 {
		raw = raw[:i]
	}
	return raw
}

func (h *Handler) deleteWebhook(w http.ResponseWriter, r *http.Request) {
	id := chi.URLParam(r, "id")
	if err := h.Webhooks.Store.DeleteEndpoint(r.Context(), h.Env.Org(r), id); err != nil {
		h.fail(w, err)
		return
	}
	h.audit(r, "webhook.deleted", "webhook", id, nil)
	writeJSON(w, 200, map[string]string{"status": "deleted"})
}

func (h *Handler) setWebhookActive(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Active bool `json:"active"`
	}
	if err := h.Env.Decode(w, r, &body); err != nil {
		h.fail(w, err)
		return
	}
	id := chi.URLParam(r, "id")
	reason := ""
	if !body.Active {
		reason = "disabled_by_admin"
	}
	if err := h.Webhooks.Store.SetActive(r.Context(), h.Env.Org(r), id, body.Active, reason); err != nil {
		h.fail(w, err)
		return
	}
	h.audit(r, "webhook.toggled", "webhook", id, map[string]any{"active": body.Active})
	writeJSON(w, 200, map[string]any{"id": id, "active": body.Active})
}

func (h *Handler) testWebhook(w http.ResponseWriter, r *http.Request) {
	d, err := h.Webhooks.SendTest(r.Context(), h.Env.Org(r), chi.URLParam(r, "id"))
	if err != nil {
		h.fail(w, err)
		return
	}
	writeJSON(w, 200, d)
}

func (h *Handler) webhookDeliveries(w http.ResponseWriter, r *http.Request) {
	limit, _ := strconv.Atoi(r.URL.Query().Get("limit"))
	ds, err := h.Webhooks.Store.ListDeliveries(r.Context(), h.Env.Org(r), chi.URLParam(r, "id"), limit)
	if err != nil {
		h.fail(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"items": ds})
}
