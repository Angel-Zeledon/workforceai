package mcpserver

import (
	"context"
	"encoding/json"
	"errors"
	"sort"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"
)

// Confirmation on screen of the destructive tools (migration 1661).
//
// The first call of a destructive tool returns a code (confirms.go) for the MCP client to repeat. Besides, it leaves a
// pending confirmation that the person who made the call sees in «Te necesitan» («Tu herramienta X quiere detener el
// departamento Y») and confirms or rejects there. Confirming runs the tool as that person, with the same checks as a call
// (permissions, department rules, switches), and burns the code: nothing has to be repeated. Rejecting burns the code.
// Only the person who made the call can decide it; the other flow (repeating the call with the code) keeps working, and
// whichever comes first wins: the tool never runs twice.

// pendingTTL is how long a confirmation waits on screen (the code of the client lasts confirmTTL, shorter).
const pendingTTL = 10 * time.Minute

// Statuses of a pending confirmation.
const (
	PendingOpen       = "pending"
	PendingConfirmed  = "confirmed"
	PendingRejected   = "rejected"
	PendingUsed       = "used"       // the client repeated the call with the code
	PendingFailed     = "failed"     // confirmed on screen, but the tool could not run
	PendingSuperseded = "superseded" // the same call was made again and got a new code
)

// Pending is one confirmation waiting for its person. Scopes, AppOffices and RPM are what the app had when it called:
// the call is run again with them, never with more.
type Pending struct {
	ID         string         `json:"id"`
	Org        string         `json:"-"`
	UserID     string         `json:"-"`
	AppID      string         `json:"app_id"`
	AppName    string         `json:"app_name"`
	Tool       string         `json:"tool"`
	OfficeID   string         `json:"office_id,omitempty"`
	Args       map[string]any `json:"-"`
	Scopes     []string       `json:"-"`
	AppOffices []string       `json:"-"`
	RPM        int            `json:"-"`
	TokenHash  string         `json:"-"`
	Binding    string         `json:"-"`
	Status     string         `json:"status"`
	CreatedAt  time.Time      `json:"created_at"`
	ExpiresAt  time.Time      `json:"expires_at"`
}

// PendingStore keeps the confirmations on screen.
type PendingStore interface {
	// Create stores it; an open one with the same binding (the same call made again) is superseded.
	Create(ctx context.Context, p Pending) error
	// ListMine are the open, not yet expired confirmations of the person, oldest first.
	ListMine(ctx context.Context, org, user string, now time.Time) ([]Pending, error)
	Get(ctx context.Context, org, id string) (Pending, bool, error)
	// Decide moves an open, not expired confirmation of THAT person to status; false when it is not open any more, has
	// expired or is someone else's. It is atomic: two decisions at once give one winner.
	Decide(ctx context.Context, org, id, user, status string, now time.Time) (Pending, bool, error)
	// SetStatus records the final state (failed) after Decide.
	SetStatus(ctx context.Context, org, id, status string) error
	// Claim is the client's repeat with the code: it moves the open confirmation of that code to used. It answers true
	// too when no confirmation exists for the code (a code issued before this feature), false when it was already
	// decided on screen or has expired.
	Claim(ctx context.Context, org, tokenHash string, now time.Time) (bool, error)
}

// ---- memory ----

// MemPending is the in-memory store (tests, or a single process without a database).
type MemPending struct {
	mu sync.Mutex
	m  map[string]Pending // org|id
}

// NewMemPending makes the in-memory store.
func NewMemPending() *MemPending { return &MemPending{m: map[string]Pending{}} }

func pkey(org, id string) string { return org + "|" + id }

func (s *MemPending) Create(_ context.Context, p Pending) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	for k, v := range s.m {
		if v.Org == p.Org && v.Binding == p.Binding && v.Status == PendingOpen {
			v.Status = PendingSuperseded
			s.m[k] = v
		}
	}
	s.m[pkey(p.Org, p.ID)] = p
	return nil
}

func (s *MemPending) ListMine(_ context.Context, org, user string, now time.Time) ([]Pending, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := []Pending{}
	for _, v := range s.m {
		if v.Org == org && v.UserID == user && v.Status == PendingOpen && !now.After(v.ExpiresAt) {
			out = append(out, v)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt.Before(out[j].CreatedAt) })
	return out, nil
}

func (s *MemPending) Get(_ context.Context, org, id string) (Pending, bool, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	p, ok := s.m[pkey(org, id)]
	return p, ok, nil
}

func (s *MemPending) Decide(_ context.Context, org, id, user, status string, now time.Time) (Pending, bool, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	p, ok := s.m[pkey(org, id)]
	if !ok || p.UserID != user || p.Status != PendingOpen || now.After(p.ExpiresAt) {
		return Pending{}, false, nil
	}
	p.Status = status
	s.m[pkey(org, id)] = p
	return p, true, nil
}

func (s *MemPending) SetStatus(_ context.Context, org, id, status string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if p, ok := s.m[pkey(org, id)]; ok {
		p.Status = status
		s.m[pkey(org, id)] = p
	}
	return nil
}

func (s *MemPending) Claim(_ context.Context, org, tokenHash string, now time.Time) (bool, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	found := false
	for k, v := range s.m {
		if v.Org != org || v.TokenHash != tokenHash {
			continue
		}
		found = true
		if v.Status == PendingOpen && !now.After(v.ExpiresAt) {
			v.Status = PendingUsed
			s.m[k] = v
			return true, nil
		}
	}
	return !found, nil
}

// ---- Postgres (migration 1661) ----

// PGPending implements PendingStore on Postgres (RLS by organization).
type PGPending struct{ DB DB }

const pendingCols = `id, user_id, app_id, app_name, tool, office_id, args, scopes, app_offices, rpm, token_hash, binding, status, created_at, expires_at`

func scanPending(org string, r pgx.Row) (Pending, error) {
	var p Pending
	var args, scopes, offs []byte
	if err := r.Scan(&p.ID, &p.UserID, &p.AppID, &p.AppName, &p.Tool, &p.OfficeID, &args, &scopes, &offs, &p.RPM, &p.TokenHash, &p.Binding, &p.Status, &p.CreatedAt, &p.ExpiresAt); err != nil {
		return Pending{}, err
	}
	p.Org = org
	_ = json.Unmarshal(args, &p.Args)
	_ = json.Unmarshal(scopes, &p.Scopes)
	_ = json.Unmarshal(offs, &p.AppOffices)
	return p, nil
}

func jsonOr(v any, empty string) []byte {
	b, err := json.Marshal(v)
	if err != nil || string(b) == "null" {
		return []byte(empty)
	}
	return b
}

func (s *PGPending) Create(ctx context.Context, p Pending) error {
	return s.DB.WithOrgTx(ctx, p.Org, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `DELETE FROM mcp_pending_confirmations WHERE org_id = $1 AND created_at < now() - interval '1 day'`, p.Org); err != nil {
			return err
		}
		if _, err := tx.Exec(ctx, `UPDATE mcp_pending_confirmations SET status = 'superseded' WHERE org_id = $1 AND binding = $2 AND status = 'pending'`, p.Org, p.Binding); err != nil {
			return err
		}
		_, err := tx.Exec(ctx, `INSERT INTO mcp_pending_confirmations (org_id, `+pendingCols+`, decided_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8::jsonb,$9::jsonb,$10::jsonb,$11,$12,$13,'pending',$14,$15,NULL)`,
			p.Org, p.ID, p.UserID, p.AppID, p.AppName, p.Tool, p.OfficeID, jsonOr(p.Args, "{}"), jsonOr(p.Scopes, "[]"), jsonOr(p.AppOffices, "[]"),
			p.RPM, p.TokenHash, p.Binding, p.CreatedAt, p.ExpiresAt)
		return err
	})
}

func (s *PGPending) ListMine(ctx context.Context, org, user string, now time.Time) ([]Pending, error) {
	out := []Pending{}
	err := s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+pendingCols+` FROM mcp_pending_confirmations
			WHERE org_id = $1 AND user_id = $2 AND status = 'pending' AND expires_at >= $3 ORDER BY created_at`, org, user, now)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			p, err := scanPending(org, rows)
			if err != nil {
				return err
			}
			out = append(out, p)
		}
		return rows.Err()
	})
	return out, err
}

func (s *PGPending) Get(ctx context.Context, org, id string) (Pending, bool, error) {
	var p Pending
	found := false
	err := s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		x, err := scanPending(org, tx.QueryRow(ctx, `SELECT `+pendingCols+` FROM mcp_pending_confirmations WHERE org_id = $1 AND id = $2`, org, id))
		if errors.Is(err, pgx.ErrNoRows) {
			return nil
		}
		p, found = x, err == nil
		return err
	})
	return p, found, err
}

func (s *PGPending) Decide(ctx context.Context, org, id, user, status string, now time.Time) (Pending, bool, error) {
	var p Pending
	won := false
	err := s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		// UPDATE ... RETURNING makes the single decision atomic between replicas; the person and the expiry are in the condition.
		x, err := scanPending(org, tx.QueryRow(ctx, `UPDATE mcp_pending_confirmations SET status = $4, decided_at = $5
			WHERE org_id = $1 AND id = $2 AND user_id = $3 AND status = 'pending' AND expires_at >= $5 RETURNING `+pendingCols, org, id, user, status, now))
		if errors.Is(err, pgx.ErrNoRows) {
			return nil
		}
		p, won = x, err == nil
		return err
	})
	return p, won, err
}

func (s *PGPending) SetStatus(ctx context.Context, org, id, status string) error {
	return s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `UPDATE mcp_pending_confirmations SET status = $3 WHERE org_id = $1 AND id = $2`, org, id, status)
		return err
	})
}

func (s *PGPending) Claim(ctx context.Context, org, tokenHash string, now time.Time) (bool, error) {
	ok := false
	err := s.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE mcp_pending_confirmations SET status = 'used', decided_at = $3
			WHERE org_id = $1 AND token_hash = $2 AND status = 'pending' AND expires_at >= $3`, org, tokenHash, now)
		if err != nil {
			return err
		}
		if tag.RowsAffected() > 0 {
			ok = true
			return nil
		}
		var n int
		if err := tx.QueryRow(ctx, `SELECT count(*) FROM mcp_pending_confirmations WHERE org_id = $1 AND token_hash = $2`, org, tokenHash).Scan(&n); err != nil {
			return err
		}
		ok = n == 0
		return nil
	})
	return ok, err
}
