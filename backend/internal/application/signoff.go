package application

import (
	"context"
	"fmt"
	"slices"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Sign-off steps (auditoría de negocio 2026-12-09): some steps of a department workflow are not work for an agent but
// the decision of a person — the controller signs the close before the report, a person approves the adjusting
// entries, the credit limit of a new client, the bank details of a supplier. Such a step is marked `signoff` in the
// template; the agent never runs it. The task asks a person (high risk, never the one who asked for the work: the
// preparer is not the reviewer) with what the previous steps produced, and:
//   - approved: the task is done, its output says who signed and with what note, and the following steps run;
//   - rejected: the task is blocked with the reason, and every step that depends on it stops.
//
// The flag only comes from a catalog template (PlannedTask.SignOff is never read from the runtime's planner), so a
// model can neither add nor remove a sign-off.

// SignOffAction is the action of the approval a sign-off step asks for.
const SignOffAction = "workflow.signoff"

// signOffKey marks the approval in its Context, so a restart attaches to it instead of superseding it.
const signOffKey = "workflow_signoff"

func isSignOffApproval(a domain.Approval) bool {
	v, _ := a.Context[signOffKey].(bool)
	return v
}

// signOffTask runs a sign-off step: it asks a person and completes or blocks the task with the answer.
func (o *Orchestrator) signOffTask(ctx context.Context, rs *run, t domain.Task) Outcome {
	org := o.org(ctx)
	prev, found := o.lastSignOff(ctx, t.ID)
	var ap domain.Approval
	var ch <-chan domain.Approval
	var err error
	switch {
	case found && prev.Status == domain.ApprovalApproved:
		o.sod.SignedOff(ctx, t.ID, approverIDs(prev))
		return o.completeSignedOff(ctx, rs, t, prev)
	case found && prev.Status == domain.ApprovalRejected:
		o.blockTask(ctx, rs, t, signOffRejected(prev))
		return OutcomeBlocked
	case found && prev.Status == domain.ApprovalPending:
		ap, ch, err = o.approvals.Attach(ctx, prev.ID) // restart: the same approval, with its original deadline
	default:
		ap = domain.Approval{TaskID: t.ID, AgentID: t.AgentID, Action: SignOffAction, Risk: "high",
			Title: "Firma: " + t.Title, Details: o.signOffDetails(ctx, rs, t),
			Context: map[string]any{signOffKey: true, "step": t.Title}}
		governApproval(&ap, rs, PolicyVerdict{RequiredApprovals: 1, NoSelfApproval: true})
		ap, ch, err = o.approvals.Request(ctx, ap)
	}
	if err != nil {
		o.failTask(ctx, rs, t, err)
		return OutcomeFailed
	}
	o.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "task.signoff_requested", Entity: "task", EntityID: t.ID,
		Details: map[string]any{"approval_id": ap.ID, "request_id": rs.req.ID}})
	tid := t.ID
	t.Status = domain.TaskAwaitingApproval
	if err := o.store.UpdateTask(ctx, org, t); err != nil {
		o.log.Warn("update task", "err", err)
	}
	o.setRequestStatus(ctx, rs, domain.RequestAwaitingApproval)
	o.setState(ctx, t.AgentID, domain.StateAwaitingApproval, "Esperando firma: "+t.Title, &tid, 80)
	o.emitMetrics(ctx)
	resume := YieldSlot(ctx) // a task waiting for a person does not hold a scheduler slot
	res, werr := o.awaitApproval(ctx, rs, ch, ap, o.approvals.Deadline(ap))
	resume()
	if werr != nil {
		return OutcomeFailed // shutdown: the approval is kept and attached again on restart
	}
	o.setRequestStatus(ctx, rs, domain.RequestRunning)
	if res.Status != domain.ApprovalApproved {
		o.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "task.signoff_rejected", Entity: "task", EntityID: t.ID,
			Details: map[string]any{"approval_id": res.ID, "by": approverIDs(res)}})
		o.blockTask(ctx, rs, t, signOffRejected(res))
		return OutcomeBlocked
	}
	o.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "task.signed_off", Entity: "task", EntityID: t.ID,
		Details: map[string]any{"approval_id": res.ID, "by": approverIDs(res)}})
	o.sod.SignedOff(ctx, t.ID, approverIDs(res)) // a signature that closes a period locks it (sod.go)
	return o.completeSignedOff(ctx, rs, t, res)
}

// signers are the people (never an agent, a link or the system) who signed an approval.
func signers(a domain.Approval) []string {
	var out []string
	for _, d := range a.Decisions {
		if p := PersonID(d.By); p != "" && !slices.Contains(out, p) {
			out = append(out, p)
		}
	}
	return out
}

// completeSignedOff completes a sign-off step and leaves the signature (who, when, with which note) on the step and
// on the deliverables it presented for signing («revisado por»). Only people sign: an approval without a person's
// decision leaves no reviewer.
func (o *Orchestrator) completeSignedOff(ctx context.Context, rs *run, t domain.Task, ap domain.Approval) Outcome {
	by := signers(ap)
	at := time.Now().UTC()
	if ap.ResolvedAt != nil {
		at = ap.ResolvedAt.UTC()
	} else if n := len(ap.Decisions); n > 0 {
		at = ap.Decisions[n-1].TS.UTC()
	}
	if len(by) == 0 {
		return o.completeGateTask(ctx, rs, t, signOffSummary(ap))
	}
	rv := domain.OutputReviewer{Kind: "signoff", By: by, Note: strings.TrimSpace(ap.Note), At: at}
	for _, id := range t.DependsOn {
		o.stampReviewer(ctx, rs, id, rv)
	}
	return o.completeGateTaskReviewed(ctx, rs, t, signOffSummary(ap), &rv)
}

// stampReviewer adds the reviewer to the output of a deliverable (once per signature).
func (o *Orchestrator) stampReviewer(ctx context.Context, rs *run, taskID string, rv domain.OutputReviewer) {
	rs.mu.Lock()
	dep, ok := rs.done[taskID]
	rs.mu.Unlock()
	if !ok {
		d, err := o.store.GetTask(ctx, o.org(ctx), taskID)
		if err != nil {
			return
		}
		dep = d
	}
	if dep.Output == nil || dep.RequestID != rs.req.ID {
		return // only the deliverables of this very request
	}
	if slices.ContainsFunc(dep.Output.ReviewedBy, func(r domain.OutputReviewer) bool { return r.Kind == rv.Kind && r.At.Equal(rv.At) }) {
		return
	}
	out := *dep.Output
	out.ReviewedBy = append(slices.Clone(out.ReviewedBy), rv)
	dep.Output = &out
	if err := o.store.UpdateTask(ctx, o.org(ctx), dep); err != nil {
		o.log.Warn("stamp reviewer", "err", err)
		return
	}
	rs.mu.Lock()
	if _, ok := rs.done[taskID]; ok {
		rs.done[taskID] = dep
	}
	rs.mu.Unlock()
}

// lastSignOff is the most recent sign-off approval of the task.
func (o *Orchestrator) lastSignOff(ctx context.Context, taskID string) (domain.Approval, bool) {
	all, err := o.store.ListApprovals(ctx, o.org(ctx), "")
	if err != nil {
		return domain.Approval{}, false
	}
	var found domain.Approval
	ok := false
	for _, a := range all {
		if a.TaskID == taskID && a.Action == SignOffAction && isSignOffApproval(a) && (!ok || a.CreatedAt.After(found.CreatedAt)) {
			found, ok = a, true
		}
	}
	return found, ok
}

// signOffDetails tells the person what they sign: the step, then what each previous step produced.
func (o *Orchestrator) signOffDetails(ctx context.Context, rs *run, t domain.Task) string {
	var b strings.Builder
	b.WriteString(strings.TrimSpace(t.Description))
	if len(t.DependsOn) > 0 {
		b.WriteString("\n\nLo que se presenta para firmar:")
	}
	for _, id := range t.DependsOn {
		rs.mu.Lock()
		dep, ok := rs.done[id]
		rs.mu.Unlock()
		if !ok {
			if d, err := o.store.GetTask(ctx, o.org(ctx), id); err == nil {
				dep, ok = d, true
			}
		}
		if !ok {
			continue
		}
		summary := "sin resumen"
		if dep.Output != nil && strings.TrimSpace(dep.Output.Summary) != "" {
			summary = truncate(strings.TrimSpace(dep.Output.Summary), 600)
		}
		fmt.Fprintf(&b, "\n- %s: %s", dep.Title, summary)
	}
	b.WriteString("\n\nSi firmas, siguen los pasos siguientes. Si rechazas, se detienen y queda el motivo.")
	return b.String()
}

func signOffSummary(a domain.Approval) string {
	s := "Revisado y firmado por una persona"
	if by := approverIDs(a); len(by) > 0 {
		s += " (" + strings.Join(by, ", ") + ")"
	}
	if n := strings.TrimSpace(a.Note); n != "" {
		s += ". Nota: " + n
	}
	return s + "."
}

func signOffRejected(a domain.Approval) string {
	s := "La persona responsable no firmó"
	if n := strings.TrimSpace(a.Note); n != "" {
		s += ": " + n
	}
	return s
}
