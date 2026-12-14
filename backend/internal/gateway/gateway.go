// Package gateway is the Tool Gateway: the only place where a connection's
// credential is used. It re-validates controls, grants and limits at execution
// time, runs the provider call through the vault-backed HTTP client and hands
// back ONLY sanitized, delimited results. Secrets never leave this process
// boundary: not to the frontend, the runtime, prompts, logs or events.
package gateway

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"log/slog"
	"net/mail"
	"regexp"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"

	"github.com/google/uuid"

	"aiworkforce/backend/internal/agentid"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/controls"
	"aiworkforce/backend/internal/dlp"
	"aiworkforce/backend/internal/sanitize"
)

// MinHoldSeconds is the mandatory cancellation window of an email send
// (owner decision 3). Configuration can only raise it.
const MinHoldSeconds = 60

// MaxHoldSeconds caps the configurable window.
const MaxHoldSeconds = 300

// Deny codes owned by the gateway.
const (
	CodeApprovalMismatch = "approval_mismatch"
	CodeNoSecrets        = connections.CodeSecretDetected
	// CodeExecutionUnavailable: the execution ledger could not be reached, so an
	// approved action is not run (it could not be guaranteed to run only once).
	CodeExecutionUnavailable = "execution_record_unavailable"
	// CodeSourceAliasRequired: the agent holds several generic sources and did
	// not say which one (connection_alias) to query.
	CodeSourceAliasRequired = "source_alias_required"
	// CodeAgentIdentity: the agent has no valid identity right now (paused, retired, revoked), so its call to the
	// company's own system is not made.
	CodeAgentIdentity = "agent_identity_unavailable"
	// CodeEnvBindingMissing: the call runs in the test environment of an agent that has environments and that
	// environment has no connection bound for the connector. It never falls back to the production connection.
	CodeEnvBindingMissing = "env_binding_missing"
)

// Gateway wires connections, controls and the sanitizer.
type Gateway struct {
	Conns    *connections.Service
	Controls *controls.Service
	Suspects *sanitize.Suspects
	Log      *slog.Logger
	Now      func() time.Time
	Emit     connections.EmitFunc
	Audit    connections.AuditFunc
	// OutboundLabel (optional) returns the «generated with the help of AI» legend the company wants on what an agent
	// sends out (empty: none). It is added to the body of a send or a draft just before it leaves (outbound_label.go).
	OutboundLabel func(ctx context.Context, org, lang string) string
	// HoldSeconds is the send window; values below MinHoldSeconds are raised.
	HoldSeconds int
	// OrgIDs lists the organizations visited by background sweeps (provider
	// revocation retries). Optional.
	OrgIDs func(ctx context.Context) []string
	// Executions (optional) records every executed approval durably, so an
	// approved action runs at most once across restarts and instances. Without
	// it the claims of this process apply (local): the outbox and the woken task
	// of one approval still run it once.
	Executions application.ExecutionLedger
	// Rehearsal (optional, B9) answers whether the agent or the request is in
	// rehearsal; GatewayCall.Rehearsal is honored without it (rehearsal.go).
	Rehearsal application.RehearsalPolicy
	// RequestOffice (optional) tells the office a request was asked from. A call that reaches the gateway without the
	// office in its context (an approved action run later, a retry) gets it from its request, so the files, memory and
	// skills of the tools never come from another office (application/office_scope.go). An error refuses the call.
	RequestOffice func(ctx context.Context, org, requestID string) (string, error)
	// Identity (optional) signs the short-lived credential of the agent that calls (internal/agentid) for the connections
	// that reach the company's OWN systems (its MCP, its API): they can verify which agent calls and for which person.
	// An error (the agent is paused, retired or revoked) denies the call with CodeAgentIdentity.
	Identity func(ctx context.Context, org, agentID, onBehalfOf, audience string) (string, error)
	// DLP (optional) holds the data-protection rules of departments, connections and agents (internal/dlp): what may not leave
	// through a connection, or come in from it. Without it nothing is looked at.
	DLP *dlp.Service
	// OnConnectionWrite (optional) is told after a write through a connection succeeded (the echo guard of the event
	// triggers: what an ERP announces right after an agent wrote to it is not news).
	OnConnectionWrite func(org, connectionID string)
	// EnvBindings (optional) tells which connection each environment of the agent uses for each connector
	// (environment -> connector -> connection id) and whether the agent has environments at all (managed). An agent that
	// is not managed works as before. A managed agent's test and draft runs use ONLY the test bindings; its live traffic
	// uses the production ones (promotion.Resolve).
	EnvBindings func(ctx context.Context, org, agentID string) (bind map[string]map[string]string, managed bool, err error)
	// RequestEnv (optional) tells the environment a request runs in; a call that reaches the gateway without it in its
	// context (an approved action run later, a retry) gets it from its request. An error refuses the call.
	RequestEnv func(ctx context.Context, org, requestID string) (string, error)
	// WriteAllowed (optional) tells whether the compliance function allowed a capability of class WRITE ("provider/capability")
	// to run without a person approving each call, in the department of the agent (internal/riskallow: it inherits down
	// the tree and the strictest wins). Without it, or on any doubt, every WRITE call waits for a person. It never applies
	// to DESTRUCTIVE calls.
	WriteAllowed func(ctx context.Context, org, agentID, capability string) bool

	mu        sync.Mutex
	seen      map[string]map[string]bool // org/task -> addresses seen in external content
	planStore *planStore
	natives   []application.NativeTool // tools served without a connection (native.go)
	approvals map[string]application.GatewayPending
	// outbox (see outbox.go)
	entries     map[string]*outboxEntry
	byKey       map[string]string // approval key -> entry id
	approvedOut map[string]application.GatewayOutcome
	local       localLedger // the claims without Executions
}

// New builds a Gateway.
func New(cs *connections.Service, ctl *controls.Service, sus *sanitize.Suspects, log *slog.Logger) *Gateway {
	if log == nil {
		log = slog.Default()
	}
	return &Gateway{Conns: cs, Controls: ctl, Suspects: sus, Log: log, Now: time.Now, HoldSeconds: MinHoldSeconds,
		Emit: func(context.Context, string, string, map[string]any) {}, Audit: func(context.Context, string, string, string, string, string, map[string]any) {},
		seen: map[string]map[string]bool{}, approvals: map[string]application.GatewayPending{},
		entries: map[string]*outboxEntry{}, byKey: map[string]string{}, approvedOut: map[string]application.GatewayOutcome{}}
}

var _ application.ToolGateway = (*Gateway)(nil)

func (g *Gateway) now() time.Time {
	if g.Now != nil {
		return g.Now().UTC()
	}
	return time.Now().UTC()
}

// HoldWindow returns the effective send window.
func (g *Gateway) HoldWindow() time.Duration {
	s := g.HoldSeconds
	if s < MinHoldSeconds {
		s = MinHoldSeconds
	}
	if s > MaxHoldSeconds {
		s = MaxHoldSeconds
	}
	return time.Duration(s) * time.Second
}

type target struct {
	provider connections.Manifest
	cap      string
	spec     connections.CapabilitySpec
}

// sameToolFamily reports whether a connection of provider a can serve a call looked up on provider b. The read-only
// SQL sources (the company database and the cloud warehouses) share the generic db.schema/db.query tools: the agent
// picks the source with connection_alias, so a grant on any of them serves the call.
func sameToolFamily(a, b string) bool {
	if a == b {
		return true
	}
	sql := func(p string) bool { return p == connections.DatabaseProvider || connections.IsWarehouse(p) }
	return sql(a) && sql(b)
}

// retarget returns the target of the provider of the chosen connection (same capability), so the risk class, error
// codes and untrusted sources are those of the system that answers, not of the first provider offering the tool.
func (g *Gateway) retarget(t target, cd candidate) target {
	if cd.conn.Provider == "" || cd.conn.Provider == t.provider.ID {
		return t
	}
	m, ok := g.Conns.Manifests()[cd.conn.Provider]
	if !ok {
		return t
	}
	spec, ok := m.Capabilities[t.cap]
	if !ok {
		return t
	}
	return target{provider: m, cap: t.cap, spec: spec}
}

// lookup maps tool+action to a provider capability.
func (g *Gateway) lookup(tool, action string) (target, bool) {
	tool, action = strings.ToLower(tool), strings.ToLower(action)
	ids := make([]string, 0, len(g.Conns.Manifests()))
	for id := range g.Conns.Manifests() {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	for _, id := range ids {
		m := g.Conns.Manifests()[id]
		if c, ok := m.CapabilityForTool(tool, action); ok {
			return target{provider: m, cap: c, spec: m.Capabilities[c]}, true
		}
	}
	return target{}, false
}

// IsSideEffect reports whether a tool action can change the outside world.
// Connection tools use their manifest; for any other tool unknown actions
// count as side effects (fail closed) unless they are well-known reads.
func (g *Gateway) IsSideEffect(tool, action string) bool {
	if _, side, ok := g.nativeFor(tool, action); ok {
		return side
	}
	if t, ok := g.lookup(tool, action); ok {
		return t.spec.SideEffects
	}
	switch strings.ToLower(action) {
	case "list", "read", "get", "search", "query", "view", "summarize", "analyze", "calculate", "evaluate", "describe", "lookup", "find", "count", "check":
		return false
	}
	return true
}

// Route implements application.ToolGateway.
func (g *Gateway) Route(ctx context.Context, org, agentID, tool, action string) application.GatewayRoute {
	if _, side, ok := g.nativeFor(tool, action); ok {
		if side {
			return application.RouteWrite
		}
		return application.RouteRead
	}
	t, ok := g.lookup(tool, action)
	if !ok {
		return application.RouteNone
	}
	cs, err := g.Conns.Store.ListConnections(ctx, org, t.provider.ID, "")
	if err == nil && len(cs) == 0 {
		return application.RouteNone // no real/simulated connection: legacy simulation
	}
	if t.spec.SideEffects {
		return application.RouteWrite
	}
	return application.RouteRead
}

// ApprovalContext returns the structured context registered for an approval.
func (g *Gateway) ApprovalContext(id string) (application.GatewayPending, bool) {
	g.mu.Lock()
	defer g.mu.Unlock()
	p, ok := g.approvals[id]
	return p, ok
}

// ArgsHash binds an approval to the exact call.
func ArgsHash(tool, action string, args map[string]any) string {
	clean := map[string]any{}
	for k, v := range args {
		if k == "connection_alias" {
			continue
		}
		clean[k] = v
	}
	b, _ := json.Marshal(map[string]any{"tool": strings.ToLower(tool), "action": strings.ToLower(action), "args": clean})
	h := sha256.Sum256(b)
	return hex.EncodeToString(h[:])
}

var autonomyRank = map[string]int{"suggest": 0, "approve_each": 1, "rules": 2, "autonomous": 3}

func effectiveAutonomy(agent, override string) string {
	a, ok := autonomyRank[agent]
	if !ok {
		return "suggest" // unknown: most restrictive
	}
	if o, ok := autonomyRank[override]; ok && o < a {
		return override
	}
	return agent
}

// candidate is a (connection, grant) pair able to serve a capability.
type candidate struct {
	conn  connections.Connection
	grant connections.Grant
}

// resolve picks the connection through the agent's grants (D1: connected is
// not granted). The task names a tool, never a connection; an optional
// connection_alias is validated against the grants.
func (g *Gateway) resolve(ctx context.Context, c application.GatewayCall, t target) (candidate, string) {
	gs, err := g.Conns.Store.ListGrantsByAgent(ctx, c.Org, c.AgentID)
	if err != nil {
		return candidate{}, controls.CodeUnavailable
	}
	alias, _ := c.Args["connection_alias"].(string)
	alias = strings.ToLower(strings.TrimSpace(alias))
	now := g.now()
	var cands []candidate
	for _, gr := range gs {
		if gr.Status != connections.GrantActive || now.Before(gr.ValidFrom) || (gr.ValidUntil != nil && now.After(*gr.ValidUntil)) {
			continue
		}
		has := false
		for _, cp := range gr.Capabilities {
			has = has || cp == t.cap
		}
		if !has {
			continue
		}
		cn, err := g.Conns.Store.GetConnection(ctx, c.Org, gr.ConnectionID)
		if err != nil || !sameToolFamily(cn.Provider, t.provider.ID) {
			continue
		}
		if !g.Conns.AgentFits(ctx, c.Org, cn, c.AgentID) {
			continue // D3: an old grant on another office's connection is no grant (fails closed when unknown)
		}
		if alias != "" && gr.Alias != alias {
			continue
		}
		cands = append(cands, candidate{cn, gr})
	}
	if g.EnvBindings != nil {
		var code string
		if cands, code = g.envFilter(ctx, c, t, cands); code != "" {
			return candidate{}, code
		}
	}
	if len(cands) == 0 {
		return candidate{}, connections.CodeScopeNotGranted
	}
	if alias == "" && len(cands) > 1 && (t.provider.ID == connections.SourceProvider || t.provider.ID == connections.DatabaseProvider || connections.IsWarehouse(t.provider.ID) || t.provider.ID == connections.MCPProvider) {
		// Generic sources are different systems: never answer from an arbitrary one.
		return candidate{}, CodeSourceAliasRequired
	}
	sort.SliceStable(cands, func(i, j int) bool { return cands[i].grant.IsDefault && !cands[j].grant.IsDefault })
	return cands[0], ""
}

// envFilter keeps the candidates of the environment the call runs in. Test and draft runs only reach the connection
// bound in test: a missing binding is a refusal, never the production connection. Live traffic reaches the production
// binding, and (without one) any grant that is not reserved for the test environment of this agent.
func (g *Gateway) envFilter(ctx context.Context, c application.GatewayCall, t target, cands []candidate) ([]candidate, string) {
	bind, managed, err := g.EnvBindings(ctx, c.Org, c.AgentID)
	if err != nil {
		return nil, controls.CodeUnavailable
	}
	if !managed {
		return cands, ""
	}
	slot, other := "production", "test"
	if env := application.EnvFrom(ctx); env == application.EnvTest || env == application.EnvDraft {
		slot, other = "test", "production"
	}
	prov := t.provider.ID
	if want := bind[slot][prov]; want != "" {
		var out []candidate
		for _, cd := range cands {
			if cd.conn.ID == want {
				out = append(out, cd)
			}
		}
		return out, ""
	}
	if slot == "test" {
		return nil, CodeEnvBindingMissing
	}
	var out []candidate
	for _, cd := range cands {
		if bind[other][prov] == cd.conn.ID { // reserved for the other environment of this agent
			continue
		}
		out = append(out, cd)
	}
	return out, ""
}

// validate re-checks everything that can change between request time and
// execution time (TOCTOU): controls, connection status, scopes, risk, limits.
func (g *Gateway) validate(ctx context.Context, c application.GatewayCall, t target, cd candidate, skipLimits bool) string {
	side := t.spec.SideEffects
	if v := g.Controls.CheckTool(ctx, c.Org, c.AgentID, c.Tool, c.Action, side); !v.Allowed {
		return v.Code
	}
	if c.ReadOnlyRequest && side {
		return connections.CodeReadOnlyMode
	}
	if !g.Conns.ProviderEnabled(cd.conn.Provider) {
		return connections.CodeProviderDisabled // v1: vendor-specific integration switched off (VENDOR_INTEGRATIONS)
	}
	switch cd.conn.Status {
	case connections.StatusActive:
	case connections.StatusNeedsReauth:
		return connections.CodeReauthRequired
	default:
		return connections.CodeConnectionUnavailable
	}
	if cd.conn.ReadOnly && side {
		return connections.CodeReadOnlyMode
	}
	has := false
	for _, cp := range cd.conn.GrantedCapabilities {
		has = has || cp == t.cap
	}
	if !has {
		return connections.CodeScopeNotGranted
	}
	if connections.RiskRank(t.spec.Risk) > connections.RiskRank(cd.grant.MaxRisk) {
		return connections.CodeRiskExceedsGrant
	}
	if skipLimits {
		return "" // a deferred send already counted when it was scheduled
	}
	code, err := g.Conns.LimitCheck(ctx, c.Org, cd.conn, cd.grant, side)
	if err != nil {
		return controls.CodeUnavailable
	}
	return code
}

var addrRe = regexp.MustCompile(`[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}`)

func recipientsOf(args map[string]any) []string {
	var out []string
	for _, k := range []string{"to", "cc", "attendees"} { // calendar invites reach people too
		switch v := args[k].(type) {
		case string:
			out = append(out, addrRe.FindAllString(v, -1)...)
		case []any:
			for _, x := range v {
				out = append(out, addrRe.FindAllString(fmt.Sprint(x), -1)...)
			}
		case []string:
			for _, x := range v {
				out = append(out, addrRe.FindAllString(x, -1)...)
			}
		}
	}
	seen := map[string]bool{}
	var uniq []string
	for _, r := range out {
		r = strings.ToLower(r)
		if !seen[r] {
			seen[r] = true
			uniq = append(uniq, r)
		}
	}
	return uniq
}

func domainOf(addr string) string {
	if a, err := mail.ParseAddress(addr); err == nil {
		addr = a.Address
	}
	if i := strings.LastIndex(addr, "@"); i >= 0 {
		return strings.ToLower(addr[i+1:])
	}
	return ""
}

func (g *Gateway) seenKey(org, task string) string { return org + "/" + task }

func (g *Gateway) remember(org, task string, texts []string) {
	if task == "" {
		return
	}
	g.mu.Lock()
	defer g.mu.Unlock()
	k := g.seenKey(org, task)
	set := g.seen[k]
	if set == nil {
		if len(g.seen) > 2000 { // bound memory
			g.seen = map[string]map[string]bool{}
		}
		set = map[string]bool{}
		g.seen[k] = set
	}
	for _, t := range texts {
		for _, a := range addrRe.FindAllString(t, 50) {
			set[strings.ToLower(a)] = true
		}
	}
}

func (g *Gateway) wasSeen(org, task, addr string) bool {
	g.mu.Lock()
	defer g.mu.Unlock()
	return g.seen[g.seenKey(org, task)][strings.ToLower(addr)]
}

// Execute implements application.ToolGateway.
func (g *Gateway) Execute(ctx context.Context, c application.GatewayCall) application.GatewayOutcome {
	if g.RequestEnv != nil && c.RequestID != "" && application.EnvFrom(ctx) == "" {
		env, err := g.RequestEnv(ctx, c.Org, c.RequestID)
		if err != nil {
			return application.GatewayOutcome{Decision: "denied", DenyReason: CodeEnvBindingMissing}
		}
		ctx = application.WithEnv(ctx, env)
	}
	if g.RequestOffice != nil && c.RequestID != "" && application.RequestOfficeFrom(ctx) == "" {
		office, err := g.RequestOffice(ctx, c.Org, c.RequestID)
		if err != nil {
			return application.GatewayOutcome{Decision: "denied", DenyReason: "office_scope_unknown"}
		}
		ctx = application.WithRequestOffice(ctx, office)
	}
	if nt, side, ok := g.nativeFor(c.Tool, c.Action); ok {
		return g.executeNative(ctx, c, nt, side)
	}
	t, ok := g.lookup(c.Tool, c.Action)
	if !ok {
		return application.GatewayOutcome{Decision: "denied", DenyReason: connections.CodeInvalidArgs}
	}
	// B9: a rehearsal never writes, approved or not. Checked before anything
	// that could execute, schedule, hold or queue the call.
	if t.spec.SideEffects && g.rehearsing(ctx, c) {
		return g.rehearseConnection(ctx, c, t)
	}
	approved := c.ApprovedArgsHash != ""
	if !approved { // the approved re-execution is the same request: count it once
		g.Controls.ObserveToolRequest(ctx, c.Org, c.AgentID)
		if t.spec.SideEffects {
			g.Controls.ObserveRecipients(ctx, c.Org, recipientsOf(c.Args))
		}
	}
	if approved {
		// Idempotent: the outbox and the waiting task may both execute the same
		// approval; the first one wins and the second gets the same outcome.
		if prev, ok := g.approvedOutcome(c.ApprovalID); ok && c.ApprovalID != "" {
			return prev
		}
		if c.ApprovedArgsHash != ArgsHash(c.Tool, c.Action, c.Args) {
			return g.deny(ctx, c, t, candidate{}, CodeApprovalMismatch)
		}
		// Editing an item invalidates the approval of its old content.
		if e := g.entryForKey(c.ApprovalID); e != nil && e.hash() != c.ApprovedArgsHash {
			return g.deny(ctx, c, t, candidate{}, CodeApprovalMismatch)
		}
	}

	// Controls first: kill switch / pause / read-only apply even before we
	// know which connection would serve the call.
	if v := g.Controls.CheckTool(ctx, c.Org, c.AgentID, c.Tool, c.Action, t.spec.SideEffects); !v.Allowed {
		return g.deny(ctx, c, t, candidate{}, v.Code)
	}
	cd, code := g.resolve(ctx, c, t)
	if code != "" {
		return g.deny(ctx, c, t, candidate{}, code)
	}
	t = g.retarget(t, cd)
	if code := g.validate(ctx, c, t, cd, false); code != "" {
		return g.deny(ctx, c, t, cd, code)
	}

	if code := mcpPrecheck(c, t, cd); code != "" {
		return g.deny(ctx, c, t, cd, code) // no approval card for a tool nobody may call
	}
	if code, why := g.schemaCheck(c, t, cd); code != "" {
		return g.denyWhy(ctx, c, t, cd, code, why) // no approval card for a call that could never work
	}

	if o := g.dlpCheckOut(ctx, c, t, cd); o != nil {
		return *o // a data-protection rule forbids what this call would send: no approval card for it
	}

	side := t.spec.SideEffects
	var rcpt []string
	if side {
		// Outgoing content must not carry credentials.
		if g.hasSecret(c.Args) {
			g.Emit(ctx, c.Org, "security.alert", map[string]any{"kind": "secret_detected", "agent_id": c.AgentID, "tool": c.Tool, "action": c.Action})
			return g.deny(ctx, c, t, cd, connections.CodeSecretDetected)
		}
		rcpt = recipientsOf(c.Args)
	}

	if !approved {
		if reasons := g.approvalReasons(ctx, c, t, cd, rcpt); len(reasons) > 0 {
			return g.pending(ctx, c, t, cd, rcpt, reasons)
		}
	}

	if approved && c.ApprovalID != "" {
		claimed, prev, err := g.ledger().ClaimExecution(ctx, c.Org, application.ApprovalExecution{ApprovalID: c.ApprovalID, TaskID: c.TaskID,
			Tool: c.Tool, Action: c.Action, ArgsHash: c.ApprovedArgsHash})
		if err != nil {
			g.Log.Warn("gateway: claim approved execution", "approval", c.ApprovalID, "err", err)
			return g.deny(ctx, c, t, cd, CodeExecutionUnavailable)
		}
		if !claimed {
			// Already executed (before a restart, by the outbox or by another
			// instance): never again. The caller learns it was not run now.
			return application.GatewayOutcome{Decision: "allowed", Status: application.StatusAlreadyExecuted, HoldID: prev.HoldID,
				Summary: "already executed", ConnectionID: cd.conn.ID}
		}
	}

	var out application.GatewayOutcome
	if side && t.spec.AlwaysApproval && !c.Immediate {
		// Only reachable with an approval for this exact call: defer the send.
		out = g.schedule(ctx, c, t, cd, rcpt)
	} else {
		out = g.run(ctx, c, t, cd, rcpt, false)
	}
	if approved && c.ApprovalID != "" && out.Decision == "allowed" && (out.Status == "scheduled" || out.Status == "succeeded") {
		g.rememberApproved(c.ApprovalID, out)
	}
	if approved && c.ApprovalID != "" {
		st := out.Status
		if out.Decision != "allowed" {
			st = "denied:" + out.DenyReason
		}
		if err := g.ledger().FinishExecution(ctx, c.Org, c.ApprovalID, st, out.HoldID); err != nil {
			g.Log.Warn("gateway: finish approved execution", "approval", c.ApprovalID, "err", err)
		}
	}
	return out
}

// approvalReasons lists why this call needs a human (empty = may run).
func (g *Gateway) approvalReasons(ctx context.Context, c application.GatewayCall, t target, cd candidate, rcpt []string) []string {
	if !t.spec.SideEffects {
		return nil
	}
	var r []string
	// The risk class decides, never the autonomy or the trust of the agent (riskclass.go): a DESTRUCTIVE call always waits
	// for a person; a WRITE call too, unless the compliance function allowed that capability in the agent's department.
	// READ and DRAFT keep what they had (autonomy and the rules below).
	class := g.riskClassOf(c, t, cd)
	writeAllowed := false
	switch class {
	case connections.ClassDestructive:
		r = append(r, "destructive_action")
	case connections.ClassWrite:
		if writeAllowed = g.writeAllowed(ctx, c, t); !writeAllowed {
			r = append(r, "write_requires_approval")
		}
	}
	if t.spec.AlwaysApproval && !writeAllowed {
		r = append(r, "always_approval") // invariant: external, irreversible effects (an allowance of compliance lifts it for a WRITE)
	}
	if c.Tainted {
		r = append(r, "tainted_task")
	}
	if c.InjectionSuspected {
		r = append(r, "injection_suspected")
	}
	if g.hasPlaceholders(c.Args) {
		r = append(r, "unfilled_placeholders") // a template gap ("[Nombre]") must not leave the company unseen
	}
	if g.carriesPII(c.Args) {
		r = append(r, "personal_data") // an IBAN or an ID leaving the company: a person looks first, whatever the autonomy
	}
	for _, id := range c.ReadConnections {
		if id != cd.conn.ID {
			r = append(r, "cross_connection")
			break
		}
	}
	if erpSensitive(c, cd) {
		r = append(r, "erp_sensitive_write") // posting an entry, a payment, supplier or bank data: a person, whatever the autonomy
	}
	switch effectiveAutonomy(c.Autonomy, cd.grant.AutonomyOverride) {
	case "suggest", "approve_each":
		r = append(r, "autonomy")
	}
	return r
}

// buildPending computes the approval card of a write (pure: no side effects).
func (g *Gateway) buildPending(c application.GatewayCall, t target, cd candidate, rcpt, reasons []string) *application.GatewayPending {
	p := &application.GatewayPending{ArgsHash: ArgsHash(c.Tool, c.Action, c.Args), Risk: t.spec.Risk, Reversibility: t.spec.Reversibility,
		Account: cd.conn.AccountLabel, Recipients: rcpt, Tainted: c.Tainted, Flags: reasons}
	if p.Reversibility == "" {
		p.Reversibility = "none"
	}
	if t.spec.AlwaysApproval {
		p.HoldSeconds = int(g.HoldWindow() / time.Second)
	}
	allow := cd.grant.Constraints.AllowedRecipientDomains
	for _, r := range rcpt {
		if len(allow) > 0 && !contains(allow, domainOf(r)) {
			p.Flags = appendOnce(p.Flags, "recipient_outside_allowlist")
		}
		if c.Tainted && g.wasSeen(c.Org, c.TaskID, r) && !contains(allow, domainOf(r)) {
			p.ExternalOrigin = true
			p.Flags = appendOnce(p.Flags, "recipient_from_external_content")
		}
	}
	// Readable card (QA 2026-11-30): "Enviar correo · cuenta", then lines a person reads; the flags stay in p.Flags.
	loc := c.Locale
	p.Title = application.ApprovalVerbIn(loc, c.Tool, c.Action) + " · " + cd.conn.AccountLabel
	subj := headline(c.Args)
	lines := []string{application.ApprovalWord(loc, "account") + ": " + cd.conn.AccountLabel}
	if len(rcpt) > 0 {
		lines = append(lines, application.ApprovalWord(loc, "to")+": "+strings.Join(rcpt, ", "))
	}
	if s := sanitize.SanitizeInline(subj, 120, sanitize.Options{Suspects: g.Suspects}); s != "" {
		lines = append(lines, application.ApprovalWord(loc, "subject")+": "+s)
	}
	switch p.Reversibility {
	case "none", "irreversible":
		lines = append(lines, application.ApprovalWord(loc, "undo_no"))
	case "reversible", "versioned":
		lines = append(lines, application.ApprovalWord(loc, "undo_yes"))
	}
	if p.HoldSeconds > 0 {
		lines = append(lines, application.ApprovalHold(loc, p.HoldSeconds))
	}
	p.Details = strings.Join(lines, "\n")
	if t.provider.ID == connections.MCPProvider {
		// What the person approves: the exact tool and arguments, as lines of text (never JSON, never internals).
		p.Title, p.Details = application.MCPApprovalTextIn(loc, c.Args, func(s string) string {
			return sanitize.SanitizeInline(s, 300, sanitize.Options{Suspects: g.Suspects})
		})
	}
	p.RiskClass = g.riskClassOf(c, t, cd)
	p.Details += "\n" + application.ApprovalWord(loc, "action_type") + ": " + classLabel(loc, p.RiskClass)
	return p
}

func (g *Gateway) pending(ctx context.Context, c application.GatewayCall, t target, cd candidate, rcpt, reasons []string) application.GatewayOutcome {
	p := g.buildPending(c, t, cd, rcpt, reasons)
	g.newEntry(c, p, cd) // the outbox item a human can read, edit, approve or reject
	g.usage(ctx, c, t, cd, connections.Usage{Decision: "needs_approval", Status: "held", ResourceRef: fmt.Sprintf("recipients=%d", len(rcpt)), Tainted: c.Tainted})
	return application.GatewayOutcome{Decision: "needs_approval", Pending: p, ConnectionID: cd.conn.ID, Tainted: c.Tainted}
}

func contains(l []string, s string) bool {
	for _, x := range l {
		if strings.EqualFold(x, s) {
			return true
		}
	}
	return false
}

func appendOnce(l []string, s string) []string {
	if contains(l, s) {
		return l
	}
	return append(l, s)
}

// hasSecret scans every string of the outgoing args.
// hasPlaceholders: the text of an outgoing message still has template gaps (sanitize.FindPlaceholders).
func (g *Gateway) hasPlaceholders(args map[string]any) bool {
	for _, k := range []string{"subject", "body", "text", "message", "content"} {
		if s, ok := args[k].(string); ok && len(sanitize.FindPlaceholders(s)) > 0 {
			return true
		}
	}
	return false
}

// carriesPII: the outgoing arguments carry validated personal or banking data (sanitize.DetectPII).
func (g *Gateway) carriesPII(args map[string]any) bool {
	found := false
	var walk func(v any)
	walk = func(v any) {
		if found {
			return
		}
		switch x := v.(type) {
		case string:
			found = len(sanitize.DetectPII(x)) > 0
		case []any:
			for _, i := range x {
				walk(i)
			}
		case map[string]any:
			for _, i := range x {
				walk(i)
			}
		}
	}
	walk(args)
	return found
}

func (g *Gateway) hasSecret(args map[string]any) bool {
	var found bool
	var walk func(v any)
	walk = func(v any) {
		switch x := v.(type) {
		case string:
			if sanitize.RedactSecrets(x, g.Suspects) != x {
				found = true
			}
		case []any:
			for _, i := range x {
				walk(i)
			}
		case map[string]any:
			for _, i := range x {
				walk(i)
			}
		}
	}
	walk(args)
	return found
}

func (g *Gateway) deny(ctx context.Context, c application.GatewayCall, t target, cd candidate, code string) application.GatewayOutcome {
	if cd.conn.ID != "" {
		g.usage(ctx, c, t, cd, connections.Usage{Decision: "denied", DenyReason: code, Status: "skipped", Tainted: c.Tainted})
		if code == connections.CodeRateLimit {
			g.Emit(ctx, c.Org, "connection.rate_limited", map[string]any{"connection_id": cd.conn.ID, "agent_id": c.AgentID, "limit": "rate"})
		}
	} else {
		g.Audit(ctx, c.Org, c.AgentID, "connection.use", "connection", "", map[string]any{"tool": c.Tool, "action": c.Action,
			"capability": t.cap, "decision": "denied", "reason": code, "task_id": c.TaskID})
	}
	return application.GatewayOutcome{Decision: "denied", DenyReason: code, ConnectionID: cd.conn.ID}
}

// usage writes the usage projection row plus the audit entry (metadata only).
func (g *Gateway) usage(ctx context.Context, c application.GatewayCall, t target, cd candidate, u connections.Usage) {
	u.OrgID, u.ConnectionID, u.GrantID, u.AgentID, u.TaskID = c.Org, cd.conn.ID, cd.grant.ID, c.AgentID, c.TaskID
	u.ApprovalID, u.OnBehalfOf, u.Tool, u.Action, u.Capability = c.ApprovalID, c.OnBehalfOf, c.Tool, c.Action, t.cap
	g.Conns.RecordUsage(ctx, u)
	g.Audit(ctx, c.Org, c.AgentID, "connection.use", "connection", cd.conn.ID, map[string]any{
		"tool": c.Tool, "action": c.Action, "capability": t.cap, "decision": u.Decision, "reason": u.DenyReason,
		"status": u.Status, "grant_id": cd.grant.ID, "task_id": c.TaskID, "on_behalf_of": c.OnBehalfOf,
		"approval_id": c.ApprovalID, "resource_ref": u.ResourceRef, "items": u.ItemsCount, "tainted": u.Tainted})
}

func minPositive(vals ...int) int {
	m := 0
	for _, v := range vals {
		if v > 0 && (m == 0 || v < m) {
			m = v
		}
	}
	return m
}

// run executes a read, or a reversible write (draft), right now.
func (g *Gateway) run(ctx context.Context, c application.GatewayCall, t target, cd candidate, rcpt []string, fromHold bool) application.GatewayOutcome {
	ex, err := g.Conns.Executor(cd.conn)
	if err != nil {
		return g.deny(ctx, c, t, cd, connections.CodeConnectionUnavailable)
	}
	maxItems := minPositive(cd.grant.Limits.MaxItemsPerCall, cd.conn.Limits.MaxItemsPerCall, 50)
	if v, ok := c.Args["max_results"].(float64); ok && int(v) > 0 {
		maxItems = minPositive(maxItems, int(v))
	}
	args := map[string]any{}
	for k, v := range c.Args {
		if k != "connection_alias" {
			args[k] = v
		}
	}
	args, blockedOut := g.dlpOut(ctx, c, t, cd, args) // the last look before it leaves, also for an approved or held call
	if blockedOut != nil {
		return *blockedOut
	}
	args = g.withOutboundLabel(ctx, c, args)
	cctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	if g.Identity != nil && c.AgentID != "" && (cd.conn.Provider == connections.MCPProvider || cd.conn.Provider == connections.SourceProvider) {
		tok, err := g.Identity(ctx, c.Org, c.AgentID, c.OnBehalfOf, cd.conn.ID)
		if err != nil {
			return g.deny(ctx, c, t, cd, CodeAgentIdentity)
		}
		cctx = agentid.WithCredential(cctx, tok)
	}
	cctx = connections.WithCaller(cctx, c.OnBehalfOf) // a connection with personal accounts uses this person's own login
	start := time.Now()
	res, err := ex.Execute(cctx, connections.ExecCall{Tool: c.Tool, Action: c.Action, Args: args, MaxItems: maxItems})
	lat := int(time.Since(start).Milliseconds())
	if err != nil {
		return g.fail(ctx, c, t, cd, err, res.Status, lat)
	}
	if t.spec.SideEffects && g.OnConnectionWrite != nil {
		g.OnConnectionWrite(c.Org, cd.conn.ID)
	}
	var inBlocked *application.GatewayOutcome
	if res.Items, inBlocked = g.dlpIn(ctx, c, t, cd, res.Items); inBlocked != nil {
		return *inBlocked
	}

	out := application.GatewayOutcome{Decision: "allowed", Status: "succeeded", Summary: res.Summary, ConnectionID: cd.conn.ID,
		RiskClass: g.riskClassOf(c, t, cd)}
	if out.RiskClass == connections.ClassDraft {
		out.Notice = draftNotice // runs directly, and the person is told
	}
	if !t.spec.SideEffects {
		blocks, suspected, seenTexts := g.sanitizeItems(c, t, cd, res.Items)
		g.remember(c.Org, c.TaskID, seenTexts)
		out.Blocks, out.Tainted, out.InjectionSuspected = blocks, true, suspected
		out.Sources = g.itemSources(c, t, res.Items)
		if suspected {
			g.injectionAlert(ctx, c, "connection", cd.conn.ID)
		}
		if len(res.Items) > 0 {
			out.Summary = fmt.Sprintf("%d item(s) returned as delimited untrusted data", len(res.Items))
		}
	} else if res.Data != nil {
		// Structured, trusted ids only (draft id); never message text.
		if id, _ := res.Data["draft_id"].(string); id != "" {
			out.Summary = "draft created (not sent): " + id
		}
		if ref, _ := res.Data["ticket_ref"].(string); ref != "" {
			out.Ref = ref
		}
		for _, k := range []string{"event_id", "issue_url", "comment_url", "message_ts"} {
			if id, _ := res.Data[k].(string); id != "" {
				out.Summary = res.Summary + ": " + id
			}
		}
	}
	status := "succeeded"
	if fromHold {
		status = "sent" // the schedule row already counted against the limits
	}
	g.usage(ctx, c, t, cd, connections.Usage{Decision: "allowed", Status: status, ResourceRef: sanitize.SanitizeInline(res.ResourceRef, 120, sanitize.Options{Suspects: g.Suspects}),
		ItemsCount: len(res.Items), BytesIn: res.BytesIn, BytesOut: res.BytesOut, LatencyMS: lat, ProviderState: res.Status, Tainted: out.Tainted})
	return out
}

func (g *Gateway) fail(ctx context.Context, c application.GatewayCall, t target, cd candidate, err error, status, lat int) application.GatewayOutcome {
	pe := connections.Classify(err)
	code := pe.Code
	switch code {
	case connections.CodeReauthRequired:
		g.Conns.MarkNeedsReauth(ctx, c.Org, cd.conn.ID)
	case "insufficient_scope":
		code = connections.CodeScopeNotGranted
	case "rate_limited":
		code = connections.CodeRateLimit
	case "not_found", connections.CodeInvalidArgs, connections.CodeOutOfScope, connections.CodeConnectionUnavailable:
	case connections.CodeOutputSchema:
	case connections.CodeMCPToolChanged:
		if tool, _ := c.Args["tool"].(string); tool != "" {
			g.Conns.MarkMCPToolChanged(ctx, c.Org, cd.conn.ID, strings.TrimSpace(tool)) // stays refused until an admin confirms
		}
	default:
		if (t.provider.ID == connections.DatabaseProvider || connections.IsWarehouse(t.provider.ID)) && (strings.HasPrefix(code, "sql_") || strings.HasPrefix(code, "db_") || strings.HasPrefix(code, "wh_")) {
			break // stable read-only database codes (sql_not_read_only, sql_timeout, db_unreachable...): the agent can act on them
		}
		code = connections.CodeProviderError
	}
	g.usage(ctx, c, t, cd, connections.Usage{Decision: "allowed", Status: "failed", ErrorCode: code, LatencyMS: lat, ProviderState: pe.Status, Tainted: c.Tainted})
	return application.GatewayOutcome{Decision: "allowed", Status: "failed", DenyReason: code, Summary: "provider call failed: " + code, ConnectionID: cd.conn.ID}
}

// injectionAlert makes a suspected prompt injection visible (B10, docs/architecture/
// shield.md): the realtime security.alert drives the shield in the office, and the
// security.injection_suspected audit entry is what the security log lists. Both
// carry ids only (agent, task, request, tool, connection): never the third-party
// text that triggered the detector. The content was already wrapped as delimited
// untrusted data and every write of the task now needs a human (approvalReasons).
func (g *Gateway) injectionAlert(ctx context.Context, c application.GatewayCall, source, connID string) {
	g.Emit(ctx, c.Org, "security.alert", map[string]any{"kind": "prompt_injection_suspected", "agent_id": c.AgentID, "tool": c.Tool,
		"action": strings.ToLower(c.Action), "task_id": c.TaskID, "request_id": c.RequestID, "connection_id": connID, "source": source,
		"treated_as_data": true})
	entity, id := "connection", connID
	if source != "connection" {
		entity, id = "tool", c.Tool
	}
	g.Audit(ctx, c.Org, c.AgentID, "security.injection_suspected", entity, id, map[string]any{"tool": c.Tool, "action": strings.ToLower(c.Action),
		"task_id": c.TaskID, "request_id": c.RequestID, "source": source, "treated_as_data": true})
}

func fieldLimit(name string) int {
	switch name {
	case "body":
		return 4000
	case "snippet":
		return 400
	}
	return 300
}

// sanitizeItems normalizes, redacts, neutralizes and wraps every item as
// delimited untrusted data. It also returns the raw text seen (for recipient
// provenance); that text is never returned to callers.
func (g *Gateway) sanitizeItems(c application.GatewayCall, t target, cd candidate, items []connections.Item) (blocks []string, suspected bool, seen []string) {
	profile := cd.grant.RedactionProfile
	if profile == "" {
		profile = sanitize.DefaultProfile // strict (owner decision 6)
	}
	source := "tool:" + strings.ToLower(c.Tool) + "." + strings.ToLower(c.Action)
	for _, it := range items {
		var b strings.Builder
		from := ""
		for _, tx := range it.Texts {
			seen = append(seen, tx.Value)
			o := sanitize.Sanitize(tx.Value, sanitize.Options{Profile: profile, MaxChars: fieldLimit(tx.Name), Suspects: g.Suspects})
			text := o.Text
			if tx.Name != "body" {
				text = strings.ReplaceAll(text, "\n", " ")
			}
			if tx.Name == "from" {
				from = text
			}
			if o.InjectionSuspect {
				suspected = true
			}
			fmt.Fprintf(&b, "%s: %s\n", tx.Name, text)
		}
		for _, k := range sortedKeys(it.Meta) {
			fmt.Fprintf(&b, "%s: %s\n", k, metaString(it.Meta[k], g.Suspects))
		}
		blocks = append(blocks, sanitize.Wrap(sanitize.SanitizeInline(it.ID, 60, sanitize.Options{Suspects: g.Suspects}), source, from, strings.TrimSpace(b.String())))
	}
	return blocks, suspected, seen
}

// itemSources lists the ids of the items a read returned (B6), sanitized exactly
// like the id attribute of their untrusted blocks, so a citation written from
// what the runtime saw ("conn:<tool>:<id>") matches. Ids only, never content.
func (g *Gateway) itemSources(c application.GatewayCall, t target, items []connections.Item) []application.ReadSource {
	out := make([]application.ReadSource, 0, len(items))
	query := readQuery(c.Args)
	for _, it := range items {
		id := sanitize.SanitizeInline(it.ID, 60, sanitize.Options{Suspects: g.Suspects})
		if strings.TrimSpace(id) == "" {
			continue
		}
		out = append(out, application.ReadSource{Kind: application.SourceConn, Tool: strings.ToLower(c.Tool), Provider: t.provider.ID, ItemID: id, Query: query})
	}
	return out
}

// readQuery is what the agent asked a connector for, in one short line: only the plain search-like arguments
// (never ids of credentials or free payloads), bounded.
func readQuery(args map[string]any) string {
	var parts []string
	for _, k := range []string{"query", "q", "search", "text", "from", "to", "subject", "label", "folder", "filter", "since", "until", "after", "before", "calendar", "project", "status"} {
		if v, ok := args[k].(string); ok && strings.TrimSpace(v) != "" {
			parts = append(parts, k+"="+strings.TrimSpace(v))
		}
	}
	q := strings.Join(parts, "; ")
	if r := []rune(q); len(r) > 200 {
		q = string(r[:200])
	}
	return strings.Join(strings.FieldsFunc(q, func(r rune) bool { return r == '\n' || r == '\r' || r == '\t' }), " ")
}

func sortedKeys(m map[string]any) []string {
	ks := make([]string, 0, len(m))
	for k := range m {
		ks = append(ks, k)
	}
	sort.Strings(ks)
	return ks
}

func metaString(v any, s *sanitize.Suspects) string {
	switch x := v.(type) {
	case string:
		return sanitize.SanitizeInline(x, 120, sanitize.Options{Suspects: s})
	case []string:
		return sanitize.SanitizeInline(strings.Join(x, ","), 120, sanitize.Options{Suspects: s})
	}
	return sanitize.SanitizeInline(fmt.Sprint(v), 120, sanitize.Options{Suspects: s})
}

// ---- deferred sends (mandatory cancellation window) ----

// schedule stores an approved send and returns immediately; the message goes
// out only when the window ends (ProcessDue) and everything re-validates.
func (g *Gateway) schedule(ctx context.Context, c application.GatewayCall, t target, cd candidate, rcpt []string) application.GatewayOutcome {
	until := g.now().Add(g.HoldWindow())
	payload := map[string]any{}
	for k, v := range c.Args {
		if k != "connection_alias" {
			payload[k] = v
		}
	}
	holdID := uuid.NewString()
	if e := g.entryForKey(c.ApprovalID); e != nil {
		holdID = e.id // one id for the item's whole life
	}
	h := connections.Hold{ID: holdID, OrgID: c.Org, ConnectionID: cd.conn.ID, GrantID: cd.grant.ID, AgentID: c.AgentID,
		TaskID: c.TaskID, ApprovalID: c.ApprovalID, Tool: c.Tool, Action: c.Action, Capability: t.cap, Payload: payload,
		Summary: g.subjectSummary(payload), Recipients: rcpt, Status: connections.HoldHeld, HoldUntil: until,
		CreatedAt: g.now(), Tainted: c.Tainted}
	if h.Recipients == nil {
		h.Recipients = []string{}
	}
	if err := g.Conns.Store.PutHold(ctx, h); err != nil {
		return g.deny(ctx, c, t, cd, controls.CodeUnavailable)
	}
	g.mu.Lock()
	delete(g.entries, h.ID) // the hold now represents the item
	g.mu.Unlock()
	g.usage(ctx, c, t, cd, connections.Usage{Decision: "allowed", Status: "scheduled", ResourceRef: fmt.Sprintf("recipients=%d hold_id=%s", len(rcpt), h.ID), Tainted: c.Tainted})
	g.Emit(ctx, c.Org, "tool_call.hold_changed", map[string]any{"hold_id": h.ID, "status": h.Status, "hold_until": until, "agent_id": c.AgentID,
		"recipients": h.Recipients, "tool_call": g.holdItem(ctx, h)})
	return application.GatewayOutcome{Decision: "allowed", Status: "scheduled", ConnectionID: cd.conn.ID, HoldID: h.ID, HoldUntil: &until,
		Summary: fmt.Sprintf("send scheduled; it can be cancelled until %s", until.Format(time.RFC3339))}
}

// Holds lists holds of an organization (payload never included).
func (g *Gateway) Holds(ctx context.Context, org, status string) ([]connections.Hold, error) {
	hs, err := g.Conns.Store.ListHolds(ctx, org, status)
	if hs == nil {
		hs = []connections.Hold{}
	}
	return hs, err
}

// CancelHold cancels a held send before it goes out.
func (g *Gateway) CancelHold(ctx context.Context, org, id, actor string) (connections.Hold, error) {
	h, err := g.Conns.Store.GetHold(ctx, org, id)
	if err != nil {
		return connections.Hold{}, err
	}
	if h.Status != connections.HoldHeld {
		return h, fmt.Errorf("%w: hold is %s", connections.ErrConflict, h.Status)
	}
	return g.finishHold(ctx, h, connections.HoldCancelled, "cancelled_by_user", actor), nil
}

func (g *Gateway) finishHold(ctx context.Context, h connections.Hold, status, reason, actor string) connections.Hold {
	h.Status, h.Reason, h.DecidedBy = status, reason, actor
	h.Payload = nil // message content is dropped once the hold is decided
	_ = g.Conns.Store.UpdateHold(context.WithoutCancel(ctx), h)
	g.Audit(ctx, h.OrgID, firstNonEmpty(actor, "system"), "tool_call.hold_"+status, "connection", h.ConnectionID, map[string]any{"hold_id": h.ID, "reason": reason, "agent_id": h.AgentID})
	g.Emit(ctx, h.OrgID, "tool_call.hold_changed", map[string]any{"hold_id": h.ID, "status": status, "reason": reason, "tool_call": g.holdItem(ctx, h)})
	return h
}

func firstNonEmpty(a, b string) string {
	if a != "" {
		return a
	}
	return b
}

// CancelHoldsFor cancels every held send of a connection (revoke/suspend).
func (g *Gateway) CancelHoldsFor(ctx context.Context, org, connID, reason string) int {
	hs, _ := g.Conns.Store.ListHolds(ctx, org, connections.HoldHeld)
	n := 0
	for _, h := range hs {
		if connID == "" || h.ConnectionID == connID {
			g.finishHold(ctx, h, connections.HoldCancelled, reason, "system")
			n++
		}
	}
	return n
}

// CancelHoldsOfTasks cancels the held sends that belong to the given tasks or approvals (a cancelled request): an
// approved send waiting in its undo window never goes out. It returns how many were cancelled.
func (g *Gateway) CancelHoldsOfTasks(ctx context.Context, org string, taskIDs, approvalIDs []string, reason, actor string) int {
	hs, err := g.Conns.Store.ListHolds(ctx, org, connections.HoldHeld)
	if err != nil {
		return 0
	}
	n := 0
	for _, h := range hs {
		if (h.TaskID != "" && slices.Contains(taskIDs, h.TaskID)) || (h.ApprovalID != "" && slices.Contains(approvalIDs, h.ApprovalID)) {
			g.finishHold(ctx, h, connections.HoldCancelled, reason, firstNonEmpty(actor, "system"))
			n++
		}
	}
	return n
}

// ProcessDue sends the holds whose window ended, after re-validating controls,
// connection, grant and limits. Anything that no longer holds is cancelled.
func (g *Gateway) ProcessDue(ctx context.Context) int {
	hs, err := g.Conns.Store.ListDueHolds(ctx, g.now())
	if err != nil {
		return 0
	}
	sent := 0
	for _, h := range hs {
		if g.sendHold(ctx, h) {
			sent++
		}
	}
	return sent
}

func (g *Gateway) sendHold(ctx context.Context, h connections.Hold) bool {
	t, ok := g.lookup(h.Tool, h.Action)
	if !ok {
		g.finishHold(ctx, h, connections.HoldFailed, connections.CodeInvalidArgs, "system")
		return false
	}
	call := application.GatewayCall{Org: h.OrgID, AgentID: h.AgentID, TaskID: h.TaskID, Tool: h.Tool, Action: h.Action, Args: h.Payload,
		ApprovalID: h.ApprovalID, Tainted: h.Tainted}
	conn, err := g.Conns.Store.GetConnection(ctx, h.OrgID, h.ConnectionID)
	if err != nil {
		g.finishHold(ctx, h, connections.HoldCancelled, connections.CodeConnectionUnavailable, "system")
		return false
	}
	gr, err := g.Conns.Store.GetGrant(ctx, h.OrgID, h.ConnectionID, h.AgentID)
	now := g.now()
	if err != nil || gr.Status != connections.GrantActive || (gr.ValidUntil != nil && now.After(*gr.ValidUntil)) || !contains(gr.Capabilities, t.cap) ||
		!g.Conns.AgentFits(ctx, h.OrgID, conn, h.AgentID) {
		g.finishHold(ctx, h, connections.HoldCancelled, connections.CodeScopeNotGranted, "system")
		return false
	}
	cd := candidate{conn: conn, grant: gr}
	if g.rehearsing(ctx, call) {
		// B9: the agent went into rehearsal while its send waited out the window:
		// nothing goes out; the item returns to the queue for a human decision.
		g.requeue(ctx, h, CodeRehearsal)
		return false
	}
	if code := g.validate(ctx, call, t, cd, true); code != "" {
		if code == controls.CodeUnavailable {
			return false // transient: retry on the next tick
		}
		if controlCodes[code] {
			g.requeue(ctx, h, code)
		} else {
			g.finishHold(ctx, h, connections.HoldCancelled, code, "system")
		}
		g.usage(ctx, call, t, cd, connections.Usage{Decision: "denied", DenyReason: code, Status: "skipped"})
		return false
	}
	out := g.run(ctx, call, t, cd, h.Recipients, true)
	if out.Status != "succeeded" {
		g.finishHold(ctx, h, connections.HoldFailed, out.DenyReason, "system")
		return false
	}
	g.finishHold(ctx, h, connections.HoldSent, "", "system")
	return true
}

// Run processes due holds and pending provider revocations until ctx ends.
func (g *Gateway) Run(ctx context.Context, every time.Duration) {
	t := time.NewTicker(every)
	defer t.Stop()
	for n := 1; ; n++ {
		select {
		case <-ctx.Done():
			return
		case <-t.C:
			g.ProcessDue(ctx)
			if n%60 == 0 && g.OrgIDs != nil {
				for _, org := range g.OrgIDs(ctx) {
					g.Conns.SweepRevocations(ctx, org)
				}
			}
		}
	}
}

// ---- control hooks ----

// OnKillSwitch cancels every held send; lockdown also suspends all connections.
func (g *Gateway) OnKillSwitch(ctx context.Context, org, level, actor string) {
	g.RequeueHolds(ctx, org, "kill_switch") // nothing runs by inertia: a human approves again
	if level == controls.LevelLockdown {
		g.Conns.SuspendAll(ctx, org, actor, "kill_switch")
	}
}

// OnRelease optionally resumes the connections a lockdown suspended.
func (g *Gateway) OnRelease(ctx context.Context, org, actor string, resume bool) {
	if resume {
		g.Conns.ResumeAll(ctx, org, actor)
	}
}
