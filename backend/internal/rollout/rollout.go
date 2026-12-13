// Package rollout is the deployment by waves (docs/auditoria-negocio/adopcion-y-despliegue.md #8). Dirección plans
// waves of departments (wave 1 the pilot, wave 2 ...), every department passes a readiness checklist before its wave
// starts, and the jump from one wave to the next is a recorded go / no-go decision taken with the measured results of
// the wave (adoption, quality, incidents, cost).
//
// The gate: once the first wave has started, a department that is not in a started wave (or whose branch is not) cannot
// be used by its people: the chat, the assistant and the requests refuse with a clear message. Before any wave starts
// nothing is gated, so organizations that never plan waves keep working as always. General (the whole company) is never
// gated. Dirección (people with the business function or admins) is never gated: they plan and run the deployment.
package rollout

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"slices"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Wave states.
const (
	WavePlanned   = "planned"
	WaveActive    = "active"    // started: its departments can be used, its results are measured
	WaveCompleted = "completed" // a go decision was taken: the next wave may start; its departments stay in use
)

// Decision kinds.
const (
	DecStart = "start"
	DecGo    = "go"
	DecNoGo  = "no_go"
)

// Readiness items every department of a wave must have before the wave starts.
const (
	ItemLeader     = "leader_named"        // a leader is named: verified from the org chart, never attested
	ItemRules      = "rules_set"           // the department's rules (approvals, limits) are set
	ItemTraining   = "training_done"       // the leader and the champions took the training
	ItemConnectors = "connectors_approved" // the connectors the department will use were approved by the platform's admin
)

// Items is the checklist, in order.
var Items = []string{ItemLeader, ItemRules, ItemTraining, ItemConnectors}

// MinOverrideReason is the shortest written reason of a decision.
const MinOverrideReason = 10

var (
	ErrNotFound   = fmt.Errorf("%w: wave or department not found", domain.ErrNotFound)
	ErrNotReady   = fmt.Errorf("%w: a department of the wave is not ready", domain.ErrConflict)
	ErrCriteria   = fmt.Errorf("%w: the wave does not meet its criteria", domain.ErrConflict)
	ErrPrevWave   = fmt.Errorf("%w: the previous wave has no go decision", domain.ErrConflict)
	ErrObserving  = fmt.Errorf("%w: the wave is still in its observation period", domain.ErrConflict)
	ErrSeparation = fmt.Errorf("%w: the person who started the wave cannot also decide it", domain.ErrForbidden)
	_             = errors.New
)

// NotInWaveError is what the people of a department that is not in a started wave read.
type NotInWaveError struct {
	Dept string
	Name string
	// State is "not_included" (no wave) or "planned" (its wave has not started).
	State string
}

func (e *NotInWaveError) Error() string {
	name := e.Name
	if name == "" {
		name = "tu departamento"
	}
	if e.State == WavePlanned {
		return fmt.Sprintf("%s todavía no ha empezado: su oleada del despliegue aún no arranca. Dirección te avisará cuando puedas usarlo.", capital(name))
	}
	return fmt.Sprintf("%s todavía no está incluido en una oleada del despliegue. Dirección te avisará cuando puedas usarlo.", capital(name))
}

// Is makes the error a forbidden one for the HTTP layer.
func (e *NotInWaveError) Is(target error) bool { return target == domain.ErrForbidden }

func capital(s string) string {
	if s == "" {
		return s
	}
	r := []rune(s)
	return strings.ToUpper(string(r[:1])) + string(r[1:])
}

// Criteria are the entry criteria to move on to the next wave, measured on the wave's departments over the
// observation period. A zero value (nil for incidents) switches that criterion off.
type Criteria struct {
	ObserveDays      int     `json:"observe_days"`        // days the wave must run before the decision (default 14)
	MinAdoptionPct   float64 `json:"min_adoption_pct"`    // people who used it / people with access, 0..100
	MaxRejectionPct  float64 `json:"max_rejection_pct"`   // approvals rejected of those decided, 0..100 (quality)
	MaxIncidents     *int    `json:"max_incidents"`       // blocked tool uses and refused chats; nil = off
	MaxCostPerPerson float64 `json:"max_cost_per_person"` // in the contract's currency, per active person
}

// Validate checks what Dirección typed.
func (c Criteria) Validate() error {
	if c.ObserveDays < 0 || c.ObserveDays > 365 {
		return fmt.Errorf("%w: the observation period must be between 0 and 365 days", domain.ErrInvalid)
	}
	for _, p := range []float64{c.MinAdoptionPct, c.MaxRejectionPct} {
		if p < 0 || p > 100 {
			return fmt.Errorf("%w: percentages go from 0 to 100", domain.ErrInvalid)
		}
	}
	if c.MaxIncidents != nil && *c.MaxIncidents < 0 || c.MaxCostPerPerson < 0 {
		return fmt.Errorf("%w: incidents and cost cannot be negative", domain.ErrInvalid)
	}
	return nil
}

func (c Criteria) days() int {
	if c.ObserveDays <= 0 {
		return 14
	}
	return c.ObserveDays
}

// Wave is one group of departments that enters together.
type Wave struct {
	ID           string     `json:"id"`
	Seq          int        `json:"seq"`
	Name         string     `json:"name"`
	Status       string     `json:"status"`
	PlannedStart string     `json:"planned_start,omitempty"` // YYYY-MM-DD
	Criteria     Criteria   `json:"criteria"`
	CreatedBy    string     `json:"created_by"`
	CreatedAt    time.Time  `json:"created_at"`
	StartedAt    *time.Time `json:"started_at,omitempty"`
	StartedBy    string     `json:"started_by,omitempty"`
	CompletedAt  *time.Time `json:"completed_at,omitempty"`
}

// Assignment puts a department in a wave.
type Assignment struct {
	DeptID string    `json:"dept_id"`
	WaveID string    `json:"wave_id"`
	By     string    `json:"by"`
	At     time.Time `json:"at"`
}

// Readiness is one item of the checklist of a department.
type Readiness struct {
	DeptID string    `json:"dept_id"`
	Item   string    `json:"item"`
	Done   bool      `json:"done"`
	Note   string    `json:"note,omitempty"`
	By     string    `json:"by,omitempty"`
	At     time.Time `json:"at"`
}

// CriterionResult is one criterion measured.
type CriterionResult struct {
	Key    string  `json:"key"`
	Target float64 `json:"target"`
	Actual float64 `json:"actual"`
	Met    bool    `json:"met"`
}

// Decision is the record of a start or of a go / no-go.
type Decision struct {
	ID       string            `json:"id"`
	WaveID   string            `json:"wave_id"`
	Kind     string            `json:"kind"`
	Reason   string            `json:"reason,omitempty"`
	Override bool              `json:"override,omitempty"` // went on although a criterion was not met
	Results  []CriterionResult `json:"results,omitempty"`
	Actor    string            `json:"actor"`
	At       time.Time         `json:"at"`
}

// State is everything one organization has planned.
type State struct {
	Waves       []Wave
	Assignments []Assignment
	Readiness   []Readiness
	Decisions   []Decision
}

// Store keeps the plan.
type Store interface {
	Load(ctx context.Context, org string) (State, error)
	PutWave(ctx context.Context, org string, w Wave) error
	// Transition moves a wave from one status to another atomically (false when it was not in from), storing w.
	Transition(ctx context.Context, org string, from string, w Wave) (bool, error)
	PutAssignment(ctx context.Context, org string, a Assignment) error
	DeleteAssignment(ctx context.Context, org, dept string) error
	PutReadiness(ctx context.Context, org string, r Readiness) error
	AddDecision(ctx context.Context, org string, d Decision) error
}

// Tree is what the service reads of the org chart.
type Tree interface {
	// Dept reports whether the department exists and, when it does, its name and its parent ("" at the root).
	Dept(ctx context.Context, org, id string) (name, parent string, ok bool)
	// HasLeader reports whether a person leads the department.
	HasLeader(ctx context.Context, org, id string) bool
	// Offices are the departments (not General) the person belongs to.
	Offices(ctx context.Context, org, person string) []string
	// Direction reports whether the person is part of the direction (never gated).
	Direction(ctx context.Context, org, person string) bool
}

// DeptMetrics are the measures of the departments over the observation period.
type DeptMetrics struct {
	People           int     `json:"people"`
	ActivePeople     int     `json:"active_people"`
	Requests         int     `json:"requests"`
	ApprovalsDecided int     `json:"approvals_decided"`
	Rejected         int     `json:"rejected"`
	Incidents        int     `json:"incidents"`
	Cost             float64 `json:"cost"` // contract currency
}

// Metrics reads the existing data (audit trail, approvals, usage).
type Metrics interface {
	Measure(ctx context.Context, org string, depts []string, from, to time.Time) (DeptMetrics, error)
}

// Service plans and runs the waves.
type Service struct {
	Store   Store
	Tree    Tree
	Metrics Metrics // optional: without it the criteria cannot be measured and a go needs an override
	Audit   func(ctx context.Context, org, action, id string, d map[string]any)
	Now     func() time.Time

	mu    sync.Mutex // serializes the transitions of one process; the store makes them atomic across processes
	cache sync.Map   // org -> *snap
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) audit(ctx context.Context, org, action, id string, d map[string]any) {
	if s.Audit != nil {
		s.Audit(ctx, org, action, id, d)
	}
}

func newID(prefix string) string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return prefix + hex.EncodeToString(b)
}

func (s *Service) forget(org string) { s.cache.Delete(org) }

func validDate(d string) error {
	if d == "" {
		return nil
	}
	if _, err := time.Parse("2006-01-02", d); err != nil {
		return fmt.Errorf("%w: the planned date must look like 2027-03-01", domain.ErrInvalid)
	}
	return nil
}

// CreateWave plans a new wave at the end of the sequence.
func (s *Service) CreateWave(ctx context.Context, org, name, plannedStart string, c Criteria, by string) (Wave, error) {
	name = strings.TrimSpace(name)
	if name == "" || len([]rune(name)) > 80 {
		return Wave{}, fmt.Errorf("%w: the wave needs a name of up to 80 letters", domain.ErrInvalid)
	}
	if err := c.Validate(); err != nil {
		return Wave{}, err
	}
	if err := validDate(plannedStart); err != nil {
		return Wave{}, err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	st, err := s.Store.Load(ctx, org)
	if err != nil {
		return Wave{}, err
	}
	seq := 1
	for _, w := range st.Waves {
		seq = max(seq, w.Seq+1)
	}
	w := Wave{ID: newID("wv_"), Seq: seq, Name: name, Status: WavePlanned, PlannedStart: plannedStart, Criteria: c, CreatedBy: by, CreatedAt: s.now()}
	if err := s.Store.PutWave(ctx, org, w); err != nil {
		return Wave{}, err
	}
	s.audit(ctx, org, "rollout.wave_created", w.ID, map[string]any{"seq": w.Seq, "name": name})
	return w, nil
}

func find(st State, id string) (Wave, bool) {
	for _, w := range st.Waves {
		if w.ID == id {
			return w, true
		}
	}
	return Wave{}, false
}

// UpdateWave edits a wave that has not started.
func (s *Service) UpdateWave(ctx context.Context, org, id, name, plannedStart string, c Criteria, by string) (Wave, error) {
	if err := c.Validate(); err != nil {
		return Wave{}, err
	}
	if err := validDate(plannedStart); err != nil {
		return Wave{}, err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	st, err := s.Store.Load(ctx, org)
	if err != nil {
		return Wave{}, err
	}
	w, ok := find(st, id)
	if !ok {
		return Wave{}, ErrNotFound
	}
	if w.Status != WavePlanned {
		return Wave{}, fmt.Errorf("%w: a wave that already started cannot be changed", domain.ErrConflict)
	}
	if n := strings.TrimSpace(name); n != "" {
		w.Name = n
	}
	if plannedStart != "" {
		w.PlannedStart = plannedStart
	}
	w.Criteria = c
	if err := s.Store.PutWave(ctx, org, w); err != nil {
		return Wave{}, err
	}
	s.audit(ctx, org, "rollout.wave_updated", w.ID, map[string]any{"by": by})
	return w, nil
}

// Assign puts a department in a wave. A department that is already in use (its wave started) cannot be moved; a
// department can be added to a started wave only when its checklist is complete.
func (s *Service) Assign(ctx context.Context, org, waveID, dept, by string) error {
	name, _, ok := s.Tree.Dept(ctx, org, dept)
	if !ok || dept == "" {
		return fmt.Errorf("%w: that department does not exist", domain.ErrNotFound)
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	st, err := s.Store.Load(ctx, org)
	if err != nil {
		return err
	}
	w, ok := find(st, waveID)
	if !ok {
		return ErrNotFound
	}
	if w.Status == WaveCompleted {
		return fmt.Errorf("%w: that wave is already completed", domain.ErrConflict)
	}
	for _, a := range st.Assignments {
		if a.DeptID != dept {
			continue
		}
		if cur, _ := find(st, a.WaveID); cur.Status != WavePlanned && a.WaveID != waveID {
			return fmt.Errorf("%w: %s is already in use in another wave", domain.ErrConflict, name)
		}
	}
	if w.Status == WaveActive {
		if missing := s.missing(ctx, org, st, []string{dept}); len(missing) > 0 {
			return fmt.Errorf("%w: %s", ErrNotReady, strings.Join(missing, "; "))
		}
	}
	if err := s.Store.PutAssignment(ctx, org, Assignment{DeptID: dept, WaveID: waveID, By: by, At: s.now()}); err != nil {
		return err
	}
	s.forget(org)
	s.audit(ctx, org, "rollout.dept_assigned", dept, map[string]any{"wave": waveID, "by": by})
	return nil
}

// Unassign takes a department out of a wave that has not started.
func (s *Service) Unassign(ctx context.Context, org, dept string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	st, err := s.Store.Load(ctx, org)
	if err != nil {
		return err
	}
	for _, a := range st.Assignments {
		if a.DeptID == dept {
			if w, _ := find(st, a.WaveID); w.Status != WavePlanned {
				return fmt.Errorf("%w: a department already in use cannot be taken out of its wave", domain.ErrConflict)
			}
			s.forget(org)
			return s.Store.DeleteAssignment(ctx, org, dept)
		}
	}
	return ErrNotFound
}

// SetReadiness records one item of the checklist. The leader is verified from the org chart and cannot be attested.
func (s *Service) SetReadiness(ctx context.Context, org, dept, item string, done bool, note, by string) error {
	if _, _, ok := s.Tree.Dept(ctx, org, dept); !ok {
		return fmt.Errorf("%w: that department does not exist", domain.ErrNotFound)
	}
	if !slices.Contains(Items, item) {
		return fmt.Errorf("%w: unknown checklist item", domain.ErrInvalid)
	}
	if item == ItemLeader {
		return fmt.Errorf("%w: the leader is read from the org chart: name them there", domain.ErrInvalid)
	}
	if len([]rune(note)) > 300 {
		return fmt.Errorf("%w: the note is too long", domain.ErrInvalid)
	}
	if err := s.Store.PutReadiness(ctx, org, Readiness{DeptID: dept, Item: item, Done: done, Note: strings.TrimSpace(note), By: by, At: s.now()}); err != nil {
		return err
	}
	s.audit(ctx, org, "rollout.readiness_set", dept, map[string]any{"item": item, "done": done, "by": by})
	return nil
}

// checklist is the checklist of a department as it stands now (the leader item is computed).
func (s *Service) checklist(ctx context.Context, org string, st State, dept string) []Readiness {
	by := map[string]Readiness{}
	for _, r := range st.Readiness {
		if r.DeptID == dept {
			by[r.Item] = r
		}
	}
	out := make([]Readiness, 0, len(Items))
	for _, it := range Items {
		r := by[it]
		r.DeptID, r.Item = dept, it
		if it == ItemLeader {
			r.Done = s.Tree.HasLeader(ctx, org, dept)
		}
		out = append(out, r)
	}
	return out
}

func (s *Service) missing(ctx context.Context, org string, st State, depts []string) []string {
	var out []string
	for _, d := range depts {
		name, _, _ := s.Tree.Dept(ctx, org, d)
		var todo []string
		for _, r := range s.checklist(ctx, org, st, d) {
			if !r.Done {
				todo = append(todo, r.Item)
			}
		}
		if len(todo) > 0 {
			out = append(out, name+" ("+strings.Join(todo, ", ")+")")
		}
	}
	return out
}

func deptsOf(st State, wave string) []string {
	var out []string
	for _, a := range st.Assignments {
		if a.WaveID == wave {
			out = append(out, a.DeptID)
		}
	}
	slices.Sort(out)
	return out
}

// Start opens a wave: every earlier wave must have a go decision, the wave needs departments and every one of them a
// complete checklist.
func (s *Service) Start(ctx context.Context, org, id, by string) (Wave, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	st, err := s.Store.Load(ctx, org)
	if err != nil {
		return Wave{}, err
	}
	w, ok := find(st, id)
	if !ok {
		return Wave{}, ErrNotFound
	}
	if w.Status != WavePlanned {
		return Wave{}, fmt.Errorf("%w: the wave already started", domain.ErrConflict)
	}
	for _, o := range st.Waves {
		if o.Seq < w.Seq && o.Status != WaveCompleted {
			return Wave{}, ErrPrevWave
		}
	}
	depts := deptsOf(st, id)
	if len(depts) == 0 {
		return Wave{}, fmt.Errorf("%w: the wave has no departments", domain.ErrConflict)
	}
	if missing := s.missing(ctx, org, st, depts); len(missing) > 0 {
		return Wave{}, fmt.Errorf("%w: %s", ErrNotReady, strings.Join(missing, "; "))
	}
	now := s.now()
	nw := w
	nw.Status, nw.StartedAt, nw.StartedBy = WaveActive, &now, by
	moved, err := s.Store.Transition(ctx, org, WavePlanned, nw)
	if err != nil {
		return Wave{}, err
	}
	if !moved {
		return Wave{}, fmt.Errorf("%w: the wave already started", domain.ErrConflict)
	}
	_ = s.Store.AddDecision(ctx, org, Decision{ID: newID("rd_"), WaveID: id, Kind: DecStart, Actor: by, At: now})
	s.forget(org)
	s.audit(ctx, org, "rollout.wave_started", id, map[string]any{"by": by, "departments": depts})
	return nw, nil
}

// Evaluate measures the wave against its criteria.
func (s *Service) Evaluate(ctx context.Context, org string, w Wave, depts []string) (DeptMetrics, []CriterionResult, error) {
	if s.Metrics == nil || w.StartedAt == nil {
		return DeptMetrics{}, nil, fmt.Errorf("%w: the results of the wave cannot be measured", domain.ErrConflict)
	}
	m, err := s.Metrics.Measure(ctx, org, depts, *w.StartedAt, s.now())
	if err != nil {
		return DeptMetrics{}, nil, err
	}
	c := w.Criteria
	var out []CriterionResult
	if c.MinAdoptionPct > 0 {
		a := 0.0
		if m.People > 0 {
			a = 100 * float64(m.ActivePeople) / float64(m.People)
		}
		out = append(out, CriterionResult{Key: "adoption", Target: c.MinAdoptionPct, Actual: round(a, 10), Met: a >= c.MinAdoptionPct})
	}
	if c.MaxRejectionPct > 0 {
		r := 0.0
		if m.ApprovalsDecided > 0 {
			r = 100 * float64(m.Rejected) / float64(m.ApprovalsDecided)
		}
		out = append(out, CriterionResult{Key: "quality", Target: c.MaxRejectionPct, Actual: round(r, 10), Met: r <= c.MaxRejectionPct})
	}
	if c.MaxIncidents != nil {
		out = append(out, CriterionResult{Key: "incidents", Target: float64(*c.MaxIncidents), Actual: float64(m.Incidents), Met: m.Incidents <= *c.MaxIncidents})
	}
	if c.MaxCostPerPerson > 0 {
		pp := 0.0
		if m.ActivePeople > 0 {
			pp = m.Cost / float64(m.ActivePeople)
		}
		out = append(out, CriterionResult{Key: "cost", Target: c.MaxCostPerPerson, Actual: round(pp, 100), Met: pp <= c.MaxCostPerPerson})
	}
	return m, out, nil
}

func round(f, scale float64) float64 { return float64(int64(f*scale+0.5)) / scale }

// Decide records the go / no-go of an active wave. A go needs the observation period to have run and every criterion
// met; otherwise it takes override = true, recorded with the figures. The decision always carries a written reason.
// The person who started the wave does not take the decision on it.
func (s *Service) Decide(ctx context.Context, org, id, kind, reason string, override bool, by string) (Wave, Decision, error) {
	if kind != DecGo && kind != DecNoGo {
		return Wave{}, Decision{}, fmt.Errorf("%w: the decision is go or no_go", domain.ErrInvalid)
	}
	reason = strings.TrimSpace(reason)
	if len([]rune(reason)) < MinOverrideReason {
		return Wave{}, Decision{}, fmt.Errorf("%w: write the reason of the decision (at least %d letters)", domain.ErrInvalid, MinOverrideReason)
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	st, err := s.Store.Load(ctx, org)
	if err != nil {
		return Wave{}, Decision{}, err
	}
	w, ok := find(st, id)
	if !ok {
		return Wave{}, Decision{}, ErrNotFound
	}
	if w.Status != WaveActive {
		return Wave{}, Decision{}, fmt.Errorf("%w: only a wave in progress is decided", domain.ErrConflict)
	}
	if w.StartedBy != "" && w.StartedBy == by {
		return Wave{}, Decision{}, ErrSeparation
	}
	now := s.now()
	d := Decision{ID: newID("rd_"), WaveID: id, Kind: kind, Reason: reason, Actor: by, At: now}
	nw := w
	_, res, merr := s.Evaluate(ctx, org, w, deptsOf(st, id))
	d.Results = res
	if kind == DecGo {
		met := merr == nil
		for _, r := range res {
			met = met && r.Met
		}
		observed := now.Sub(*w.StartedAt) >= time.Duration(w.Criteria.days())*24*time.Hour
		if !observed || !met {
			if !override {
				if !observed {
					return Wave{}, d, ErrObserving
				}
				return Wave{}, d, ErrCriteria
			}
			d.Override = true
		}
		nw.Status, nw.CompletedAt = WaveCompleted, &now
		moved, err := s.Store.Transition(ctx, org, WaveActive, nw)
		if err != nil {
			return Wave{}, d, err
		}
		if !moved {
			return Wave{}, d, fmt.Errorf("%w: the wave was decided meanwhile", domain.ErrConflict)
		}
	}
	if err := s.Store.AddDecision(ctx, org, d); err != nil {
		return Wave{}, d, err
	}
	s.forget(org)
	s.audit(ctx, org, "rollout.wave_"+kind, id, map[string]any{"by": by, "override": d.Override, "reason": reason})
	return nw, d, nil
}

// DeptView is a department in the plan.
type DeptView struct {
	DeptID    string      `json:"dept_id"`
	Name      string      `json:"name"`
	Checklist []Readiness `json:"checklist"`
	Ready     bool        `json:"ready"`
}

// WaveView is a wave with its departments and, when it runs, its results.
type WaveView struct {
	Wave
	Depts    []DeptView        `json:"departments"`
	Metrics  *DeptMetrics      `json:"metrics,omitempty"`
	Results  []CriterionResult `json:"results,omitempty"`
	CanStart bool              `json:"can_start"`
}

// Overview is what Dirección reads.
type Overview struct {
	Waves     []WaveView `json:"waves"`
	Decisions []Decision `json:"decisions"`
	Enabled   bool       `json:"enabled"` // a wave started: the departments outside a started wave are closed
	Items     []string   `json:"items"`
}

// Overview builds the plan with the checklists and the live results.
func (s *Service) Overview(ctx context.Context, org string) (Overview, error) {
	st, err := s.Store.Load(ctx, org)
	if err != nil {
		return Overview{}, err
	}
	waves := slices.Clone(st.Waves)
	slices.SortFunc(waves, func(a, b Wave) int { return a.Seq - b.Seq })
	ov := Overview{Items: Items, Decisions: st.Decisions, Waves: []WaveView{}}
	if ov.Decisions == nil {
		ov.Decisions = []Decision{}
	}
	prevDone := true
	for _, w := range waves {
		v := WaveView{Wave: w, Depts: []DeptView{}}
		ds := deptsOf(st, w.ID)
		ready := len(ds) > 0
		for _, d := range ds {
			name, _, _ := s.Tree.Dept(ctx, org, d)
			cl := s.checklist(ctx, org, st, d)
			ok := true
			for _, r := range cl {
				ok = ok && r.Done
			}
			ready = ready && ok
			v.Depts = append(v.Depts, DeptView{DeptID: d, Name: name, Checklist: cl, Ready: ok})
		}
		v.CanStart = w.Status == WavePlanned && prevDone && ready
		if w.Status != WavePlanned {
			ov.Enabled = true
			if m, res, err := s.Evaluate(ctx, org, w, ds); err == nil {
				v.Metrics, v.Results = &m, res
			}
		}
		prevDone = prevDone && w.Status == WaveCompleted
		ov.Waves = append(ov.Waves, v)
	}
	return ov, nil
}
