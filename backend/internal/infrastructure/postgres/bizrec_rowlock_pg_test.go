package postgres

import (
	"context"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

// More callers than pool connections lock the same record, and each one's work uses the pool. Waiters parked in the
// database used to hold every connection and leave the holder unable to finish: the whole server hung. Now they queue
// in memory first, so all of them finish, one at a time.
func TestRowLockDoesNotStarveThePoolPostgres(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-rl")
	sep := "?"
	if strings.Contains(env.rawURL, "?") {
		sep = "&"
	}
	small, err := Open(ctx, Options{URL: env.rawURL + sep + "pool_max_conns=3", AppRole: "app_user"})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(small.Close)
	bs := &BizRecStore{S: small}
	at := time.Now().UTC()
	if err := bs.Put(ctx, "org-rl", bizrec.Record{ID: "r1", Kind: bizrec.KindBoardPack, Status: "draft", Data: []byte(`{}`), CreatedBy: "u", CreatedAt: at, UpdatedAt: at}); err != nil {
		t.Fatal(err)
	}

	tctx, cancel := context.WithTimeout(ctx, 60*time.Second)
	defer cancel()
	var inside, maxInside, done int32
	var wg sync.WaitGroup
	for i := 0; i < 20; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			err := bs.WithRowLock(tctx, "org-rl", "r1", func(ctx context.Context) error {
				n := atomic.AddInt32(&inside, 1)
				for m := atomic.LoadInt32(&maxInside); n > m && !atomic.CompareAndSwapInt32(&maxInside, m, n); m = atomic.LoadInt32(&maxInside) {
				}
				defer atomic.AddInt32(&inside, -1)
				_, err := bs.Get(ctx, "org-rl", "r1") // the work needs a pool connection of its own
				time.Sleep(10 * time.Millisecond)
				return err
			})
			if err == nil {
				atomic.AddInt32(&done, 1)
			} else {
				t.Errorf("row lock: %v", err)
			}
		}()
	}
	wg.Wait()
	if tctx.Err() != nil {
		t.Fatal("callers of one record hung on a small pool")
	}
	if done != 20 || maxInside != 1 {
		t.Fatalf("done=%d, at most %d inside at once (want 20 and 1)", done, maxInside)
	}
}
