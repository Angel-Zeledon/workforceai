// Package agentchange is "Pedir un cambio a mi agente": an employee describes what they would like different in their
// agent ("que responda más corto", "que tenga acceso a la carpeta de contratos") and the person who answers for the
// agent (else the department's leader, else the direction) gets it in "Te necesitan". They open the agent's
// configuration, change what they decide to, and mark the request done or declined with a short note the employee
// reads. The request changes nothing by itself: configuring an agent keeps its own permissions and audit.
package agentchange

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"
	"unicode/utf8"
)

var (
	ErrInvalid  = errors.New("invalid")
	ErrNotFound = errors.New("not found")
)

// Statuses of a request.
const (
	Pending  = "pending"
	Done     = "done"
	Declined = "declined"
)

// Limits: the text of the request, the note of the answer, and how many requests a person may have waiting.
const (
	MaxText    = 1000
	MaxNote    = 500
	MaxPending = 5
)

// Request is one "Pedir un cambio a mi agente".
type Request struct {
	ID         string     `json:"id"`
	Person     string     `json:"person"`
	AgentID    string     `json:"agent_id"`
	OfficeID   string     `json:"office_id"` // the agent's department when it was asked
	Text       string     `json:"text"`
	Status     string     `json:"status"`
	Note       string     `json:"note,omitempty"` // what the person who answered tells the employee
	ResolvedBy string     `json:"resolved_by,omitempty"`
	Seen       bool       `json:"seen"` // the employee read the answer
	CreatedAt  time.Time  `json:"created_at"`
	ResolvedAt *time.Time `json:"resolved_at,omitempty"`
}

// Store is the persistence (memory for tests, Postgres in production).
type Store interface {
	Create(ctx context.Context, org string, r Request) error
	Get(ctx context.Context, org, id string) (Request, error)
	// List returns the requests of a status ("" = all), oldest first; person "" = everybody's.
	List(ctx context.Context, org, status, person string) ([]Request, error)
	Update(ctx context.Context, org string, r Request) error
	// MarkSeen marks the answered requests of a person as read and returns how many it changed.
	MarkSeen(ctx context.Context, org, person string) (int, error)
}

// Service holds the rules.
type Service struct {
	Store Store
	Now   func() time.Time
	NewID func() string
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

// Ask records the request of a person about one agent.
func (s *Service) Ask(ctx context.Context, org, person, agentID, officeID, text string) (Request, error) {
	text = strings.TrimSpace(text)
	switch {
	case strings.TrimSpace(person) == "" || strings.TrimSpace(agentID) == "":
		return Request{}, fmt.Errorf("%w: the person and the agent are required", ErrInvalid)
	case text == "":
		return Request{}, fmt.Errorf("%w: say what you would like changed", ErrInvalid)
	case utf8.RuneCountInString(text) > MaxText:
		return Request{}, fmt.Errorf("%w: the request has at most %d characters", ErrInvalid, MaxText)
	}
	open, err := s.Store.List(ctx, org, Pending, person)
	if err != nil {
		return Request{}, err
	}
	if len(open) >= MaxPending {
		return Request{}, fmt.Errorf("%w: you already have %d requests waiting; wait for an answer before asking for more", ErrInvalid, MaxPending)
	}
	id := fmt.Sprintf("ac_%d", s.now().UnixNano())
	if s.NewID != nil {
		id = s.NewID()
	}
	r := Request{ID: id, Person: person, AgentID: agentID, OfficeID: officeID, Text: text, Status: Pending, CreatedAt: s.now()}
	if err := s.Store.Create(ctx, org, r); err != nil {
		return Request{}, err
	}
	return r, nil
}

// Resolve answers a pending request: done (the change was made, or something close) or declined. Declining needs the
// reason; both notes are what the employee reads.
func (s *Service) Resolve(ctx context.Context, org, id string, done bool, note, by string) (Request, error) {
	r, err := s.Store.Get(ctx, org, id)
	if err != nil {
		return Request{}, err
	}
	if r.Status != Pending {
		return Request{}, fmt.Errorf("%w: the request was already answered", ErrInvalid)
	}
	note = strings.TrimSpace(note)
	if utf8.RuneCountInString(note) > MaxNote {
		return Request{}, fmt.Errorf("%w: the note has at most %d characters", ErrInvalid, MaxNote)
	}
	if !done && note == "" {
		return Request{}, fmt.Errorf("%w: tell the person why it cannot be done", ErrInvalid)
	}
	now := s.now()
	r.Status, r.Note, r.ResolvedBy, r.ResolvedAt = Done, note, by, &now
	if !done {
		r.Status = Declined
	}
	return r, s.Store.Update(ctx, org, r)
}
