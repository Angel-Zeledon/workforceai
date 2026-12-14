package application

import (
	"context"
	"fmt"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Projects hook (docs/architecture/workflow-visualization.md): a project is a
// set of real tasks submitted as ONE request (SubmitPlan), so scheduling,
// dependencies, parallelism, budget caps, approvals, the kill switch and the
// audit trail are the orchestrator's. The only thing the orchestrator does not
// know is the project itself: pause/cancel of a whole project and the human
// gates of a project plan. internal/projects plugs in here through a TaskGate,
// consulted once per task right after the execution guard (kill switch, agent
// pause) admitted it and before any budget is reserved.

// GateAction is what a TaskGate decides for one task.
type GateAction int

const (
	// GateRun lets the task run normally (the zero value: no gate, no change).
	GateRun GateAction = iota
	// GateHold keeps the task waiting (project paused); it is asked again shortly.
	GateHold
	// GateAbort blocks the task for good (project cancelled, gate rejected).
	GateAbort
	// GateComplete finishes the task without calling the runtime (milestones and
	// approved human gates); its dependents are released.
	GateComplete
	// GateApproval asks a human before the task starts; the answer is reported
	// back with GateResolved and the gate is consulted again.
	GateApproval
)

// GateApprovalSpec describes the approval of a GateApproval decision.
type GateApprovalSpec struct {
	Action  string
	Title   string
	Details string
	Risk    string // low|medium|high
}

// GateDecision is the answer of a TaskGate.
type GateDecision struct {
	Action  GateAction
	Reason  string
	Summary string // GateComplete: summary stored as the task output
	// Until (GateHold, optional) is the moment the gate will let the task go (the next opening of a working
	// schedule): the orchestrator sleeps until then and records a durable hold (hold.go).
	Until    time.Time
	Approval GateApprovalSpec
}

// TaskGate is implemented by the projects layer. Implementations must be
// idempotent: a task can be consulted several times.
type TaskGate interface {
	GateTask(ctx context.Context, org string, t domain.Task) GateDecision
	GateResolved(ctx context.Context, org string, t domain.Task, approvalID string, approved bool)
}

// SetTaskGate installs the project gate (nil removes it).
// A gate that is also a RequestOwner (projects) keeps its requests out of the
// restart recovery (durable.go).
func (o *Orchestrator) SetTaskGate(g TaskGate) {
	o.conn.gate = g
	o.conn.reviewPolicy, _ = g.(ReviewPolicy)
	o.durable.owner, _ = g.(RequestOwner)
}

const gatePoll = 100 * time.Millisecond

// projectGate consults the TaskGate for a task that the execution guard
// admitted. handled=false means "run the task normally".
func (o *Orchestrator) projectGate(ctx context.Context, rs *run, t domain.Task) (out Outcome, handled bool) {
	g := o.conn.gate
	if g == nil {
		return OutcomeDone, false
	}
	org := o.org(ctx)
	held := false
	resume := func() {}
	defer func() { resume() }()
	defer func() {
		if held && ctx.Err() == nil { // a shutdown keeps the hold: the restart wakes it at the same opening
			o.holdRelease(ctx, t.ID)
		}
	}()
	for {
		wake := o.holdWakeChan() // fetched BEFORE asking, so a change in between is never missed
		d := g.GateTask(ctx, org, t)
		if d.Action != GateHold {
			resume() // back from a pause: take a scheduler slot before continuing
		}
		switch d.Action {
		case GateRun:
			if held {
				// The guard may have changed while the project was paused: check again.
				if !o.admitTask(ctx, rs, t) {
					return OutcomeFailed, true
				}
				o.setState(ctx, t.AgentID, domain.StateWorking, "Reanudado: "+t.Title, &t.ID, 10)
			}
			return OutcomeDone, false
		case GateHold:
			if !held {
				held = true
				resume = YieldSlot(ctx) // a paused project task does not hold a scheduler slot
				tid := t.ID
				o.setState(ctx, t.AgentID, domain.StateBlocked, "En pausa (proyecto): "+t.Title, &tid, 0)
				o.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "task.paused", Entity: "task", EntityID: t.ID,
					Details: map[string]any{"reason": d.Reason, "agent_id": t.AgentID}})
			}
			o.holdRecord(ctx, t, d) // durable wake-up (hold.go); no-op without Until or without a store
			if !o.holdSleep(ctx, wake, d) {
				return OutcomeFailed, true
			}
		case GateAbort:
			o.blockTask(ctx, rs, t, d.Reason)
			return OutcomeBlocked, true
		case GateComplete:
			return o.completeGateTask(ctx, rs, t, d.Summary), true
		case GateApproval:
			if !o.gateApproval(ctx, rs, &t, d.Approval, g) {
				return OutcomeFailed, true
			}
		default:
			return OutcomeDone, false
		}
	}
}

// gateApproval asks a human and reports the answer to the gate. It returns
// false when the wait was interrupted (shutdown) or the approval could not be
// created (the task is then failed).
func (o *Orchestrator) gateApproval(ctx context.Context, rs *run, t *domain.Task, spec GateApprovalSpec, g TaskGate) bool {
	risk := spec.Risk
	if risk != "low" && risk != "medium" && risk != "high" {
		risk = "medium"
	}
	ap := domain.Approval{TaskID: t.ID, AgentID: t.AgentID, Action: spec.Action, Risk: risk, Title: spec.Title, Details: spec.Details,
		Context: map[string]any{gateApprovalKey: true}}
	governApproval(&ap, rs, PolicyVerdict{RequiredApprovals: 1})
	t.Status = domain.TaskAwaitingApproval
	if err := o.store.UpdateTask(ctx, o.org(ctx), *t); err != nil {
		o.failTask(ctx, rs, *t, err)
		return false
	}
	var ch <-chan domain.Approval
	var err error
	if prev, ok := o.pendingGateApproval(ctx, t.ID, spec.Action); ok {
		// Resumed after a restart: wait on the same approval, with its original
		// deadline (a decision taken meanwhile is delivered at once).
		ap, ch, err = o.approvals.Attach(ctx, prev.ID)
	} else {
		ap, ch, err = o.approvals.Request(ctx, ap)
	}
	if err != nil {
		o.failTask(ctx, rs, *t, err)
		return false
	}
	tid := t.ID
	o.setRequestStatus(ctx, rs, domain.RequestAwaitingApproval)
	o.setState(ctx, t.AgentID, domain.StateAwaitingApproval, "Esperando aprobación: "+ap.Title, &tid, 80)
	o.emitMetrics(ctx)
	resume := YieldSlot(ctx) // a task waiting for a human does not hold a scheduler slot
	res, err := o.awaitApproval(ctx, rs, ch, ap, o.approvals.Deadline(ap))
	resume()
	if err != nil {
		return false // cancelled
	}
	o.setRequestStatus(ctx, rs, domain.RequestRunning)
	t.Status = domain.TaskPending
	if err := o.store.UpdateTask(ctx, o.org(ctx), *t); err != nil {
		o.log.Warn("update task", "err", err)
	}
	g.GateResolved(ctx, o.org(ctx), *t, res.ID, res.Status == domain.ApprovalApproved)
	return true
}

// gateApprovalKey marks (in Approval.Context) the approvals of a project gate,
// so a restart resumes them instead of superseding them.
const gateApprovalKey = "project_gate"

func isGateApproval(a domain.Approval) bool {
	v, _ := a.Context[gateApprovalKey].(bool)
	return v || isSignOffApproval(a) // a sign-off (signoff.go) also survives a restart
}

// pendingGateApproval finds the gate approval a task was already waiting on
// before a restart: pending, or decided while no process was waiting (its
// answer never reached the gate, which would not be asking otherwise). The
// most recent one wins.
func (o *Orchestrator) pendingGateApproval(ctx context.Context, taskID, action string) (domain.Approval, bool) {
	all, err := o.store.ListApprovals(ctx, o.org(ctx), "")
	if err != nil {
		return domain.Approval{}, false
	}
	var found domain.Approval
	ok := false
	for _, a := range all {
		if a.TaskID == taskID && a.Action == action && isGateApproval(a) && (!ok || a.CreatedAt.After(found.CreatedAt)) {
			found, ok = a, true
		}
	}
	return found, ok
}

// blockTask marks a task that will never run (project cancelled or gate rejected).
func (o *Orchestrator) blockTask(ctx context.Context, rs *run, t domain.Task, why string) {
	fin := time.Now().UTC()
	t.Status, t.FinishedAt = domain.TaskBlocked, &fin
	defer o.recordExecution(ctx, rs, t, "blocked")
	if err := o.store.UpdateTask(context.WithoutCancel(ctx), o.org(ctx), t); err != nil {
		o.log.Warn("update task", "err", err)
	}
	o.rec.Emit(ctx, Action{Type: domain.EvTaskBlocked, AgentID: t.AgentID, Entity: "task", EntityID: t.ID,
		Payload: map[string]any{"task": t, "reason": why}, Text: fmt.Sprintf("Tarea bloqueada (%s): %s", why, t.Title)})
	o.emitMetrics(ctx)
}

// completeGateTask finishes a gate/milestone task without a runtime call.
func (o *Orchestrator) completeGateTask(ctx context.Context, rs *run, t domain.Task, summary string) Outcome {
	return o.completeGateTaskReviewed(ctx, rs, t, summary, nil)
}

// completeGateTaskReviewed is completeGateTask whose output also says who signed it.
func (o *Orchestrator) completeGateTaskReviewed(ctx context.Context, rs *run, t domain.Task, summary string, rv *domain.OutputReviewer) Outcome {
	fin := time.Now().UTC()
	t.Status, t.StartedAt, t.FinishedAt = domain.TaskDone, &fin, &fin
	t.Output = &domain.StructuredOutput{Summary: summary, Confidence: 1}
	if rv != nil {
		t.Output.AddReviewer(*rv)
	}
	t.Output.Normalize()
	if err := o.store.UpdateTask(ctx, o.org(ctx), t); err != nil {
		o.failTask(ctx, rs, t, err)
		return OutcomeFailed
	}
	rs.mu.Lock()
	rs.done[t.ID] = t
	rs.mu.Unlock()
	o.rec.Emit(ctx, Action{Type: domain.EvTaskCompleted, AgentID: t.AgentID, Entity: "task", EntityID: t.ID,
		Payload: map[string]any{"task": t}, Text: "Completado: " + t.Title})
	o.emitMetrics(ctx)
	return OutcomeDone
}
