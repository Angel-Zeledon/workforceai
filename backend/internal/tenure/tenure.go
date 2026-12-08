// Package tenure is "Ayudantes temporales" and "copias del catálogo": what a hired agent knows about its own stay.
//
//   - A temporary helper is an agent hired for a peak (month-end close, a campaign) with an end date. The date is
//     visible everywhere the agent is. A few days before it, the responsible and the leader of its department get a
//     notice to extend or let it end. When the day is over the agent stops taking new work (graceful pause: what it
//     already has in hand is finished, and the record says which), its files stay in the department, and it stops
//     counting toward the plan. Extending brings it back.
//   - A copy from the catalog remembers where it came from (catalog entry, original agent and department).
//
// Time is injected (Config.Now); nothing here sleeps. Sweep is what a loop calls; the status shown to people is
// computed from the clock on every read, so a late sweep never shows a helper as active after its day.
package tenure

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

const (
	// NoticeDays is how many days before the end the responsible and the leader are told.
	NoticeDays = 3
	// MaxDays is the longest stay: a helper is for a peak, not a permanent post.
	MaxDays = 180
	// Actor is who ends a helper by itself.
	Actor = "system"
	// PauseMarker is the actor written on the pause of an ended helper, so only that pause is lifted on extending.
	PauseMarker = "system:temporary-end"
)

// Statuses of a temporary helper, computed from the clock.
const (
	StatusActive = "active"
	StatusEnding = "ending" // within NoticeDays of its end
	StatusEnded  = "ended"
)

// Codes of the refusals.
const (
	CodeBadDate  = "bad_date"
	CodePast     = "past_date"
	CodeTooLong  = "too_long"
	CodeDaysOrOn = "days_or_date"
	CodeNotFound = "not_temporary"
)

// Error carries a stable code next to the domain kind.
type Error struct {
	Kind error
	Code string
	Msg  string
}

func (e *Error) Error() string { return e.Code + ": " + e.Msg }
func (e *Error) Unwrap() error { return e.Kind }

// CodeOf is the code of an error of this package, "" otherwise.
func CodeOf(err error) string {
	var e *Error
	if errors.As(err, &e) {
		return e.Code
	}
	return ""
}

func invalid(code, msg string) *Error { return &Error{domain.ErrInvalid, code, msg} }

// Work is one task a helper had in hand when it ended.
type Work struct {
	ID    string `json:"id"`
	Title string `json:"title"`
}

// Temporary is the stay of one helper.
type Temporary struct {
	AgentID    string    `json:"agent_id"`
	EndsOn     string    `json:"ends_on"` // YYYY-MM-DD, the last day it works (UTC)
	HiredBy    string    `json:"hired_by"`
	HiredAt    time.Time `json:"hired_at"`
	Extensions int       `json:"extensions"`
	NoticeAt   time.Time `json:"notice_at"` // zero: the notice was not sent yet
	EndedAt    time.Time `json:"ended_at"`  // zero: still working
	// InProgress is what it had in hand when it ended: it finishes it and takes nothing new.
	InProgress []Work    `json:"in_progress"`
	UpdatedAt  time.Time `json:"updated_at"`
}

// View is a stay with what the clock decides.
type View struct {
	Temporary
	Status   string `json:"status"`
	DaysLeft int    `json:"days_left"` // days until its last day; 0 on the last day; negative once over
}

// Origin says where a copy came from.
type Origin struct {
	AgentID          string    `json:"agent_id"` // the copy
	CatalogID        string    `json:"catalog_id"`
	SourceAgentID    string    `json:"source_agent_id"`
	SourceName       string    `json:"source_name"`
	SourceOfficeID   string    `json:"source_office_id"`
	SourceOfficeName string    `json:"source_office_name"`
	CopiedBy         string    `json:"copied_by"`
	CopiedAt         time.Time `json:"copied_at"`
}

// Store persists both. Every call is scoped by organization (RLS in Postgres). Get* answer domain.ErrNotFound.
type Store interface {
	ListTemporary(ctx context.Context, org string) ([]Temporary, error)
	GetTemporary(ctx context.Context, org, agentID string) (Temporary, error)
	PutTemporary(ctx context.Context, org string, t Temporary) error
	DeleteTemporary(ctx context.Context, org, agentID string) error
	ListOrigins(ctx context.Context, org string) ([]Origin, error)
	GetOrigin(ctx context.Context, org, agentID string) (Origin, error)
	PutOrigin(ctx context.Context, org string, o Origin) error
}

// Config wires the service to the rest of the platform.
type Config struct {
	Store Store
	OrgID string
	// Pause stops new work for the agent (graceful: what is in hand is finished); Resume lifts only that pause.
	Pause  func(ctx context.Context, org, agentID, reason, actor string) error
	Resume func(ctx context.Context, org, agentID, actor string) error
	// Busy lists what the agent has in hand right now.
	Busy func(ctx context.Context, org, agentID string) []Work
	// Notice tells the people who answer for the agent that its end is near.
	Notice func(ctx context.Context, org string, v View)
	// Audit writes one audit entry (entity "agent").
	Audit func(ctx context.Context, org, actor, action, agentID string, d map[string]any)
	Now   func() time.Time
}

// Service is the temporary helpers and the origin of copies.
type Service struct {
	cfg Config
	mu  sync.Mutex
}

func New(cfg Config) *Service { return &Service{cfg: cfg} }

func (s *Service) now() time.Time {
	if s.cfg.Now != nil {
		return s.cfg.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) org(ctx context.Context) string { return application.OrgFrom(ctx, s.cfg.OrgID) }

func (s *Service) audit(ctx context.Context, org, actor, action, agentID string, d map[string]any) {
	if s.cfg.Audit != nil {
		s.cfg.Audit(ctx, org, actor, action, agentID, d)
	}
}

const dayLayout = "2006-01-02"

func today(now time.Time) time.Time {
	y, m, d := now.UTC().Date()
	return time.Date(y, m, d, 0, 0, 0, 0, time.UTC)
}

// lastDay is the date of the last day of the stay (zero when unreadable).
func lastDay(t Temporary) time.Time {
	d, err := time.Parse(dayLayout, t.EndsOn)
	if err != nil {
		return time.Time{}
	}
	return d
}

// Compute is the stay as the clock sees it: over from the start of the day after its last day, or once closed.
func Compute(t Temporary, now time.Time) View {
	v := View{Temporary: t, Status: StatusActive}
	if v.InProgress == nil {
		v.InProgress = []Work{}
	}
	last := lastDay(t)
	if last.IsZero() {
		return v
	}
	v.DaysLeft = int(last.Sub(today(now)).Hours() / 24)
	switch {
	case !t.EndedAt.IsZero() || v.DaysLeft < 0:
		v.Status = StatusEnded
	case v.DaysLeft <= NoticeDays:
		v.Status = StatusEnding
	}
	return v
}

// Plan validates how long a stay is asked for ("por X días" or "hasta la fecha") and returns its last day.
func (s *Service) Plan(days int, until string) (string, error) {
	until = strings.TrimSpace(until)
	if (days > 0) == (until != "") {
		return "", invalid(CodeDaysOrOn, "say either how many days or until which date")
	}
	now := today(s.now())
	var end time.Time
	if days > 0 {
		end = now.AddDate(0, 0, days-1) // "por 1 día" works today only
	} else {
		d, err := time.Parse(dayLayout, until)
		if err != nil {
			return "", invalid(CodeBadDate, "the date must be written as year-month-day")
		}
		end = d
	}
	if end.Before(now) {
		return "", invalid(CodePast, "the end date has already passed")
	}
	if end.After(now.AddDate(0, 0, MaxDays-1)) {
		return "", invalid(CodeTooLong, fmt.Sprintf("a temporary helper stays at most %d days", MaxDays))
	}
	return end.Format(dayLayout), nil
}

func actorOr(a string) string {
	if a == "" {
		return Actor
	}
	return a
}

// Set makes the agent a temporary helper until the date, or moves the end of one that already is (even one that
// already ended: it is brought back). The caller already checked the person may.
func (s *Service) Set(ctx context.Context, actor, agentID string, days int, until string) (View, error) {
	end, err := s.Plan(days, until)
	if err != nil {
		return View{}, err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	org, now := s.org(ctx), s.now()
	cur, err := s.cfg.Store.GetTemporary(ctx, org, agentID)
	action := "agent.temporary_set"
	switch {
	case err == nil:
		action = "agent.temporary_extended"
		cur.Extensions++
		cur.NoticeAt = time.Time{} // the next notice is for the new end
		if !cur.EndedAt.IsZero() {
			if s.cfg.Resume != nil {
				if err := s.cfg.Resume(ctx, org, agentID, actorOr(actor)); err != nil {
					return View{}, err
				}
			}
			cur.EndedAt, cur.InProgress = time.Time{}, nil
		}
	case errors.Is(err, domain.ErrNotFound):
		cur = Temporary{AgentID: agentID, HiredBy: actor, HiredAt: now}
	default:
		return View{}, err
	}
	prev := cur.EndsOn
	cur.EndsOn, cur.UpdatedAt = end, now
	if err := s.cfg.Store.PutTemporary(ctx, org, cur); err != nil {
		return View{}, err
	}
	s.audit(ctx, org, actorOr(actor), action, agentID, map[string]any{"ends_on": end, "previous_ends_on": prev})
	return Compute(cur, now), nil
}

// Finish lets the helper end now: it stops taking new work and finishes what it has.
func (s *Service) Finish(ctx context.Context, actor, agentID string) (View, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	org := s.org(ctx)
	cur, err := s.cfg.Store.GetTemporary(ctx, org, agentID)
	if errors.Is(err, domain.ErrNotFound) {
		return View{}, &Error{domain.ErrNotFound, CodeNotFound, "this agent is not a temporary helper"}
	}
	if err != nil {
		return View{}, err
	}
	if cur.EndedAt.IsZero() {
		return s.closeStay(ctx, org, actor, cur, "manual")
	}
	return Compute(cur, s.now()), nil
}

// closeStay ends the stay: pause (no new work), record what is in hand, audit. The caller holds the lock.
func (s *Service) closeStay(ctx context.Context, org, actor string, t Temporary, how string) (View, error) {
	now := s.now()
	work := []Work{}
	if s.cfg.Busy != nil {
		if w := s.cfg.Busy(ctx, org, t.AgentID); w != nil {
			work = w
		}
	}
	if s.cfg.Pause != nil {
		if err := s.cfg.Pause(ctx, org, t.AgentID, "temporary helper: its time ended on "+t.EndsOn, PauseMarker); err != nil {
			return View{}, err // not marked as ended: the next sweep tries again
		}
	}
	t.EndedAt, t.InProgress, t.UpdatedAt = now, work, now
	if how == "manual" {
		t.EndsOn = today(now).Format(dayLayout)
	}
	if err := s.cfg.Store.PutTemporary(ctx, org, t); err != nil {
		return View{}, err
	}
	ids := make([]string, 0, len(work))
	for _, w := range work {
		ids = append(ids, w.ID)
	}
	s.audit(ctx, org, actorOr(actor), "agent.temporary_ended", t.AgentID, map[string]any{"ends_on": t.EndsOn, "how": how,
		"in_progress": ids, "outcome": "finishes_what_it_has_no_new_work"})
	return Compute(t, now), nil
}

// SweepResult counts what one sweep did.
type SweepResult struct{ Ended, Notified int }

// Sweep ends the helpers whose last day is over and sends the notice of those about to end. It is safe to run it as
// often as wanted. A failure with one helper does not stop the others (the first error is returned).
func (s *Service) Sweep(ctx context.Context, org string) (SweepResult, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	var res SweepResult
	list, err := s.cfg.Store.ListTemporary(ctx, org)
	if err != nil {
		return res, err
	}
	now := s.now()
	var first error
	fail := func(err error) {
		if first == nil {
			first = err
		}
	}
	for _, t := range list {
		v := Compute(t, now)
		switch {
		case v.Status == StatusEnded && t.EndedAt.IsZero():
			if _, err := s.closeStay(ctx, org, Actor, t, "date"); err != nil {
				fail(err)
				continue
			}
			res.Ended++
		case v.Status == StatusEnding && t.NoticeAt.IsZero():
			t.NoticeAt, t.UpdatedAt = now, now
			if err := s.cfg.Store.PutTemporary(ctx, org, t); err != nil {
				fail(err)
				continue
			}
			if s.cfg.Notice != nil {
				s.cfg.Notice(ctx, org, Compute(t, now))
			}
			s.audit(ctx, org, Actor, "agent.temporary_notice", t.AgentID, map[string]any{"ends_on": t.EndsOn, "days_left": v.DaysLeft})
			res.Notified++
		}
	}
	return res, first
}

// Get is the stay of one agent; ok=false when it is not a temporary helper.
func (s *Service) Get(ctx context.Context, agentID string) (View, bool) {
	t, err := s.cfg.Store.GetTemporary(ctx, s.org(ctx), agentID)
	if err != nil {
		return View{}, false
	}
	return Compute(t, s.now()), true
}

// All is every stay of the organization by agent id.
func (s *Service) All(ctx context.Context) map[string]View {
	out := map[string]View{}
	list, err := s.cfg.Store.ListTemporary(ctx, s.org(ctx))
	if err != nil {
		return out
	}
	now := s.now()
	for _, t := range list {
		out[t.AgentID] = Compute(t, now)
	}
	return out
}

// Ended is the set of helpers whose time is over: they do not count toward the plan.
func (s *Service) Ended(ctx context.Context) map[string]bool {
	out := map[string]bool{}
	for id, v := range s.All(ctx) {
		if v.Status == StatusEnded {
			out[id] = true
		}
	}
	return out
}

// RecordOrigin remembers where a copy came from.
func (s *Service) RecordOrigin(ctx context.Context, actor string, o Origin) error {
	org := s.org(ctx)
	o.CopiedBy, o.CopiedAt = actor, s.now()
	if err := s.cfg.Store.PutOrigin(ctx, org, o); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "agent.copied_from_catalog", o.AgentID, map[string]any{"catalog_id": o.CatalogID,
		"source_agent_id": o.SourceAgentID, "source_office_id": o.SourceOfficeID})
	return nil
}

// Origins is where every copy of the organization came from, by the copy's agent id.
func (s *Service) Origins(ctx context.Context) map[string]Origin {
	out := map[string]Origin{}
	list, err := s.cfg.Store.ListOrigins(ctx, s.org(ctx))
	if err != nil {
		return out
	}
	for _, o := range list {
		out[o.AgentID] = o
	}
	return out
}

// OriginOf is where one copy came from.
func (s *Service) OriginOf(ctx context.Context, agentID string) (Origin, bool) {
	o, err := s.cfg.Store.GetOrigin(ctx, s.org(ctx), agentID)
	return o, err == nil
}

// MemStore is the in-memory Store (tests, no database).
type MemStore struct {
	mu   sync.Mutex
	temp map[string]Temporary
	orig map[string]Origin
}

func NewMemStore() *MemStore {
	return &MemStore{temp: map[string]Temporary{}, orig: map[string]Origin{}}
}

func key(org, id string) string { return org + "\x00" + id }

func (m *MemStore) ListTemporary(_ context.Context, org string) ([]Temporary, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Temporary
	for k, t := range m.temp {
		if strings.HasPrefix(k, org+"\x00") {
			out = append(out, t)
		}
	}
	return out, nil
}

func (m *MemStore) GetTemporary(_ context.Context, org, id string) (Temporary, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if t, ok := m.temp[key(org, id)]; ok {
		return t, nil
	}
	return Temporary{}, domain.ErrNotFound
}

func (m *MemStore) PutTemporary(_ context.Context, org string, t Temporary) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.temp[key(org, t.AgentID)] = t
	return nil
}

func (m *MemStore) DeleteTemporary(_ context.Context, org, id string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.temp, key(org, id))
	return nil
}

func (m *MemStore) ListOrigins(_ context.Context, org string) ([]Origin, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Origin
	for k, o := range m.orig {
		if strings.HasPrefix(k, org+"\x00") {
			out = append(out, o)
		}
	}
	return out, nil
}

func (m *MemStore) GetOrigin(_ context.Context, org, id string) (Origin, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if o, ok := m.orig[key(org, id)]; ok {
		return o, nil
	}
	return Origin{}, domain.ErrNotFound
}

func (m *MemStore) PutOrigin(_ context.Context, org string, o Origin) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.orig[key(org, o.AgentID)] = o
	return nil
}
