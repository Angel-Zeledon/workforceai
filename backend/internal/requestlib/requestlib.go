// Package requestlib is the "Biblioteca de pedidos": ready-to-use requests with blanks ({{cliente}}, {{mes}}) that
// leads publish for their department, direction publishes for the whole company (General) or any department, and
// each person can keep privately or propose to their lead. Who sees what is decided by the API (internal/api/
// request_library.go) with the offices model; this package keeps the data, validates it and counts the uses.
package requestlib

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"sort"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"aiworkforce/backend/internal/domain"
)

// Status of an item.
const (
	Private   = "private"   // only its author
	Proposed  = "proposed"  // the author proposed it to the lead of OfficeID; not usable by others yet
	Published = "published" // usable by the members of OfficeID (General: everybody)
	Archived  = "archived"  // kept for the lead, usable by nobody
)

const (
	MaxTitle  = 120
	MaxText   = 4000
	MaxFields = 12
)

// Item is a saved request. OfficeID is "" for a private one, the office id otherwise ("general" = the whole company).
type Item struct {
	ID        string    `json:"id"`
	Title     string    `json:"title"`
	Text      string    `json:"text"`
	OfficeID  string    `json:"office_id"`
	AgentID   string    `json:"agent_id"` // optional: the agent that does it best
	Status    string    `json:"status"`
	Author    string    `json:"author"`
	Uses      int       `json:"uses"`
	CreatedAt time.Time `json:"created_at"`
	UpdatedAt time.Time `json:"updated_at"`
}

// Input is what a person writes.
type Input struct {
	Title   string `json:"title"`
	Text    string `json:"text"`
	AgentID string `json:"agent_id"`
}

// Store keeps the items of an organization.
type Store interface {
	List(ctx context.Context, org string) ([]Item, error)
	Get(ctx context.Context, org, id string) (Item, error)
	// Put inserts or updates an item; the use counter is only moved by AddUse.
	Put(ctx context.Context, org string, it Item) error
	AddUse(ctx context.Context, org, id string) (int, error)
}

// Fields lists the blanks {{name}} of a text, in order of appearance and without repeats.
func Fields(text string) []string {
	var out []string
	seen := map[string]bool{}
	for rest := text; ; {
		i := strings.Index(rest, "{{")
		if i < 0 {
			return out
		}
		j := strings.Index(rest[i+2:], "}}")
		if j < 0 {
			return out
		}
		name := strings.TrimSpace(rest[i+2 : i+2+j])
		if name != "" && !seen[name] && !strings.ContainsAny(name, "{}\n") {
			seen[name] = true
			out = append(out, name)
		}
		rest = rest[i+2+j+2:]
	}
}

// Clean validates and trims an input.
func Clean(in Input) (Input, error) {
	in.Title, in.Text, in.AgentID = strings.TrimSpace(in.Title), strings.TrimSpace(in.Text), strings.TrimSpace(in.AgentID)
	switch {
	case in.Title == "":
		return in, fmt.Errorf("%w: the request needs a title", domain.ErrInvalid)
	case utf8.RuneCountInString(in.Title) > MaxTitle:
		return in, fmt.Errorf("%w: the title is too long", domain.ErrInvalid)
	case in.Text == "":
		return in, fmt.Errorf("%w: the request needs a text", domain.ErrInvalid)
	case utf8.RuneCountInString(in.Text) > MaxText:
		return in, fmt.Errorf("%w: the text is too long", domain.ErrInvalid)
	case len(Fields(in.Text)) > MaxFields:
		return in, fmt.Errorf("%w: too many blanks", domain.ErrInvalid)
	case utf8.RuneCountInString(in.AgentID) > 80:
		return in, fmt.Errorf("%w: invalid agent", domain.ErrInvalid)
	}
	return in, nil
}

// NewItem builds a new item (the caller sets Status and OfficeID).
func NewItem(author string, in Input, now time.Time) Item {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return Item{ID: "rl_" + hex.EncodeToString(b), Title: in.Title, Text: in.Text, AgentID: in.AgentID, Author: author, CreatedAt: now, UpdatedAt: now}
}

// MemStore is the in-memory store.
type MemStore struct {
	mu    sync.Mutex
	items map[string]map[string]Item
}

func NewMemStore() *MemStore { return &MemStore{items: map[string]map[string]Item{}} }

func (m *MemStore) List(_ context.Context, org string) ([]Item, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := make([]Item, 0, len(m.items[org]))
	for _, it := range m.items[org] {
		out = append(out, it)
	}
	sort.Slice(out, func(i, j int) bool {
		if !out[i].CreatedAt.Equal(out[j].CreatedAt) {
			return out[i].CreatedAt.Before(out[j].CreatedAt)
		}
		return out[i].ID < out[j].ID
	})
	return out, nil
}

func (m *MemStore) Get(_ context.Context, org, id string) (Item, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	it, ok := m.items[org][id]
	if !ok {
		return Item{}, domain.ErrNotFound
	}
	return it, nil
}

func (m *MemStore) Put(_ context.Context, org string, it Item) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.items[org] == nil {
		m.items[org] = map[string]Item{}
	}
	if old, ok := m.items[org][it.ID]; ok {
		it.Uses = old.Uses
	}
	m.items[org][it.ID] = it
	return nil
}

func (m *MemStore) AddUse(_ context.Context, org, id string) (int, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	it, ok := m.items[org][id]
	if !ok {
		return 0, domain.ErrNotFound
	}
	it.Uses++
	m.items[org][id] = it
	return it.Uses, nil
}
