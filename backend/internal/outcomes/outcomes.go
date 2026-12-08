// Package outcomes measures the RESULT of the work of the agents, not the activity: how long a piece of work takes from
// the request to the delivered result, how much of it needs no person to touch it, how much goes wrong or comes back,
// and whether it arrives in time. It is computed per agent, per department and per kind of work (the workflow of the
// task) and compared with the baseline the leader of the department entered for that kind of work ("before the agent
// we took 3 days"). Without a baseline there is only a trend against the previous period: nothing here estimates time or
// money saved, and nothing assumes minutes per task.
//
// How a finished task is read (pure, from the task and its approvals; see Classify):
//   - counted: status done or failed, finished inside the period, with an agent, not skipped or omitted;
//   - cycle time: finished - created, for done tasks;
//   - exception: failed, or a person rejected an approval of it, or the quality review said "fail";
//   - rework (sent back): the quality review asked to redo it (verdict "rework" or reworks > 0) or it needed a retry;
//   - resolved without intervention: done, and neither an exception nor rework. An approval a person accepted as it
//     was does not break it (they decided, they did not edit); a standing permission asks nobody.
//
// Small samples are never turned into percentages: below MinCases the derived figures are nil and the screen says
// "pocos casos todavía".
package outcomes

import (
	"fmt"
	"math"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
)

const (
	// MinCases is the least number of finished tasks before a rate, a median or a trend is shown.
	MinCases          = 5
	DefaultWindowDays = 30
	MaxWindowDays     = 180
	// AllKind is the baseline of all the work of a department (tasks that do not come from a workflow).
	AllKind = "all"
	// MaxBaselineHours is one year.
	MaxBaselineHours = 24 * 365
	maxNote          = 200
)

// Outcome is what one finished task says. Counted is false for the tasks that are not measured at all.
type Outcome struct {
	Counted    bool
	Done       bool
	Exception  bool
	Reworked   bool
	Unattended bool // done with no exception and no rework
	CycleHours float64
	HasCycle   bool
}

// Classify reads one task. rejected says a person rejected an approval of the task.
func Classify(t domain.Task, rejected bool) Outcome {
	if t.AgentID == "" || (t.Status != domain.TaskDone && t.Status != domain.TaskFailed) {
		return Outcome{}
	}
	o := Outcome{Counted: true, Done: t.Status == domain.TaskDone}
	if t.Output != nil {
		if sk, _ := t.Output.Metrics["skipped"].(bool); sk {
			return Outcome{}
		}
		if hm, _ := t.Output.Metrics["helper_missing"].(bool); hm {
			return Outcome{}
		}
		if r := t.Output.Review; r != nil {
			switch {
			case r.Verdict == domain.VerdictFail:
				o.Exception = true
			case r.Reworks > 0 || r.Verdict != domain.VerdictPass:
				o.Reworked = true
			}
		}
		if metricInt(t.Output.Metrics["attempts"]) > 1 {
			o.Reworked = true
		}
	}
	if !o.Done || rejected {
		o.Exception = true
	}
	o.Unattended = o.Done && !o.Exception && !o.Reworked
	if o.Done && t.FinishedAt != nil && t.FinishedAt.After(t.CreatedAt) {
		o.CycleHours, o.HasCycle = t.FinishedAt.Sub(t.CreatedAt).Hours(), true
	}
	return o
}

func metricInt(v any) int {
	switch n := v.(type) {
	case int:
		return n
	case int64:
		return int(n)
	case float64:
		return int(n)
	}
	return 0
}

// Measures are the figures of a set of tasks. The derived ones are nil when there are too few cases.
type Measures struct {
	Cases      int  `json:"cases"`      // finished tasks counted
	Done       int  `json:"done"`       // delivered
	Unattended int  `json:"unattended"` // delivered with no person editing, rejecting or redoing
	Exceptions int  `json:"exceptions"` // failed, rejected or failed review
	Reworked   int  `json:"reworked"`   // results sent back
	Few        bool `json:"few"`        // fewer than MinCases: "pocos casos todavía"

	CycleMedianHours *float64 `json:"cycle_median_hours"`
	CycleP90Hours    *float64 `json:"cycle_p90_hours"`
	UnattendedPct    *float64 `json:"unattended_pct"`
	ExceptionPct     *float64 `json:"exception_pct"`
	ReworkPct        *float64 `json:"rework_pct"`

	// Deadline: only when the kind of work has a target time (OnTimeCases = delivered tasks measured against it).
	OnTimeCases int      `json:"on_time_cases"`
	OnTimePct   *float64 `json:"on_time_pct"`
}

func round(v float64, places int) float64 {
	p := math.Pow10(places)
	return math.Round(v*p) / p
}

func pct(n, total int) *float64 {
	v := round(float64(n)*100/float64(total), 1)
	return &v
}

func hoursPtr(v float64) *float64 { v = round(v, 2); return &v }

// Median of a sorted slice.
func median(s []float64) float64 {
	n := len(s)
	if n%2 == 1 {
		return s[n/2]
	}
	return (s[n/2-1] + s[n/2]) / 2
}

// Percentile by nearest rank on a sorted slice (p in 0..100).
func Percentile(s []float64, p float64) float64 {
	if len(s) == 0 {
		return 0
	}
	i := int(math.Ceil(p/100*float64(len(s)))) - 1
	return s[min(max(i, 0), len(s)-1)]
}

// Measure computes the figures of the outcomes of one group. target is the target time in hours of the kind of work
// (nil = none); with it, the share of delivered tasks inside it is also given.
func Measure(outs []Outcome, target *float64) Measures {
	var m Measures
	var cycles []float64
	onTime := 0
	for _, o := range outs {
		if !o.Counted {
			continue
		}
		m.Cases++
		if o.Done {
			m.Done++
		}
		if o.Unattended {
			m.Unattended++
		}
		if o.Exception {
			m.Exceptions++
		}
		if o.Reworked {
			m.Reworked++
		}
		if o.HasCycle {
			cycles = append(cycles, o.CycleHours)
			if target != nil {
				m.OnTimeCases++
				if o.CycleHours <= *target {
					onTime++
				}
			}
		}
	}
	m.Few = m.Cases < MinCases
	if !m.Few {
		m.UnattendedPct = pct(m.Unattended, m.Cases)
		m.ExceptionPct = pct(m.Exceptions, m.Cases)
		m.ReworkPct = pct(m.Reworked, m.Cases)
	}
	if len(cycles) >= MinCases {
		sort.Float64s(cycles)
		m.CycleMedianHours = hoursPtr(median(cycles))
		m.CycleP90Hours = hoursPtr(Percentile(cycles, 90))
	}
	if m.OnTimeCases >= MinCases {
		m.OnTimePct = pct(onTime, m.OnTimeCases)
	}
	return m
}

// Trend compares a period with the one before it. Every field is nil when either period has too few cases.
// Cycle is the change of the median in percent (negative = faster); the others are percentage points.
type Trend struct {
	CyclePct        *float64 `json:"cycle_pct"`
	UnattendedPoint *float64 `json:"unattended_points"`
	ExceptionPoint  *float64 `json:"exception_points"`
}

// TrendOf compares now with before; nil when there is nothing honest to say.
func TrendOf(now, before Measures) *Trend {
	var t Trend
	any := false
	if now.CycleMedianHours != nil && before.CycleMedianHours != nil && *before.CycleMedianHours > 0 {
		v := round((*now.CycleMedianHours-*before.CycleMedianHours)*100 / *before.CycleMedianHours, 1)
		t.CyclePct, any = &v, true
	}
	if now.UnattendedPct != nil && before.UnattendedPct != nil {
		v := round(*now.UnattendedPct-*before.UnattendedPct, 1)
		t.UnattendedPoint, any = &v, true
	}
	if now.ExceptionPct != nil && before.ExceptionPct != nil {
		v := round(*now.ExceptionPct-*before.ExceptionPct, 1)
		t.ExceptionPoint, any = &v, true
	}
	if !any {
		return nil
	}
	return &t
}

// Baseline is what the leader of a department says about a kind of work before the agents: how long it took
// (BaselineHours) and, optionally, the time it should take (TargetHours, the deadline of the kind of work).
type Baseline struct {
	Office        string    `json:"office"`
	Kind          string    `json:"kind"` // a workflow key, or AllKind
	BaselineHours float64   `json:"baseline_hours"`
	TargetHours   *float64  `json:"target_hours"`
	Note          string    `json:"note"`
	UpdatedBy     string    `json:"updated_by,omitempty"`
	UpdatedAt     time.Time `json:"updated_at"`
}

// Validate cleans and checks what a person typed.
func (b *Baseline) Validate() error {
	b.Office, b.Kind, b.Note = strings.TrimSpace(b.Office), strings.TrimSpace(b.Kind), strings.TrimSpace(b.Note)
	if b.Office == "" || b.Kind == "" || len(b.Kind) > 100 {
		return fmt.Errorf("%w: office and kind of work are required", domain.ErrInvalid)
	}
	if !(b.BaselineHours > 0) || b.BaselineHours > MaxBaselineHours || math.IsNaN(b.BaselineHours) {
		return fmt.Errorf("%w: the time before the agents must be more than 0 and at most a year", domain.ErrInvalid)
	}
	b.BaselineHours = round(b.BaselineHours, 2)
	if b.TargetHours != nil {
		v := *b.TargetHours
		switch {
		case math.IsNaN(v) || v < 0 || v > MaxBaselineHours:
			return fmt.Errorf("%w: the target time must be between 0 and a year", domain.ErrInvalid)
		case v == 0:
			b.TargetHours = nil
		default:
			v = round(v, 2)
			b.TargetHours = &v
		}
	}
	if len([]rune(b.Note)) > maxNote {
		return fmt.Errorf("%w: the note is too long (max %d characters)", domain.ErrInvalid, maxNote)
	}
	return nil
}

// BaselineView is a baseline next to what is measured now. ChangePct is (now - before) / before of the median cycle
// time (negative = faster than before); nil when the median is not there yet.
type BaselineView struct {
	BaselineHours float64    `json:"baseline_hours"`
	TargetHours   *float64   `json:"target_hours"`
	Note          string     `json:"note"`
	UpdatedAt     *time.Time `json:"updated_at,omitempty"`
	ChangePct     *float64   `json:"change_pct"`
}

func viewOf(b *Baseline, m Measures) *BaselineView {
	if b == nil {
		return nil
	}
	at := b.UpdatedAt
	v := &BaselineView{BaselineHours: b.BaselineHours, TargetHours: b.TargetHours, Note: b.Note, UpdatedAt: &at}
	if m.CycleMedianHours != nil {
		c := round((*m.CycleMedianHours-b.BaselineHours)*100/b.BaselineHours, 1)
		v.ChangePct = &c
	}
	return v
}

// Group is the outcome of one agent, one kind of work or one department.
type Group struct {
	ID       string        `json:"id"`
	Name     string        `json:"name"`
	Measures Measures      `json:"measures"`
	Trend    *Trend        `json:"trend"`
	Baseline *BaselineView `json:"baseline"`
}

// Dept is one department: its own figures, then per agent and per kind of work. CountsOnly leaves the agent and the
// kind rows out (a private department the viewer is not part of).
type Dept struct {
	Group
	CountsOnly bool    `json:"counts_only"`
	Agents     []Group `json:"agents"`
	Kinds      []Group `json:"kinds"`
}

// OfficeRef is a department to report.
type OfficeRef struct {
	ID         string
	Name       string
	CountsOnly bool
}

// In is everything the report needs.
type In struct {
	Tasks     []domain.Task
	Rejected  map[string]bool // task id -> a person rejected one of its approvals
	OfficeOf  func(taskOffice string) string
	Baselines []Baseline
	AgentName func(id string) string
	KindName  func(kind string) string
	From, To  time.Time
	Offices   []OfficeRef
}

type bucket struct {
	now, before []Outcome
}

func (b *bucket) add(o Outcome, previous bool) {
	if previous {
		b.before = append(b.before, o)
	} else {
		b.now = append(b.now, o)
	}
}

// KindOf is the kind of work of a task: its workflow, or "" when it did not come from one.
func KindOf(t domain.Task) string {
	if t.WorkflowID != nil {
		return strings.TrimSpace(*t.WorkflowID)
	}
	return ""
}

// Compute builds the report of the departments of in.Offices for [From, To), the period before it being the
// reference for the trend.
func Compute(in In) []Dept {
	span := in.To.Sub(in.From)
	prevFrom := in.From.Add(-span)
	bases := map[[2]string]*Baseline{}
	for i := range in.Baselines {
		b := &in.Baselines[i]
		bases[[2]string{b.Office, b.Kind}] = b
	}
	type deptAcc struct {
		all    bucket
		agents map[string]*bucket
		kinds  map[string]*bucket
	}
	accs := map[string]*deptAcc{}
	for _, o := range in.Offices {
		accs[o.ID] = &deptAcc{agents: map[string]*bucket{}, kinds: map[string]*bucket{}}
	}
	for _, t := range in.Tasks {
		if t.FinishedAt == nil || t.FinishedAt.Before(prevFrom) || !t.FinishedAt.Before(in.To) {
			continue
		}
		a := accs[in.OfficeOf(t.OfficeID)]
		if a == nil {
			continue
		}
		o := Classify(t, in.Rejected[t.ID])
		if !o.Counted {
			continue
		}
		previous := t.FinishedAt.Before(in.From)
		a.all.add(o, previous)
		ab := a.agents[t.AgentID]
		if ab == nil {
			ab = &bucket{}
			a.agents[t.AgentID] = ab
		}
		ab.add(o, previous)
		if k := KindOf(t); k != "" {
			kb := a.kinds[k]
			if kb == nil {
				kb = &bucket{}
				a.kinds[k] = kb
			}
			kb.add(o, previous)
		}
	}
	group := func(id, name string, b *bucket, base *Baseline) Group {
		var target *float64
		if base != nil {
			target = base.TargetHours
		}
		now := Measure(b.now, target)
		return Group{ID: id, Name: name, Measures: now, Trend: TrendOf(now, Measure(b.before, target)), Baseline: viewOf(base, now)}
	}
	var out []Dept
	for _, o := range in.Offices {
		a := accs[o.ID]
		d := Dept{Group: group(o.ID, o.Name, &a.all, bases[[2]string{o.ID, AllKind}]), CountsOnly: o.CountsOnly, Agents: []Group{}, Kinds: []Group{}}
		if !o.CountsOnly {
			for id, b := range a.agents {
				d.Agents = append(d.Agents, group(id, in.AgentName(id), b, nil))
			}
			for k, b := range a.kinds {
				d.Kinds = append(d.Kinds, group(k, in.KindName(k), b, bases[[2]string{o.ID, k}]))
			}
			// kinds that have a baseline but no work yet still show, so the leader sees what was entered
			for key, base := range bases {
				if key[0] == o.ID && key[1] != AllKind && a.kinds[key[1]] == nil {
					d.Kinds = append(d.Kinds, group(key[1], in.KindName(key[1]), &bucket{}, base))
				}
			}
			order := func(g []Group) {
				sort.Slice(g, func(i, j int) bool {
					if g[i].Measures.Cases != g[j].Measures.Cases {
						return g[i].Measures.Cases > g[j].Measures.Cases
					}
					return g[i].ID < g[j].ID
				})
			}
			order(d.Agents)
			order(d.Kinds)
		}
		out = append(out, d)
	}
	return out
}
