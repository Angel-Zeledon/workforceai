package slo

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"math"
	"strings"
	"testing"
	"time"
)

var t0 = time.Date(2026, 12, 9, 12, 0, 0, 0, time.UTC)

type fakeSource struct {
	byOrg map[string][]Sample
	waits map[string][]Wait
}

func (f fakeSource) Samples(_ context.Context, org string, since time.Time) ([]Sample, []Wait, error) {
	var ss []Sample
	for _, s := range f.byOrg[org] {
		if !s.At.Before(since) {
			ss = append(ss, s)
		}
	}
	return ss, f.waits[org], nil
}

type fakeDir struct {
	depts  map[string]map[string]Dept
	agents map[string]map[string]AgentRef
}

func (d fakeDir) Departments(_ context.Context, org string) (map[string]Dept, error) {
	return d.depts[org], nil
}
func (d fakeDir) Agents(_ context.Context, org string) (map[string]AgentRef, error) {
	return d.agents[org], nil
}

func samples(agent, office string, ok, fail int, latencyMS int64, at time.Time) []Sample {
	var out []Sample
	for i := 0; i < ok; i++ {
		out = append(out, Sample{AgentID: agent, OfficeID: office, At: at.Add(-time.Duration(i) * time.Minute), OK: true, LatencyMS: latencyMS + int64(i), CostUSD: 0.02})
	}
	for i := 0; i < fail; i++ {
		out = append(out, Sample{AgentID: agent, OfficeID: office, At: at.Add(-time.Duration(i) * time.Second), OK: false, LatencyMS: latencyMS, CostUSD: 0.01, ErrorKind: ErrTimeout})
	}
	return out
}

func setup(t *testing.T) (*Service, *MemStore, *[]Alert) {
	t.Helper()
	st := NewMemStore()
	var notified []Alert
	dir := fakeDir{
		depts: map[string]map[string]Dept{
			"org-a": {"fin": {Name: "Finanzas"}, "ap": {Name: "Cuentas por pagar", ParentID: "fin"}, "ven": {Name: "Ventas"}},
			"org-b": {"x": {Name: "Secreto B"}},
		},
		agents: map[string]map[string]AgentRef{
			"org-a": {"ana": {Name: "Ana", OfficeID: "ap"}, "leo": {Name: "Leo", OfficeID: "ven"}},
			"org-b": {"zed": {Name: "Zed", OfficeID: "x"}},
		},
	}
	src := fakeSource{byOrg: map[string][]Sample{
		"org-a": append(samples("ana", "ap", 90, 10, 2000, t0), samples("leo", "ven", 100, 0, 500, t0)...),
		"org-b": samples("zed", "x", 5, 20, 9000, t0),
	}, waits: map[string][]Wait{"org-a": {{AgentID: "ana", OfficeID: "ap", At: t0, WaitMS: 60_000}, {AgentID: "ana", OfficeID: "ap", At: t0, WaitMS: 120_000}}}}
	svc := New(Config{Store: st, Source: src, Directory: dir, Now: func() time.Time { return t0 },
		Notify: func(_ context.Context, _ string, a Alert) { notified = append(notified, a) }})
	return svc, st, &notified
}

func row(rows []Row, id string) Row {
	for _, r := range rows {
		if r.ID == id {
			return r
		}
	}
	return Row{ID: "MISSING"}
}

func TestFiguresPerAgentAndDepartmentWithBranch(t *testing.T) {
	svc, _, _ := setup(t)
	rep, err := svc.Report(context.Background(), "org-a", 7)
	if err != nil {
		t.Fatal(err)
	}
	ana := row(rep.Agents, "ana")
	if ana.Tasks != 100 || ana.Failed != 10 || math.Abs(ana.SuccessRate-0.9) > 1e-9 || ana.Errors[ErrTimeout] != 10 {
		t.Fatalf("ana = %+v", ana.Stats)
	}
	if ana.P95MS < 2000 || ana.P50MS < 2000 {
		t.Fatalf("latency = %d/%d", ana.P50MS, ana.P95MS)
	}
	if math.Abs(ana.CostPerTask-(90*0.02+10*0.01)/100) > 1e-9 {
		t.Fatalf("cost per task = %v", ana.CostPerTask)
	}
	if ana.Approvals != 2 || ana.WaitP50MS != 60_000 || ana.WaitP95MS != 120_000 {
		t.Fatalf("waits = %+v", ana.Stats)
	}
	fin := row(rep.Departments, "fin") // the parent includes the subdepartment "ap"
	if fin.Tasks != 100 || fin.Failed != 10 {
		t.Fatalf("Finanzas must include its subdepartment: %+v", fin.Stats)
	}
	if ap := row(rep.Departments, "ap"); ap.Tasks != 100 {
		t.Fatalf("ap = %+v", ap.Stats)
	}
	if rep.Org.Tasks != 200 {
		t.Fatalf("org = %+v", rep.Org.Stats)
	}
}

func TestErrorBudgetStatusesAndInheritance(t *testing.T) {
	svc, _, _ := setup(t)
	ctx := context.Background()
	if _, err := svc.SetTarget(ctx, "org-a", "u-ti", Target{Scope: ScopeOrg, SuccessPct: 90, WindowDays: 28}); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.SetTarget(ctx, "org-a", "u-ti", Target{Scope: ScopeAgent, ScopeID: "ana", SuccessPct: 99, P95MS: 1000, WindowDays: 28}); err != nil {
		t.Fatal(err)
	}
	rep, _ := svc.Report(ctx, "org-a", 0)
	ana := row(rep.Agents, "ana") // 10 % failures against 1 % allowed: ten times the budget
	if ana.Status != StatusBurned || math.Abs(ana.Consumed-10) > 1e-6 || !ana.LatencyOver || ana.Inherited {
		t.Fatalf("ana = %+v", ana)
	}
	leo := row(rep.Agents, "leo") // no failures, the company target applies
	if leo.Status != StatusOK || !leo.Inherited || leo.Target == nil || leo.Target.SuccessPct != 90 {
		t.Fatalf("leo = %+v", leo)
	}
	if rep.Org.Status != StatusOK || math.Abs(rep.Org.Consumed-0.5) > 1e-6 {
		t.Fatalf("org = %+v", rep.Org)
	}
	// the department chain: a target on Finanzas covers its subdepartment "ap"
	_, _ = svc.SetTarget(ctx, "org-a", "u-ti", Target{Scope: ScopeDepartment, ScopeID: "fin", SuccessPct: 80, WindowDays: 28})
	rep, _ = svc.Report(ctx, "org-a", 0)
	if ap := row(rep.Departments, "ap"); !ap.Inherited || ap.Target.SuccessPct != 80 {
		t.Fatalf("ap should inherit the target of Finanzas: %+v", ap)
	}
}

func TestAtRiskAndNoData(t *testing.T) {
	svc, st, _ := setup(t)
	ctx := context.Background()
	_ = st.PutTarget(ctx, "org-a", Target{Scope: ScopeOrg, SuccessPct: 87, WindowDays: 28}) // 10 % of failures against 13 % allowed: 77 %
	rep, _ := svc.Report(ctx, "org-a", 0)
	if ana := row(rep.Agents, "ana"); ana.Status != StatusAtRisk {
		t.Fatalf("ana = %+v", ana)
	}
	svc2, st2, _ := setup(t)
	svc2.c.Source = fakeSource{byOrg: map[string][]Sample{"org-a": samples("ana", "ap", 2, 3, 100, t0)}}
	_ = st2.PutTarget(ctx, "org-a", Target{Scope: ScopeOrg, SuccessPct: 99, WindowDays: 28})
	rep2, _ := svc2.Report(ctx, "org-a", 0)
	if ana := row(rep2.Agents, "ana"); ana.Status != StatusNoData {
		t.Fatalf("5 tasks are not enough to judge: %+v", ana)
	}
}

func TestPerfectTargetOneFailureBurns(t *testing.T) {
	if c := budgetConsumed(1, 1000, 100); !math.IsInf(c, 1) {
		t.Fatalf("100 %% target with a failure = %v", c)
	}
	if finite(math.Inf(1)) != 1000 || finite(math.NaN()) != 1000 {
		t.Fatal("finite")
	}
	if budgetConsumed(0, 0, 99) != 0 || budgetConsumed(0, 100, 100) != 0 {
		t.Fatal("no failures, nothing consumed")
	}
}

func TestAlertsOpenOnceAndCloseWhenRecovered(t *testing.T) {
	svc, st, notified := setup(t)
	ctx := context.Background()
	_ = st.PutTarget(ctx, "org-a", Target{Scope: ScopeAgent, ScopeID: "ana", SuccessPct: 99, P95MS: 1000, WindowDays: 28})
	opened, err := svc.Evaluate(ctx, "org-a")
	if err != nil || len(opened) != 2 {
		t.Fatalf("opened = %+v %v", opened, err)
	}
	if len(*notified) != 2 {
		t.Fatalf("notified = %d", len(*notified))
	}
	again, _ := svc.Evaluate(ctx, "org-a")
	if len(again) != 0 {
		t.Fatalf("the same alert opened twice: %+v", again)
	}
	open := 0
	al, _ := st.Alerts(ctx, "org-a", 10)
	for _, a := range al {
		if a.State == "open" {
			open++
		}
	}
	if open != 2 {
		t.Fatalf("open alerts = %d", open)
	}
	// recovers: the target is loosened
	_ = st.PutTarget(ctx, "org-a", Target{Scope: ScopeAgent, ScopeID: "ana", SuccessPct: 50, P95MS: 60000, WindowDays: 28})
	svc.forget("org-a")
	if _, err := svc.Evaluate(ctx, "org-a"); err != nil {
		t.Fatal(err)
	}
	al, _ = st.Alerts(ctx, "org-a", 10)
	for _, a := range al {
		if a.State != "closed" || a.ClosedAt == nil {
			t.Fatalf("the alert did not close: %+v", a)
		}
	}
}

func TestTargetValidationAndDirectoryChecks(t *testing.T) {
	svc, _, _ := setup(t)
	ctx := context.Background()
	for name, tg := range map[string]Target{
		"zero":            {Scope: ScopeOrg, SuccessPct: 0},
		"over 100":        {Scope: ScopeOrg, SuccessPct: 100.1},
		"NaN":             {Scope: ScopeOrg, SuccessPct: math.NaN()},
		"negative p95":    {Scope: ScopeOrg, SuccessPct: 99, P95MS: -1},
		"org with id":     {Scope: ScopeOrg, ScopeID: "x", SuccessPct: 99},
		"dept without id": {Scope: ScopeDepartment, SuccessPct: 99},
		"bad scope":       {Scope: "team", ScopeID: "x", SuccessPct: 99},
		"window":          {Scope: ScopeOrg, SuccessPct: 99, WindowDays: 91},
	} {
		if _, err := svc.SetTarget(ctx, "org-a", "u", tg); !errors.Is(err, ErrInvalid) {
			t.Errorf("%s: %v", name, err)
		}
	}
	// a department or agent of ANOTHER organization is not valid here
	if _, err := svc.SetTarget(ctx, "org-a", "u", Target{Scope: ScopeDepartment, ScopeID: "x", SuccessPct: 99}); !errors.Is(err, ErrNotFound) {
		t.Errorf("department of org-b: %v", err)
	}
	if _, err := svc.SetTarget(ctx, "org-a", "u", Target{Scope: ScopeAgent, ScopeID: "zed", SuccessPct: 99}); !errors.Is(err, ErrNotFound) {
		t.Errorf("agent of org-b: %v", err)
	}
}

func TestNothingOfAnotherOrganizationInTheReportOrTheMetrics(t *testing.T) {
	svc, _, _ := setup(t)
	ctx := context.Background()
	_, _ = svc.SetTarget(ctx, "org-b", "u", Target{Scope: ScopeAgent, ScopeID: "zed", SuccessPct: 99, WindowDays: 28})
	_, _ = svc.Evaluate(ctx, "org-b")
	rep, _ := svc.Report(ctx, "org-a", 0)
	var buf bytes.Buffer
	WriteMetrics(&buf, rep)
	out := buf.String()
	for _, leak := range []string{"zed", "Zed", "Secreto B", `id="x"`} {
		if strings.Contains(out, leak) {
			t.Errorf("the metrics of org-a leak %q", leak)
		}
	}
	for _, a := range rep.Alerts {
		t.Errorf("org-a sees an alert of org-b: %+v", a)
	}
	if rep.Org.Tasks != 200 {
		t.Errorf("org-a totals include org-b: %d", rep.Org.Tasks)
	}
}

func TestPrometheusFormat(t *testing.T) {
	svc, _, _ := setup(t)
	ctx := context.Background()
	_, _ = svc.SetTarget(ctx, "org-a", "u", Target{Scope: ScopeOrg, SuccessPct: 99, WindowDays: 28})
	rep, _ := svc.Report(ctx, "org-a", 0)
	var buf bytes.Buffer
	WriteMetrics(&buf, rep)
	out := buf.String()
	for _, want := range []string{"# TYPE wfai_task_success_ratio gauge", `wfai_tasks{scope="agent",id="ana",name="Ana"} 100`, `quantile="0.95"`,
		`wfai_task_errors{scope="agent",id="ana",name="Ana",category="timeout"} 10`, "wfai_slo_error_budget_consumed_ratio", "wfai_approval_wait_seconds"} {
		if !strings.Contains(out, want) {
			t.Errorf("missing %q in\n%s", want, out)
		}
	}
	// every non comment line is `name{labels} value`
	for _, l := range strings.Split(strings.TrimSpace(out), "\n") {
		if strings.HasPrefix(l, "#") {
			continue
		}
		if !strings.Contains(l, "{") || !strings.Contains(l, "} ") || strings.Count(l, " ") < 1 {
			t.Errorf("bad line %q", l)
		}
	}
}

func TestPrometheusLabelEscaping(t *testing.T) {
	rep := Report{Org: Row{Scope: ScopeOrg}, Agents: []Row{{Scope: ScopeAgent, ID: `a"b`, Name: "Ana\nPérez\\\"} injected 1", Stats: Stats{Tasks: 1}}}, Alerts: []Alert{}}
	var buf bytes.Buffer
	WriteMetrics(&buf, rep)
	out := buf.String()
	for _, l := range strings.Split(strings.TrimSpace(out), "\n") {
		if !strings.HasPrefix(l, "wfai_") && !strings.HasPrefix(l, "# ") {
			t.Fatalf("a label injected a line %q:\n%s", l, out)
		}
	}
	if !strings.Contains(out, `id="a\"b"`) {
		t.Fatalf("quote not escaped:\n%s", out)
	}
}

func TestCategorize(t *testing.T) {
	for in, want := range map[string]string{
		"context deadline exceeded": ErrTimeout, "HTTP 429 too many requests": ErrRateLimit, "budget cap reached": ErrBudget,
		"denied by policy": ErrPolicy, "connector unavailable": ErrTool, "openai overloaded": ErrModel, "": ErrOther, "boom": ErrOther,
	} {
		if got := Categorize(in); got != want {
			t.Errorf("Categorize(%q) = %s, want %s", in, got, want)
		}
	}
}

func TestPercentile(t *testing.T) {
	var xs []int64
	for i := 1; i <= 100; i++ {
		xs = append(xs, int64(i))
	}
	if percentile(xs, 0.5) != 50 || percentile(xs, 0.95) != 95 || percentile(nil, 0.5) != 0 || percentile(xs, 1) != 100 {
		t.Fatal(fmt.Sprint(percentile(xs, 0.5), percentile(xs, 0.95)))
	}
}

func TestCacheServesTheSameFiguresUntilATargetChanges(t *testing.T) {
	svc, _, _ := setup(t)
	svc.c.CacheFor = time.Minute
	ctx := context.Background()
	a, _ := svc.Report(ctx, "org-a", 7)
	svc.c.Source = fakeSource{}
	b, _ := svc.Report(ctx, "org-a", 7)
	if a.Org.Tasks != b.Org.Tasks || b.Org.Tasks == 0 {
		t.Fatal("the report was not cached")
	}
	_, _ = svc.SetTarget(ctx, "org-a", "u", Target{Scope: ScopeOrg, SuccessPct: 99, WindowDays: 28})
	c, _ := svc.Report(ctx, "org-a", 7)
	if c.Org.Tasks != 0 {
		t.Fatal("a change of target must drop the cache")
	}
}
