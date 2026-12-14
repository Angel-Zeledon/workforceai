// Package bizrec is the common ground of the working records of Marketing/Comunicación and Dirección/PMO
// (docs/auditoria-negocio/departamentos/marketing-y-direccion.md): approved claims, brand voice, editorial calendar,
// agreements, key results, status reports, board packs, the AI-content register, budget captures.
//
// One Record carries the typed content in Data and, apart from it, what decides who sees it:
//   - OfficeID: the department the record belongs to ("" = the whole company). Inside a department the records are
//     read by its members and by the leaders of the branch above it; another department does not read them, does not
//     use them (a claim library is never applied to another office's content) and does not find them in a search.
//   - Audience: a SEALED record (board pack). Only the people named read it. Nobody else, administrators included.
//   - Embargo: a press embargo. While it lasts only the members of the department read the piece; it is not indexed,
//     not recalled by the agents of other offices and not listed to anybody else.
//
// The rules live here once (Guard), so every feature that stores a Record gets them and a test can break them in one place.
package bizrec

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"sync"
	"time"

	"github.com/google/uuid"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

// Kinds of record.
const (
	KindClaim        = "claim"
	KindVoice        = "voice"
	KindEditorial    = "editorial"
	KindAgreement    = "agreement"
	KindObjective    = "objective"
	KindKeyResult    = "key_result"
	KindCheckin      = "checkin"
	KindStatusReport = "status_report"
	KindBoardPack    = "board_pack"
	KindAIContent    = "ai_content"
	KindBudgetSheet  = "budget_sheet"
	KindSettings     = "settings"
)

// Record is one working record.
type Record struct {
	ID           string          `json:"id"`
	Kind         string          `json:"kind"`
	OfficeID     string          `json:"office_id,omitempty"`
	ParentID     string          `json:"parent_id,omitempty"`
	Status       string          `json:"status,omitempty"`
	Audience     []string        `json:"audience,omitempty"`
	Embargo      bool            `json:"embargo,omitempty"`
	EmbargoUntil *time.Time      `json:"embargo_until,omitempty"`
	Data         json.RawMessage `json:"data"`
	CreatedBy    string          `json:"created_by"`
	CreatedAt    time.Time       `json:"created_at"`
	UpdatedAt    time.Time       `json:"updated_at"`
}

// Sealed reports whether the record is readable only by the people named in Audience.
func (r Record) Sealed() bool { return len(r.Audience) > 0 }

// Embargoed reports whether a press embargo is in force at the given time.
func (r Record) Embargoed(now time.Time) bool {
	return r.Embargo && (r.EmbargoUntil == nil || now.Before(*r.EmbargoUntil))
}

// Decode reads the typed content of the record.
func (r Record) Decode(dst any) error {
	if len(r.Data) == 0 {
		return nil
	}
	return json.Unmarshal(r.Data, dst)
}

// Encode sets the typed content of the record.
func (r *Record) Encode(v any) error {
	b, err := json.Marshal(v)
	if err != nil {
		return err
	}
	r.Data = b
	return nil
}

// NewID returns a fresh record id.
func NewID() string { return uuid.NewString() }

// Store persists the records of every organization; every call is scoped by org.
type Store interface {
	// Put creates or replaces the record (the id is the key).
	Put(ctx context.Context, org string, r Record) error
	Get(ctx context.Context, org, id string) (Record, error)
	// List returns the records of a kind, newest first. The caller filters by visibility (Guard).
	List(ctx context.Context, org, kind string) ([]Record, error)
}

// RowLocker is implemented by a store that can hold a lock on one record while fn runs, across server instances (Postgres:
// SELECT ... FOR UPDATE). The purchase ceilings use it; a store without it falls back to an in-process mutex.
type RowLocker interface {
	WithRowLock(ctx context.Context, org, id string, fn func(ctx context.Context) error) error
}

// MemStore keeps the records in memory (no DATABASE_URL, tests).
type MemStore struct {
	mu sync.RWMutex
	m  map[string]map[string]Record
}

func NewMemStore() *MemStore { return &MemStore{m: map[string]map[string]Record{}} }

var _ Store = (*MemStore)(nil)

func clone(r Record) Record {
	r.Audience = append([]string(nil), r.Audience...)
	r.Data = append(json.RawMessage(nil), r.Data...)
	return r
}

func (s *MemStore) Put(_ context.Context, org string, r Record) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.m[org] == nil {
		s.m[org] = map[string]Record{}
	}
	s.m[org][r.ID] = clone(r)
	return nil
}

func (s *MemStore) Get(_ context.Context, org, id string) (Record, error) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	r, ok := s.m[org][id]
	if !ok {
		return Record{}, fmt.Errorf("%w: record", domain.ErrNotFound)
	}
	return clone(r), nil
}

func (s *MemStore) List(_ context.Context, org, kind string) ([]Record, error) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	out := []Record{}
	for _, r := range s.m[org] {
		if kind == "" || r.Kind == kind {
			out = append(out, clone(r))
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if !out[i].CreatedAt.Equal(out[j].CreatedAt) {
			return out[i].CreatedAt.After(out[j].CreatedAt)
		}
		return out[i].ID > out[j].ID
	})
	return out, nil
}

// Actor is the person asking. Admin: the role has org:manage. Open: the open demo without accounts.
type Actor struct {
	ID    string
	Admin bool
	Open  bool
}

// ErrSealed is returned when a person tries to write a record they may not read.
var ErrSealed = errors.New("sealed")

// Guard decides who reads and who writes. Offices returns the departments model; nil = no departments (the open
// demo): every office record is the company's.
type Guard struct {
	Offices func(ctx context.Context, org string) (*offices.Model, error)
	Now     func() time.Time
}

func (g Guard) now() time.Time {
	if g.Now != nil {
		return g.Now()
	}
	return time.Now()
}

// View is what the guard knows of the departments for one call.
type View struct {
	m      *offices.Model
	failed bool
	g      Guard
}

// View loads the departments once for a series of checks.
func (g Guard) View(ctx context.Context, org string) View {
	v := View{g: g}
	if g.Offices == nil {
		return v
	}
	m, err := g.Offices(ctx, org)
	if err != nil || m == nil {
		v.failed = true
		return v
	}
	v.m = m
	return v
}

// Model returns the departments model (nil when there are none or they could not be read).
func (v View) Model() *offices.Model { return v.m }

// Member: the actor belongs to the office or leads the branch it hangs from. A company record ("") is everybody's.
func (v View) Member(a Actor, office string) bool {
	if office == "" {
		return true
	}
	if v.failed {
		return false
	}
	if v.m == nil {
		return true // no departments: nothing to separate
	}
	if _, ok := v.m.Office(office); !ok {
		return a.Admin // the department was closed: only administrators still find its records
	}
	return v.m.IsMember(a.ID, office) || v.m.IsLead(a.ID, office)
}

// Lead: the actor leads the office (or the branch above it). A company record: the administrators.
func (v View) Lead(a Actor, office string) bool {
	if office == "" {
		return a.Admin || a.Open
	}
	if v.failed {
		return false
	}
	if v.m == nil {
		return true
	}
	if _, ok := v.m.Office(office); !ok {
		return a.Admin
	}
	return v.m.IsLead(a.ID, office)
}

// CanRead is the single rule of visibility of a record.
func (v View) CanRead(a Actor, r Record) bool {
	if r.Sealed() { // a sealed record is read by the people named, nobody else (no administrator bypass)
		for _, p := range r.Audience {
			if p == a.ID && a.ID != "" {
				return true
			}
		}
		return false
	}
	if r.Embargoed(v.g.now()) {
		// the department only; an embargoed company-wide record is the author's
		if r.OfficeID == "" {
			return a.ID != "" && a.ID == r.CreatedBy
		}
		return v.Member(a, r.OfficeID)
	}
	return v.Member(a, r.OfficeID)
}

// Applies reports whether a record of office `owner` may be used on content of office `on`: a company-wide record
// everywhere, a department's own records in that department and in the ones below it, nowhere else.
func (v View) Applies(owner, on string) bool {
	if owner == "" || owner == on {
		return true
	}
	if v.m == nil {
		return !v.failed
	}
	return v.m.IsAncestor(owner, on)
}

// Visible filters records by CanRead.
func (v View) Visible(a Actor, rs []Record) []Record {
	out := make([]Record, 0, len(rs))
	for _, r := range rs {
		if v.CanRead(a, r) {
			out = append(out, r)
		}
	}
	return out
}

// Invalid, Forbidden and NotFound build the errors of the domain.
func Invalid(msg string) error   { return fmt.Errorf("%w: %s", domain.ErrInvalid, msg) }
func Forbidden(msg string) error { return fmt.Errorf("%w: %s", domain.ErrForbidden, msg) }
func NotFound(what string) error { return fmt.Errorf("%w: %s", domain.ErrNotFound, what) }
