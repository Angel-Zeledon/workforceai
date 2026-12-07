// Package feedback is the thumb of usefulness on every answer of an agent (the "was this useful?" of Glean, ChatGPT
// and Copilot): one vote per person and message (changeable, removable), with an optional reason when it goes down.
// It keeps no copy of an answer. A down vote with a reason also keeps the clipped question it answered, only so the
// lead of the office can turn it into a case of the employee test ("Prueba de empleado"); the lead reads it when
// converting, never in a listing. Aggregates are counts per agent and per office over the last 30 days.
package feedback

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

const (
	Up   = "up"
	Down = "down"

	ReasonIncorrect    = "incorrect"
	ReasonIncomplete   = "incomplete"
	ReasonInstructions = "instructions"
	ReasonOther        = "other"

	WindowDays   = 30
	MaxComment   = 300
	MaxPrompt    = 800
	maxVotesRead = 20000
)

var reasons = map[string]bool{ReasonIncorrect: true, ReasonIncomplete: true, ReasonInstructions: true, ReasonOther: true}

// Vote is one person's vote on one message.
type Vote struct {
	ID             string    `json:"id"`
	MessageID      string    `json:"message_id"`
	ConversationID string    `json:"conversation_id"`
	AgentID        string    `json:"agent_id"`
	OfficeID       string    `json:"office_id"`
	UserID         string    `json:"-"`
	Value          string    `json:"value"`
	Reason         string    `json:"reason,omitempty"`
	Comment        string    `json:"comment,omitempty"`
	Prompt         string    `json:"-"` // the question answered; only for a down vote with a reason; never listed
	CaseID         string    `json:"case_id,omitempty"`
	CreatedAt      time.Time `json:"created_at"`
	UpdatedAt      time.Time `json:"updated_at"`
}

// Input is what the person sends.
type Input struct {
	Value   string `json:"value"`
	Reason  string `json:"reason"`
	Comment string `json:"comment"`
}

// Store keeps the votes (one per org, user and message).
type Store interface {
	// Put inserts or replaces the vote of (user, message); the id of an existing vote is kept.
	Put(ctx context.Context, org string, v Vote) (Vote, error)
	Delete(ctx context.Context, org, user, messageID string) error
	Mine(ctx context.Context, org, user, conversationID string) ([]Vote, error)
	Get(ctx context.Context, org, id string) (Vote, error)
	SetCase(ctx context.Context, org, id, caseID string) error
	// Since lists the votes updated since a moment (newest first, bounded).
	Since(ctx context.Context, org string, since time.Time) ([]Vote, error)
}

// Clean validates what the person sent. A reason and a comment only go with a down vote.
func Clean(in Input) (Input, error) {
	in.Value = strings.TrimSpace(in.Value)
	in.Reason = strings.TrimSpace(in.Reason)
	in.Comment = clip(strings.Join(strings.Fields(in.Comment), " "), MaxComment)
	if in.Value != Up && in.Value != Down {
		return in, domain.ErrInvalid
	}
	if in.Value == Up {
		in.Reason, in.Comment = "", ""
	}
	if in.Reason != "" && !reasons[in.Reason] {
		return in, domain.ErrInvalid
	}
	return in, nil
}

func clip(s string, n int) string {
	if r := []rune(s); len(r) > n {
		return string(r[:n])
	}
	return s
}

// Clip is the question kept with a down vote.
func Clip(s string) string { return clip(strings.TrimSpace(s), MaxPrompt) }

// NewID builds a vote id.
func NewID() string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return "fb_" + hex.EncodeToString(b)
}

// ReasonCount is how many down votes gave a reason.
type ReasonCount struct {
	Reason string `json:"reason"`
	Count  int    `json:"count"`
}

// Utility is the aggregate of a group of votes.
type Utility struct {
	Votes int `json:"votes"`
	Up    int `json:"up"`
	Down  int `json:"down"`
	// UsefulPct is the share of positive votes (nil without votes: there is nothing to say).
	UsefulPct *int          `json:"useful_pct"`
	Reasons   []ReasonCount `json:"reasons"`
}

// Aggregate counts votes (the reasons, most common first).
func Aggregate(votes []Vote) Utility {
	u := Utility{Reasons: []ReasonCount{}}
	by := map[string]int{}
	for _, v := range votes {
		u.Votes++
		if v.Value == Up {
			u.Up++
			continue
		}
		u.Down++
		if v.Reason != "" {
			by[v.Reason]++
		}
	}
	if u.Votes > 0 {
		p := (u.Up*100 + u.Votes/2) / u.Votes
		u.UsefulPct = &p
	}
	for r, n := range by {
		u.Reasons = append(u.Reasons, ReasonCount{r, n})
	}
	sort.Slice(u.Reasons, func(i, j int) bool {
		if u.Reasons[i].Count != u.Reasons[j].Count {
			return u.Reasons[i].Count > u.Reasons[j].Count
		}
		return u.Reasons[i].Reason < u.Reasons[j].Reason
	})
	return u
}

// MemStore is the in-memory Store (tests, and installations without Postgres).
type MemStore struct {
	mu    sync.Mutex
	votes map[string]Vote // org/id
}

// NewMemStore builds an empty store.
func NewMemStore() *MemStore { return &MemStore{votes: map[string]Vote{}} }

var _ Store = (*MemStore)(nil)

func (m *MemStore) Put(_ context.Context, org string, v Vote) (Vote, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for k, o := range m.votes {
		if strings.HasPrefix(k, org+"/") && o.UserID == v.UserID && o.MessageID == v.MessageID {
			v.ID, v.CreatedAt, v.CaseID = o.ID, o.CreatedAt, ""
			if o.Value == Down && v.Value == Down && o.Reason == v.Reason {
				v.CaseID = o.CaseID
			}
			delete(m.votes, k)
			break
		}
	}
	m.votes[org+"/"+v.ID] = v
	return v, nil
}

func (m *MemStore) Delete(_ context.Context, org, user, messageID string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for k, o := range m.votes {
		if strings.HasPrefix(k, org+"/") && o.UserID == user && o.MessageID == messageID {
			delete(m.votes, k)
		}
	}
	return nil
}

func (m *MemStore) Mine(_ context.Context, org, user, conv string) ([]Vote, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Vote{}
	for k, o := range m.votes {
		if strings.HasPrefix(k, org+"/") && o.UserID == user && o.ConversationID == conv {
			out = append(out, o)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ID < out[j].ID })
	return out, nil
}

func (m *MemStore) Get(_ context.Context, org, id string) (Vote, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	v, ok := m.votes[org+"/"+id]
	if !ok {
		return Vote{}, domain.ErrNotFound
	}
	return v, nil
}

func (m *MemStore) SetCase(_ context.Context, org, id, caseID string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	v, ok := m.votes[org+"/"+id]
	if !ok {
		return domain.ErrNotFound
	}
	v.CaseID = caseID
	m.votes[org+"/"+id] = v
	return nil
}

func (m *MemStore) Since(_ context.Context, org string, since time.Time) ([]Vote, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Vote{}
	for k, o := range m.votes {
		if strings.HasPrefix(k, org+"/") && !o.UpdatedAt.Before(since) {
			out = append(out, o)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].UpdatedAt.After(out[j].UpdatedAt) })
	if len(out) > maxVotesRead {
		out = out[:maxVotesRead]
	}
	return out, nil
}
