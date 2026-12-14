package postgres

import (
	"context"
	"fmt"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
)

// Migration 1371: the lease queue in Postgres. A dead owner's job is claimed by exactly one of many racing instances
// (FOR UPDATE SKIP LOCKED), a live lease is never taken, the owner renews and completes (needs TEST_DATABASE_URL).
func TestDurableJobQueue(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	q := &JobQueue{S: env.Store}
	key := func(i int) application.JobKey {
		return application.JobKey{Org: "org-a", Kind: application.JobKindRequest, Ref: fmt.Sprint("req-", i)}
	}

	// a live lease is respected; the owner can take it again; a stranger cannot claim it
	if ok, err := q.Acquire(ctx, key(0), "A", time.Minute); err != nil || !ok {
		t.Fatal(ok, err)
	}
	if ok, _ := q.Acquire(ctx, key(0), "B", time.Minute); ok {
		t.Fatal("a live lease must not be taken")
	}
	if ok, _ := q.Acquire(ctx, key(0), "A", time.Minute); !ok {
		t.Fatal("the owner takes its own job again")
	}
	if got, err := q.Claim(ctx, "B", time.Minute, 10); err != nil || len(got) != 0 {
		t.Fatalf("nothing is due: %v %v", got, err)
	}
	if ks, err := q.Heartbeat(ctx, "A", time.Minute); err != nil || len(ks) != 1 || ks[0] != key(0) {
		t.Fatalf("heartbeat: %v %v", ks, err)
	}
	if ks, _ := q.Heartbeat(ctx, "B", time.Minute); len(ks) != 0 {
		t.Fatal("B has no jobs to renew")
	}

	// a dead owner: many expired jobs, many racing instances, each job goes to exactly one
	const jobs = 30
	for i := 1; i <= jobs; i++ {
		if ok, err := q.Acquire(ctx, key(i), "dead", 50*time.Millisecond); err != nil || !ok {
			t.Fatal(ok, err)
		}
	}
	time.Sleep(120 * time.Millisecond)
	var mu sync.Mutex
	seen := map[string]int{}
	var wg sync.WaitGroup
	for n := 0; n < 6; n++ {
		wg.Add(1)
		go func(me string) {
			defer wg.Done()
			for {
				got, err := q.Claim(ctx, me, time.Minute, 4)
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
					if j.PrevOwner != "dead" || j.Attempts != 2 {
						t.Errorf("claimed job: %+v", j)
					}
				}
				mu.Unlock()
			}
		}(fmt.Sprint("inst-", n))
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

	// only the owner completes; a released job is claimable at once and does not count as an attempt
	if err := q.Complete(ctx, key(0), "B"); err != nil {
		t.Fatal(err)
	}
	if ok, _ := q.Acquire(ctx, key(0), "B", time.Minute); ok {
		t.Fatal("a stranger's Complete must not delete the job")
	}
	if err := q.Release(ctx, key(0), "A"); err != nil {
		t.Fatal(err)
	}
	got, err := q.Claim(ctx, "B", time.Minute, 5)
	if err != nil || len(got) != 1 || got[0].PrevOwner != "A" || got[0].Attempts != 1 {
		t.Fatalf("released job: %+v %v", got, err)
	}
	if err := q.Complete(ctx, key(0), "B"); err != nil {
		t.Fatal(err)
	}
	var n int
	if err := env.Store.pool.QueryRow(ctx, `SELECT count(*) FROM durable_jobs WHERE ref = 'req-0'`).Scan(&n); err != nil || n != 0 {
		t.Fatalf("completed job must be gone: %d %v", n, err)
	}
}
