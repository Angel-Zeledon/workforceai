// Package reconreview keeps a reconciliation run (internal/recon) between visits so that a PERSON confirms or rejects
// its suggested matches, in batch, with the decision audited and the workbook exported again with the decisions in it.
// The engine never decides a suggestion by itself; this package is where a person does. A review belongs to ONE
// department (an office of the tree): who may enter it is decided by the API with the offices model.
package reconreview

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/recon"
)

// Limits.
const (
	MaxItemsPerSide = 20_000 // a bigger run is delivered as a file, not kept for review
	MaxBatch        = 500    // decisions in one call
	MaxTitleRunes   = 120
)

// Errors.
var (
	ErrNotFound = errors.New("reconreview: not found")
	ErrConflict = errors.New("reconreview: changed by someone else")
	ErrInvalid  = errors.New("reconreview: invalid")
)

func invalid(f string, a ...any) error { return fmt.Errorf("%w: %s", ErrInvalid, fmt.Sprintf(f, a...)) }

// Decision is what a person decided on one suggestion.
type Decision struct {
	Pair   string    `json:"pair"`
	Action string    `json:"action"` // confirm | reject
	By     string    `json:"by"`
	At     time.Time `json:"at"`
}

// Review is a stored run.
type Review struct {
	ID        string       `json:"id"`
	OfficeID  string       `json:"office_id"`
	Title     string       `json:"title"`
	CreatedBy string       `json:"created_by"`
	CreatedAt time.Time    `json:"created_at"`
	UpdatedAt time.Time    `json:"updated_at"`
	Version   int          `json:"version"`
	Result    recon.Result `json:"result"`
	Decisions []Decision   `json:"decisions"`
}

// Summary is the line of a list.
type Summary struct {
	ID        string    `json:"id"`
	OfficeID  string    `json:"office_id"`
	Title     string    `json:"title"`
	CreatedBy string    `json:"created_by"`
	CreatedAt time.Time `json:"created_at"`
	Pending   int       `json:"pending"`
	Matched   int       `json:"matched"`
	Unmatched int       `json:"unmatched"`
}

// Summarize builds the list line of a review.
func Summarize(r Review) Summary {
	return Summary{ID: r.ID, OfficeID: r.OfficeID, Title: r.Title, CreatedBy: r.CreatedBy, CreatedAt: r.CreatedAt,
		Pending: len(r.Result.Suggested), Matched: len(r.Result.Matched), Unmatched: len(r.Result.UnmatchedA) + len(r.Result.UnmatchedB)}
}

// Store persists reviews (Postgres in production, MemStore in tests).
type Store interface {
	Create(ctx context.Context, org string, r Review) error
	Get(ctx context.Context, org, id string) (Review, error)
	// Save replaces the review when its stored version is r.Version-1 (r.Version is the new one); else ErrConflict.
	Save(ctx context.Context, org string, r Review) error
	List(ctx context.Context, org, office string, limit int) ([]Review, error)
}

// Service is the use of the store.
type Service struct {
	Store Store
	Now   func() time.Time
	// Audit records a decision (action, details); optional.
	Audit func(ctx context.Context, org, by, action, id string, details map[string]any)
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

// Create stores a run for review.
func (s *Service) Create(ctx context.Context, org, office, by, title string, res recon.Result) (Review, error) {
	if strings.TrimSpace(by) == "" || strings.TrimSpace(office) == "" {
		return Review{}, invalid("falta la persona o el departamento")
	}
	if len(res.A) > MaxItemsPerSide || len(res.B) > MaxItemsPerSide {
		return Review{}, invalid("la conciliación tiene más de %d movimientos por lado: se entrega como archivo, no se guarda para revisar", MaxItemsPerSide)
	}
	title = strings.TrimSpace(title)
	if r := []rune(title); len(r) > MaxTitleRunes {
		title = string(r[:MaxTitleRunes])
	}
	if title == "" {
		title = "Conciliación " + s.now().Format("2006-01-02")
	}
	var rb [8]byte
	if _, err := rand.Read(rb[:]); err != nil {
		return Review{}, err
	}
	rv := Review{ID: "rcv_" + hex.EncodeToString(rb[:]), OfficeID: office, Title: title, CreatedBy: by, CreatedAt: s.now(), UpdatedAt: s.now(), Version: 1, Result: res, Decisions: []Decision{}}
	if err := s.Store.Create(ctx, org, rv); err != nil {
		return Review{}, err
	}
	s.audit(ctx, org, by, "recon_review.created", rv.ID, map[string]any{"office": office, "pending": len(res.Suggested), "matched": len(res.Matched)})
	return rv, nil
}

func (s *Service) audit(ctx context.Context, org, by, action, id string, d map[string]any) {
	if s.Audit != nil {
		s.Audit(ctx, org, by, action, id, d)
	}
}

// Get reads a review (its lookups rebuilt).
func (s *Service) Get(ctx context.Context, org, id string) (Review, error) {
	r, err := s.Store.Get(ctx, org, id)
	if err != nil {
		return Review{}, err
	}
	r.Result.Rebuild()
	return r, nil
}

// Outcome of a batch.
type Outcome struct {
	Confirmed int      `json:"confirmed"`
	Rejected  int      `json:"rejected"`
	Skipped   []string `json:"skipped,omitempty"` // pairs that were no longer pending suggestions (decided by someone else)
}

// Decide applies a batch: every listed pair is confirmed or rejected by the person. A pair that is not a pending
// suggestion any more is skipped and reported, never an error for the others. The whole batch is audited once.
func (s *Service) Decide(ctx context.Context, org, id, by string, confirm, reject []string) (Review, Outcome, error) {
	if strings.TrimSpace(by) == "" {
		return Review{}, Outcome{}, invalid("una persona debe confirmar las sugerencias")
	}
	if len(confirm)+len(reject) == 0 {
		return Review{}, Outcome{}, invalid("no hay nada que decidir")
	}
	if len(confirm)+len(reject) > MaxBatch {
		return Review{}, Outcome{}, invalid("como máximo %d decisiones por vez", MaxBatch)
	}
	seen := map[string]bool{}
	for _, p := range append(append([]string{}, confirm...), reject...) {
		if seen[p] {
			return Review{}, Outcome{}, invalid("la pareja %s aparece dos veces", p)
		}
		seen[p] = true
	}
	for attempt := 0; attempt < 3; attempt++ {
		rv, err := s.Get(ctx, org, id)
		if err != nil {
			return Review{}, Outcome{}, err
		}
		var out Outcome
		now := s.now()
		apply := func(ids []string, action string, do func(string, string) error) {
			for _, p := range ids {
				if err := do(p, by); err != nil {
					out.Skipped = append(out.Skipped, p)
					continue
				}
				rv.Decisions = append(rv.Decisions, Decision{Pair: p, Action: action, By: by, At: now})
				if action == "confirm" {
					out.Confirmed++
				} else {
					out.Rejected++
				}
			}
		}
		apply(confirm, "confirm", rv.Result.Confirm)
		apply(reject, "reject", rv.Result.Reject)
		if out.Confirmed+out.Rejected == 0 {
			return rv, out, nil
		}
		rv.Version++
		rv.UpdatedAt = now
		if err := s.Store.Save(ctx, org, rv); err != nil {
			if errors.Is(err, ErrConflict) {
				continue
			}
			return Review{}, Outcome{}, err
		}
		ids := func(l []string) []string {
			if len(l) > 50 {
				return l[:50]
			}
			return l
		}
		s.audit(ctx, org, by, "recon_review.decided", id, map[string]any{"confirmed": out.Confirmed, "rejected": out.Rejected, "confirm_pairs": ids(confirm), "reject_pairs": ids(reject), "skipped": len(out.Skipped), "pending_left": len(rv.Result.Suggested)})
		return rv, out, nil
	}
	return Review{}, Outcome{}, ErrConflict
}

// List returns the reviews of a department, newest first.
func (s *Service) List(ctx context.Context, org, office string, limit int) ([]Summary, error) {
	if limit <= 0 || limit > 100 {
		limit = 50
	}
	rs, err := s.Store.List(ctx, org, office, limit)
	if err != nil {
		return nil, err
	}
	out := make([]Summary, 0, len(rs))
	for _, r := range rs {
		out = append(out, Summarize(r))
	}
	return out, nil
}

// ---- memory store ----

// MemStore keeps reviews in memory (tests and the demo).
type MemStore struct {
	mu sync.Mutex
	m  map[string]map[string][]byte // org -> id -> json
}

// NewMemStore returns an empty MemStore.
func NewMemStore() *MemStore { return &MemStore{m: map[string]map[string][]byte{}} }

func (s *MemStore) Create(_ context.Context, org string, r Review) error {
	b, err := json.Marshal(r)
	if err != nil {
		return err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.m[org] == nil {
		s.m[org] = map[string][]byte{}
	}
	s.m[org][r.ID] = b
	return nil
}

func (s *MemStore) Get(_ context.Context, org, id string) (Review, error) {
	s.mu.Lock()
	b, ok := s.m[org][id]
	s.mu.Unlock()
	if !ok {
		return Review{}, ErrNotFound
	}
	var r Review
	return r, json.Unmarshal(b, &r)
}

func (s *MemStore) Save(_ context.Context, org string, r Review) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	b, ok := s.m[org][r.ID]
	if !ok {
		return ErrNotFound
	}
	var cur Review
	if err := json.Unmarshal(b, &cur); err != nil {
		return err
	}
	if cur.Version != r.Version-1 {
		return ErrConflict
	}
	nb, err := json.Marshal(r)
	if err != nil {
		return err
	}
	s.m[org][r.ID] = nb
	return nil
}

func (s *MemStore) List(_ context.Context, org, office string, limit int) ([]Review, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	var out []Review
	for _, b := range s.m[org] {
		var r Review
		if json.Unmarshal(b, &r) == nil && (office == "" || r.OfficeID == office) {
			out = append(out, r)
		}
	}
	for i := 1; i < len(out); i++ { // newest first (insertion sort: lists are short)
		for j := i; j > 0 && out[j].CreatedAt.After(out[j-1].CreatedAt); j-- {
			out[j], out[j-1] = out[j-1], out[j]
		}
	}
	if len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}
