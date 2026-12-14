// Package mytasks are the scheduled tasks of a PERSON: «cada lunes a las 9 mándame el resumen de ventas de la semana».
//
// The assistant proposes a card (what, when, where the result lands, which agent) and the person confirms. The task is
// owned by the person, not by a department: it runs with THEIR permissions (the request is submitted as them, so their
// quota, their department's rules and the budgets above it apply exactly as if they had typed it), and it stops by
// itself when they leave the department or the company (it is paused with the reason "owner_left", never run on as
// somebody who is gone). Underneath it is a schedule of internal/triggers: the same cron and time zone reading, the same
// claim of each occurrence (it fires once even with several servers), the same rate limit, kill switch, budget check and
// run log; the task only adds the person as owner, sharing and the lifecycle.
//
// Who sees what: the owner sees and edits it; people it was shared with see it (and when it ran) but cannot change it;
// the leader of the department (and direction) sees every task of the department and can pause or delete one, never
// rewrite what it asks for.
package mytasks

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"sort"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/triggers"
)

// Limits.
const (
	MaxTitle         = 120
	MaxInstruction   = 2000
	MaxPerPerson     = 25
	MaxShared        = 20
	MaxPerHour       = 4 // a task is never a flood: the trigger rate limit of one task
	DestinationChat  = "chat"
	DestinationFiles = "folder"
)

// PausedReason values.
const (
	PausedByOwner   = "owner"
	PausedByLeader  = "leader"
	PausedOwnerGone = "owner_left"
	PausedFailing   = "failing"
)

// Destination is where the result lands: the chat of the person (always listed in «Lo que espera de ti»/notifications), or
// a folder of the person that they can write to.
type Destination struct {
	Kind   string `json:"kind"`
	Folder string `json:"folder,omitempty"`
}

// Task is one scheduled task.
type Task struct {
	ID           string      `json:"id"`
	OfficeID     string      `json:"office_id"`
	Owner        string      `json:"owner"`
	Title        string      `json:"title"`
	Instruction  string      `json:"instruction"`
	AgentID      string      `json:"agent_id"`
	Cron         string      `json:"cron"`
	Timezone     string      `json:"timezone"`
	Destination  Destination `json:"destination"`
	Enabled      bool        `json:"enabled"`
	PausedReason string      `json:"paused_reason,omitempty"`
	SharedWith   []string    `json:"shared_with"`
	CreatedAt    time.Time   `json:"created_at"`
	UpdatedAt    time.Time   `json:"updated_at"`
	LastRunAt    *time.Time  `json:"last_run_at,omitempty"`
	// NextAt is computed for the screen, never stored.
	NextAt *time.Time `json:"next_at,omitempty"`
}

// Input is what the person confirms on the card.
type Input struct {
	Title       string       `json:"title"`
	Instruction string       `json:"instruction"`
	AgentID     string       `json:"agent_id"`
	Cron        string       `json:"cron"`
	Timezone    string       `json:"timezone"`
	OfficeID    string       `json:"office_id"`
	Destination *Destination `json:"destination"`
	Enabled     *bool        `json:"enabled"`
}

// Store keeps the tasks (memory, or Postgres: migration 1420).
type Store interface {
	Put(ctx context.Context, org string, t Task) error
	Get(ctx context.Context, org, id string) (Task, error)
	List(ctx context.Context, org string) ([]Task, error)
	Delete(ctx context.Context, org, id string) error
	// Touch records that the task started work (nothing else is written: an edit made in between survives).
	Touch(ctx context.Context, org, id string, at time.Time) error
}

// Firer is the triggers service: one occurrence of the schedule becomes one run (or a recorded refusal).
type Firer interface {
	Fire(ctx context.Context, org string, t triggers.Trigger, ev triggers.Event) triggers.Outcome
}

// People answers who still belongs where.
type People interface {
	// Active says whether the person still belongs to the department (and to the company).
	Active(ctx context.Context, org, user, office string) bool
}

// Agents checks that an agent works for the department.
type Agents interface {
	AgentWorksFor(ctx context.Context, org, agentID, office string) (bool, error)
}

// Config wires the service.
type Config struct {
	Store  Store
	Firer  Firer
	People People
	Agents Agents
	// FolderWritable says whether the person may write to the folder (nil = no folder destination is accepted).
	FolderWritable func(ctx context.Context, org, user, path string) bool
	Audit          func(ctx context.Context, org, actor, action, id string, details map[string]any)
	Now            func() time.Time
}

// Service is the personal tasks.
type Service struct{ cfg Config }

// New builds the service.
func New(cfg Config) *Service {
	if cfg.Now == nil {
		cfg.Now = time.Now
	}
	return &Service{cfg: cfg}
}

func (s *Service) now() time.Time { return s.cfg.Now().UTC() }

func (s *Service) audit(ctx context.Context, org, actor, action, id string, d map[string]any) {
	if s.cfg.Audit != nil {
		s.cfg.Audit(ctx, org, actor, action, id, d)
	}
}

func invalid(format string, a ...any) error {
	return fmt.Errorf("%w: %s", domain.ErrInvalid, fmt.Sprintf(format, a...))
}

func clean(v string, max int, what string) (string, error) {
	v = strings.TrimSpace(v)
	if v == "" {
		return "", invalid("%s is required", what)
	}
	if utf8.RuneCountInString(v) > max {
		return "", invalid("%s is too long", what)
	}
	return v, nil
}

func randID() string {
	b := make([]byte, 10)
	_, _ = rand.Read(b)
	return "mt_" + hex.EncodeToString(b)
}

func (s *Service) validate(ctx context.Context, org, owner string, t *Task, in Input) error {
	var err error
	if t.Title, err = clean(in.Title, MaxTitle, "title"); err != nil {
		return err
	}
	if t.Instruction, err = clean(in.Instruction, MaxInstruction, "instruction"); err != nil {
		return err
	}
	t.AgentID = strings.TrimSpace(in.AgentID)
	if t.AgentID != "" && s.cfg.Agents != nil {
		if ok, err := s.cfg.Agents.AgentWorksFor(ctx, org, t.AgentID, t.OfficeID); err != nil || !ok {
			return invalid("that agent does not work for your department")
		}
	}
	c, err := triggers.ParseCron(in.Cron)
	if err != nil {
		return invalid("the schedule is not valid: %v", err)
	}
	if _, err := triggers.LoadZone(in.Timezone); err != nil {
		return invalid("the time zone is not valid")
	}
	t.Cron, t.Timezone = c.String(), strings.TrimSpace(in.Timezone)
	if in.Destination != nil {
		d := *in.Destination
		switch d.Kind {
		case DestinationChat, "":
			t.Destination = Destination{Kind: DestinationChat}
		case DestinationFiles:
			p, err := triggers.CleanFolder(d.Folder)
			if err != nil {
				return invalid("the folder is not valid")
			}
			if s.cfg.FolderWritable == nil || !s.cfg.FolderWritable(ctx, org, owner, p) {
				return invalid("you cannot save files in that folder")
			}
			t.Destination = Destination{Kind: DestinationFiles, Folder: p}
		default:
			return invalid("unknown destination")
		}
	} else if t.Destination.Kind == "" {
		t.Destination = Destination{Kind: DestinationChat}
	}
	return nil
}

// Create saves a task the person confirmed. The person must belong to the department.
func (s *Service) Create(ctx context.Context, org, owner string, in Input) (Task, error) {
	if owner == "" {
		return Task{}, invalid("a task belongs to a person")
	}
	office := strings.TrimSpace(in.OfficeID)
	if office == "" {
		return Task{}, invalid("choose the department the task works for")
	}
	if s.cfg.People != nil && !s.cfg.People.Active(ctx, org, owner, office) {
		return Task{}, fmt.Errorf("%w: you do not belong to that department", domain.ErrForbidden)
	}
	all, err := s.cfg.Store.List(ctx, org)
	if err != nil {
		return Task{}, err
	}
	n := 0
	for _, x := range all {
		if x.Owner == owner {
			n++
		}
	}
	if n >= MaxPerPerson {
		return Task{}, invalid("you can have at most %d scheduled tasks", MaxPerPerson)
	}
	t := Task{ID: randID(), OfficeID: office, Owner: owner, Enabled: in.Enabled == nil || *in.Enabled, SharedWith: []string{},
		CreatedAt: s.now(), UpdatedAt: s.now()}
	if err := s.validate(ctx, org, owner, &t, in); err != nil {
		return Task{}, err
	}
	if err := s.cfg.Store.Put(ctx, org, t); err != nil {
		return Task{}, err
	}
	s.audit(ctx, org, owner, "mytask.created", t.ID, map[string]any{"office_id": office, "cron": t.Cron, "timezone": t.Timezone, "agent_id": t.AgentID, "destination": t.Destination.Kind})
	return s.view(t), nil
}

func (s *Service) view(t Task) Task {
	if t.SharedWith == nil {
		t.SharedWith = []string{}
	}
	if t.Enabled {
		if c, err := triggers.ParseCron(t.Cron); err == nil {
			if loc, err := triggers.LoadZone(t.Timezone); err == nil {
				if o, ok := c.Next(loc, s.now()); ok {
					at := o.At
					t.NextAt = &at
				}
			}
		}
	}
	return t
}

// Get reads one task.
func (s *Service) Get(ctx context.Context, org, id string) (Task, error) {
	t, err := s.cfg.Store.Get(ctx, org, id)
	if err != nil {
		return Task{}, err
	}
	return s.view(t), nil
}

// Update edits what the OWNER confirmed; nobody else rewrites a task. A task paused because the owner left stays
// paused: it is not the owner's any more.
func (s *Service) Update(ctx context.Context, org, actor, id string, in Input) (Task, error) {
	t, err := s.cfg.Store.Get(ctx, org, id)
	if err != nil {
		return Task{}, err
	}
	if t.Owner != actor {
		return Task{}, fmt.Errorf("%w: only the owner edits a task", domain.ErrForbidden)
	}
	if t.PausedReason == PausedOwnerGone {
		return Task{}, fmt.Errorf("%w: this task was stopped", domain.ErrForbidden)
	}
	if s.cfg.People != nil && !s.cfg.People.Active(ctx, org, actor, t.OfficeID) {
		return Task{}, fmt.Errorf("%w: you no longer belong to that department", domain.ErrForbidden)
	}
	if err := s.validate(ctx, org, actor, &t, in); err != nil {
		return Task{}, err
	}
	if in.Enabled != nil {
		t.Enabled = *in.Enabled
		if t.Enabled {
			t.PausedReason = ""
		}
	}
	t.UpdatedAt = s.now()
	if err := s.cfg.Store.Put(ctx, org, t); err != nil {
		return Task{}, err
	}
	s.audit(ctx, org, actor, "mytask.updated", t.ID, map[string]any{"office_id": t.OfficeID, "cron": t.Cron, "enabled": t.Enabled})
	return s.view(t), nil
}

// SetEnabled pauses or resumes. The owner does both; a leader (leader=true, checked by the caller) may only pause.
func (s *Service) SetEnabled(ctx context.Context, org, actor string, leader bool, id string, enabled bool) (Task, error) {
	t, err := s.cfg.Store.Get(ctx, org, id)
	if err != nil {
		return Task{}, err
	}
	switch {
	case t.Owner == actor:
		if enabled && t.PausedReason == PausedOwnerGone {
			return Task{}, fmt.Errorf("%w: this task was stopped", domain.ErrForbidden)
		}
		if enabled && s.cfg.People != nil && !s.cfg.People.Active(ctx, org, actor, t.OfficeID) {
			return Task{}, fmt.Errorf("%w: you no longer belong to that department", domain.ErrForbidden)
		}
	case leader && !enabled:
	default:
		return Task{}, fmt.Errorf("%w: only the owner resumes a task", domain.ErrForbidden)
	}
	t.Enabled = enabled
	switch {
	case enabled:
		t.PausedReason = ""
	case t.Owner == actor:
		t.PausedReason = PausedByOwner
	default:
		t.PausedReason = PausedByLeader
	}
	t.UpdatedAt = s.now()
	if err := s.cfg.Store.Put(ctx, org, t); err != nil {
		return Task{}, err
	}
	s.audit(ctx, org, actor, "mytask.toggled", t.ID, map[string]any{"enabled": enabled, "by_leader": t.Owner != actor})
	return s.view(t), nil
}

// Delete removes a task (the owner, or a leader of the department: checked by the caller).
func (s *Service) Delete(ctx context.Context, org, actor string, leader bool, id string) error {
	t, err := s.cfg.Store.Get(ctx, org, id)
	if err != nil {
		return err
	}
	if t.Owner != actor && !leader {
		return fmt.Errorf("%w: only the owner deletes a task", domain.ErrForbidden)
	}
	if err := s.cfg.Store.Delete(ctx, org, id); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "mytask.deleted", id, map[string]any{"office_id": t.OfficeID, "by_leader": t.Owner != actor})
	return nil
}

// Share sets who else sees the task. They must belong to the same department: a task never leaks to another office.
func (s *Service) Share(ctx context.Context, org, actor, id string, users []string) (Task, error) {
	t, err := s.cfg.Store.Get(ctx, org, id)
	if err != nil {
		return Task{}, err
	}
	if t.Owner != actor {
		return Task{}, fmt.Errorf("%w: only the owner shares a task", domain.ErrForbidden)
	}
	seen := map[string]bool{actor: true}
	out := []string{}
	for _, u := range users {
		u = strings.TrimSpace(u)
		if u == "" || seen[u] {
			continue
		}
		seen[u] = true
		if s.cfg.People == nil || !s.cfg.People.Active(ctx, org, u, t.OfficeID) {
			return Task{}, invalid("you can only share with people of the same department")
		}
		out = append(out, u)
	}
	if len(out) > MaxShared {
		return Task{}, invalid("a task is shared with at most %d people", MaxShared)
	}
	sort.Strings(out)
	t.SharedWith, t.UpdatedAt = out, s.now()
	if err := s.cfg.Store.Put(ctx, org, t); err != nil {
		return Task{}, err
	}
	s.audit(ctx, org, actor, "mytask.shared", t.ID, map[string]any{"office_id": t.OfficeID, "with": out})
	return s.view(t), nil
}

// Visible filters the tasks a person may see: their own and the ones shared with them. The leaders' view is the API's.
func (s *Service) List(ctx context.Context, org string, keep func(Task) bool) ([]Task, error) {
	all, err := s.cfg.Store.List(ctx, org)
	if err != nil {
		return nil, err
	}
	out := []Task{}
	for _, t := range all {
		if keep == nil || keep(t) {
			out = append(out, s.view(t))
		}
	}
	return out, nil
}

// Triggerize is the trigger an occurrence of a task fires: never stored, built each time from the task, so an edit or a
// pause is honoured on the next occurrence. Its id is the task id (the run log of the trigger is the run log of the task).
func Triggerize(t Task) triggers.Trigger {
	instr := t.Instruction
	switch t.Destination.Kind {
	case DestinationFiles:
		instr += "\n\nGuarda el resultado como archivo en la carpeta «" + t.Destination.Folder + "» de la persona."
	default:
		instr += "\n\nEntrega el resultado en el chat de la persona."
	}
	return triggers.Trigger{ID: t.ID, OfficeID: t.OfficeID, Name: t.Title, Kind: triggers.KindSchedule, Instruction: instr, AgentID: t.AgentID,
		Enabled: true, MaxPerHour: MaxPerHour, CooldownSeconds: 0, Cron: t.Cron, Timezone: t.Timezone, RequestedBy: t.Owner, CreatedBy: t.Owner,
		CreatedAt: t.CreatedAt, UpdatedAt: t.UpdatedAt}
}

// FireDue fires the occurrences that came due since the last pass (the scheduler of the triggers calls it on every tick,
// under the same lease). What was missed more than ScheduleCatchUp ago is not run late. A task whose owner left is paused
// first and never fires.
func (s *Service) FireDue(ctx context.Context, org string) int {
	all, err := s.cfg.Store.List(ctx, org)
	if err != nil {
		return 0
	}
	now := s.now()
	started := 0
	for _, t := range all {
		if !t.Enabled {
			continue
		}
		if s.cfg.People != nil && !s.cfg.People.Active(ctx, org, t.Owner, t.OfficeID) {
			t.Enabled, t.PausedReason, t.UpdatedAt = false, PausedOwnerGone, now
			if s.cfg.Store.Put(ctx, org, t) == nil {
				s.audit(ctx, org, "system", "mytask.stopped", t.ID, map[string]any{"office_id": t.OfficeID, "reason": PausedOwnerGone, "owner": t.Owner})
			}
			continue
		}
		c, err := triggers.ParseCron(t.Cron)
		if err != nil {
			continue
		}
		loc, err := triggers.LoadZone(t.Timezone)
		if err != nil {
			continue
		}
		lo := now.Add(-triggers.ScheduleCatchUp)
		if t.UpdatedAt.After(lo) {
			lo = t.UpdatedAt
		}
		for _, o := range c.Between(loc, lo, now, 12) {
			out := s.cfg.Firer.Fire(ctx, org, Triggerize(t), triggers.Event{Type: "schedule.tick", IdemKey: "sched:" + o.Key, FileID: "sched:" + o.Key,
				Scheduled: o.Key, Quiet: true, Origin: triggers.Origin{Kind: "external"}})
			if out.Started {
				started++
				_ = s.cfg.Store.Touch(ctx, org, t.ID, now)
			}
		}
	}
	return started
}

// ErrNotVisible is what a person gets for a task that is not theirs and was not shared with them: the same as not found.
var ErrNotVisible = errors.New("mytasks: not visible")

// MemStore is the in-memory store.
type MemStore struct {
	mu sync.Mutex
	m  map[string]map[string]Task
}

func NewMemStore() *MemStore { return &MemStore{m: map[string]map[string]Task{}} }

func (m *MemStore) Put(_ context.Context, org string, t Task) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.m[org] == nil {
		m.m[org] = map[string]Task{}
	}
	if old, ok := m.m[org][t.ID]; ok && t.LastRunAt == nil {
		t.LastRunAt = old.LastRunAt
	}
	m.m[org][t.ID] = t
	return nil
}

func (m *MemStore) Get(_ context.Context, org, id string) (Task, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	t, ok := m.m[org][id]
	if !ok {
		return Task{}, domain.ErrNotFound
	}
	return t, nil
}

func (m *MemStore) List(_ context.Context, org string) ([]Task, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := make([]Task, 0, len(m.m[org]))
	for _, t := range m.m[org] {
		out = append(out, t)
	}
	sort.Slice(out, func(i, j int) bool {
		if !out[i].CreatedAt.Equal(out[j].CreatedAt) {
			return out[i].CreatedAt.Before(out[j].CreatedAt)
		}
		return out[i].ID < out[j].ID
	})
	return out, nil
}

func (m *MemStore) Delete(_ context.Context, org, id string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.m[org][id]; !ok {
		return domain.ErrNotFound
	}
	delete(m.m[org], id)
	return nil
}

func (m *MemStore) Touch(_ context.Context, org, id string, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if t, ok := m.m[org][id]; ok {
		t.LastRunAt = &at
		m.m[org][id] = t
	}
	return nil
}
