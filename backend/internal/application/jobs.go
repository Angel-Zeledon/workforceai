package application

import (
	"context"
	"errors"
	"fmt"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Shared durable job queue (A1c). A request runs in a goroutine of the instance that received it; what that
// goroutine needs after a restart is persisted (durable.go) and Recover rebuilds it at startup. With several
// instances that was not enough: if the instance that owns a request dies, nobody picks it up until somebody
// restarts, and two instances that start together would both resume the same orphan.
//
// The queue gives every running request a LEASE in a shared table (Postgres, SKIP LOCKED):
//
//   - the instance that runs a request holds its lease and renews it every few seconds (heartbeat);
//   - an instance that dies stops renewing: the lease expires and ANY other instance claims the job and resumes the
//     request from its checkpoint (the same code as Recover);
//   - an instance that is alive but could not renew (a long pause, a partition) finds out at its next heartbeat that the
//     job is no longer its own and stops its local run (fencing), so two instances never go on with the same request;
//   - a graceful shutdown RELEASES the leases, so the next instance takes the work at once.
//
// Side effects keep their own exactly-once guarantee: the execution ledger (one claim per approval id, in any
// process) and the per-task locks. The queue only decides WHO runs the request; it never replaces them.
//
// Granularity is the request: its tasks, checkpoints and approvals are resumed by the run itself, exactly as after a
// restart. A deployment without the queue (memory, tests) behaves as before.

// JobKindRequest is the only kind today: a request being run.
const JobKindRequest = "request"

// Defaults of the lease.
const (
	DefaultJobLease = 30 * time.Second
	// MaxJobAttempts: a request whose job was taken over more often than this keeps killing its instance; it is failed
	// with an explanation instead of being tried forever.
	MaxJobAttempts = 5
	jobClaimBatch  = 8
)

// JobKey identifies a job.
type JobKey struct {
	Org  string
	Kind string
	Ref  string
}

// ClaimedJob is a job taken over from another instance.
type ClaimedJob struct {
	JobKey
	PrevOwner string
	Attempts  int
}

// JobQueue is the shared lease table. Every method is atomic across instances.
type JobQueue interface {
	// Acquire registers the job for owner: true when it did not exist, was already owner's, or its lease had expired.
	// false means another live instance holds it.
	Acquire(ctx context.Context, k JobKey, owner string, ttl time.Duration) (bool, error)
	// Heartbeat renews every lease owner holds and returns them: a job the instance runs that is not in the answer is no
	// longer its own.
	Heartbeat(ctx context.Context, owner string, ttl time.Duration) ([]JobKey, error)
	// Claim takes over up to limit jobs whose lease expired (of other instances), for owner. Of all the instances that
	// race for the same job exactly one gets it.
	Claim(ctx context.Context, owner string, ttl time.Duration, limit int) ([]ClaimedJob, error)
	// Complete deletes the job when owner still holds it; Release makes it claimable at once (a graceful shutdown).
	Complete(ctx context.Context, k JobKey, owner string) error
	Release(ctx context.Context, k JobKey, owner string) error
}

// errLeaseLost is the cause of the context of a run stopped because its job now belongs to another instance. Like a
// shutdown it leaves the request as it is: the new owner continues it.
var errLeaseLost = errors.New("the job lease was lost: another instance continues this request")

type jobState struct {
	q        JobQueue
	instance string
	ttl      time.Duration
	// orgOf: requests this process holds a job for (id -> org); lost: the ones it must not complete or release.
	orgOf  map[string]string
	lost   map[string]bool
	lastOK time.Time
}

// SetJobQueue installs the shared job queue. instance names this process (stable across restarts when it can be, so a
// restarted single instance takes its own jobs back at once); ttl is the lease (0 = DefaultJobLease). nil removes it.
func (o *Orchestrator) SetJobQueue(q JobQueue, instance string, ttl time.Duration) {
	if ttl <= 0 {
		ttl = DefaultJobLease
	}
	d := &o.durable
	d.mu.Lock()
	d.job = jobState{q: q, instance: instance, ttl: ttl, orgOf: map[string]string{}, lost: map[string]bool{}, lastOK: time.Now()}
	d.mu.Unlock()
}

// claimRun reserves the right to run a request in this process: it is not running here and no other live instance holds
// it. Without a queue it is only the in-process check, as always.
func (o *Orchestrator) claimRun(ctx context.Context, org, id string) bool {
	if !o.track(id) {
		return false
	}
	if !o.acquireJob(ctx, org, id) {
		o.untrackQuiet(id)
		return false
	}
	return true
}

// acquireJob takes the lease of a request this process starts. A queue that cannot be reached does not stop the work: it
// runs un-leased, like a deployment without the queue.
func (o *Orchestrator) acquireJob(ctx context.Context, org, id string) bool {
	d := &o.durable
	d.mu.Lock()
	q, inst, ttl := d.job.q, d.job.instance, d.job.ttl
	d.mu.Unlock()
	if q == nil {
		return true
	}
	ok, err := q.Acquire(context.WithoutCancel(ctx), JobKey{Org: org, Kind: JobKindRequest, Ref: id}, inst, ttl)
	if err != nil {
		o.log.Warn("job queue: acquire", "request", id, "err", err)
		return true
	}
	if ok {
		d.mu.Lock()
		d.job.orgOf[id] = org
		delete(d.job.lost, id)
		d.mu.Unlock()
	}
	return ok
}

// finishJob settles the job of a run that ended: completed when the request is over, released on a shutdown (the next
// instance resumes it at once), untouched when the lease was lost (the new owner holds it).
func (o *Orchestrator) finishJob(id string) {
	d := &o.durable
	d.mu.Lock()
	q, inst := d.job.q, d.job.instance
	org, ok := d.job.orgOf[id]
	lost := d.job.lost[id]
	delete(d.job.orgOf, id)
	delete(d.job.lost, id)
	d.mu.Unlock()
	if q == nil || !ok || lost {
		return
	}
	ctx, cancel := context.WithTimeout(context.WithoutCancel(o.base), 5*time.Second)
	defer cancel()
	k := JobKey{Org: org, Kind: JobKindRequest, Ref: id}
	var err error
	if o.base.Err() != nil { // shutting down: the request stays as it is and somebody else resumes it
		err = q.Release(ctx, k, inst)
	} else {
		err = q.Complete(ctx, k, inst)
	}
	if err != nil {
		o.log.Warn("job queue: settle", "request", id, "err", err)
	}
}

// stopLost stops the local runs of a request whose job another instance took.
func (o *Orchestrator) stopLost(id string) {
	d := &o.durable
	d.mu.Lock()
	d.job.lost[id] = true
	fns := make([]context.CancelCauseFunc, 0, len(d.stops[id]))
	for _, f := range d.stops[id] {
		fns = append(fns, f)
	}
	d.mu.Unlock()
	for _, f := range fns {
		f(errLeaseLost)
	}
}

// jobTick is one pass of the worker: renew the leases, fence what was lost, adopt what other instances left.
func (o *Orchestrator) jobTick(ctx context.Context) {
	d := &o.durable
	d.mu.Lock()
	q, inst, ttl := d.job.q, d.job.instance, d.job.ttl
	mine := make([]string, 0, len(d.job.orgOf))
	for id := range d.job.orgOf {
		mine = append(mine, id)
	}
	d.mu.Unlock()
	if q == nil {
		return
	}
	renewed, err := q.Heartbeat(ctx, inst, ttl)
	switch {
	case err != nil:
		o.log.Warn("job queue: heartbeat", "err", err)
		d.mu.Lock()
		silent := time.Since(d.job.lastOK)
		d.mu.Unlock()
		if silent > ttl { // we cannot prove we are alive: another instance may have taken the work; stop first (fencing)
			for _, id := range mine {
				o.stopLost(id)
			}
		}
		return // nothing to claim while the queue is unreachable
	default:
		d.mu.Lock()
		d.job.lastOK = time.Now()
		d.mu.Unlock()
	}
	have := map[string]bool{}
	for _, k := range renewed {
		have[k.Ref] = true
	}
	for _, id := range mine {
		if !have[id] {
			o.stopLost(id)
		}
	}
	claimed, err := q.Claim(ctx, inst, ttl, jobClaimBatch)
	if err != nil {
		o.log.Warn("job queue: claim", "err", err)
		return
	}
	for _, c := range claimed {
		o.adoptJob(ctx, c)
	}
}

// adoptJob resumes a request whose owner died. The request must still be unfinished; one that keeps taking instances
// down is failed with an explanation.
func (o *Orchestrator) adoptJob(ctx context.Context, c ClaimedJob) {
	if c.Kind != JobKindRequest {
		return
	}
	octx := WithOrg(ctx, c.Org)
	d := &o.durable
	d.mu.Lock()
	q, inst := d.job.q, d.job.instance
	d.mu.Unlock()
	drop := func() {
		if err := q.Complete(context.WithoutCancel(ctx), c.JobKey, inst); err != nil {
			o.log.Warn("job queue: drop", "request", c.Ref, "err", err)
		}
	}
	req, err := o.store.GetRequest(octx, c.Org, c.Ref)
	if err != nil {
		if errors.Is(err, domain.ErrNotFound) {
			drop() // the request is gone (purged organization): nothing to run
		}
		return
	}
	if !resumableStatus(req.Status) && !beforeStartStatus(req.Status) {
		drop() // it finished while its owner was dying
		return
	}
	d.mu.Lock()
	d.job.orgOf[c.Ref] = c.Org
	delete(d.job.lost, c.Ref)
	d.mu.Unlock()
	if !o.track(c.Ref) {
		return // this process already runs it (it renewed late, nobody else took it): the lease is ours again
	}
	o.rec.Audit(octx, domain.AuditLog{Actor: "system", Action: "request.adopted", Entity: "request", EntityID: req.ID, RequestID: req.ID,
		Details: map[string]any{"from_instance": c.PrevOwner, "instance": inst, "attempt": c.Attempts}})
	if c.Attempts > MaxJobAttempts {
		if rs, err := o.rebuildRun(octx, req); err == nil {
			o.abandon(octx, rs, "Pedido interrumpido varias veces", fmt.Errorf("el trabajo se interrumpió %d veces seguidas; vuelve a enviarlo", c.Attempts))
		}
		o.untrack(c.Ref) // completes the job
		return
	}
	if !o.recoverRequest(octx, req) {
		o.untrack(c.Ref) // abandoned with an explanation: the job is over
	}
}

// StartJobWorker renews the leases and adopts orphaned requests every `every` (0 = a third of the lease) until ctx ends.
// The returned channel is closed once the worker has stopped.
func (o *Orchestrator) StartJobWorker(ctx context.Context, every time.Duration) <-chan struct{} {
	done := make(chan struct{})
	o.durable.mu.Lock()
	ttl := o.durable.job.ttl
	o.durable.mu.Unlock()
	if every <= 0 {
		every = max(ttl/3, 50*time.Millisecond)
	}
	go func() {
		defer close(done)
		t := time.NewTicker(every)
		defer t.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-t.C:
				o.jobTick(ctx)
			}
		}
	}()
	return done
}
