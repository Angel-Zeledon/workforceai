package postgres

import (
	"context"
	"sync"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/bizrec"
)

// BizRecStore implements bizrec.Store on Postgres (migration 1500). Every call runs through WithOrgTx, so Row-Level
// Security isolates the organizations; the org_id filters are a second barrier.
type BizRecStore struct {
	S *Store

	// Per-record queue on this server (see WithRowLock). Zero value is ready; the store is always used by pointer.
	mu    sync.Mutex
	locks map[string]*recordLock
}

type recordLock struct {
	mu      sync.Mutex
	waiters int
}

// rowLockTimeout bounds how long a server waits for another server holding the same record: a slow or stuck holder
// makes the call fail with an error instead of hanging forever.
const rowLockTimeout = "15s"

var _ bizrec.Store = (*BizRecStore)(nil)

const bizCols = `id, kind, office_id, parent_id, status, audience, embargo, embargo_until, data, created_by, created_at, updated_at`

func scanBiz(r scanner) (bizrec.Record, error) {
	var x bizrec.Record
	var data []byte
	err := r.Scan(&x.ID, &x.Kind, &x.OfficeID, &x.ParentID, &x.Status, &x.Audience, &x.Embargo, &x.EmbargoUntil, &data, &x.CreatedBy, &x.CreatedAt, &x.UpdatedAt)
	x.Data = data
	if len(x.Audience) == 0 {
		x.Audience = nil
	}
	return x, err
}

func (s *BizRecStore) Put(ctx context.Context, org string, r bizrec.Record) error {
	aud := r.Audience
	if aud == nil {
		aud = []string{}
	}
	data := []byte(r.Data)
	if len(data) == 0 {
		data = []byte("{}")
	}
	return s.S.exec(ctx, org, `INSERT INTO work_records (org_id, id, kind, office_id, parent_id, status, audience, embargo, embargo_until, data, created_by, created_at, updated_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)
		ON CONFLICT (org_id, id) DO UPDATE SET office_id=EXCLUDED.office_id, parent_id=EXCLUDED.parent_id, status=EXCLUDED.status,
		  audience=EXCLUDED.audience, embargo=EXCLUDED.embargo, embargo_until=EXCLUDED.embargo_until, data=EXCLUDED.data, updated_at=EXCLUDED.updated_at`,
		org, r.ID, r.Kind, r.OfficeID, r.ParentID, r.Status, aud, r.Embargo, r.EmbargoUntil, data, r.CreatedBy, r.CreatedAt, r.UpdatedAt)
}

func (s *BizRecStore) Get(ctx context.Context, org, id string) (bizrec.Record, error) {
	r, err := one(ctx, s.S, org, scanBiz, `SELECT `+bizCols+` FROM work_records WHERE org_id=$1 AND id=$2`, org, id)
	return r, mapErr(err)
}

func (s *BizRecStore) List(ctx context.Context, org, kind string) ([]bizrec.Record, error) {
	if kind == "" {
		return many(ctx, s.S, org, scanBiz, `SELECT `+bizCols+` FROM work_records WHERE org_id=$1 ORDER BY created_at DESC, id DESC`, org)
	}
	return many(ctx, s.S, org, scanBiz, `SELECT `+bizCols+` FROM work_records WHERE org_id=$1 AND kind=$2 ORDER BY created_at DESC, id DESC`, org, kind)
}

var _ bizrec.RowLocker = (*BizRecStore)(nil)

// WithRowLock holds SELECT ... FOR UPDATE on one record while fn runs. Whoever else asks for the same record waits for
// the transaction to end, on this server or any other, so what fn checks and writes is not raced.
//
// Callers on this server queue in memory first, without holding a pool connection: fn uses the pool itself, so
// waiters parked in the database (each holding a connection) could fill the pool and leave the holder unable to
// finish, a deadlock that hangs every caller. Only one caller per record and server reaches the database; across
// servers, lock_timeout turns a long wait into an error.
func (s *BizRecStore) WithRowLock(ctx context.Context, org, id string, fn func(ctx context.Context) error) error {
	release, err := s.queue(ctx, org+"\x00"+id)
	if err != nil {
		return err
	}
	defer release()
	return s.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, "SET LOCAL lock_timeout = '"+rowLockTimeout+"'"); err != nil {
			return err
		}
		var got string
		if err := tx.QueryRow(ctx, `SELECT id FROM work_records WHERE org_id=$1 AND id=$2 FOR UPDATE`, org, id).Scan(&got); err != nil {
			return mapErr(err)
		}
		return fn(ctx)
	})
}

// queue waits for this server's turn on one record, or for ctx to end. The returned func gives the turn back.
func (s *BizRecStore) queue(ctx context.Context, key string) (func(), error) {
	s.mu.Lock()
	if s.locks == nil {
		s.locks = map[string]*recordLock{}
	}
	l := s.locks[key]
	if l == nil {
		l = &recordLock{}
		s.locks[key] = l
	}
	l.waiters++
	s.mu.Unlock()
	done := func() {
		s.mu.Lock()
		l.waiters--
		if l.waiters == 0 {
			delete(s.locks, key)
		}
		s.mu.Unlock()
	}
	got := make(chan struct{})
	go func() { l.mu.Lock(); close(got) }()
	select {
	case <-got:
		return func() { l.mu.Unlock(); done() }, nil
	case <-ctx.Done():
		go func() { <-got; l.mu.Unlock(); done() }() // hand the turn on as soon as it arrives
		return nil, ctx.Err()
	}
}
