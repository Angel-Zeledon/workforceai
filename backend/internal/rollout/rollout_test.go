package rollout

import (
	"context"
	"errors"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
)

type fakeTree struct {
	parent  map[string]string
	leaders map[string]bool
	people  map[string][]string
	admins  map[string]bool
}

func (f fakeTree) Dept(_ context.Context, _, id string) (string, string, bool) {
	if id == GeneralID {
		return "General", "", true
	}
	p, ok := f.parent[id]
	return "Dept " + id, p, ok
}
func (f fakeTree) HasLeader(_ context.Context, _, id string) bool  { return f.leaders[id] }
func (f fakeTree) Offices(_ context.Context, _, p string) []string { return f.people[p] }
func (f fakeTree) Direction(_ context.Context, _, p string) bool   { return f.admins[p] }

type fakeMetrics struct{ m DeptMetrics }

func (f fakeMetrics) Measure(context.Context, string, []string, time.Time, time.Time) (DeptMetrics, error) {
	return f.m, nil
}

func fixture() (*Service, *fakeMetrics, *time.Time) {
	now := time.Date(2027, 3, 1, 9, 0, 0, 0, time.UTC)
	fm := &fakeMetrics{}
	svc := &Service{Store: NewMem(), Now: func() time.Time { return now }, Metrics: fm,
		Tree: fakeTree{
			parent:  map[string]string{"fin": "", "ap": "fin", "ven": "", "rh": ""},
			leaders: map[string]bool{"fin": true, "ap": true, "ven": true},
			people:  map[string][]string{"ana": {"general", "ap"}, "bob": {"general", "ven"}, "eva": {"general"}, "rhp": {"general", "rh"}},
			admins:  map[string]bool{"boss": true},
		}}
	return svc, fm, &now
}

func ready(t *testing.T, s *Service, dept string) {
	t.Helper()
	for _, it := range []string{ItemRules, ItemTraining, ItemConnectors} {
		if err := s.SetReadiness(context.Background(), "o", dept, it, true, "", "boss"); err != nil {
			t.Fatal(err)
		}
	}
}

func TestNothingGatedBeforeAWaveStarts(t *testing.T) {
	s, _, _ := fixture()
	if _, err := s.CreateWave(context.Background(), "o", "Piloto", "2027-03-01", Criteria{}, "boss"); err != nil {
		t.Fatal(err)
	}
	if err := s.Check(context.Background(), "o", "ana", "ap"); err != nil {
		t.Fatalf("a planned wave must not close anything: %v", err)
	}
}

func TestStartNeedsReadinessAndLeader(t *testing.T) {
	s, _, _ := fixture()
	ctx := context.Background()
	w, _ := s.CreateWave(ctx, "o", "Piloto", "", Criteria{}, "boss")
	if _, err := s.Start(ctx, "o", w.ID, "boss"); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("empty wave must not start: %v", err)
	}
	if err := s.Assign(ctx, "o", w.ID, "rh", "boss"); err != nil { // rh has no leader
		t.Fatal(err)
	}
	ready(t, s, "rh")
	if _, err := s.Start(ctx, "o", w.ID, "boss"); !errors.Is(err, ErrNotReady) {
		t.Fatalf("a department without a leader is not ready: %v", err)
	}
	if err := s.SetReadiness(ctx, "o", "rh", ItemLeader, true, "", "boss"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("the leader cannot be attested: %v", err)
	}
	if err := s.SetReadiness(ctx, "o", "nope", ItemRules, true, "", "boss"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("unknown department: %v", err)
	}
}

func TestGateAndWaves(t *testing.T) {
	s, fm, now := fixture()
	ctx := context.Background()
	w1, _ := s.CreateWave(ctx, "o", "Piloto", "", Criteria{MinAdoptionPct: 50, MaxRejectionPct: 30, ObserveDays: 7}, "boss")
	w2, _ := s.CreateWave(ctx, "o", "Segunda", "", Criteria{}, "boss")
	if err := s.Assign(ctx, "o", w1.ID, "fin", "boss"); err != nil {
		t.Fatal(err)
	}
	if err := s.Assign(ctx, "o", w2.ID, "ven", "boss"); err != nil {
		t.Fatal(err)
	}
	ready(t, s, "fin")
	ready(t, s, "ven")
	if _, err := s.Start(ctx, "o", w2.ID, "boss"); !errors.Is(err, ErrPrevWave) {
		t.Fatalf("wave 2 cannot start before wave 1 has a go: %v", err)
	}
	if _, err := s.Start(ctx, "o", w1.ID, "boss"); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Start(ctx, "o", w1.ID, "boss"); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("second start: %v", err)
	}
	// the gate: fin (and its sub-department ap) is open; ven, rh not
	for _, c := range []struct {
		person, office string
		blocked        bool
	}{
		{"ana", "ap", false}, {"ana", "", false}, {"ana", "general", false}, {"ana", "fin", false},
		{"bob", "ven", true}, {"bob", "", true}, {"bob", "general", true}, {"rhp", "rh", true},
		{"eva", "", false}, {"eva", "general", false}, // only in General: nothing to gate
		{"boss", "ven", false}, // direction plans and is never gated
		{"ana", "ven", true},   // a person naming another department's office to get around the gate
		{"", "ven", true},      // a token or a schedule naming the office
		{"", "", false},
	} {
		err := s.Check(ctx, "o", c.person, c.office)
		var nw *NotInWaveError
		if c.blocked != errors.As(err, &nw) {
			t.Errorf("%+v: err = %v", c, err)
		}
		if c.blocked && !errors.Is(err, domain.ErrForbidden) {
			t.Errorf("%+v: not forbidden: %v", c, err)
		}
	}
	// the message is clear, in Spanish and not technical
	if err := s.Check(ctx, "o", "rhp", "rh"); err == nil || err.Error() != "Dept rh todavía no está incluido en una oleada del despliegue. Dirección te avisará cuando puedas usarlo." {
		t.Fatalf("message: %v", err)
	}

	// go: not observed yet, criteria not met
	fm.m = DeptMetrics{People: 10, ActivePeople: 2, ApprovalsDecided: 4, Rejected: 1}
	if _, _, err := s.Decide(ctx, "o", w1.ID, DecGo, "ya está listo", false, "boss2"); !errors.Is(err, ErrObserving) {
		t.Fatalf("go before the observation period: %v", err)
	}
	*now = now.AddDate(0, 0, 8)
	if _, _, err := s.Decide(ctx, "o", w1.ID, DecGo, "ya está listo", false, "boss2"); !errors.Is(err, ErrCriteria) {
		t.Fatalf("go with 20%% adoption: %v", err)
	}
	if _, _, err := s.Decide(ctx, "o", w1.ID, DecGo, "ya está listo", true, "boss"); !errors.Is(err, ErrSeparation) {
		t.Fatalf("the person who started the wave decides it: %v", err)
	}
	if _, _, err := s.Decide(ctx, "o", w1.ID, DecGo, "corto", true, "boss2"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("reason too short: %v", err)
	}
	// a no-go keeps the wave running and the next one closed
	if _, d, err := s.Decide(ctx, "o", w1.ID, DecNoGo, "adopción baja, esperar", false, "boss2"); err != nil || d.Kind != DecNoGo {
		t.Fatalf("no-go: %v %+v", err, d)
	}
	if _, err := s.Start(ctx, "o", w2.ID, "boss2"); !errors.Is(err, ErrPrevWave) {
		t.Fatalf("a no-go must not open wave 2: %v", err)
	}
	fm.m = DeptMetrics{People: 10, ActivePeople: 8, ApprovalsDecided: 4, Rejected: 1}
	nw, d, err := s.Decide(ctx, "o", w1.ID, DecGo, "criterios cumplidos", false, "boss2")
	if err != nil || nw.Status != WaveCompleted || d.Override {
		t.Fatalf("go: %v %+v %+v", err, nw, d)
	}
	if _, _, err := s.Decide(ctx, "o", w1.ID, DecGo, "criterios cumplidos", false, "boss2"); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("a wave is decided once: %v", err)
	}
	if _, err := s.Start(ctx, "o", w2.ID, "boss2"); err != nil {
		t.Fatalf("wave 2 after a go: %v", err)
	}
	if err := s.Check(ctx, "o", "bob", "ven"); err != nil {
		t.Fatalf("ven is open once its wave runs: %v", err)
	}
	if err := s.Check(ctx, "o", "rhp", "rh"); err == nil {
		t.Fatal("rh is in no wave")
	}
	// a department in use cannot be moved or taken out
	if err := s.Unassign(ctx, "o", "fin"); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("unassign in use: %v", err)
	}
	w3, _ := s.CreateWave(ctx, "o", "Tercera", "", Criteria{}, "boss")
	if err := s.Assign(ctx, "o", w3.ID, "fin", "boss"); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("moving a department in use: %v", err)
	}
	// adding rh to the running wave 2 needs its checklist
	if err := s.Assign(ctx, "o", w2.ID, "rh", "boss"); !errors.Is(err, ErrNotReady) {
		t.Fatalf("adding an unready department to a running wave: %v", err)
	}
	ov, err := s.Overview(ctx, "o")
	if err != nil || !ov.Enabled || len(ov.Waves) != 3 || len(ov.Decisions) < 4 {
		t.Fatalf("overview: %v %+v", err, ov)
	}
}

func TestOverrideIsRecorded(t *testing.T) {
	s, fm, now := fixture()
	ctx := context.Background()
	zero := 0
	w, _ := s.CreateWave(ctx, "o", "Piloto", "", Criteria{MaxIncidents: &zero, ObserveDays: 1}, "boss")
	_ = s.Assign(ctx, "o", w.ID, "ven", "boss")
	ready(t, s, "ven")
	_, _ = s.Start(ctx, "o", w.ID, "boss")
	*now = now.AddDate(0, 0, 2)
	fm.m = DeptMetrics{People: 3, ActivePeople: 3, Incidents: 2}
	nw, d, err := s.Decide(ctx, "o", w.ID, DecGo, "el incidente fue una prueba", true, "boss2")
	if err != nil || !d.Override || nw.Status != WaveCompleted || len(d.Results) != 1 || d.Results[0].Met {
		t.Fatalf("%v %+v", err, d)
	}
}

func TestConcurrentStartAndDecideOnlyOnce(t *testing.T) {
	s, fm, now := fixture()
	ctx := context.Background()
	w, _ := s.CreateWave(ctx, "o", "Piloto", "", Criteria{ObserveDays: 1}, "boss")
	_ = s.Assign(ctx, "o", w.ID, "ven", "boss")
	ready(t, s, "ven")
	var wg sync.WaitGroup
	var ok int
	var mu sync.Mutex
	for i := 0; i < 8; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if _, err := s.Start(ctx, "o", w.ID, "boss"); err == nil {
				mu.Lock()
				ok++
				mu.Unlock()
			}
		}()
	}
	wg.Wait()
	if ok != 1 {
		t.Fatalf("started %d times", ok)
	}
	*now = now.AddDate(0, 0, 3)
	fm.m = DeptMetrics{People: 1, ActivePeople: 1}
	ok = 0
	for i := 0; i < 8; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if _, _, err := s.Decide(ctx, "o", w.ID, DecGo, "todo bien por aquí", false, "boss2"); err == nil {
				mu.Lock()
				ok++
				mu.Unlock()
			}
		}()
	}
	wg.Wait()
	if ok != 1 {
		t.Fatalf("decided %d times", ok)
	}
}

func TestCycleInTheTreeDoesNotHang(t *testing.T) {
	s, _, _ := fixture()
	s.Tree = fakeTree{parent: map[string]string{"a": "b", "b": "a"}, leaders: map[string]bool{"a": true}, people: map[string][]string{"p": {"a"}}}
	ctx := context.Background()
	w, _ := s.CreateWave(ctx, "o", "W", "", Criteria{}, "boss")
	// start a wave with a department that is not part of the cycle: a is assigned to nothing, so it is closed
	s.Tree = fakeTree{parent: map[string]string{"a": "b", "b": "a", "c": ""}, leaders: map[string]bool{"c": true}, people: map[string][]string{"p": {"a"}}}
	_ = s.Assign(ctx, "o", w.ID, "c", "boss")
	ready(t, s, "c")
	if _, err := s.Start(ctx, "o", w.ID, "boss"); err != nil {
		t.Fatal(err)
	}
	if err := s.Check(ctx, "o", "p", "a"); err == nil {
		t.Fatal("a department in a cycle outside every wave stays closed")
	}
}
