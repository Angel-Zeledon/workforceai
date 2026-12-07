package tenure

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
)

// fixture: a service with an injected clock and recording hooks. Nothing sleeps.
type fixture struct {
	svc     *Service
	now     time.Time
	paused  map[string]string // agent -> actor of the pause
	resumed []string
	notices []View
	audits  []string
	busy    []Work
	pauseEr error
}

func newFixture(start string) *fixture {
	t0, _ := time.Parse(time.RFC3339, start)
	f := &fixture{now: t0, paused: map[string]string{}}
	f.svc = New(Config{Store: NewMemStore(), OrgID: "org",
		Now: func() time.Time { return f.now },
		Pause: func(_ context.Context, _, id, _, actor string) error {
			if f.pauseEr != nil {
				return f.pauseEr
			}
			f.paused[id] = actor
			return nil
		},
		Resume: func(_ context.Context, _, id, _ string) error {
			delete(f.paused, id)
			f.resumed = append(f.resumed, id)
			return nil
		},
		Busy:   func(context.Context, string, string) []Work { return f.busy },
		Notice: func(_ context.Context, _ string, v View) { f.notices = append(f.notices, v) },
		Audit:  func(_ context.Context, _, _, action, _ string, _ map[string]any) { f.audits = append(f.audits, action) }})
	return f
}

func (f *fixture) at(s string) { f.now, _ = time.Parse(time.RFC3339, s) }

func TestPlanDaysAndDate(t *testing.T) {
	f := newFixture("2026-12-07T15:00:00Z")
	for _, c := range []struct {
		days  int
		until string
		want  string
		code  string
	}{
		{days: 1, want: "2026-12-07"},
		{days: 14, want: "2026-12-20"},
		{until: "2026-12-31", want: "2026-12-31"},
		{until: "2026-12-07", want: "2026-12-07"},
		{until: "2026-12-06", code: CodePast},
		{until: "31/12/2026", code: CodeBadDate},
		{days: MaxDays + 1, code: CodeTooLong},
		{until: "2027-12-31", code: CodeTooLong},
		{code: CodeDaysOrOn},
		{days: 3, until: "2026-12-31", code: CodeDaysOrOn},
	} {
		got, err := f.svc.Plan(c.days, c.until)
		if c.code != "" {
			if CodeOf(err) != c.code || !errors.Is(err, domain.ErrInvalid) {
				t.Fatalf("%+v: err = %v, want %s", c, err, c.code)
			}
			continue
		}
		if err != nil || got != c.want {
			t.Fatalf("%+v: got %q %v, want %q", c, got, err, c.want)
		}
	}
}

func TestStatusFollowsTheClock(t *testing.T) {
	tmp := Temporary{AgentID: "a", EndsOn: "2026-12-31"}
	for _, c := range []struct {
		now    string
		status string
		left   int
	}{
		{"2026-12-01T00:00:00Z", StatusActive, 30},
		{"2026-12-27T23:59:59Z", StatusActive, 4},
		{"2026-12-28T00:00:00Z", StatusEnding, 3},
		{"2026-12-31T23:59:59Z", StatusEnding, 0}, // the whole last day it still works
		{"2027-01-01T00:00:00Z", StatusEnded, -1},
	} {
		now, _ := time.Parse(time.RFC3339, c.now)
		v := Compute(tmp, now)
		if v.Status != c.status || v.DaysLeft != c.left {
			t.Fatalf("%s: %s/%d, want %s/%d", c.now, v.Status, v.DaysLeft, c.status, c.left)
		}
	}
	// closed early (let it end) is over even on its last day
	tmp.EndedAt = time.Now()
	if v := Compute(tmp, time.Date(2026, 12, 20, 0, 0, 0, 0, time.UTC)); v.Status != StatusEnded {
		t.Fatalf("closed = %s", v.Status)
	}
}

func TestNoticeThenEndThenExtend(t *testing.T) {
	f := newFixture("2026-12-07T09:00:00Z")
	ctx := context.Background()
	v, err := f.svc.Set(ctx, "ana", "helper", 0, "2026-12-31")
	if err != nil || v.Status != StatusActive || v.EndsOn != "2026-12-31" {
		t.Fatalf("set = %+v %v", v, err)
	}
	// far from the end: nothing happens
	if r, err := f.svc.Sweep(ctx, "org"); err != nil || r.Ended+r.Notified != 0 {
		t.Fatalf("early sweep = %+v %v", r, err)
	}
	// three days before: ONE notice, however many times the loop runs
	f.at("2026-12-28T09:00:00Z")
	for i := 0; i < 3; i++ {
		if _, err := f.svc.Sweep(ctx, "org"); err != nil {
			t.Fatal(err)
		}
	}
	if len(f.notices) != 1 || f.notices[0].AgentID != "helper" || f.notices[0].Status != StatusEnding {
		t.Fatalf("notices = %+v", f.notices)
	}
	if len(f.paused) != 0 {
		t.Fatal("it must keep working until its last day is over")
	}
	// the last day, late in the evening: still working
	f.at("2026-12-31T23:30:00Z")
	if _, err := f.svc.Sweep(ctx, "org"); err != nil || len(f.paused) != 0 {
		t.Fatalf("last day: paused=%v err=%v", f.paused, err)
	}
	// the day after: it stops taking new work, and the record says what it had in hand
	f.busy = []Work{{ID: "t1", Title: "Conciliar bancos"}}
	f.at("2027-01-01T00:05:00Z")
	r, err := f.svc.Sweep(ctx, "org")
	if err != nil || r.Ended != 1 {
		t.Fatalf("sweep = %+v %v", r, err)
	}
	if f.paused["helper"] != PauseMarker {
		t.Fatalf("paused = %v", f.paused)
	}
	got, _ := f.svc.Get(ctx, "helper")
	if got.Status != StatusEnded || len(got.InProgress) != 1 || got.InProgress[0].Title != "Conciliar bancos" {
		t.Fatalf("after the end = %+v", got)
	}
	if !f.svc.Ended(ctx)["helper"] {
		t.Fatal("an ended helper must not count toward the plan")
	}
	// running the sweep again changes nothing
	if r, _ := f.svc.Sweep(ctx, "org"); r.Ended != 0 {
		t.Fatalf("second sweep ended %d", r.Ended)
	}
	// extending brings it back, clears what was in hand and gets a new notice for the new end
	f.at("2027-01-02T10:00:00Z")
	v, err = f.svc.Set(ctx, "ana", "helper", 7, "")
	if err != nil || v.Status != StatusActive && v.Status != StatusEnding || v.Extensions != 1 || v.EndsOn != "2027-01-08" {
		t.Fatalf("extend = %+v %v", v, err)
	}
	if len(f.resumed) != 1 || len(f.paused) != 0 || f.svc.Ended(ctx)["helper"] {
		t.Fatalf("extend must resume it: resumed=%v paused=%v", f.resumed, f.paused)
	}
	want := []string{"agent.temporary_set", "agent.temporary_notice", "agent.temporary_ended", "agent.temporary_extended"}
	if len(f.audits) != len(want) {
		t.Fatalf("audits = %v", f.audits)
	}
	for i, a := range want {
		if f.audits[i] != a {
			t.Fatalf("audits = %v, want %v", f.audits, want)
		}
	}
}

func TestEndNowAndPauseFailure(t *testing.T) {
	f := newFixture("2026-12-07T09:00:00Z")
	ctx := context.Background()
	if _, err := f.svc.Finish(ctx, "ana", "nobody"); CodeOf(err) != CodeNotFound || !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("finish of a non-helper = %v", err)
	}
	if _, err := f.svc.Set(ctx, "ana", "helper", 30, ""); err != nil {
		t.Fatal(err)
	}
	f.busy = []Work{{ID: "t9", Title: "Campaña"}}
	f.pauseEr = errors.New("controls down")
	if _, err := f.svc.Finish(ctx, "ana", "helper"); err == nil {
		t.Fatal("a failed pause must be reported")
	}
	if g, _ := f.svc.Get(ctx, "helper"); g.Status == StatusEnded {
		t.Fatal("a helper whose pause failed must not look ended: it is still taking work")
	}
	f.pauseEr = nil
	v, err := f.svc.Finish(ctx, "ana", "helper")
	if err != nil || v.Status != StatusEnded || len(v.InProgress) != 1 || v.EndsOn != "2026-12-07" {
		t.Fatalf("finish = %+v %v", v, err)
	}
}

func TestOriginOfACopy(t *testing.T) {
	f := newFixture("2026-12-07T09:00:00Z")
	ctx := context.Background()
	if _, ok := f.svc.OriginOf(ctx, "copy"); ok {
		t.Fatal("an agent that is not a copy has no origin")
	}
	if err := f.svc.RecordOrigin(ctx, "beto", Origin{AgentID: "copy", CatalogID: "cat1", SourceAgentID: "legal", SourceName: "Valeria", SourceOfficeID: "d1", SourceOfficeName: "Legal"}); err != nil {
		t.Fatal(err)
	}
	o, ok := f.svc.OriginOf(ctx, "copy")
	if !ok || o.SourceName != "Valeria" || o.SourceOfficeName != "Legal" || o.CopiedBy != "beto" || !o.CopiedAt.Equal(f.now) {
		t.Fatalf("origin = %+v", o)
	}
	if f.svc.Origins(ctx)["copy"].CatalogID != "cat1" || f.audits[len(f.audits)-1] != "agent.copied_from_catalog" {
		t.Fatalf("origins/audits = %+v %v", f.svc.Origins(ctx), f.audits)
	}
}
