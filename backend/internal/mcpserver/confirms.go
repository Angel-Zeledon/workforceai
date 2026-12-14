package mcpserver

import (
	"context"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"
)

// ConfirmStore keeps the codes of the second confirmation of the destructive tools: only the hash of the code, bound to
// the person, app, tool and arguments, with a short life, and spendable once.
type ConfirmStore interface {
	Put(ctx context.Context, org, hash, binding string, exp time.Time) error
	// Take spends the code: true only if it exists for this organization, matches the binding, has not expired and was not used.
	Take(ctx context.Context, org, hash, binding string, now time.Time) (bool, error)
}

// MemConfirms is the in-memory store (tests, or a single process without a database).
type MemConfirms struct {
	mu  sync.Mutex
	now func() time.Time
	m   map[string]memConfirm
}

type memConfirm struct {
	binding string
	exp     time.Time
}

// NewMemConfirms makes the in-memory store; now gives the clock.
func NewMemConfirms(now func() time.Time) *MemConfirms {
	return &MemConfirms{now: now, m: map[string]memConfirm{}}
}

func (c *MemConfirms) Put(_ context.Context, org, hash, binding string, exp time.Time) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	for k, v := range c.m {
		if c.now().After(v.exp) {
			delete(c.m, k)
		}
	}
	c.m[org+"|"+hash] = memConfirm{binding, exp}
	return nil
}

func (c *MemConfirms) Take(_ context.Context, org, hash, binding string, now time.Time) (bool, error) {
	c.mu.Lock()
	defer c.mu.Unlock()
	k := org + "|" + hash
	v, ok := c.m[k]
	if !ok {
		return false, nil
	}
	if v.binding != binding || now.After(v.exp) {
		return false, nil
	}
	delete(c.m, k)
	return true, nil
}

// PGConfirms implements ConfirmStore on Postgres (migration 1631, RLS by organization).
type PGConfirms struct{ DB DB }

func (p *PGConfirms) Put(ctx context.Context, org, hash, binding string, exp time.Time) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `DELETE FROM mcp_confirmations WHERE org_id = $1 AND expires_at < now() - interval '1 hour'`, org); err != nil {
			return err
		}
		_, err := tx.Exec(ctx, `INSERT INTO mcp_confirmations (org_id, token_hash, binding, expires_at) VALUES ($1, $2, $3, $4)`, org, hash, binding, exp)
		return err
	})
}

func (p *PGConfirms) Take(ctx context.Context, org, hash, binding string, now time.Time) (bool, error) {
	ok := false
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		// DELETE ... RETURNING makes the single use atomic between replicas; the binding and the expiry are part of the condition.
		tag, err := tx.Exec(ctx, `DELETE FROM mcp_confirmations WHERE org_id = $1 AND token_hash = $2 AND binding = $3 AND expires_at >= $4`, org, hash, binding, now)
		ok = err == nil && tag.RowsAffected() == 1
		return err
	})
	return ok, err
}
