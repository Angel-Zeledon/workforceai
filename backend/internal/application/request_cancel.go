package application

import (
	"context"
	"errors"
	"fmt"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Cancelling a normal request while it runs (the person changed their mind, or it is doing the wrong thing).
//
// It reuses what already stops work: the context of every run of the request is cancelled (a task in the middle of
// a call, a wait for an approval or an answer, the scheduler), the tasks are blocked with the same note a cancelled
// stalled task gets (cancelTask), the approvals are withdrawn like the ones of a cancelled project (Withdraw), the
// open questions are closed (CancelQuestions) and the held sends of the request are cancelled in the gateway.

// RequestCancelNote is the note of the approvals and questions closed because the request was cancelled.
const RequestCancelNote = "pedido cancelado"

// CancelResult says what a cancellation stopped.
type CancelResult struct {
	RequestID string `json:"request_id"`
	Status    string `json:"status"`
	// Already is true when the request had been cancelled before (nothing changed now).
	Already bool `json:"already,omitempty"`
	// StoppedTasks counts the tasks that were running, waiting or queued; RunningTasks the ones among them that were
	// in the middle of their work.
	StoppedTasks int `json:"stopped_tasks"`
	RunningTasks int `json:"running_tasks"`
	// CancelledApprovals counts the approvals that were open; CancelledHolds the sends held in their undo window.
	CancelledApprovals int `json:"cancelled_approvals"`
	CancelledHolds     int `json:"cancelled_holds"`
	CancelledQuestions int `json:"cancelled_questions"`
}

// HoldCanceller is optionally implemented by a ToolGateway that holds sends before they go out: it cancels the
// held ones of the given tasks / approvals and returns how many.
type HoldCanceller interface {
	CancelHoldsOfTasks(ctx context.Context, org string, taskIDs, approvalIDs []string, reason, actor string) int
}

// withRunStop derives the context of one run of a request that CancelRequest can stop. done must be called when the
// run ends.
func (o *Orchestrator) withRunStop(ctx context.Context, reqID string) (context.Context, func()) {
	rctx, cancel := context.WithCancelCause(ctx)
	d := &o.durable
	d.mu.Lock()
	if d.stops == nil {
		d.stops = map[string]map[int]context.CancelCauseFunc{}
	}
	if d.stops[reqID] == nil {
		d.stops[reqID] = map[int]context.CancelCauseFunc{}
	}
	d.stopSeq++
	n := d.stopSeq
	d.stops[reqID][n] = cancel
	gone := d.cancelled[reqID] // cancelled while it was starting: it never runs
	d.mu.Unlock()
	if gone {
		cancel(errRequestCancelled)
	}
	return rctx, func() {
		d.mu.Lock()
		delete(d.stops[reqID], n)
		if len(d.stops[reqID]) == 0 {
			delete(d.stops, reqID)
		}
		d.mu.Unlock()
		cancel(nil)
	}
}

// errRequestCancelled is the cause of the context of a run stopped by CancelRequest.
var errRequestCancelled = errors.New("request cancelled by a person")

// stopRuns cancels every run of the request in this process.
func (o *Orchestrator) stopRuns(reqID string) {
	d := &o.durable
	d.mu.Lock()
	if d.cancelled == nil {
		d.cancelled = map[string]bool{}
	}
	d.cancelled[reqID] = true
	fns := make([]context.CancelCauseFunc, 0, len(d.stops[reqID]))
	for _, f := range d.stops[reqID] {
		fns = append(fns, f)
	}
	d.mu.Unlock()
	for _, f := range fns {
		f(errRequestCancelled)
	}
}

// requestCancelled says whether a person cancelled the request in this process.
func (o *Orchestrator) requestCancelled(reqID string) bool {
	o.durable.mu.Lock()
	defer o.durable.mu.Unlock()
	return o.durable.cancelled[reqID]
}

// awaitRunsEnd waits (bounded) until no run of the request is alive in this process.
func (o *Orchestrator) awaitRunsEnd(reqID string) {
	deadline := time.Now().Add(settleWait)
	for time.Now().Before(deadline) {
		if !o.requestLive(reqID) {
			return
		}
		time.Sleep(10 * time.Millisecond)
	}
}

// openTaskStatus says whether a task still has work ahead (it is not finished, failed or blocked).
func openTaskStatus(s domain.TaskStatus) bool {
	switch s {
	case domain.TaskPending, domain.TaskRunning, domain.TaskAwaitingApproval, domain.TaskNeedsInput:
		return true
	}
	return false
}

// CancelRequest stops a request a person no longer wants: running tasks stop, queued and waiting ones are cancelled,
// its open approvals are withdrawn (nothing is decided or executed for them, a held send is cancelled too), its open
// questions are closed and the request ends as cancelled. Human-only. Idempotent: a cancelled request answers the
// same without doing anything; a finished one is a conflict.
func (o *Orchestrator) CancelRequest(ctx context.Context, requestID, reason string) (CancelResult, error) {
	org := o.org(ctx)
	actor := ActorFrom(ctx, "user")
	req, err := o.store.GetRequest(ctx, org, requestID)
	if err != nil {
		return CancelResult{}, err
	}
	if isAgentPrincipal(actor, "") {
		o.rec.Audit(ctx, domain.AuditLog{Actor: actor, Action: "request.cancel_refused", Entity: "request", EntityID: req.ID, RequestID: req.ID,
			Details: map[string]any{"reason": "agents_cannot_cancel"}})
		return CancelResult{}, fmt.Errorf("%w: only people can cancel a request", domain.ErrForbidden)
	}
	prev := req.Status
	res := CancelResult{RequestID: req.ID, Status: string(domain.RequestCancelled)}
	switch req.Status {
	case domain.RequestCancelled:
		res.Already = true
		return res, nil
	case domain.RequestDone, domain.RequestFailed:
		return CancelResult{}, fmt.Errorf("%w: the request already finished (%s)", domain.ErrConflict, req.Status)
	}
	if ow := o.durable.owner; ow != nil && ow.OwnsRequest(ctx, org, req.ID) {
		return CancelResult{}, fmt.Errorf("%w: the request belongs to a project: cancel the project", domain.ErrConflict)
	}
	unlock, ok, err := o.locks.Lock(ctx, "cancel:"+org+":"+req.ID, time.Minute)
	if err != nil {
		return CancelResult{}, err
	}
	if !ok {
		return CancelResult{}, fmt.Errorf("%w: the request is being cancelled", domain.ErrConflict)
	}
	defer unlock()
	ctx = context.WithoutCancel(ctx)

	// The state first: a restart in the middle never resumes it, and a late write of a run cannot undo it.
	req.Status = domain.RequestCancelled
	if err := o.store.UpdateRequest(ctx, org, req); err != nil {
		return CancelResult{}, err
	}
	o.stopRuns(req.ID)
	o.awaitRunsEnd(req.ID)

	tasks, err := o.store.ListTasksByRequest(ctx, org, req.ID)
	if err != nil {
		return CancelResult{}, err
	}
	taskIDs := make([]string, 0, len(tasks))
	mine := make(map[string]bool, len(tasks))
	for _, t := range tasks {
		taskIDs = append(taskIDs, t.ID)
		mine[t.ID] = true
	}
	// Approvals: withdrawn (rejected, "pedido cancelado"), and the gateway closes the outbox item of each.
	var approvalIDs []string
	if ps, err := o.store.ListApprovals(ctx, org, string(domain.ApprovalPending)); err == nil {
		for _, a := range ps {
			if !mine[a.TaskID] {
				continue
			}
			if _, err := o.approvals.Withdraw(WithActor(ctx, actor), a.ID, RequestCancelNote); err != nil {
				if !errors.Is(err, domain.ErrConflict) {
					o.log.Warn("withdraw approval of cancelled request", "approval", a.ID, "err", err)
				}
				continue
			}
			res.CancelledApprovals++
			approvalIDs = append(approvalIDs, a.ID)
			if gw := o.conn.gw; gw != nil {
				gw.ApprovalResolved(a.ID, false)
			}
		}
	}
	// An approved send waiting in its undo window must not go out either.
	if hc, ok := o.conn.gw.(HoldCanceller); ok {
		res.CancelledHolds = hc.CancelHoldsOfTasks(ctx, org, taskIDs, approvalIDs, "request_cancelled", actor)
	}
	res.CancelledQuestions = o.CancelQuestions(ctx, req.ID, RequestCancelNote)

	for _, t := range tasks {
		if !openTaskStatus(t.Status) {
			continue
		}
		cur, err := o.store.GetTask(ctx, org, t.ID)
		if err != nil || !openTaskStatus(cur.Status) {
			continue
		}
		res.StoppedTasks++
		if cur.Status == domain.TaskRunning || cur.Status == domain.TaskAwaitingApproval || cur.Status == domain.TaskNeedsInput {
			res.RunningTasks++
		}
		o.dropHold(ctx, org, cur.ID)
		o.cancelTask(ctx, cur, actor, "request_cancelled", RequestCancelNote, "the request was cancelled")
	}

	// A late write of a stopping run may have moved the request: the cancellation has the last word.
	if cur, err := o.store.GetRequest(ctx, org, req.ID); err == nil && cur.Status != domain.RequestCancelled {
		cur.Status = domain.RequestCancelled
		_ = o.store.UpdateRequest(ctx, org, cur)
	}
	o.setState(ctx, assistantID, domain.StateIdle, "Disponible", nil, 0)
	o.rec.Emit(ctx, Action{Type: domain.EvRequestStatus, Entity: "request", EntityID: req.ID, SkipAudit: true,
		Payload: map[string]any{"request_id": req.ID, "status": domain.RequestCancelled, "result": res}, Text: "Pedido cancelado"})
	o.rec.Emit(ctx, Action{Type: domain.EvRequestCancelled, Entity: "request", EntityID: req.ID, SkipAudit: true,
		Payload: map[string]any{"request_id": req.ID, "result": res}, Text: "Pedido cancelado por una persona"})
	o.rec.Audit(ctx, domain.AuditLog{Actor: actor, Action: "request.cancelled", Entity: "request", EntityID: req.ID, RequestID: req.ID,
		Details: map[string]any{"request_id": req.ID, "reason": reason, "previous_status": prev, "stopped_tasks": res.StoppedTasks,
			"running_tasks": res.RunningTasks, "approvals": res.CancelledApprovals, "holds": res.CancelledHolds, "questions": res.CancelledQuestions}})
	o.emitMetrics(ctx)
	return res, nil
}

// dropHold forgets the durable hold (a wait for a working schedule) of a task.
func (o *Orchestrator) dropHold(ctx context.Context, org, taskID string) {
	if hs := o.holdStore(); hs != nil {
		_ = hs.DeleteHold(ctx, org, taskID)
	}
}
