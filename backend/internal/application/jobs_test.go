package application_test

import (
	"context"
	"fmt"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/memory"
)

// Shared durable job queue (jobs.go): a request whose owner instance died is resumed by another instance once the lease
// expires, only one of several racing instances takes it, a zombie owner is fenced, and the side effect still happens
// once (the execution ledger).

// crashQueue is a queue whose owner can "die": after crash() its writes silently do nothing (a dead process cannot
// renew, complete or release).
type crashQueue struct {
	application.JobQueue
	dead atomic.Bool
}

func (c *crashQueue) Heartbeat(ctx context.Context, o string, ttl time.Duration) ([]application.JobKey, error) {
	if c.dead.Load() {
		return nil, fmt.Errorf("dead")
	}
	return c.JobQueue.Heartbeat(ctx, o, ttl)
}
func (c *crashQueue) Complete(ctx context.Context, k application.JobKey, o string) error {
	if c.dead.Load() {
		return nil
	}
	return c.JobQueue.Complete(ctx, k, o)
}
func (c *crashQueue) Release(ctx context.Context, k application.JobKey, o string) error {
	if c.dead.Load() {
		return nil
	}
	return c.JobQueue.Release(ctx, k, o)
}

const jobTTL = 30 * time.Second

type cluster struct {
	t     *testing.T
	store *memory.Store
	pub   *capture
	q     *application.MemJobQueue
	clock *fakeNow
}

func newCluster(t *testing.T) *cluster {
	c := &cluster{t: t, store: newStore(t), pub: &capture{}, clock: &fakeNow{t: time.Now()}}
	c.q = application.NewMemJobQueue()
	c.q.Now = c.clock.Now
	return c
}

// node starts one instance over the shared store and queue. worker=true starts its heartbeat/adoption loop.
func (c *cluster) node(name string, worker bool) (*process, *crashQueue) {
	p := startProcess(c.t, c.store, c.pub, sendProposalRuntime(proposalPlan()), nil)
	cq := &crashQueue{JobQueue: c.q}
	p.orch.SetJobQueue(cq, name, jobTTL)
	if worker {
		ctx, cancel := context.WithCancel(context.Background())
		done := p.orch.StartJobWorker(ctx, 5*time.Millisecond)
		c.t.Cleanup(func() { cancel(); <-done })
	}
	return p, cq
}

func (c *cluster) adopted() int {
	n := 0
	for _, a := range c.store.Audit() {
		if a.Action == "request.adopted" {
			n++
		}
	}
	return n
}

func (c *cluster) key(req string) application.JobKey {
	return application.JobKey{Org: domain.DemoOrgID, Kind: application.JobKindRequest, Ref: req}
}

func (c *cluster) wait(what string, cond func() bool) {
	c.t.Helper()
	deadline := time.Now().Add(5 * time.Second)
	for time.Now().Before(deadline) {
		if cond() {
			return
		}
		time.Sleep(5 * time.Millisecond)
	}
	c.t.Fatalf("timeout waiting for %s", what)
}

// submitAndDie: instance A runs a request up to its approval and then dies without releasing anything.
func (c *cluster) submitAndDie() (string, domain.Approval) {
	a, aq := c.node("A", false)
	reqID, err := a.orch.Submit(context.Background(), "enviar propuesta de $50,000")
	if err != nil {
		c.t.Fatal(err)
	}
	ap := a.awaitApproval()
	if got := c.q.Owner(c.key(reqID)); got != "A" {
		c.t.Fatalf("the running request must be leased to its instance, got %q", got)
	}
	aq.dead.Store(true)
	a.stop()
	return reqID, ap
}

func TestDeadOwnerRequestIsAdoptedAfterTheLeaseExpires(t *testing.T) {
	c := newCluster(t)
	reqID, ap := c.submitAndDie()
	b, _ := c.node("B", true)

	time.Sleep(80 * time.Millisecond) // the lease is still valid: nobody touches the request
	if c.adopted() != 0 || c.q.Owner(c.key(reqID)) != "A" {
		t.Fatalf("a live lease must be respected (adopted=%d owner=%q)", c.adopted(), c.q.Owner(c.key(reqID)))
	}

	c.clock.Add(jobTTL + time.Second)
	c.wait("adoption", func() bool { return c.adopted() == 1 })
	b.waitFor("agent waiting again", func() bool { return b.agent("sales").State == domain.StateAwaitingApproval })
	if _, err := b.appr.Decide(context.Background(), ap.ID, "approve", "ok"); err != nil {
		t.Fatal(err)
	}
	b.orch.Wait()
	if r := b.request(reqID); r.Status != domain.RequestDone {
		t.Fatalf("request after adoption: %s", r.Status)
	}
	if n := b.auditCount("tool.executed"); n != 1 {
		t.Fatalf("tool.executed = %d, want exactly 1", n)
	}
	c.wait("job completed", func() bool { return c.q.Owner(c.key(reqID)) == "" })
}

func TestTwoInstancesRaceForTheSameOrphanOnlyOneRunsIt(t *testing.T) {
	c := newCluster(t)
	reqID, ap := c.submitAndDie()
	b, _ := c.node("B", true)
	d, _ := c.node("C", true)

	c.clock.Add(jobTTL + time.Second)
	c.wait("adoption", func() bool { return c.adopted() >= 1 })
	time.Sleep(150 * time.Millisecond) // give the loser every chance to run it too
	if n := c.adopted(); n != 1 {
		t.Fatalf("exactly one instance must adopt the request, adopted %d times", n)
	}
	owner := c.q.Owner(c.key(reqID))
	winner := b
	if owner == "C" {
		winner = d
	} else if owner != "B" {
		t.Fatalf("owner = %q", owner)
	}
	winner.waitFor("agent waiting again", func() bool { return winner.agent("sales").State == domain.StateAwaitingApproval })
	if _, err := winner.appr.Decide(context.Background(), ap.ID, "approve", "ok"); err != nil {
		t.Fatal(err)
	}
	winner.orch.Wait()
	if r := winner.request(reqID); r.Status != domain.RequestDone {
		t.Fatalf("request: %s", r.Status)
	}
	if n := winner.auditCount("tool.executed"); n != 1 {
		t.Fatalf("tool.executed = %d, want exactly 1", n)
	}
}

// A paused owner that comes back after another instance took the job finds out at its next heartbeat and stops; the
// request is neither run twice nor failed by the loser.
func TestZombieOwnerIsFencedAndTheActionRunsOnce(t *testing.T) {
	c := newCluster(t)
	a, _ := c.node("A", false) // no heartbeat: a long pause
	reqID, err := a.orch.Submit(context.Background(), "enviar propuesta de $50,000")
	if err != nil {
		t.Fatal(err)
	}
	ap := a.awaitApproval()
	b, _ := c.node("B", true)
	c.clock.Add(jobTTL + time.Second)
	c.wait("adoption", func() bool { return c.adopted() == 1 })
	b.waitFor("B waits on the approval", func() bool { return b.agent("sales").State == domain.StateAwaitingApproval })

	ctx, cancel := context.WithCancel(context.Background())
	done := a.orch.StartJobWorker(ctx, 5*time.Millisecond) // A wakes up: its heartbeat no longer owns the job
	t.Cleanup(func() { cancel(); <-done })
	time.Sleep(100 * time.Millisecond)
	if got := c.q.Owner(c.key(reqID)); got != "B" {
		t.Fatalf("the job must stay with B, got %q", got)
	}

	if _, err := b.appr.Decide(context.Background(), ap.ID, "approve", "ok"); err != nil {
		t.Fatal(err)
	}
	b.orch.Wait()
	a.orch.Wait()
	if r := b.request(reqID); r.Status != domain.RequestDone {
		t.Fatalf("request: %s", r.Status)
	}
	if n := b.auditCount("tool.executed"); n != 1 {
		t.Fatalf("tool.executed = %d, want exactly 1", n)
	}
}

func TestSingleInstanceLeasesAndCompletesItsJobs(t *testing.T) {
	c := newCluster(t)
	a, _ := c.node("A", true)
	reqID, err := a.orch.Submit(context.Background(), "enviar propuesta de $50,000")
	if err != nil {
		t.Fatal(err)
	}
	ap := a.awaitApproval()
	c.clock.Add(jobTTL / 2)
	time.Sleep(30 * time.Millisecond) // heartbeats renew the lease
	c.clock.Add(jobTTL * 3 / 4)       // well past the first lease, within the renewed one
	time.Sleep(30 * time.Millisecond)
	if c.adopted() != 0 || c.q.Owner(c.key(reqID)) != "A" {
		t.Fatalf("a live instance keeps its job (adopted=%d owner=%q)", c.adopted(), c.q.Owner(c.key(reqID)))
	}
	if _, err := a.appr.Decide(context.Background(), ap.ID, "approve", "ok"); err != nil {
		t.Fatal(err)
	}
	a.orch.Wait()
	if r := a.request(reqID); r.Status != domain.RequestDone {
		t.Fatalf("request: %s", r.Status)
	}
	c.wait("job completed", func() bool { return c.q.Owner(c.key(reqID)) == "" })
}

// Of many instances claiming at once, every expired job goes to exactly one.
func TestQueueClaimRaceGivesEachJobToOneInstance(t *testing.T) {
	q := application.NewMemJobQueue()
	ctx := context.Background()
	const jobs = 40
	for i := 0; i < jobs; i++ {
		if ok, err := q.Acquire(ctx, application.JobKey{Org: "o", Kind: "request", Ref: fmt.Sprint("r", i)}, "dead", time.Nanosecond); err != nil || !ok {
			t.Fatal(ok, err)
		}
	}
	time.Sleep(2 * time.Millisecond)
	var mu sync.Mutex
	seen := map[string]int{}
	var wg sync.WaitGroup
	for n := 0; n < 8; n++ {
		wg.Add(1)
		go func(me string) {
			defer wg.Done()
			for {
				got, err := q.Claim(ctx, me, time.Minute, 3)
				if err != nil {
					t.Error(err)
					return
				}
				if len(got) == 0 {
					return
				}
				mu.Lock()
				for _, j := range got {
					seen[j.Ref]++
				}
				mu.Unlock()
			}
		}(fmt.Sprint("i", n))
	}
	wg.Wait()
	if len(seen) != jobs {
		t.Fatalf("claimed %d of %d jobs", len(seen), jobs)
	}
	for ref, n := range seen {
		if n != 1 {
			t.Fatalf("%s claimed %d times", ref, n)
		}
	}
}

func TestQueueRulesAcquireReleaseComplete(t *testing.T) {
	q := application.NewMemJobQueue()
	now := time.Now()
	q.Now = func() time.Time { return now }
	ctx, k := context.Background(), application.JobKey{Org: "o", Kind: "request", Ref: "r"}
	if ok, _ := q.Acquire(ctx, k, "A", time.Minute); !ok {
		t.Fatal("first acquire")
	}
	if ok, _ := q.Acquire(ctx, k, "B", time.Minute); ok {
		t.Fatal("a live lease is not taken")
	}
	if ok, _ := q.Acquire(ctx, k, "A", time.Minute); !ok {
		t.Fatal("the owner takes it again (restart with the same name)")
	}
	_ = q.Release(ctx, k, "B") // a stranger cannot release it
	if got, _ := q.Claim(ctx, "B", time.Minute, 5); len(got) != 0 {
		t.Fatal("a stranger's release must not free the job")
	}
	_ = q.Release(ctx, k, "A")
	got, _ := q.Claim(ctx, "B", time.Minute, 5)
	if len(got) != 1 || got[0].PrevOwner != "A" {
		t.Fatalf("a released job is claimable at once: %+v", got)
	}
	_ = q.Complete(ctx, k, "A") // A no longer owns it
	if q.Owner(k) != "B" {
		t.Fatal("only the owner completes a job")
	}
	_ = q.Complete(ctx, k, "B")
	if q.Owner(k) != "" {
		t.Fatal("completed")
	}
}
