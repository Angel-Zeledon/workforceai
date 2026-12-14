package application

import (
	"cmp"
	"context"
	"errors"
	"fmt"
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

// Approvals manages human-in-the-loop decisions. The orchestrator registers a
// waiter before publishing the approval; Decide wakes it up.
type Approvals struct {
	cfg     Config
	store   Store
	rec     *Recorder
	mu      sync.Mutex
	waiters map[string]chan domain.Approval
	// decideMu serializes decisions so that the count of approvals of a
	// double-approval request cannot be raced.
	decideMu sync.Mutex
	// Observer (optional) is told about rejected approvals (anomaly detection).
	Observer AnomalyObserver
	// policy (optional, D3) narrows who decides and who sees an approval by the office of its agent.
	policy atomic.Pointer[approverBox]
	// duty (optional) knows the earlier work of people (incompatible functions across requests, sod.go).
	duty atomic.Pointer[dutyBox]
	// kinds (optional) says what kind of person each decider is: a guest (external, auditor) decides nothing and a
	// contractor decides nothing financial (approvals_kinds.go).
	kinds atomic.Pointer[kindBox]
	// now is the clock of the escalation (tests inject one with SetClock); time.Now when nil.
	now func() time.Time
	// sla (optional) is the plazo the organization configured for the department of an approval (sla.go).
	sla SLAFunc
}

// SetClock replaces the clock the escalation reads (before serving; tests).
func (a *Approvals) SetClock(now func() time.Time) { a.now = now }

func (a *Approvals) clock() time.Time {
	if a.now != nil {
		return a.now()
	}
	return time.Now()
}

// AuthorityPolicy is the optional part of an ApproverPolicy that says what lets a person decide an approval (the kind of
// approver and the level, "dept_lead@0"): it is stored with the decision, the evidence an audit asks for.
type AuthorityPolicy interface {
	Authority(ctx context.Context, org, userID string, a domain.Approval) string
}

// LevelsPolicy is the optional part of an ApproverPolicy that knows the chain of approvers of an approval: how many
// levels it can go through (leader, leaders above, direction). Without it an approval has a single level.
type LevelsPolicy interface {
	Levels(ctx context.Context, org string, a domain.Approval) int
}

// levelSpan is how long each level of the approval waits and whether it is counted in business hours (Monday to
// Friday): the rule's own deadline; else ApprovalTimeout as plain clock time when set; else 24 business hours.
func (a *Approvals) levelSpan(ap domain.Approval) (d time.Duration, business bool) {
	switch {
	case ap.DeadlineHours > 0:
		return time.Duration(ap.DeadlineHours) * time.Hour, true
	case a.cfg.ApprovalTimeout > 0:
		return a.cfg.ApprovalTimeout, false
	}
	return policy.DefaultDeadlineHours * time.Hour, true
}

// levelStart is the instant the approval reaches level n (n = Levels is the instant it expires).
func (a *Approvals) levelStart(ap domain.Approval, n int) time.Time {
	d, business := a.levelSpan(ap)
	if business {
		return policy.AddBusiness(ap.CreatedAt, time.Duration(n)*d)
	}
	return ap.CreatedAt.Add(time.Duration(n) * d)
}

// EscalationLevelAt is the level the approval has reached at now (0 = the first approvers), never past its last.
func (a *Approvals) EscalationLevelAt(ap domain.Approval, now time.Time) int {
	top := max(ap.Levels, 1) - 1
	d, business := a.levelSpan(ap)
	lvl := 0
	if business {
		lvl = policy.EscalationLevel(ap.CreatedAt, now, d, top)
	} else if d > 0 && now.After(ap.CreatedAt) {
		lvl = min(int(now.Sub(ap.CreatedAt)/d), top)
	}
	return max(lvl, min(ap.EscalationLevel, top))
}

type approverBox struct{ p ApproverPolicy }
type dutyBox struct{ g DutyGuard }

// SetDutyGuard installs the matrix of incompatible functions (nil removes it).
func (a *Approvals) SetDutyGuard(g DutyGuard) {
	if g == nil {
		a.duty.Store(nil)
		return
	}
	a.duty.Store(&dutyBox{g})
}

func (a *Approvals) dutyGuard() DutyGuard {
	if b := a.duty.Load(); b != nil {
		return b.g
	}
	return nil
}

// ApproverPolicy (D3, equipos-oficinas.md §4.2) says who decides an approval and who sees it, by the office of its
// agent: the approvals of an office with a responsible are its responsibles' (the admins' when it has none); an
// agent of General keeps today's rules; whoever does not see the agent's work does not see its approvals either.
// It only narrows: the rules of Decide (minimum role, no self-approval, double approval, agents never decide) still
// apply on top. userID is a person (PersonID).
type ApproverPolicy interface {
	// CanDecide reports whether the office rule lets the person decide a (true for an agent of General).
	CanDecide(ctx context.Context, org, userID string, a domain.Approval) (bool, error)
	// Sees reports whether the person sees a (the work of its agent; false when it cannot be told).
	Sees(ctx context.Context, org, userID string, a domain.Approval) bool
	// Approvers returns the people who decide a by the office rule; none means today's rules (General, or nobody of
	// the office may: the admins who see the work).
	Approvers(ctx context.Context, org string, a domain.Approval) []string
}

// SetPolicy installs the approver policy (before serving).
func (a *Approvals) SetPolicy(p ApproverPolicy) { a.policy.Store(&approverBox{p}) }

// Policy returns the approver policy (nil: today's rules only).
func (a *Approvals) Policy() ApproverPolicy {
	if a == nil {
		return nil
	}
	if b := a.policy.Load(); b != nil {
		return b.p
	}
	return nil
}

// SetApproverPolicy installs the D3 approver policy on the orchestrator's approvals.
func (o *Orchestrator) SetApproverPolicy(p ApproverPolicy) { o.approvals.SetPolicy(p) }

// Responsible reports whether the person is one of the responsibles who decide ap by the office rule: they decide it
// without the approvals:decide permission of their role.
func (a *Approvals) Responsible(ctx context.Context, userID string, ap domain.Approval) bool {
	p := a.Policy()
	if p == nil || PersonID(userID) == "" {
		return false
	}
	return slices.Contains(p.Approvers(ctx, a.org(ctx), ap), userID)
}

// SoleApproverPolicy is the optional part of an ApproverPolicy that knows whether anybody other than the requester
// could decide the approval (role at least the required one, sees the work, not away without a substitute).
type SoleApproverPolicy interface {
	NoOtherApprover(ctx context.Context, org string, a domain.Approval) bool
}

// MinSelfApprovalNote is the shortest written justification of a requester who approves their own request.
const MinSelfApprovalNote = 10

// SoleApprover reports whether userID asked for ap, «el que pide no aprueba» applies, and nobody else could decide it:
// then they may approve it themselves with a written justification (maker-checker exception). Dual approval is
// never affected: two different people are still needed.
func SoleApprover(ctx context.Context, p ApproverPolicy, org string, ap domain.Approval, userID string) bool {
	if p == nil || isPeopleDecision(ap) || ap.Status != domain.ApprovalPending || !ap.NoSelfApproval || ap.RequestedBy == "" || ap.RequestedBy != userID ||
		max(ap.RequiredApprovals, 1) > 1 || len(ap.Decisions) > 0 {
		return false
	}
	sp, ok := p.(SoleApproverPolicy)
	return ok && sp.NoOtherApprover(ctx, org, ap)
}

// DecidesApproval is CanDecideApproval plus the office rule of p (nil: today's rules): the person must see the
// approval and be let by the rule, and a responsible of the office decides without approvals:decide.
func DecidesApproval(ctx context.Context, p ApproverPolicy, org string, ap domain.Approval, userID, role string, hasDecide bool) bool {
	if p == nil || PersonID(userID) == "" {
		return CanDecideApproval(ap, userID, role, hasDecide)
	}
	if SoleApprover(ctx, p, org, ap, userID) {
		ap.NoSelfApproval = false // nobody else can decide it: the requester may, leaving a reason (see Decide)
	}
	if !p.Sees(ctx, org, userID, ap) {
		return false
	}
	if ok, err := p.CanDecide(ctx, org, userID, ap); err != nil || !ok {
		return false
	}
	if slices.Contains(p.Approvers(ctx, org, ap), userID) {
		hasDecide = true
	}
	return CanDecideApproval(ap, userID, role, hasDecide)
}

// officeRule applies the approver policy to a person deciding: a hidden approval answers like a missing one, and
// outside the responsibles of its office the decision is refused (audited). Non-person actors (signed links, the
// system) keep today's rules: links are only sent where the rule allows (notify).
func (a *Approvals) officeRule(ctx context.Context, ap domain.Approval, actor string) error {
	person, pol := PersonID(actor), a.Policy()
	if pol == nil || person == "" {
		return nil
	}
	org := a.org(ctx)
	if !pol.Sees(ctx, org, person, ap) {
		return fmt.Errorf("%w: approval %s", domain.ErrNotFound, ap.ID)
	}
	ok, err := pol.CanDecide(ctx, org, person, ap)
	if err != nil {
		return err
	}
	if !ok {
		a.deny(ctx, ap, actor, "not_office_responsible")
		return fmt.Errorf("%w: the responsible of the agent's office decides this approval", domain.ErrForbidden)
	}
	return nil
}

func NewApprovals(cfg Config, store Store, rec *Recorder) *Approvals {
	return &Approvals{cfg: cfg, store: store, rec: rec, waiters: map[string]chan domain.Approval{}}
}

// Request stores a pending approval, registers its waiter and emits
// approval.requested. ap.ID is kept when set (a caller that must bind context
// to the id before the approval becomes visible); otherwise a new one is made.
func (a *Approvals) Request(ctx context.Context, ap domain.Approval) (domain.Approval, <-chan domain.Approval, error) {
	if ap.ID == "" {
		ap.ID = newID()
	}
	ap.Status, ap.CreatedAt = domain.ApprovalPending, time.Now().UTC()
	ap.RequiredApprovals = max(ap.RequiredApprovals, 1)
	ap.Decisions = []domain.ApprovalDecision{}
	ap.EscalationLevel = 0
	if levelHours, _ := a.slaOf(ctx, ap); levelHours > 0 && (ap.DeadlineHours <= 0 || levelHours < ap.DeadlineHours) {
		ap.DeadlineHours = levelHours // the strictest plazo wins: the rule's own or the one of the organization / department
	}
	if lp, ok := a.Policy().(LevelsPolicy); ok {
		ap.Levels = lp.Levels(ctx, a.org(ctx), ap)
	}
	ap.Levels = max(ap.Levels, 1)
	// decideMu: nobody can decide the approval before its "requested" entry is
	// in the audit trail (the row is visible as soon as it is stored).
	a.decideMu.Lock()
	defer a.decideMu.Unlock()
	if err := a.store.CreateApproval(ctx, a.org(ctx), ap); err != nil {
		return ap, nil, err
	}
	ch := make(chan domain.Approval, 1)
	a.mu.Lock()
	a.waiters[ap.ID] = ch
	a.mu.Unlock()
	a.rec.Emit(ctx, Action{Type: domain.EvApprovalRequest, AgentID: ap.AgentID, Entity: "approval", EntityID: ap.ID,
		Payload: map[string]any{"approval": ap},
		Text:    fmt.Sprintf("Aprobación requerida: %s", ap.Title)})
	return ap, ch, nil
}

// RequestAuto stores an approval that a standing approval already decided: it
// is born approved, with the decision attributed to "standing:<id>", audited as
// approval.auto_approved and announced as resolved (never as requested: nobody
// is asked, so nothing is pushed to phones). The returned channel already holds
// the decision, so the caller continues exactly as after a human approval.
func (a *Approvals) RequestAuto(ctx context.Context, ap domain.Approval, standingID string) (domain.Approval, <-chan domain.Approval, error) {
	if ap.ID == "" {
		ap.ID = newID()
	}
	now := time.Now().UTC()
	ap.Status, ap.CreatedAt, ap.ResolvedAt = domain.ApprovalApproved, now, &now
	ap.RequiredApprovals = 1
	ap.Note = "standing approval"
	ap.Decisions = []domain.ApprovalDecision{{By: "standing:" + standingID, Role: "standing", Note: "always allowed in this project", TS: now}}
	a.decideMu.Lock()
	defer a.decideMu.Unlock()
	if err := a.store.CreateApproval(ctx, a.org(ctx), ap); err != nil {
		return ap, nil, err
	}
	a.rec.Audit(ctx, domain.AuditLog{Actor: "standing:" + standingID, Action: "approval.auto_approved", Entity: "approval", EntityID: ap.ID,
		Details: map[string]any{"task_id": ap.TaskID, "action": ap.Action, "tool": ap.Tool, "risk": ap.Risk, "project_id": ap.ProjectID,
			"agent_id": ap.AgentID, "standing_id": standingID, "policy_rule": ap.PolicyRule}})
	a.rec.Emit(ctx, Action{Type: domain.EvApprovalResolved, AgentID: ap.AgentID, Entity: "approval", EntityID: ap.ID, SkipAudit: true,
		Payload: map[string]any{"approval": ap},
		Text:    fmt.Sprintf("Aprobación automática (permiso del proyecto): %s", ap.Title)})
	ch := make(chan domain.Approval, 1)
	ch <- ap
	return ap, ch, nil
}

// Attach registers a waiter for an approval that already exists (a task
// resumed after a restart). If the approval was decided meanwhile, the channel
// already holds the decision.
func (a *Approvals) Attach(ctx context.Context, id string) (domain.Approval, <-chan domain.Approval, error) {
	// decideMu: a decision cannot slip between reading the status and registering the waiter.
	a.decideMu.Lock()
	defer a.decideMu.Unlock()
	ap, err := a.store.GetApproval(ctx, a.org(ctx), id)
	if err != nil {
		return ap, nil, err
	}
	ch := make(chan domain.Approval, 1)
	if ap.Status != domain.ApprovalPending {
		ch <- ap
		return ap, ch, nil
	}
	a.mu.Lock()
	a.waiters[id] = ch
	a.mu.Unlock()
	return ap, ch, nil
}

// Deadline is when a pending approval expires: after the deadline of its LAST level (an approval nobody answers
// goes up one level per deadline first). It derives from the creation time, so a restart never extends (or resets)
// the wait.
func (a *Approvals) Deadline(ap domain.Approval) time.Time {
	return a.levelStart(ap, max(ap.Levels, 1))
}

// Supersede rejects a pending approval as the system because the action it
// guarded will be asked again (its task restarts from scratch after a restart).
func (a *Approvals) Supersede(ctx context.Context, id, note string) (domain.Approval, error) {
	return a.resolve(ctx, id, domain.ApprovalRejected, note, "system")
}

// Withdraw rejects a pending approval because the work it guarded was cancelled (a cancelled project). It is not a
// human decision, so none of Decide's rules apply (D3: whoever cancels need not be the responsible of the approval's
// office); the audit names who cancelled.
func (a *Approvals) Withdraw(ctx context.Context, id, note string) (domain.Approval, error) {
	return a.resolve(ctx, id, domain.ApprovalRejected, note, ActorFrom(ctx, "system"))
}

// Wait blocks until the approval is resolved, the timeout expires (auto-reject)
// or ctx is cancelled.
func (a *Approvals) Wait(ctx context.Context, ch <-chan domain.Approval, id string) (domain.Approval, error) {
	deadline := time.Now().Add(a.cfg.ApprovalWait())
	if cur, err := a.store.GetApproval(ctx, a.org(ctx), id); err == nil {
		deadline = a.Deadline(cur)
	}
	return a.WaitUntil(ctx, ch, id, deadline)
}

// ApprovalExpiredNote is the note of an approval nobody answered, not even the last level, before its deadline
// (rejected by the system). It starts with "sin respuesta": the quality and trust reports do not count it against the agent.
const ApprovalExpiredNote = "sin respuesta: nadie la decidió a tiempo, ni siquiera el último nivel. No se hizo nada; vuelve a pedirlo o avisa a quien debe aprobarla"

// WaitUntil is Wait with an absolute deadline (already past: auto-reject now).
func (a *Approvals) WaitUntil(ctx context.Context, ch <-chan domain.Approval, id string, deadline time.Time) (domain.Approval, error) {
	select {
	case ap := <-ch: // decided before the wait started (Attach)
		return ap, nil
	default:
	}
	// The approval goes up one level at each deadline without an answer; only the last deadline expires it.
	cur, gerr := a.store.GetApproval(ctx, a.org(ctx), id)
	reached := 0
	if gerr == nil {
		reached = a.EscalationLevelAt(cur, a.clock())
		for l := cur.EscalationLevel + 1; l <= reached; l++ {
			a.escalate(ctx, id, l)
		}
	}
	_, remindEvery := a.slaOf(ctx, cur)
	for {
		next, at := 0, deadline
		if gerr == nil && reached+1 < max(cur.Levels, 1) {
			if t := a.levelStart(cur, reached+1); t.Before(deadline) {
				next, at = reached+1, t
			}
		}
		remindN := 0
		if gerr == nil && remindEvery > 0 {
			if t, n := a.nextReminder(cur, remindEvery, time.Now()); n > 0 && t.Before(at) {
				next, at, remindN = 0, t, n
			}
		}
		timer := time.NewTimer(max(time.Until(at), 0))
		select {
		case ap := <-ch:
			timer.Stop()
			return ap, nil
		case <-timer.C:
			if remindN > 0 { // the level in course gets a reminder before the approval goes up
				a.remind(ctx, cur, remindN, time.Since(cur.CreatedAt))
				continue
			}
			if next > 0 {
				a.escalate(ctx, id, next)
				reached = next
				continue
			}
			ap, err := a.resolve(ctx, id, domain.ApprovalRejected, ApprovalExpiredNote, "system")
			if err != nil {
				// Someone resolved it concurrently; use that decision.
				select {
				case ap2 := <-ch:
					return ap2, nil
				default:
				}
			}
			return ap, err
		case <-ctx.Done():
			timer.Stop()
			a.forget(id)
			return domain.Approval{}, ctx.Err()
		}
	}
}

// escalate moves a pending approval up to level: the next approvers (the leader above, then the direction) see it in
// "Te necesitan" and are notified, the requester is told, and the audit keeps it. It never goes back.
func (a *Approvals) escalate(ctx context.Context, id string, level int) {
	a.decideMu.Lock()
	defer a.decideMu.Unlock()
	ap, err := a.store.GetApproval(ctx, a.org(ctx), id)
	if err != nil || ap.Status != domain.ApprovalPending || level <= ap.EscalationLevel {
		return
	}
	ap.EscalationLevel = level
	if err := a.store.UpdateApproval(ctx, a.org(ctx), ap); err != nil {
		return
	}
	a.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "approval.escalated", Entity: "approval", EntityID: id, RequestID: a.requestOf(ctx, ap),
		Details: map[string]any{"task_id": ap.TaskID, "action": ap.Action, "level": level, "levels": ap.Levels, "requested_by": ap.RequestedBy,
			"approver_kind": ap.ApproverKind, "policy_rule": ap.PolicyRule}})
	a.rec.Emit(ctx, Action{Type: domain.EvApprovalEscalated, AgentID: ap.AgentID, Entity: "approval", EntityID: id, SkipAudit: true,
		Payload: map[string]any{"approval": ap, "level": level},
		Text:    fmt.Sprintf("Nadie respondió a tiempo y la aprobación subió al siguiente nivel: %s", ap.Title)})
}

// WaitReminding is the wait of a project approval (W2): it never auto-rejects
// on the interactive 30-minute deadline. Every `every` it emits
// approval.reminder (also pushed to the subscriptions of the organization) and
// it keeps waiting until a human decides or ctx is cancelled. timeout > 0
// restores an auto-reject after that long since the approval was created.
// The reminder cadence follows the approval's age, so a restart does not
// reset it.
func (a *Approvals) WaitReminding(ctx context.Context, ch <-chan domain.Approval, ap domain.Approval, every, timeout time.Duration) (domain.Approval, error) {
	select {
	case res := <-ch: // decided before the wait started (Attach)
		return res, nil
	default:
	}
	created := ap.CreatedAt
	if created.IsZero() {
		created = time.Now()
	}
	var expire <-chan time.Time
	if timeout > 0 {
		t := time.NewTimer(max(time.Until(created.Add(timeout)), 0))
		defer t.Stop()
		expire = t.C
	}
	var tick <-chan time.Time
	var timer *time.Timer
	next := func() {
		d := every - (time.Since(created) % every)
		if timer == nil {
			timer = time.NewTimer(d)
		} else {
			timer.Reset(d)
		}
		tick = timer.C
	}
	if every > 0 {
		next()
		defer timer.Stop()
	}
	n := 0
	for {
		select {
		case res := <-ch:
			return res, nil
		case <-tick:
			n++
			a.remind(ctx, ap, n, time.Since(created))
			next()
		case <-expire:
			res, err := a.resolve(ctx, ap.ID, domain.ApprovalRejected, ApprovalExpiredNote, "system")
			if err != nil {
				select {
				case res2 := <-ch:
					return res2, nil
				default:
				}
			}
			return res, err
		case <-ctx.Done():
			a.forget(ap.ID)
			return domain.Approval{}, ctx.Err()
		}
	}
}

// remind emits approval.reminder for a still pending approval. It is a system
// notification, not an audited decision (SkipAudit): the approval itself keeps
// its audit trail.
func (a *Approvals) remind(ctx context.Context, ap domain.Approval, n int, waited time.Duration) {
	cur, err := a.store.GetApproval(ctx, a.org(ctx), ap.ID)
	if err == nil {
		if cur.Status != domain.ApprovalPending {
			return // decided meanwhile
		}
		ap = cur
		// a project approval never expires, but it still goes up a level at each deadline without an answer
		if lvl := a.EscalationLevelAt(cur, a.clock()); lvl > cur.EscalationLevel {
			a.escalate(ctx, cur.ID, lvl)
			ap.EscalationLevel = lvl
		}
	}
	a.rec.Emit(ctx, Action{Type: domain.EvApprovalReminder, AgentID: ap.AgentID, Entity: "approval", EntityID: ap.ID, SkipAudit: true,
		Payload: map[string]any{"approval": ap, "reminder": n, "waiting_seconds": int(waited.Seconds())},
		Text:    fmt.Sprintf("Recordatorio: aprobación pendiente desde hace %s: %s", waited.Round(time.Minute), ap.Title)})
}

// Decide applies a human decision ("approve" | "reject").
//
// Governance rules enforced here (docs/architecture/06-permisos-autonomia.md 3.2):
//   - only humans decide: an agent or system principal never can;
//   - every approver needs at least the approval's required role;
//   - the requester cannot approve when double approval or maker-checker applies;
//   - with double approval the first approval only records itself: the approval
//     stays pending until a second, different human approves. One rejection by
//     any authorized human is final.
func (a *Approvals) Decide(ctx context.Context, id, decision, note string) (domain.Approval, error) {
	return a.DecideIf(ctx, id, decision, note, nil)
}

// ErrApprovalVoted is what WhileUndecided answers when the approval already has a vote or a decision.
var ErrApprovalVoted = fmt.Errorf("%w: the approval already has a vote", domain.ErrConflict)

// DecideIf is Decide with check run right before the decision is recorded, in the same critical section as every
// other decision and as WhileUndecided: what check verifies (the outbox: the e-mail is still the version the person
// approved) cannot change before the vote is stored. A check error refuses the decision and is returned as is.
func (a *Approvals) DecideIf(ctx context.Context, id, decision, note string, check func(domain.Approval) error) (domain.Approval, error) {
	return a.decide(ctx, id, decision, note, check)
}

// WhileUndecided runs fn while nobody can decide the approval id, and only if it has no vote yet (ErrApprovalVoted
// otherwise): an edit of what the approval is about (the outbox) cannot cross a vote. A missing approval runs fn.
func (a *Approvals) WhileUndecided(ctx context.Context, id string, fn func() error) error {
	a.decideMu.Lock()
	defer a.decideMu.Unlock()
	ap, err := a.store.GetApproval(ctx, a.org(ctx), id)
	switch {
	case errors.Is(err, domain.ErrNotFound):
		return fn()
	case err != nil:
		return err
	case ap.Status != domain.ApprovalPending || len(ap.Decisions) > 0:
		return ErrApprovalVoted
	}
	return fn()
}

func (a *Approvals) decide(ctx context.Context, id, decision, note string, check func(domain.Approval) error) (domain.Approval, error) {
	var st domain.ApprovalStatus
	switch strings.ToLower(decision) {
	case "approve":
		st = domain.ApprovalApproved
	case "reject":
		st = domain.ApprovalRejected
	default:
		return domain.Approval{}, fmt.Errorf("%w: decision must be approve or reject", domain.ErrInvalid)
	}
	actor := ActorFrom(ctx, "user")
	a.decideMu.Lock()
	defer a.decideMu.Unlock()
	ap, err := a.store.GetApproval(ctx, a.org(ctx), id)
	if err != nil {
		return ap, err
	}
	// D3: the office rule first, so a hidden approval answers like a missing one whatever its state
	if err := a.officeRule(ctx, ap, actor); err != nil {
		return domain.Approval{}, err
	}
	if ap.Status != domain.ApprovalPending {
		return ap, fmt.Errorf("%w: approval already %s", domain.ErrConflict, ap.Status)
	}
	// A substitute decides for the responsibles who are away: the decision and its audit carry both names.
	behalf, substitute := a.onBehalf(ctx, ap, PersonID(actor))
	if substitute {
		ctx = context.WithValue(ctx, behalfKey{}, behalf)
	}
	if isAgentPrincipal(actor, ap.AgentID) {
		a.deny(ctx, ap, actor, "agents_cannot_decide")
		return ap, fmt.Errorf("%w: agents and system principals can never decide approvals", domain.ErrForbidden)
	}
	if err := a.kindRule(ctx, ap, actor); err != nil {
		return ap, err
	}
	if check != nil {
		if err := check(ap); err != nil {
			return ap, err
		}
	}
	if err := peopleDecisionRule(ap, st, actor, behalf, note); err != nil { // a decision about people: never the requester, always with a reason
		a.deny(ctx, ap, actor, "people_decision_rule")
		return ap, err
	}
	if st == domain.ApprovalRejected {
		return a.resolveLocked(ctx, ap, st, note, actor)
	}
	role := ActorRoleFrom(ctx, policy.RoleOwner) // without auth the demo acts as owner
	if policy.RoleRank(role) < policy.RoleRank(ap.RequiredRole) || policy.RoleRank(role) == 0 {
		a.deny(ctx, ap, actor, "role_too_low")
		return ap, fmt.Errorf("%w: this approval needs the %s role or higher", domain.ErrForbidden, ap.RequiredRole)
	}
	selfNoOther := false
	if ap.NoSelfApproval && ap.RequestedBy != "" && actor == ap.RequestedBy {
		if !SoleApprover(ctx, a.Policy(), a.org(ctx), ap, actor) {
			a.deny(ctx, ap, actor, "self_approval")
			return ap, fmt.Errorf("%w: the person who requested the action cannot approve it", domain.ErrForbidden)
		}
		if len([]rune(strings.TrimSpace(note))) < MinSelfApprovalNote {
			return ap, fmt.Errorf("%w: nadie más puede aprobarlo, así que puedes aprobarlo tú, pero debes dejar el motivo por escrito (al menos %d letras)", domain.ErrInvalid, MinSelfApprovalNote)
		}
		selfNoOther = true
	}
	// Incompatible functions across requests: whoever registered the supplier or prepared the entry does not approve
	// its payment or its review, in whatever request, department or role they did it (and a substitute carries the
	// earlier work of the person they decide for).
	conflicted := false
	if g := a.dutyGuard(); g != nil {
		persons := []string{PersonID(actor)}
		for _, o := range behalf.of {
			persons = append(persons, o.ID)
		}
		if c, bad := g.Conflict(ctx, a.org(ctx), ap, persons); bad {
			a.rec.Audit(ctx, domain.AuditLog{Actor: actor, Action: "approval.incompatible_duty", Entity: "approval", EntityID: id, RequestID: a.requestOf(ctx, ap),
				Details: withChannel(ctx, map[string]any{"task_id": ap.TaskID, "action": ap.Action, "mode": c.Mode, "earlier_work": string(c.Prior), "approving": string(c.Now), "person": c.Person})})
			if c.Mode != policy.SoDSecondApprover {
				a.deny(ctx, ap, actor, "incompatible_duty")
				return ap, fmt.Errorf("%w: %s", domain.ErrForbidden, c.Words())
			}
			conflicted = true
		}
	}
	for _, d := range ap.Decisions {
		if d.By == actor {
			return ap, fmt.Errorf("%w: you already approved this request; a different person must give the next approval", domain.ErrConflict)
		}
		// One seat, one vote: the absent person and their substitute never count twice for the same approval.
		for _, o := range d.OnBehalfOf {
			if o.ID == actor {
				return ap, fmt.Errorf("%w: your substitute already approved this request on your behalf; a different person must give the next approval", domain.ErrConflict)
			}
		}
		for _, o := range behalf.of {
			if o.ID == d.By {
				return ap, fmt.Errorf("%w: %s already approved this request; a different person must give the next approval", domain.ErrConflict, cmp.Or(o.Name, o.ID))
			}
		}
	}
	now := time.Now().UTC()
	dec := domain.ApprovalDecision{By: actor, Role: role, Note: note, TS: now}
	if pol, ok := a.Policy().(AuthorityPolicy); ok {
		dec.Authority = pol.Authority(ctx, a.org(ctx), PersonID(actor), ap)
	}
	if ChannelFrom(ctx) == ChannelExternalSystem {
		dec.Via, dec.ExternalRef = ChannelExternalSystem, ExternalRefFrom(ctx)
	}
	if substitute {
		dec.ByName, dec.OnBehalfOf = behalf.by, behalf.of
	}
	dec.Conflicted = conflicted
	if len(ap.Chain) > 0 {
		dec.Level = len(ap.Decisions) + 1 // decisions come in order: this one satisfies the next level of the chain
	}
	if selfNoOther {
		dec.SelfApprovedNoOther = true
		a.rec.Audit(ctx, domain.AuditLog{Actor: actor, Action: "approval.self_approved_no_other", Entity: "approval", EntityID: id, RequestID: a.requestOf(ctx, ap),
			Details: withChannel(ctx, map[string]any{"task_id": ap.TaskID, "action": ap.Action, "note": strings.TrimSpace(note), "flagged_for": "dirección",
				"reason": "nadie más podía aprobarlo"})})
	}
	ap.Decisions = append(append([]domain.ApprovalDecision{}, ap.Decisions...), dec)
	if conflicted && ap.RequiredApprovals < 2 {
		ap.RequiredApprovals = 2 // a second approver is needed
	}
	if !slices.ContainsFunc(ap.Decisions, func(d domain.ApprovalDecision) bool { return !d.Conflicted }) && len(ap.Decisions) >= max(ap.RequiredApprovals, 1) {
		ap.RequiredApprovals = len(ap.Decisions) + 1 // somebody without the incompatible work must still decide
	}
	if len(ap.Decisions) < max(ap.RequiredApprovals, 1) {
		if err := a.store.UpdateApproval(ctx, a.org(ctx), ap); err != nil {
			return ap, err
		}
		a.rec.Audit(ctx, domain.AuditLog{Actor: actor, Action: "approval.partial", Entity: "approval", EntityID: id, RequestID: a.requestOf(ctx, ap),
			Details: withChannel(ctx, map[string]any{"task_id": ap.TaskID, "action": ap.Action, "received": len(ap.Decisions), "required": ap.RequiredApprovals,
				"required_role": ap.RequiredRole, "policy_rule": ap.PolicyRule})})
		a.rec.Emit(ctx, Action{Type: domain.EvApprovalProgress, AgentID: ap.AgentID, Entity: "approval", EntityID: id, SkipAudit: true,
			Payload: map[string]any{"approval": ap},
			Text:    fmt.Sprintf("Aprobación %d/%d: %s%s", len(ap.Decisions), ap.RequiredApprovals, ap.Title, behalfSuffix(ctx))})
		return ap, nil
	}
	return a.resolveLocked(ctx, ap, st, note, actor)
}

// deny audits a refused decision attempt (who tried, and why it was refused).
func (a *Approvals) deny(ctx context.Context, ap domain.Approval, actor, why string) {
	a.rec.Audit(ctx, domain.AuditLog{Actor: actor, Action: "approval.decision_refused", Entity: "approval", EntityID: ap.ID, RequestID: a.requestOf(ctx, ap),
		Details: withChannel(ctx, map[string]any{"reason": why, "task_id": ap.TaskID, "action": ap.Action, "required_role": ap.RequiredRole})})
}

// withChannel adds the channel of a decision made outside the app (WithChannel), and the person a substitute decides
// for (decidedFor), to audit details.
func withChannel(ctx context.Context, d map[string]any) map[string]any {
	if ch := ChannelFrom(ctx); ch != "" {
		d["channel"] = ch
		if ch == ChannelExternalSystem {
			d["decided_from"] = "sistema externo" // shown in the audit as "decidido desde sistema externo"
			if ref := ExternalRefFrom(ctx); ref != "" {
				d["external_ref"] = ref
			}
		}
	}
	if b, ok := ctx.Value(behalfKey{}).(behalfInfo); ok {
		d["decided_by_name"], d["on_behalf_of"] = b.by, b.of
		d["delegation"] = "decided by " + b.by + " on behalf of " + b.names()
	}
	return d
}

// BehalfPolicy is the optional part of an ApproverPolicy that knows substitutes (offices.ApprovalPolicy): who the
// person decides the approval for while those responsibles are away. Empty when they decide for themselves.
type BehalfPolicy interface {
	OnBehalfOf(ctx context.Context, org, userID string, a domain.Approval) (by string, of []domain.OnBehalf)
}

type behalfKey struct{}

// behalfSuffix is the " (decidido por B en nombre de A)" of an event text ("" when nobody decided for another).
func behalfSuffix(ctx context.Context) string {
	if b, ok := ctx.Value(behalfKey{}).(behalfInfo); ok {
		return " (decidido por " + b.by + " en nombre de " + b.names() + ")"
	}
	return ""
}

type behalfInfo struct {
	by string
	of []domain.OnBehalf
}

func (b behalfInfo) names() string {
	names := make([]string, 0, len(b.of))
	for _, o := range b.of {
		names = append(names, cmp.Or(o.Name, o.ID))
	}
	return strings.Join(names, ", ")
}

// onBehalf returns who the person decides ap for as a substitute (zero when for themselves).
func (a *Approvals) onBehalf(ctx context.Context, ap domain.Approval, person string) (behalfInfo, bool) {
	bp, ok := a.Policy().(BehalfPolicy)
	if !ok || person == "" {
		return behalfInfo{}, false
	}
	by, of := bp.OnBehalfOf(ctx, a.org(ctx), person, ap)
	return behalfInfo{by: by, of: of}, len(of) > 0
}

// OnBehalfOf returns, for the listing of an approval, the names of the absent responsibles the person would decide
// it for as their substitute (nil when for themselves or without substitutes).
func (a *Approvals) OnBehalfOf(ctx context.Context, userID string, ap domain.Approval) []domain.OnBehalf {
	b, _ := a.onBehalf(ctx, ap, PersonID(userID))
	return b.of
}

// isAgentPrincipal: agents never receive the "approve" capability. Their
// principals ("agent:<id>", an agent id) and the system cannot decide, even if
// a bug or a forged context tried to.
func isAgentPrincipal(actor, agentID string) bool {
	actor = strings.ToLower(strings.TrimSpace(actor))
	return actor == "" || actor == "system" || actor == "orchestrator" || strings.HasPrefix(actor, "agent:") ||
		(agentID != "" && actor == strings.ToLower(agentID))
}

// requestOf finds the request an approval belongs to (via its task).
func (a *Approvals) requestOf(ctx context.Context, ap domain.Approval) string {
	if t, err := a.store.GetTask(ctx, a.org(ctx), ap.TaskID); err == nil {
		return t.RequestID
	}
	return ""
}

// resolve finalizes a pending approval (timeouts and cancellations).
func (a *Approvals) resolve(ctx context.Context, id string, st domain.ApprovalStatus, note, actor string) (domain.Approval, error) {
	a.decideMu.Lock()
	defer a.decideMu.Unlock()
	ap, err := a.store.GetApproval(ctx, a.org(ctx), id)
	if err != nil {
		return ap, err
	}
	if ap.Status != domain.ApprovalPending {
		return ap, fmt.Errorf("%w: approval already %s", domain.ErrConflict, ap.Status)
	}
	return a.resolveLocked(ctx, ap, st, note, actor)
}

func (a *Approvals) resolveLocked(ctx context.Context, ap domain.Approval, st domain.ApprovalStatus, note, actor string) (domain.Approval, error) {
	id := ap.ID
	now := time.Now().UTC()
	ap.Status, ap.Note, ap.ResolvedAt = st, note, &now
	if err := a.store.UpdateApproval(ctx, a.org(ctx), ap); err != nil {
		return ap, err
	}
	approvers := make([]string, 0, len(ap.Decisions))
	for _, d := range ap.Decisions {
		approvers = append(approvers, d.By)
	}
	a.rec.Audit(ctx, domain.AuditLog{Actor: actor, Action: "approval." + string(st), Entity: "approval", EntityID: id, RequestID: a.requestOf(ctx, ap),
		Details: withChannel(ctx, map[string]any{"note": note, "task_id": ap.TaskID, "action": ap.Action, "risk": ap.Risk, "approvers": approvers,
			"required_approvals": ap.RequiredApprovals, "required_role": ap.RequiredRole, "requested_by": ap.RequestedBy, "policy_rule": ap.PolicyRule})})
	if st == domain.ApprovalRejected && a.Observer != nil {
		a.Observer.ObserveApprovalRejected(ctx, a.org(ctx), ap.AgentID)
	}
	a.rec.Emit(ctx, Action{Type: domain.EvApprovalResolved, AgentID: ap.AgentID, Entity: "approval", EntityID: id, SkipAudit: true,
		Payload: map[string]any{"approval": ap},
		Text:    fmt.Sprintf("Aprobación %s: %s%s", spanishStatus(st), ap.Title, behalfSuffix(ctx))})

	if st == domain.ApprovalApproved {
		if g, ok := a.dutyGuard().(interface {
			ApprovalResolved(ctx context.Context, org string, ap domain.Approval)
		}); ok {
			g.ApprovalResolved(ctx, a.org(ctx), ap) // the approver of a supplier or bank change carries it in the ledger
		}
	}

	if st != domain.ApprovalApproved {
		if g, ok := a.dutyGuard().(interface {
			ApprovalEndedWithout(ctx context.Context, org string, ap domain.Approval)
		}); ok {
			g.ApprovalEndedWithout(ctx, a.org(ctx), ap)
		}
	}

	a.mu.Lock()
	ch := a.waiters[id]
	delete(a.waiters, id)
	a.mu.Unlock()
	if ch != nil {
		ch <- ap // buffered(1), single send
	}
	return ap, nil
}

func (a *Approvals) forget(id string) {
	a.mu.Lock()
	delete(a.waiters, id)
	a.mu.Unlock()
}

func spanishStatus(s domain.ApprovalStatus) string {
	if s == domain.ApprovalApproved {
		return "aprobada"
	}
	return "rechazada"
}
