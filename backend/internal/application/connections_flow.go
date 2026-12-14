package application

import (
	"context"
	"fmt"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// This file wires the connections/controls ports into the orchestrator
// (docs/architecture/integrations-credentials.md sections 7, 8 and 14). Every
// hook is a no-op while the ports are not set, so the simulation keeps working
// exactly as before.

// connState holds the optional ports.
type connState struct {
	guard ExecutionGuard
	gw    ToolGateway
	plans PlanReviewer
	gate  TaskGate // optional project gate (projects_hooks.go)
	// reviewPolicy says which tasks get a quality review (review.go); set with the gate when it implements it.
	reviewPolicy ReviewPolicy
	// poll is how often a blocked task re-checks the guard.
	poll time.Duration
}

// runExt is the per-request state added by this feature.
type runExt struct {
	mu        sync.Mutex
	readOnly  bool                  // the human marked the request "no external actions"
	env       string                // the environment the request runs in (envpin.go): "" = live traffic, "draft" = an evaluation of the draft
	rehearsal bool                  // B9: the request runs as a rehearsal (rehearsal.go): no side effect is executed
	tainted   bool                  // the request was started by third-party content (an inbox trigger): every task starts tainted
	taint     map[string]*taskTaint // task id -> what it read
	seen      map[string]*taskSeen  // task id -> ids of what its reads returned (evidence.go)
}

type taskTaint struct {
	tainted   bool
	suspected bool
	conns     []string
}

// SetConnections installs the controls guard, the Tool Gateway and the plan
// reviewer. Any of them may be nil.
func (o *Orchestrator) SetConnections(g ExecutionGuard, gw ToolGateway, p PlanReviewer) {
	o.conn.guard, o.conn.gw, o.conn.plans = g, gw, p
	if o.conn.poll <= 0 {
		o.conn.poll = 500 * time.Millisecond
	}
}

// SetGuardPoll changes how often blocked tasks re-check the guard (tests).
func (o *Orchestrator) SetGuardPoll(d time.Duration) { o.conn.poll = d }

func (r *run) taintOf(taskID string) *taskTaint {
	r.ext.mu.Lock()
	defer r.ext.mu.Unlock()
	if r.ext.taint == nil {
		r.ext.taint = map[string]*taskTaint{}
	}
	t := r.ext.taint[taskID]
	if t == nil {
		t = &taskTaint{tainted: r.ext.tainted}
		r.ext.taint[taskID] = t
	}
	return t
}

func (r *run) readOnlyRequest() bool {
	r.ext.mu.Lock()
	defer r.ext.mu.Unlock()
	return r.ext.readOnly
}

// SetAnomalyObserver installs the anomaly detection observer for spend.
func (o *Orchestrator) SetAnomalyObserver(a AnomalyObserver) { o.budget.observer = a }

// admitTask blocks (visibly) while the kill switch, an agent pause or a drain
// forbids work, and returns false only when ctx ends. A paused task is not
// lost: it resumes from the same point once allowed (the guard fails closed,
// so an unreachable controls store keeps the task waiting).
func (o *Orchestrator) admitTask(ctx context.Context, rs *run, t domain.Task) bool {
	g := o.conn.guard
	if g == nil {
		return true
	}
	org := o.org(ctx)
	announced := false
	resume := func() {}
	defer func() { resume() }()
	for {
		v := g.Admit(ctx, org, t.AgentID)
		if v.Allowed {
			if announced {
				resume() // take a scheduler slot again before continuing
				o.setState(ctx, t.AgentID, domain.StateWorking, "Reanudado: "+t.Title, &t.ID, 10)
			}
			return true
		}
		if !announced {
			announced = true
			resume = YieldSlot(ctx) // a paused task does not hold a scheduler slot
			tid := t.ID
			o.setState(ctx, t.AgentID, domain.StateBlocked, "En pausa ("+pauseWhy(v.Code)+"): "+t.Title, &tid, 0)
			o.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "task.paused", Entity: "task", EntityID: t.ID,
				Details: map[string]any{"reason": v.Code, "agent_id": t.AgentID}})
		}
		select {
		case <-ctx.Done():
			return false
		case <-time.After(o.conn.poll):
		}
	}
}

// reviewPlan implements the mandatory plan review (owner decision 7): when the
// plan can reach a connection with write capabilities (or the org asks for
// review of everything) nothing runs until a human approves. Removed tasks are
// wired to a dependency that never completes, so the scheduler skips them and
// everything that depends on them.
func (o *Orchestrator) reviewPlan(ctx context.Context, rs *run, tasks []domain.Task) bool {
	return o.reviewPlanSince(ctx, rs, tasks, time.Now().UTC())
}

// reviewPlanSince is reviewPlan for a review that began at since (a request
// resumed after a restart keeps the original deadline, decision D-A1b).
func (o *Orchestrator) reviewPlanSince(ctx context.Context, rs *run, tasks []domain.Task, since time.Time) bool {
	p := o.conn.plans
	if p == nil {
		return true
	}
	org := o.org(ctx)
	// A project's plan review waits like its approvals (W2): no 30-minute expiry
	// unless PROJECT_APPROVAL_TIMEOUT is set.
	wait := o.cfg.ApprovalWait()
	if o.projectOwned(ctx, rs) {
		wait = o.cfg.ProjectApprovalTimeout
	}
	deadline := since.Add(wait)
	if wait > 0 && !time.Now().Before(deadline) {
		o.cancelPlanned(ctx, rs, tasks, "plan sin revisar")
		o.failRequest(ctx, rs, assistantID, "Plan sin revisar", fmt.Errorf("el plan no se revisó a tiempo"))
		return false
	}
	infos := make([]PlanTaskInfo, 0, len(tasks))
	for _, t := range tasks {
		infos = append(infos, PlanTaskInfo{ID: t.ID, Title: t.Title, AgentID: t.AgentID, DependsOn: t.DependsOn})
	}
	_, required, ch, err := p.Begin(ctx, org, rs.req.ID, infos)
	if err != nil {
		o.cancelPlanned(ctx, rs, tasks, "revisión de plan no disponible")
		o.failRequest(ctx, rs, assistantID, "No pude preparar la revisión del plan", err)
		return false
	}
	if !required {
		return true
	}
	o.setGate(ctx, rs, &RunGate{Kind: GatePlanReview, StartedAt: since}) // durable: the review survives a restart
	o.setState(ctx, assistantID, domain.StateWaiting, "Esperando la revisión de tu plan", nil, 20)
	o.emitMetrics(ctx)
	var timerC <-chan time.Time
	if wait > 0 {
		timer := time.NewTimer(time.Until(deadline))
		defer timer.Stop()
		timerC = timer.C
	}
	select {
	case d := <-ch:
		if !d.Approved {
			o.cancelPlanned(ctx, rs, tasks, "plan rechazado")
			o.failRequest(ctx, rs, assistantID, "Plan rechazado", fmt.Errorf("el plan no fue aprobado"))
			return false
		}
		rs.ext.mu.Lock()
		rs.ext.readOnly = d.NoExternalActions
		rs.ext.mu.Unlock()
		removed := map[string]bool{}
		for _, id := range d.RemoveTaskIDs {
			removed[id] = true
		}
		for i := range tasks {
			if removed[tasks[i].ID] {
				tasks[i].DependsOn = append(append([]string{}, tasks[i].DependsOn...), "removed:"+tasks[i].ID)
			}
		}
		o.rec.Audit(ctx, domain.AuditLog{Actor: ActorFrom(ctx, "user"), Action: "plan.approved", Entity: "request", EntityID: rs.req.ID,
			Details: map[string]any{"removed": d.RemoveTaskIDs, "no_external_actions": d.NoExternalActions}})
		rs.removed = append([]string{}, d.RemoveTaskIDs...)
		o.setGate(ctx, rs, nil) // a resumed run keeps "no external actions" and the removed tasks
		return true
	case <-timerC:
		p.Forget(org, rs.req.ID)
		o.cancelPlanned(ctx, rs, tasks, "plan sin revisar")
		o.failRequest(ctx, rs, assistantID, "Plan sin revisar", fmt.Errorf("el plan no se revisó a tiempo"))
		return false
	case <-ctx.Done():
		p.Forget(org, rs.req.ID)
		return false
	}
}

// sourcesFor lists the platforms the agent may query (nil without a gateway
// that can tell).
func (o *Orchestrator) sourcesFor(ctx context.Context, agentID string) []SourceRef {
	sl, ok := o.conn.gw.(SourceLister)
	if !ok {
		return nil
	}
	return sl.SourcesFor(ctx, o.org(ctx), agentID)
}

const maxReadsPerRound = 5

// connectionReads executes the connection-backed READ tool requests of a task
// between runtime turns (up to two rounds): results come back sanitized and
// delimited as untrusted data and are handed to the runtime as external
// content; the task becomes tainted. Write requests are never run here.
func (o *Orchestrator) connectionReads(ctx context.Context, rs *run, t *domain.Task, agent domain.Agent, in RunTaskRequest, resp RunTaskResponse) RunTaskResponse {
	resp = o.webReads(ctx, rs, t, agent, in, resp) // web search/fetch: its own reads (web_flow.go)
	resp = o.extReads(ctx, rs, t, agent, in, resp) // external agents of other platforms, governed (ext_flow.go)
	gw := o.conn.gw
	if gw == nil {
		return resp
	}
	org := o.org(ctx)
	var notes []string // evidence lines; appended to whichever response we return
	fin := func() RunTaskResponse {
		resp.Output.Evidence = append(resp.Output.Evidence, notes...)
		return resp
	}
	rounds := o.cfg.WorkReadRounds // F2: bounded work loop (WORK_READ_ROUNDS, default 4, at most 10)
	if rounds <= 0 {
		rounds = 4
	}
	rounds = min(rounds, 10)
	for round := 0; round < rounds; round++ {
		var reads, rest []ToolRequest
		for _, tr := range resp.ToolRequests {
			if gw.Route(ctx, org, agent.ID, tr.Tool, tr.Action) == RouteRead {
				reads = append(reads, tr)
			} else {
				rest = append(rest, tr)
			}
		}
		if len(reads) == 0 {
			return fin()
		}
		if !o.admitTask(ctx, rs, *t) {
			resp.ToolRequests = rest
			return fin()
		}
		taint := rs.taintOf(t.ID)
		var blocks []string
		var trusted []TrustedBlock
		var images []ImagePart
		for i, tr := range reads {
			if i >= maxReadsPerRound {
				break
			}
			// RBAC + ABAC access rules also judge reads (access_flow.go); without access rules this is one cached lookup.
			if o.policy != nil {
				if pv := o.policy.DecideRead(ctx, o.policyInput(rs, agent, tr)); pv.Denied() {
					o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "tool.denied", Entity: "task", EntityID: t.ID,
						Details: map[string]any{"tool": tr.Tool, "action": tr.Action, "reason": "policy:" + pv.RuleID, "effect": pv.Effect,
							"trace": pv.Trace, "on_behalf_of": rs.requestedBy}})
					notes = append(notes, fmt.Sprintf("Lectura %s.%s no disponible: una regla de acceso de la empresa no lo permite", tr.Tool, tr.Action))
					continue
				}
			}
			out := gw.Execute(ctx, GatewayCall{Org: org, AgentID: agent.ID, TaskID: t.ID, RequestID: rs.req.ID, OnBehalfOf: rs.requestedBy,
				Tool: tr.Tool, Action: tr.Action, Args: tr.Args, Autonomy: agent.Autonomy, Tainted: taint.tainted,
				ReadOnlyRequest: rs.readOnlyRequest()})
			switch {
			case out.Decision == "allowed" && out.Status == "succeeded":
				blocks = append(blocks, out.Blocks...)
				trusted = append(trusted, out.Trusted...)
				images = append(images, out.Images...)
				rs.ext.mu.Lock()
				taint.tainted = taint.tainted || out.Tainted
				taint.suspected = taint.suspected || out.InjectionSuspected
				if out.ConnectionID != "" {
					taint.conns = append(taint.conns, out.ConnectionID)
				}
				rs.ext.mu.Unlock()
				rs.recordSources(t.ID, out.Sources, time.Now().UTC()) // B6: what citations may point to
			default:
				reason := out.DenyReason
				if reason == "" {
					reason = out.Decision
				}
				o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "tool.denied", Entity: "task", EntityID: t.ID,
					Details: map[string]any{"tool": tr.Tool, "action": tr.Action, "reason": reason}})
				notes = append(notes, fmt.Sprintf("Lectura %s.%s no disponible (%s)", tr.Tool, tr.Action, reason))
			}
		}
		if len(blocks) == 0 && len(trusted) == 0 {
			resp.ToolRequests = rest
			return fin()
		}
		in2 := in
		in2.ExternalContent = append(append([]string{}, in.ExternalContent...), blocks...)
		withImages(&in2, images)
		in2.LoadedSkills = append([]TrustedBlock{}, in.LoadedSkills...)
		for _, tb := range trusted {
			addLoadedSkill(&in2, tb)
		}
		res, err := o.reserveOrPause(ctx, rs, agent.ID, t.ID, domain.UsageRunTask)
		if err != nil {
			resp.ToolRequests = rest
			return fin()
		}
		var next RunTaskResponse
		err = o.call(ctx, "run-task", func(c context.Context) (err error) {
			next, err = o.rtRunTask(c, rs, "read-followup", in2)
			return err
		})
		if err != nil {
			res.Release()
			resp.ToolRequests = rest
			return fin()
		}
		o.recordUsage(ctx, rs, t.ID, agent.ID, domain.UsageRunTask, next.Usage, next.ToolRequests, res)
		next.Notices = mergeNotices(resp.Notices, next.Notices)
		resp, in = next, in2
		resp.Output.Normalize()
	}
	// Reads left after the last round are dropped (the model asked for too much).
	var keep []ToolRequest
	for _, tr := range resp.ToolRequests {
		if gw.Route(ctx, org, agent.ID, tr.Tool, tr.Action) != RouteRead {
			keep = append(keep, tr)
		}
	}
	resp.ToolRequests = keep
	return fin()
}

// legacyBlocked applies read-only mode and the per-tool kill switch to tools
// that are NOT connection-backed (the simulated fakes), so the controls hold
// everywhere. It returns true when the request must not run.
func (o *Orchestrator) legacyBlocked(ctx context.Context, rs *run, t *domain.Task, agent domain.Agent, tr ToolRequest) bool {
	g := o.conn.guard
	if g == nil {
		return false
	}
	org := o.org(ctx)
	reason := ""
	switch {
	case g.ToolBlocked(ctx, org, tr.Tool, tr.Action):
		reason = "tool_disabled"
	case g.IsSideEffect(tr.Tool, tr.Action) && (rs.readOnlyRequest() || g.SideEffectsBlocked(ctx, org, agent.ID)):
		reason = "read_only_mode"
	}
	if reason == "" {
		return false
	}
	o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "tool.denied", Entity: "task", EntityID: t.ID,
		Details: map[string]any{"tool": tr.Tool, "action": tr.Action, "reason": reason, "simulated": true}})
	if t.Output != nil {
		t.Output.Evidence = append(t.Output.Evidence, fmt.Sprintf("Acción %s.%s bloqueada (%s)", tr.Tool, tr.Action, reason))
	}
	return true
}

// gatewayCall builds the gateway call of a tool request with the taint of the task.
func (o *Orchestrator) gatewayCall(ctx context.Context, rs *run, t domain.Task, agent domain.Agent, tr ToolRequest) GatewayCall {
	taint := rs.taintOf(t.ID)
	rs.ext.mu.Lock()
	defer rs.ext.mu.Unlock()
	return GatewayCall{Org: o.org(ctx), Locale: rs.style.Locale, AgentID: agent.ID, TaskID: t.ID, RequestID: rs.req.ID, OnBehalfOf: rs.requestedBy,
		Tool: tr.Tool, Action: tr.Action, Args: tr.Args, Autonomy: agent.Autonomy, Tainted: taint.tainted,
		ReadConnections: append([]string{}, taint.conns...), InjectionSuspected: taint.suspected, ReadOnlyRequest: rs.ext.readOnly}
}

// gatewayTool routes a tool request through the Tool Gateway when it is
// connection-backed. handled=false means "use the legacy path". pv is the
// verdict of the policy layer (already checked: not a deny); its approval
// requirements (role, double approval) are attached to the gateway's approval.
// onPending (optional) is told about the approval right after it is requested
// (the durable checkpoint of the task).
func (o *Orchestrator) gatewayTool(ctx context.Context, rs *run, t *domain.Task, agent domain.Agent, tr ToolRequest, pv PolicyVerdict,
	onPending func(approvalID string, p GatewayPending)) (handled bool, out Outcome) {
	gw := o.conn.gw
	if gw == nil {
		return false, OutcomeDone
	}
	org := o.org(ctx)
	switch gw.Route(ctx, org, agent.ID, tr.Tool, tr.Action) {
	case RouteNone:
		return false, OutcomeDone
	case RouteRead:
		// A read that survived connectionReads (budget of rounds): not executed.
		o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "tool.read_skipped", Entity: "task", EntityID: t.ID,
			Details: map[string]any{"tool": tr.Tool, "action": tr.Action}})
		execFrom(ctx).decide(tr.Tool, tr.Action, "allow")
		return true, OutcomeDone
	}
	if !o.admitTask(ctx, rs, *t) {
		return true, OutcomeFailed
	}
	call := o.gatewayCall(ctx, rs, *t, agent, tr)
	if pv.NeedsApproval() && isPermissionRule(pv.RuleID) {
		// The agent's approval permissions ask for this action (permissions.go): the gateway must hold it too,
		// as it does for an agent that asks for everything. Other engine rules keep their documented behaviour.
		call.Autonomy = "approve_each"
	}
	res := gw.Execute(ctx, call)

	switch res.Decision {
	case DecisionRehearsed: // B9: the gateway found a rehearsal the orchestrator did not (switch turned on just now)
		o.rehearsedByGateway(ctx, rs, t, agent, tr, res)
		execFrom(ctx).decide(tr.Tool, tr.Action, "rehearsed")
		return true, OutcomeDone
	case "denied":
		o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "tool.denied", Entity: "task", EntityID: t.ID,
			Details: map[string]any{"tool": tr.Tool, "action": tr.Action, "reason": res.DenyReason}})
		execFrom(ctx).decide(tr.Tool, tr.Action, "deny")
		noteTask(t, "Acción %s.%s denegada (%s) %s", tr.Tool, tr.Action, res.DenyReason, res.Summary)
		return true, OutcomeDone
	case "allowed":
		if o.policy != nil {
			o.policy.Reserve(ctx, o.policyInput(rs, agent, tr)) // counts against the windowed limits
		}
		o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "tool.executed", Entity: "task", EntityID: t.ID,
			Details: map[string]any{"tool": tr.Tool, "action": tr.Action, "status": res.Status, "hold_id": res.HoldID}})
		execFrom(ctx).decide(tr.Tool, tr.Action, "allow")
		noteTask(t, "%s.%s: %s", tr.Tool, tr.Action, res.Summary)
		if res.Notice != "" { // a draft ran without asking: the person is told what was prepared (class DRAFT)
			noteTask(t, "%s", res.Notice)
			o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "tool.draft_prepared", Entity: "task", EntityID: t.ID,
				Details: map[string]any{"tool": tr.Tool, "action": tr.Action, "risk_class": res.RiskClass}})
		}
		if res.Status == "failed" && isFileWrite(tr) {
			rs.noteFailedWrite(t.ID, tr, res.Summary)
		}
		return true, OutcomeDone
	}
	// needs_approval: the human decides; the approval is bound to these exact args.
	p := res.Pending
	if p == nil {
		return true, OutcomeDone
	}
	execFrom(ctx).decide(tr.Tool, tr.Action, "require_approval")
	risk := strings.ToLower(p.Risk)
	if risk != "low" && risk != "medium" && risk != "high" {
		risk = "high"
	}
	ap := domain.Approval{TaskID: t.ID, AgentID: agent.ID, Action: tr.Action, Risk: risk, Title: p.Title, Details: p.Details,
		Context: map[string]any{"account": p.Account, "recipients": p.Recipients, "reversibility": p.Reversibility, "tainted": p.Tainted,
			"external_origin": p.ExternalOrigin, "hold_seconds": p.HoldSeconds, "flags": p.Flags, "args_hash": p.ArgsHash, "outbox_id": p.OutboxID}}
	if p.Path != "" { // a drive change: which file and what is done to it (other tools carry no path)
		ap.Context["path"], ap.Context["action"] = p.Path, p.Action
	}
	governApproval(&ap, rs, pv)
	standing, hasStanding := o.markStanding(ctx, rs, &ap, agent, tr.Tool, nativeStandingRule(*p))
	t.Status = domain.TaskAwaitingApproval
	if err := o.store.UpdateTask(ctx, org, *t); err != nil {
		o.failTask(ctx, rs, *t, err)
		return true, OutcomeFailed
	}
	// Bind the outbox item to the approval before the approval is visible: a
	// human approving from the outbox right away must resolve this approval.
	ap.ID = newID()
	gw.RegisterApproval(ap.ID, *p)
	var ch <-chan domain.Approval
	var err error
	if hasStanding {
		ap, ch, err = o.approvals.RequestAuto(ctx, ap, standing.ID)
		if err == nil {
			o.standing.Used(ctx, standing, ap.ID, t.ID)
		}
	} else {
		ap, ch, err = o.approvals.Request(ctx, ap)
	}
	if err != nil {
		gw.ApprovalResolved(ap.ID, false)
		o.failTask(ctx, rs, *t, err)
		return true, OutcomeFailed
	}
	if onPending != nil {
		onPending(ap.ID, *p)
	}
	return true, o.gatewayAwait(ctx, rs, t, agent, tr, call, *p, ap, ch, o.approvals.Deadline(ap))
}

// nativeStandingRule maps what a native tool (the drive) held for approval to a
// rule id StandingEligibility understands: only a hold caused by the agent's own
// autonomy level, on a versioned (undoable) change that carries nothing read
// from outside, can be remembered. Connection-backed actions (email and the
// like) never qualify: their tools are not on the allow-list.
func nativeStandingRule(p GatewayPending) string {
	// Only versioned, internal changes (the drive keeps every version: one click
	// undoes them). A task that read other agents' files (long-term memory, project
	// inputs) is tainted, but its versioned write to the drive can still be
	// remembered: content from outside the organization (ExternalOrigin) cannot.
	if p.ExternalOrigin || p.Reversibility != "versioned" {
		return "native.restricted"
	}
	for _, f := range p.Flags {
		if f != "autonomy" {
			return "native.restricted"
		}
	}
	return "native.autonomy"
}

func noteTask(t *domain.Task, format string, a ...any) {
	if t.Output != nil {
		t.Output.Evidence = append(t.Output.Evidence, fmt.Sprintf(format, a...))
	}
}

// gatewayAwait waits for the human decision on a gateway action and executes
// it (re-validated by the gateway) once approved. It is also the resume point
// of a task interrupted by a restart, which keeps the approval's original
// deadline. The approved action runs at most once: the checkpoint is marked
// before the call and the gateway claims the approval id in its ledger.
func (o *Orchestrator) gatewayAwait(ctx context.Context, rs *run, t *domain.Task, agent domain.Agent, tr ToolRequest, call GatewayCall,
	p GatewayPending, ap domain.Approval, ch <-chan domain.Approval, deadline time.Time) Outcome {
	gw := o.conn.gw
	org := o.org(ctx)
	tid := t.ID
	o.setRequestStatus(ctx, rs, domain.RequestAwaitingApproval)
	o.setState(ctx, agent.ID, domain.StateAwaitingApproval, "Esperando aprobación: "+ap.Title, &tid, 80)
	o.emitMetrics(ctx)
	decision, err := o.awaitApproval(ctx, rs, ch, ap, deadline)
	if err != nil {
		return OutcomeFailed // cancelled
	}
	approved := decision.Status == domain.ApprovalApproved
	if approved && o.policy != nil {
		// The rules may have changed while the approval waited: re-validate.
		if rv := o.policy.Recheck(ctx, o.policyInput(rs, agent, tr), decision.ID, approverIDs(decision)); rv.Denied() {
			approved = false
			o.policyDenied(ctx, t, agent, tr, rv, false)
		}
	}
	gw.ApprovalResolved(ap.ID, approved)
	o.setRequestStatus(ctx, rs, domain.RequestRunning)
	if !approved {
		fin := time.Now().UTC()
		t.Status, t.FinishedAt = domain.TaskBlocked, &fin
		if err := o.store.UpdateTask(ctx, org, *t); err != nil {
			o.log.Warn("update task", "err", err)
		}
		o.setState(ctx, agent.ID, domain.StateBlocked, "Acción rechazada: "+ap.Title, &tid, 80)
		o.rec.Emit(ctx, Action{Type: domain.EvTaskBlocked, AgentID: agent.ID, Entity: "task", EntityID: t.ID,
			Payload: map[string]any{"task": *t}, Text: fmt.Sprintf("Tarea bloqueada (aprobación rechazada): %s", t.Title)})
		o.emitMetrics(ctx)
		o.approvalExpired(ctx, *t, decision)
		return OutcomeBlocked
	}
	t.Status = domain.TaskRunning
	call.ApprovedArgsHash, call.ApprovalID = p.ArgsHash, decision.ID
	// At most once: a restart after this point never executes it again.
	o.markExecuted(ctx, t.ID, decision.ID)
	// Everything is re-validated at execution time (TOCTOU): a revoked grant or
	// an active kill switch stops an approved action.
	res2 := gw.Execute(ctx, call)
	switch {
	case res2.Decision == DecisionRehearsed:
		// B9: the agent went into rehearsal while the approval waited. The approval
		// does not override it: nothing ran; it is recorded as "would have done".
		o.rehearsedByGateway(ctx, rs, t, agent, tr, res2)
	case res2.Decision == "denied":
		o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "tool.denied", Entity: "task", EntityID: t.ID,
			Details: map[string]any{"tool": tr.Tool, "action": tr.Action, "reason": res2.DenyReason, "approval_id": decision.ID}})
		noteTask(t, "Acción aprobada pero denegada al ejecutar (%s)", res2.DenyReason)
	case res2.Status == StatusAlreadyExecuted:
		o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "tool.execution_skipped", Entity: "task", EntityID: t.ID,
			Details: map[string]any{"tool": tr.Tool, "action": tr.Action, "approval_id": decision.ID, "reason": "already_executed", "hold_id": res2.HoldID}})
		noteTask(t, "%s.%s: la acción aprobada ya se había ejecutado", tr.Tool, tr.Action)
	default:
		o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "tool.executed", Entity: "task", EntityID: t.ID,
			Details: map[string]any{"tool": tr.Tool, "action": tr.Action, "status": res2.Status, "approval_id": decision.ID, "approvers": approverIDs(decision), "hold_id": res2.HoldID}})
		noteTask(t, "%s.%s: %s", tr.Tool, tr.Action, res2.Summary)
	}
	o.setState(ctx, agent.ID, domain.StateWorking, "Acción aprobada, finalizando: "+t.Title, &tid, 90)
	return OutcomeDone
}

// pauseWhy is the reason of a pause in words (the agent card showed "En pausa (kill_switch_active)").
func pauseWhy(code string) string {
	switch code {
	case "kill_switch_active":
		return "todo detenido"
	case "agent_paused":
		return "agente en pausa"
	case "read_only_mode":
		return "solo lectura"
	case "outside_hours":
		return "fuera de horario"
	case "controls_unavailable":
		return "controles no disponibles"
	}
	return "control de seguridad"
}
