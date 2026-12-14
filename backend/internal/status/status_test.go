package status

import (
	"context"
	"errors"
	"testing"
	"time"
)

func svc(dbErr error) (*Service, *int) {
	calls := 0
	now := time.Date(2026, 12, 13, 10, 0, 0, 0, time.UTC)
	s := &Service{Store: &Mem{}, TTL: 30 * time.Second, Now: func() time.Time { return now }}
	s.Probes = []Probe{
		{ID: "app", Name: "Aplicación"},
		{ID: "api", Name: "API"},
		{ID: "database", Name: "Base de datos", Check: func(context.Context) error { calls++; return dbErr }},
	}
	return s, &calls
}

func TestSnapshotOperationalAndCached(t *testing.T) {
	s, calls := svc(nil)
	for i := 0; i < 5; i++ {
		if got := s.Snapshot(context.Background()); got.Overall != Operational || len(got.Components) != 3 {
			t.Fatalf("got %+v", got)
		}
	}
	if *calls != 1 {
		t.Fatalf("probe ran %d times in the cache window, want 1", *calls)
	}
}

func TestDatabaseDownShowsNoErrorText(t *testing.T) {
	s, _ := svc(errors.New("dial tcp 10.0.0.5:5432: connection refused"))
	got := s.Snapshot(context.Background())
	if got.Overall != Down || got.Components[2].State != Down {
		t.Fatalf("got %+v", got)
	}
}

func TestIncidentLifecycleDegradesComponent(t *testing.T) {
	s, _ := svc(nil)
	ctx := context.Background()
	if _, err := s.Open(ctx, "i1", "Lentitud en el API", "Investigamos.", "major", []string{"api"}); err != nil {
		t.Fatal(err)
	}
	got := s.Snapshot(ctx)
	if got.Overall != Degraded || got.Components[1].State != Degraded || len(got.Incidents) != 1 {
		t.Fatalf("open incident: %+v", got)
	}
	if _, err := s.Progress(ctx, "i1", "resolved", "Resuelto."); err != nil {
		t.Fatal(err)
	}
	got = s.Snapshot(ctx)
	if got.Overall != Operational || got.Incidents[0].ResolvedAt == nil {
		t.Fatalf("resolved incident: %+v", got)
	}
}

func TestInvalidIncident(t *testing.T) {
	s, _ := svc(nil)
	ctx := context.Background()
	cases := []struct {
		id, title, impact string
		comps             []string
	}{
		{"", "t", "minor", nil}, {"i", "", "minor", nil}, {"i", "t", "huge", nil}, {"i", "t", "minor", []string{"nope"}},
	}
	for _, c := range cases {
		if _, err := s.Open(ctx, c.id, c.title, "", c.impact, c.comps); !errors.Is(err, ErrInvalid) {
			t.Errorf("%+v: err = %v", c, err)
		}
	}
	if _, err := s.Progress(ctx, "missing", "resolved", ""); !errors.Is(err, ErrNotFound) {
		t.Errorf("missing: %v", err)
	}
}
