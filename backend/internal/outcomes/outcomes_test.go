package outcomes

import (
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
)

var t0 = time.Date(2030, 3, 1, 0, 0, 0, 0, time.UTC)

func task(id, agent string, st domain.TaskStatus, created time.Time, hours float64, mod func(*domain.Task)) domain.Task {
	fin := created.Add(time.Duration(hours * float64(time.Hour)))
	t := domain.Task{ID: id, AgentID: agent, Status: st, CreatedAt: created, FinishedAt: &fin, Output: &domain.StructuredOutput{Metrics: map[string]any{}}}
	if mod != nil {
		mod(&t)
	}
	return t
}

func f(v *float64) float64 {
	if v == nil {
		return -1
	}
	return *v
}

func TestClassify(t *testing.T) {
	clean := task("a", "ag", domain.TaskDone, t0, 2, nil)
	if o := Classify(clean, false); !o.Counted || !o.Unattended || o.Exception || o.Reworked || o.CycleHours != 2 {
		t.Fatalf("clean = %+v", o)
	}
	if o := Classify(clean, true); o.Unattended || !o.Exception {
		t.Errorf("rejected by a person must be an exception: %+v", o)
	}
	rw := task("b", "ag", domain.TaskDone, t0, 1, func(x *domain.Task) { x.Output.Review = &domain.Review{Verdict: domain.VerdictRework, Reworks: 1} })
	if o := Classify(rw, false); !o.Reworked || o.Unattended || o.Exception {
		t.Errorf("rework = %+v", o)
	}
	retry := task("c", "ag", domain.TaskDone, t0, 1, func(x *domain.Task) { x.Output.Metrics["attempts"] = float64(2) })
	if o := Classify(retry, false); !o.Reworked || o.Unattended {
		t.Errorf("retry = %+v", o)
	}
	fail := task("d", "ag", domain.TaskFailed, t0, 1, nil)
	if o := Classify(fail, false); !o.Counted || !o.Exception || o.Done || o.HasCycle {
		t.Errorf("failed = %+v", o)
	}
	rev := task("e", "ag", domain.TaskDone, t0, 1, func(x *domain.Task) { x.Output.Review = &domain.Review{Verdict: domain.VerdictFail} })
	if o := Classify(rev, false); !o.Exception {
		t.Errorf("failed review = %+v", o)
	}
	skipped := task("f", "ag", domain.TaskDone, t0, 1, func(x *domain.Task) { x.Output.Metrics["skipped"] = true })
	if Classify(skipped, false).Counted {
		t.Error("skipped tasks are not measured")
	}
	if Classify(task("g", "ag", domain.TaskRunning, t0, 1, nil), false).Counted || Classify(task("h", "", domain.TaskDone, t0, 1, nil), false).Counted {
		t.Error("unfinished or agentless tasks are not measured")
	}
}

func outs(n int, hours func(i int) float64, mod func(i int, o *Outcome)) []Outcome {
	var r []Outcome
	for i := 0; i < n; i++ {
		o := Outcome{Counted: true, Done: true, Unattended: true, HasCycle: true, CycleHours: hours(i)}
		if mod != nil {
			mod(i, &o)
		}
		r = append(r, o)
	}
	return r
}

func TestMeasureMedianP90AndRates(t *testing.T) {
	// 10 delivered tasks of 1..10 hours: median 5.5, p90 (nearest rank) 9
	m := Measure(outs(10, func(i int) float64 { return float64(i + 1) }, func(i int, o *Outcome) {
		switch i {
		case 0: // sent back
			o.Reworked, o.Unattended = true, false
		case 1: // rejected
			o.Exception, o.Unattended = true, false
		}
	}), nil)
	if m.Few || m.Cases != 10 || m.Unattended != 8 || m.Exceptions != 1 || m.Reworked != 1 {
		t.Fatalf("counts = %+v", m)
	}
	if f(m.CycleMedianHours) != 5.5 || f(m.CycleP90Hours) != 9 {
		t.Errorf("median %v p90 %v", f(m.CycleMedianHours), f(m.CycleP90Hours))
	}
	if f(m.UnattendedPct) != 80 || f(m.ExceptionPct) != 10 || f(m.ReworkPct) != 10 {
		t.Errorf("rates = %v %v %v", f(m.UnattendedPct), f(m.ExceptionPct), f(m.ReworkPct))
	}
	if m.OnTimePct != nil || m.OnTimeCases != 0 {
		t.Errorf("no target, no deadline figure: %+v", m)
	}
}

func TestMeasureSmallSampleSaysFew(t *testing.T) {
	m := Measure(outs(4, func(int) float64 { return 3 }, nil), nil)
	if !m.Few || m.Cases != 4 || m.UnattendedPct != nil || m.CycleMedianHours != nil || m.CycleP90Hours != nil || m.ExceptionPct != nil {
		t.Fatalf("4 cases must not become percentages: %+v", m)
	}
	if Measure(nil, nil).Cases != 0 || !Measure(nil, nil).Few {
		t.Error("nothing is few")
	}
}

func TestMeasureDeadline(t *testing.T) {
	target := 4.0
	m := Measure(outs(8, func(i int) float64 { return float64(i + 1) }, nil), &target) // 1..8 h: 4 of 8 inside 4 h
	if m.OnTimeCases != 8 || f(m.OnTimePct) != 50 {
		t.Fatalf("on time = %d cases %v", m.OnTimeCases, f(m.OnTimePct))
	}
	few := Measure(outs(3, func(int) float64 { return 1 }, nil), &target)
	if few.OnTimePct != nil {
		t.Error("3 cases against a deadline is not a percentage")
	}
}

func TestPercentile(t *testing.T) {
	s := []float64{1, 2, 3, 4, 5}
	if Percentile(s, 90) != 5 || Percentile(s, 50) != 3 || Percentile(s, 0) != 1 || Percentile(nil, 90) != 0 {
		t.Error("nearest rank")
	}
}

func TestTrend(t *testing.T) {
	now := Measure(outs(10, func(int) float64 { return 2 }, nil), nil)
	before := Measure(outs(10, func(int) float64 { return 4 }, func(i int, o *Outcome) {
		if i < 4 {
			o.Unattended, o.Exception = false, true
		}
	}), nil)
	tr := TrendOf(now, before)
	if tr == nil || f(tr.CyclePct) != -50 || f(tr.UnattendedPoint) != 40 || f(tr.ExceptionPoint) != -40 {
		t.Fatalf("trend = %+v", tr)
	}
	if TrendOf(now, Measure(outs(2, func(int) float64 { return 4 }, nil), nil)) != nil {
		t.Error("no trend against a thin period")
	}
}

func TestBaselineValidate(t *testing.T) {
	ok := Baseline{Office: "ventas", Kind: AllKind, BaselineHours: 72, Note: " antes tardábamos 3 días "}
	if err := ok.Validate(); err != nil || ok.Note != "antes tardábamos 3 días" {
		t.Fatalf("valid = %v %q", err, ok.Note)
	}
	zero := 0.0
	z := Baseline{Office: "a", Kind: "k", BaselineHours: 5, TargetHours: &zero}
	if err := z.Validate(); err != nil || z.TargetHours != nil {
		t.Errorf("target 0 clears it: %v %v", err, z.TargetHours)
	}
	for name, b := range map[string]Baseline{
		"no hours":   {Office: "a", Kind: "k"},
		"negative":   {Office: "a", Kind: "k", BaselineHours: -1},
		"too long":   {Office: "a", Kind: "k", BaselineHours: MaxBaselineHours + 1},
		"no kind":    {Office: "a", BaselineHours: 1},
		"no office":  {Kind: "k", BaselineHours: 1},
		"long note":  {Office: "a", Kind: "k", BaselineHours: 1, Note: string(make([]rune, 300))},
		"bad target": {Office: "a", Kind: "k", BaselineHours: 1, TargetHours: ptr(-3)},
	} {
		if err := b.Validate(); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("%s: %v", name, err)
		}
	}
}

func ptr(v float64) *float64 { return &v }

func TestUsageDetailValidate(t *testing.T) {
	off := UsageDetail{Enabled: false, LegalBasis: "ignored"}
	if err := off.Validate(); err != nil || off.LegalBasis != "" {
		t.Fatalf("off = %v %q", err, off.LegalBasis)
	}
	if err := (&UsageDetail{Enabled: true, LegalBasis: "  corto "}).Validate(); !errors.Is(err, domain.ErrInvalid) {
		t.Errorf("enabling without a real legal basis must fail: %v", err)
	}
	on := UsageDetail{Enabled: true, LegalBasis: " Acuerdo con la representación de los trabajadores, acta 12 "}
	if err := on.Validate(); err != nil || on.LegalBasis[0] == ' ' {
		t.Errorf("on = %v", err)
	}
}

func TestComputeGroupsAndBaseline(t *testing.T) {
	wf := "factura"
	var tasks []domain.Task
	for i := 0; i < 6; i++ { // current period: ventas, agent a1, workflow, 12 h each
		tasks = append(tasks, task("n"+string(rune('a'+i)), "a1", domain.TaskDone, t0.Add(time.Duration(i)*time.Hour), 12, func(x *domain.Task) { x.WorkflowID = &wf; x.OfficeID = "ventas" }))
	}
	for i := 0; i < 2; i++ { // another office, too few
		tasks = append(tasks, task("o"+string(rune('a'+i)), "a2", domain.TaskDone, t0, 1, func(x *domain.Task) { x.OfficeID = "legal" }))
	}
	tasks = append(tasks, task("z", "a1", domain.TaskDone, t0.AddDate(0, 0, -100), 1, func(x *domain.Task) { x.OfficeID = "ventas" })) // outside both periods
	target := 24.0
	in := In{Tasks: tasks, From: t0.AddDate(0, 0, -10), To: t0.AddDate(0, 0, 20),
		OfficeOf: func(id string) string {
			if id == "" {
				return "general"
			}
			return id
		},
		AgentName: func(id string) string { return "Agente " + id }, KindName: func(k string) string { return "Tipo " + k },
		Baselines: []Baseline{{Office: "ventas", Kind: "factura", BaselineHours: 72, TargetHours: &target}, {Office: "ventas", Kind: "otro", BaselineHours: 5}},
		Offices:   []OfficeRef{{ID: "ventas", Name: "Ventas"}, {ID: "legal", Name: "Legal"}, {ID: "priv", Name: "Privada", CountsOnly: true}},
	}
	rep := Compute(in)
	if len(rep) != 3 {
		t.Fatalf("departments = %d", len(rep))
	}
	v := rep[0]
	if v.Measures.Cases != 6 || f(v.Measures.CycleMedianHours) != 12 || len(v.Agents) != 1 || v.Agents[0].Name != "Agente a1" {
		t.Fatalf("ventas = %+v", v.Measures)
	}
	if len(v.Kinds) != 2 {
		t.Fatalf("kinds = %+v", v.Kinds)
	}
	k := v.Kinds[0]
	if k.ID != "factura" || k.Baseline == nil || f(k.Baseline.ChangePct) != -83.3 || f(k.Measures.OnTimePct) != 100 {
		t.Errorf("kind = %+v baseline %+v", k.Measures, k.Baseline)
	}
	if v.Kinds[1].ID != "otro" || v.Kinds[1].Measures.Cases != 0 || v.Kinds[1].Baseline == nil || v.Kinds[1].Baseline.ChangePct != nil {
		t.Errorf("a baseline without work still shows, with no change: %+v", v.Kinds[1])
	}
	if v.Baseline != nil {
		t.Error("the department has no baseline of all its work")
	}
	l := rep[1]
	if !l.Measures.Few || l.Measures.CycleMedianHours != nil || l.Trend != nil {
		t.Errorf("legal must say few cases: %+v", l.Measures)
	}
	if p := rep[2]; !p.CountsOnly || len(p.Agents) != 0 || len(p.Kinds) != 0 {
		t.Errorf("private = %+v", p)
	}
}
