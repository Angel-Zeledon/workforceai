package pilots

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/outcomes"
)

var ctx = context.Background()

// the clock of the tests: Wednesday 2026-12-09
var t0 = time.Date(2026, 12, 9, 10, 0, 0, 0, time.UTC)

type people map[string]map[string]string // org -> user -> name

func (p people) Member(_ context.Context, org, user string) (string, bool) {
	n, ok := p[org][user]
	return n, ok
}

type tree struct{ kids map[string][]string }

func (t tree) Exists(_ context.Context, _, o string) bool {
	if o == "general" {
		return true
	}
	if _, ok := t.kids[o]; ok {
		return true
	}
	return false
}

func (t tree) Scope(_ context.Context, _ string, in []string) (map[string]bool, error) {
	out := map[string]bool{}
	var add func(o string)
	add = func(o string) {
		out[o] = true
		for _, k := range t.kids[o] {
			add(k)
		}
	}
	for _, o := range in {
		add(o)
	}
	return out, nil
}

type metrics struct {
	tasks outcomes.Measures
	base  outcomes.Measures
	use   Usage
	buse  Usage
	calls []map[string]bool
	mu    sync.Mutex
}

func (m *metrics) Tasks(_ context.Context, _ string, scope map[string]bool, from, to time.Time) (outcomes.Measures, error) {
	m.mu.Lock()
	m.calls = append(m.calls, scope)
	m.mu.Unlock()
	_ = to
	if !from.Before(time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC)) {
		return m.tasks, nil
	}
	return m.base, nil
}

func (m *metrics) Usage(_ context.Context, _ string, _ map[string]bool, _ []string, from, _ time.Time) (Usage, error) {
	if !from.Before(time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC)) {
		return m.use, nil
	}
	return m.buse, nil
}

type rec struct {
	mu   sync.Mutex
	rows []string
}

func (r *rec) write(_ context.Context, org, actor, action, id string, _ map[string]any) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.rows = append(r.rows, org+"|"+actor+"|"+action+"|"+id)
}

func (r *rec) has(action string) int {
	r.mu.Lock()
	defer r.mu.Unlock()
	n := 0
	for _, x := range r.rows {
		if strings.Contains(x, "|"+action+"|") {
			n++
		}
	}
	return n
}

type env struct {
	svc *Service
	st  *MemStore
	m   *metrics
	au  *rec
	now time.Time
	rem []string
}

func fp(v float64) *float64 { return &v }

func newEnv() *env {
	e := &env{st: NewMemStore(), m: &metrics{}, au: &rec{}, now: t0}
	pp := people{"org1": {"ana": "Ana", "luis": "Luis", "eva": "Eva", "boss": "Dirección"}, "org2": {"zoe": "Zoe"}}
	n := 0
	e.svc = &Service{Store: e.st, People: pp, Tree: tree{kids: map[string][]string{"ventas": {"ventas-mx"}, "ventas-mx": nil, "legal": nil}}, Metrics: e.m,
		Audit: e.au.write, Now: func() time.Time { return e.now }, NewID: func() string { n++; return fmt.Sprintf("%03d", n) },
		Remind: func(_ context.Context, _ string, p Pilot, tier string, _ int) { e.rem = append(e.rem, p.ID+":"+tier) }}
	return e
}

func okInput() Input {
	return Input{Name: "Piloto de cotizaciones", SponsorID: "boss", StartDate: "2026-12-10", DecisionDate: "2027-01-20", BudgetUSD: 500,
		Offices: []string{"ventas"}, Participants: []string{"ana", "luis"},
		Criteria: []CriterionInput{{Name: "Casos terminados", Metric: MetricCases, Target: 40}, {Name: "Sin retocar", Metric: MetricUnattended, Target: 70},
			{Name: "Errores", Metric: MetricExceptions, Target: 10}, {Name: "Satisfacción", Metric: MetricManual, Direction: AtLeast, Target: 4}}}
}

func (e *env) create(t *testing.T, mod func(*Input)) Pilot {
	t.Helper()
	in := okInput()
	if mod != nil {
		mod(&in)
	}
	p, err := e.svc.Create(ctx, "org1", "boss", in)
	if err != nil {
		t.Fatalf("create: %v", err)
	}
	return p
}

func TestCreateValidation(t *testing.T) {
	e := newEnv()
	for name, mod := range map[string]func(*Input){
		"decision date in the past":       func(i *Input) { i.StartDate = "2026-12-09"; i.DecisionDate = "2026-12-01" },
		"decision today":                  func(i *Input) { i.StartDate = "2026-12-09"; i.DecisionDate = "2026-12-09" },
		"decision before start":           func(i *Input) { i.StartDate = "2026-12-20"; i.DecisionDate = "2026-12-15" },
		"shorter than a week":             func(i *Input) { i.StartDate = "2026-12-10"; i.DecisionDate = "2026-12-14" },
		"longer than 120 days":            func(i *Input) { i.StartDate = "2026-12-10"; i.DecisionDate = "2027-06-30" },
		"starts in the past":              func(i *Input) { i.StartDate = "2026-12-01" },
		"starts too far ahead":            func(i *Input) { i.StartDate = "2027-06-01"; i.DecisionDate = "2027-07-01" },
		"bad date":                        func(i *Input) { i.DecisionDate = "mañana" },
		"no name":                         func(i *Input) { i.Name = " " },
		"no criteria":                     func(i *Input) { i.Criteria = nil },
		"too many criteria":               func(i *Input) { i.Criteria = append(append(i.Criteria, i.Criteria...), i.Criteria[0]) },
		"unknown metric":                  func(i *Input) { i.Criteria[0].Metric = "magic" },
		"manual without direction":        func(i *Input) { i.Criteria[3].Direction = "" },
		"pct over 100":                    func(i *Input) { i.Criteria[1].Target = 150 },
		"zero target that proves nothing": func(i *Input) { i.Criteria[0].Target = 0 },
		"negative budget":                 func(i *Input) { i.BudgetUSD = -1 },
		"no offices":                      func(i *Input) { i.Offices = nil },
		"unknown office":                  func(i *Input) { i.Offices = []string{"ghost"} },
		"no people":                       func(i *Input) { i.Participants = nil },
		"unknown sponsor":                 func(i *Input) { i.SponsorID = "ghost" },
		"person of another company":       func(i *Input) { i.Participants = []string{"ana", "zoe"} },
		"sponsor of another company":      func(i *Input) { i.SponsorID = "zoe" },
		"bad data handling":               func(i *Input) { i.DataHandling = "burn" },
		"bad keep days":                   func(i *Input) { i.KeepDays = 4000 },
	} {
		in := okInput()
		mod(&in)
		if _, err := e.svc.Create(ctx, "org1", "boss", in); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("%s: %v", name, err)
		}
	}
	p := e.create(t, func(i *Input) { i.Participants = []string{"ana", "ana", " luis "} })
	if len(p.Participants) != 2 || p.Participants[0].Name != "Ana" || p.DataHandling != DataExportDelete || p.KeepDays != DefaultKeepDays || !p.RestrictAccess {
		t.Fatalf("defaults: %+v", p)
	}
	if e.au.has("pilot.created") != 1 {
		t.Fatal("creation is audited")
	}
	// the same people in another company's pilot list are not visible
	if l, _ := e.svc.List(ctx, "org2"); len(l) != 0 {
		t.Fatal("org2 sees the pilot of org1")
	}
	if _, err := e.svc.Get(ctx, "org2", p.ID); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("get across organizations: %v", err)
	}
	if _, err := e.svc.Decide(ctx, "org2", "zoe", p.ID, DecideInput{Outcome: DecideEnd}); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("decide across organizations: %v", err)
	}
	if _, err := e.svc.Update(ctx, "org2", "zoe", p.ID, Update{Note: ptr("x")}); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("update across organizations: %v", err)
	}
}

func ptr[T any](v T) *T { return &v }

func TestPhasesAndTheGate(t *testing.T) {
	e := newEnv()
	p := e.create(t, nil) // starts tomorrow
	if p.Phase(e.now) != PhasePlanned {
		t.Fatalf("phase: %s", p.Phase(e.now))
	}
	// named people and administrators pass; everybody else never had access
	for user, want := range map[string]bool{"ana": true, "luis": true, "boss": true, "eva": false, "ghost": false, "": false} {
		if got := e.svc.Allowed(ctx, "org1", user, false); got != want {
			t.Errorf("%q: allowed = %v, want %v", user, got, want)
		}
	}
	if !e.svc.Allowed(ctx, "org1", "eva", true) {
		t.Error("an administrator runs the company")
	}
	if !e.svc.Allowed(ctx, "org2", "zoe", false) {
		t.Error("another company is not in the pilot")
	}
	e.now = time.Date(2026, 12, 15, 9, 0, 0, 0, time.UTC)
	if ph := p.Phase(e.now); ph != PhaseRunning {
		t.Fatalf("phase: %s", ph)
	}
	e.now = time.Date(2027, 1, 21, 9, 0, 0, 0, time.UTC)
	if ph := p.Phase(e.now); ph != PhaseOverdue {
		t.Fatalf("phase: %s", ph)
	}
	// a pilot that does not restrict leaves everybody in
	e2 := newEnv()
	e2.create(t, func(i *Input) { f := false; i.Restrict = &f })
	if !e2.svc.Allowed(ctx, "org1", "eva", false) {
		t.Error("restrict_access=false")
	}
}

func TestDecisionsAndWhatHappensToAccess(t *testing.T) {
	e := newEnv()
	p := e.create(t, nil)
	e.now = time.Date(2027, 1, 18, 9, 0, 0, 0, time.UTC)
	// extend: new date must be after the current one and in the future
	for name, d := range map[string]string{"same date": "2027-01-20", "earlier": "2027-01-10", "garbage": "pronto", "too far": "2027-08-01"} {
		if _, err := e.svc.Decide(ctx, "org1", "boss", p.ID, DecideInput{Outcome: DecideExtend, NewDecisionDate: d}); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("extend %s: %v", name, err)
		}
	}
	if _, err := e.svc.Decide(ctx, "org1", "boss", p.ID, DecideInput{Outcome: "maybe"}); !errors.Is(err, domain.ErrInvalid) {
		t.Errorf("unknown outcome: %v", err)
	}
	for i, d := range []string{"2027-02-10", "2027-03-01"} {
		x, err := e.svc.Decide(ctx, "org1", "boss", p.ID, DecideInput{Outcome: DecideExtend, NewDecisionDate: d, Note: "falta evidencia"})
		if err != nil || x.DecisionDate != d || x.Extensions != i+1 || !x.Open() {
			t.Fatalf("extend %d: %+v %v", i, x, err)
		}
	}
	if _, err := e.svc.Decide(ctx, "org1", "boss", p.ID, DecideInput{Outcome: DecideExtend, NewDecisionDate: "2027-03-10"}); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("at most two extensions: %v", err)
	}
	// end: nobody but administrators gets in, ever, and a decided pilot cannot be changed
	x, err := e.svc.Decide(ctx, "org1", "boss", p.ID, DecideInput{Outcome: DecideEnd, Note: "no alcanzó"})
	if err != nil || x.Status != StatusEnded || x.ClosedAt == nil || len(x.Decisions) != 3 || x.Decisions[2].Report == nil {
		t.Fatalf("end: %+v %v", x, err)
	}
	for _, u := range []string{"ana", "luis", "eva"} {
		if e.svc.Allowed(ctx, "org1", u, false) {
			t.Errorf("%s must not get in after the pilot ended: the data is being handled", u)
		}
	}
	if !e.svc.Allowed(ctx, "org1", "boss", true) {
		t.Error("an administrator handles the data")
	}
	if _, err := e.svc.Decide(ctx, "org1", "boss", p.ID, DecideInput{Outcome: DecideConvert}); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("a decided pilot is final: %v", err)
	}
	if _, err := e.svc.Update(ctx, "org1", "boss", p.ID, Update{Note: ptr("x")}); !errors.Is(err, domain.ErrConflict) {
		t.Fatalf("update after the decision: %v", err)
	}
	// convert a second pilot: the company becomes a customer and everybody is let in
	e.now = t0
	p2 := e.create(t, nil)
	if _, err := e.svc.Decide(ctx, "org1", "fin", p2.ID, DecideInput{Outcome: DecideConvert}); err != nil {
		t.Fatal(err)
	}
	if !e.svc.Allowed(ctx, "org1", "eva", false) {
		t.Error("converted: the company is a customer")
	}
	if e.au.has("pilot.decided") != 4 {
		t.Fatalf("audit: %v", e.au.rows)
	}
}

func TestDashboardMeasuresAgainstCriteriaAndBaseline(t *testing.T) {
	e := newEnv()
	e.m.tasks = outcomes.Measures{Cases: 50, Done: 48, UnattendedPct: fp(75), ExceptionPct: fp(12)}
	e.m.base = outcomes.Measures{Cases: 20, UnattendedPct: fp(40), ExceptionPct: fp(20)}
	e.m.use = Usage{SpendUSD: 125, People: map[string]bool{"ana": true, "eva": true /* not named: not counted */}}
	p := e.create(t, nil)
	e.now = time.Date(2026, 12, 20, 9, 0, 0, 0, time.UTC)
	d, err := e.svc.Dashboard(ctx, "org1", p.ID)
	if err != nil {
		t.Fatal(err)
	}
	if d.Phase != PhaseRunning || d.Active != 1 || d.NamedTotal != 2 || d.SpendUSD != 125 || d.SpendPct == nil || *d.SpendPct != 25 || d.DaysTotal != 41 {
		t.Fatalf("dashboard: %+v", d)
	}
	st := map[string]string{}
	for _, c := range d.Criteria {
		st[c.Metric] = c.Status
	}
	if st[MetricCases] != CriterionMet || st[MetricUnattended] != CriterionMet || st[MetricExceptions] != CriterionNotMet || st[MetricManual] != CriterionNoData {
		t.Fatalf("criteria: %+v", st)
	}
	if d.Criteria[0].Baseline == nil || *d.Criteria[0].Baseline != 20 {
		t.Fatalf("baseline: %+v", d.Criteria[0])
	}
	if d.Recommendation != "not_enough_data" || d.Met != 2 {
		t.Fatalf("a criterion without data keeps the recommendation open: %+v", d)
	}
	// the scope of the metrics covers the sub-departments
	if s := e.m.calls[0]; !s["ventas"] || !s["ventas-mx"] || s["legal"] {
		t.Fatalf("scope: %v", s)
	}
	// a person enters the manual criterion and the exception rate improves: everything is met
	e.m.tasks.ExceptionPct = fp(8)
	if _, err := e.svc.RecordManual(ctx, "org1", "boss", p.ID, p.Criteria[3].ID, 4.4, "encuesta de 12 personas"); err != nil {
		t.Fatal(err)
	}
	d, _ = e.svc.Dashboard(ctx, "org1", p.ID)
	if d.Met != 4 || d.Recommendation != "all_met" {
		t.Fatalf("all met: %+v", d)
	}
	if _, err := e.svc.RecordManual(ctx, "org1", "boss", p.ID, p.Criteria[0].ID, 1, ""); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a measured criterion cannot be typed in: %v", err)
	}
	if _, err := e.svc.RecordManual(ctx, "org1", "boss", p.ID, "cr_nope", 1, ""); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("unknown criterion: %v", err)
	}
	if _, err := e.svc.RecordManual(ctx, "org1", "boss", p.ID, p.Criteria[3].ID, -3, ""); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("negative value: %v", err)
	}
	// a small sample is never turned into a figure
	e.m.tasks = outcomes.Measures{Cases: 3, Few: true, UnattendedPct: fp(100)}
	d, _ = e.svc.Dashboard(ctx, "org1", p.ID)
	for _, c := range d.Criteria {
		if c.Metric == MetricUnattended && (c.Value != nil || c.Status != CriterionNoData || !c.Few) {
			t.Fatalf("few cases: %+v", c)
		}
	}
	// the report at the decision is frozen: later data does not change it
	e.m.tasks = outcomes.Measures{Cases: 50, UnattendedPct: fp(75), ExceptionPct: fp(8)}
	if _, err := e.svc.Decide(ctx, "org1", "fin", p.ID, DecideInput{Outcome: DecideConvert}); err != nil {
		t.Fatal(err)
	}
	e.m.tasks = outcomes.Measures{Cases: 1, Few: true}
	d, _ = e.svc.Dashboard(ctx, "org1", p.ID)
	if d.Cases != 50 || d.Phase != PhaseRunning && d.Phase != PhaseConverted {
		t.Fatalf("frozen: %+v", d)
	}
}

func TestPlannedPilotShowsNoFigures(t *testing.T) {
	e := newEnv()
	e.m.tasks = outcomes.Measures{Cases: 99}
	p := e.create(t, nil)
	d, err := e.svc.Dashboard(ctx, "org1", p.ID)
	if err != nil || d.Phase != PhasePlanned || d.Cases != 0 || d.Recommendation != "not_enough_data" {
		t.Fatalf("%+v %v", d, err)
	}
}

func TestUpdateKeepsCriteriaAndDatesFixedAndChecksPeople(t *testing.T) {
	e := newEnv()
	p := e.create(t, nil)
	x, err := e.svc.Update(ctx, "org1", "boss", p.ID, Update{Participants: &[]string{"ana", "eva"}, BudgetUSD: ptr(800.0)})
	if err != nil || len(x.Participants) != 2 || x.BudgetUSD != 800 || x.DecisionDate != p.DecisionDate || len(x.Criteria) != len(p.Criteria) {
		t.Fatalf("%+v %v", x, err)
	}
	if e.svc.Allowed(ctx, "org1", "luis", false) || !e.svc.Allowed(ctx, "org1", "eva", false) {
		t.Fatal("the gate follows the named people")
	}
	if _, err := e.svc.Update(ctx, "org1", "boss", p.ID, Update{Participants: &[]string{"zoe"}}); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("a person of another company: %v", err)
	}
	if _, err := e.svc.Update(ctx, "org1", "boss", p.ID, Update{Participants: &[]string{}}); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("nobody: %v", err)
	}
	if _, err := e.svc.Update(ctx, "org1", "boss", p.ID, Update{BudgetUSD: ptr(-5.0)}); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("budget: %v", err)
	}
}

func TestRemindersGoOutOncePerTierAndRestartAfterAnExtension(t *testing.T) {
	e := newEnv()
	p := e.create(t, nil) // decision 2027-01-20
	run := func(day string) []Due {
		e.now, _ = time.Parse("2006-01-02 15:04", day+" 08:00")
		d, err := e.svc.Reminders(ctx, "org1")
		if err != nil {
			t.Fatal(err)
		}
		return d
	}
	if d := run("2027-01-01"); len(d) != 0 {
		t.Fatalf("19 days left: nothing yet: %+v", d)
	}
	if d := run("2027-01-06"); len(d) != 1 || d[0].Tier != Tier14 {
		t.Fatalf("14 days: %+v", d)
	}
	if d := run("2027-01-06"); len(d) != 0 {
		t.Fatalf("not twice: %+v", d)
	}
	if d := run("2027-01-13"); len(d) != 1 || d[0].Tier != Tier7 {
		t.Fatalf("7 days: %+v", d)
	}
	if d := run("2027-01-18"); len(d) != 1 || d[0].Tier != Tier3 {
		t.Fatalf("2 days: %+v", d)
	}
	if d := run("2027-01-19"); len(d) != 1 || d[0].Tier != Tier1 {
		t.Fatalf("1 day: %+v", d)
	}
	if d := run("2027-01-20"); len(d) != 1 || d[0].Tier != Tier0 {
		t.Fatalf("today: %+v", d)
	}
	if d := run("2027-01-21"); len(d) != 1 || d[0].DaysLeft != -1 {
		t.Fatalf("overdue: %+v", d)
	}
	if d := run("2027-01-22"); len(d) != 1 {
		t.Fatalf("overdue again the next day: %+v", d)
	}
	if len(e.rem) != 7 || e.au.has("pilot.reminder") != 7 {
		t.Fatalf("notified %v, audited %d", e.rem, e.au.has("pilot.reminder"))
	}
	if _, err := e.svc.Decide(ctx, "org1", "boss", p.ID, DecideInput{Outcome: DecideExtend, NewDecisionDate: "2027-02-20"}); err != nil {
		t.Fatal(err)
	}
	if d := run("2027-02-10"); len(d) != 1 || d[0].Tier != Tier14 {
		t.Fatalf("the new date starts its own reminders: %+v", d)
	}
	// a decided pilot is never reminded
	if _, err := e.svc.Decide(ctx, "org1", "boss", p.ID, DecideInput{Outcome: DecideEnd}); err != nil {
		t.Fatal(err)
	}
	if d := run("2027-02-19"); len(d) != 0 {
		t.Fatalf("decided: %+v", d)
	}
	// and a pilot that has not started is not reminded either
	e2 := newEnv()
	e2.create(t, func(i *Input) { i.StartDate = "2026-12-30"; i.DecisionDate = "2027-01-10" })
	e2.now = time.Date(2026, 12, 29, 8, 0, 0, 0, time.UTC)
	if d, _ := e2.svc.Reminders(ctx, "org1"); len(d) != 0 {
		t.Fatalf("planned: %+v", d)
	}
}

func TestAttentionListsPilotsNearTheirDecision(t *testing.T) {
	e := newEnv()
	p := e.create(t, nil)
	e.now = time.Date(2027, 1, 2, 8, 0, 0, 0, time.UTC)
	if a, _ := e.svc.Attention(ctx, "org1"); len(a) != 0 {
		t.Fatalf("18 days: %v", a)
	}
	e.now = time.Date(2027, 1, 8, 8, 0, 0, 0, time.UTC)
	if a, _ := e.svc.Attention(ctx, "org1"); len(a) != 1 || a[0].ID != p.ID {
		t.Fatalf("12 days: %v", a)
	}
	e.now = time.Date(2027, 2, 1, 8, 0, 0, 0, time.UTC)
	if a, _ := e.svc.Attention(ctx, "org1"); len(a) != 1 {
		t.Fatalf("overdue stays: %v", a)
	}
	if _, err := e.svc.Decide(ctx, "org1", "boss", p.ID, DecideInput{Outcome: DecideEnd}); err != nil {
		t.Fatal(err)
	}
	if a, _ := e.svc.Attention(ctx, "org1"); len(a) != 0 {
		t.Fatalf("decided: %v", a)
	}
}

func TestTierOf(t *testing.T) {
	for left, want := range map[int]string{20: "", 15: "", 14: Tier14, 8: Tier14, 7: Tier7, 4: Tier7, 3: Tier3, 2: Tier3, 1: Tier1, 0: Tier0, -1: "over-2026-12-09"} {
		if got := TierOf(left, t0); got != want {
			t.Errorf("%d days: %q want %q", left, got, want)
		}
	}
}
