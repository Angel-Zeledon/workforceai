package pilots

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"log/slog"
	"math"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/outcomes"
)

// Store is the persistence of the pilots. Everything is scoped to one organization.
type Store interface {
	Get(ctx context.Context, org, id string) (Pilot, error) // ErrNotFound when there is none
	List(ctx context.Context, org string) ([]Pilot, error)
	Put(ctx context.Context, org string, p Pilot) error
	// Reminded says whether the reminder of a tier was already sent; MarkReminded records it (false: somebody else did first).
	Reminded(ctx context.Context, org, pilotID, tier string) (bool, error)
	MarkReminded(ctx context.Context, org, pilotID, tier string, at time.Time) (bool, error)
}

// People knows the members of an organization (a person named in a pilot must be one of them, of THAT organization).
type People interface {
	// Member returns the display name of the user when they belong to the organization.
	Member(ctx context.Context, org, userID string) (string, bool)
}

// Tree knows the departments.
type Tree interface {
	Exists(ctx context.Context, org, office string) bool
	// Scope returns the departments and every department below them.
	Scope(ctx context.Context, org string, offices []string) (map[string]bool, error)
}

// Usage is what the named people and the departments of the pilot used.
type Usage struct {
	SpendUSD float64
	// People are the users (of the ones asked for) who used the platform in the window.
	People map[string]bool
}

// Metrics reads the data the platform already has.
type Metrics interface {
	Tasks(ctx context.Context, org string, scope map[string]bool, from, to time.Time) (outcomes.Measures, error)
	Usage(ctx context.Context, org string, scope map[string]bool, named []string, from, to time.Time) (Usage, error)
}

// Service holds the rules.
type Service struct {
	Store   Store
	People  People
	Tree    Tree
	Metrics Metrics
	// Remind tells the people who decide that a decision date is near (nil: the reminder is only recorded, audited and shown
	// in the list «Te necesitan» and the dashboard).
	Remind func(ctx context.Context, org string, p Pilot, tier string, daysLeft int)
	// OrgName (optional) gives the name of the company the owner must type to end a pilot with deletion.
	OrgName func(ctx context.Context, org string) (string, error)
	// OtherUse (optional) lists the reasons (Block constants) the company is used beyond the pilot: a paid plan, departments
	// outside the pilot in use. Without it a deletion is refused as unverified.
	OtherUse func(ctx context.Context, org string, p Pilot) ([]string, error)
	// Data (optional) carries out the data handling of the contract when a pilot ends (tenantdata lifecycle).
	Data DataEnder
	// Ended (optional) tells the people who decide, and the customer's administrators, what was decided and what happens to the data.
	Ended func(ctx context.Context, org string, p Pilot, res DataResult)
	// Audit writes an entry of the audit trail.
	Audit func(ctx context.Context, org, actor, action, id string, details map[string]any)
	Now   func() time.Time
	NewID func() string
	// OrgIDs lists the organizations for the scheduled reminders.
	OrgIDs func(ctx context.Context) ([]string, error)
	Logger *slog.Logger

	cacheMu sync.Mutex
	cache   map[string]gateEntry
}

type gateEntry struct {
	at   time.Time
	mode gateMode
	ok   map[string]bool
}

type gateMode int

const (
	gateOpen   gateMode = iota // no pilot restricts the organization
	gateNamed                  // only the named people
	gateClosed                 // a pilot ended: only administrators, to handle the data
)

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

// NowUTC is the clock of the service.
func (s *Service) NowUTC() time.Time { return s.now() }

func (s *Service) newID() string {
	if s.NewID != nil {
		return s.NewID()
	}
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

func (s *Service) audit(ctx context.Context, org, actor, action, id string, d map[string]any) {
	if s.Audit != nil {
		s.Audit(ctx, org, actor, action, id, d)
	}
}

func (s *Service) log() *slog.Logger {
	if s.Logger != nil {
		return s.Logger
	}
	return slog.Default()
}

// Input is what the direction types to create a pilot.
type Input struct {
	Name         string
	SponsorID    string
	StartDate    string
	DecisionDate string
	BudgetUSD    float64
	Offices      []string
	Participants []string // user ids
	Criteria     []CriterionInput
	Restrict     *bool // default true
	DataHandling string
	KeepDays     int
	Note         string
}

// CriterionInput is one success criterion typed by the direction.
type CriterionInput struct {
	Name      string
	Metric    string
	Direction string // only for a manual metric
	Target    float64
}

func clean(s string, n int) string {
	s = strings.Join(strings.Fields(s), " ")
	if r := []rune(s); len(r) > n {
		return string(r[:n])
	}
	return s
}

func parseDay(s string) (time.Time, bool) {
	t, err := time.Parse(dateLayout, strings.TrimSpace(s))
	return t, err == nil
}

func (s *Service) today() time.Time {
	t, _ := time.Parse(dateLayout, dayOf(s.now()))
	return t
}

func validCriteria(in []CriterionInput, newID func() string) ([]Criterion, error) {
	if len(in) == 0 {
		return nil, invalid("write at least one success criterion before the pilot starts")
	}
	if len(in) > MaxCriteria {
		return nil, invalid("at most %d criteria", MaxCriteria)
	}
	out := make([]Criterion, 0, len(in))
	for _, c := range in {
		name := clean(c.Name, NameMax)
		if name == "" {
			return nil, invalid("every criterion needs a name")
		}
		if !slices.Contains(MetricKinds, c.Metric) {
			return nil, invalid("choose what each criterion measures")
		}
		dir := DirectionOf(c.Metric)
		if c.Metric == MetricManual {
			if c.Direction != AtLeast && c.Direction != AtMost {
				return nil, invalid("say whether the value must be at least or at most the target")
			}
			dir = c.Direction
		}
		if math.IsNaN(c.Target) || math.IsInf(c.Target, 0) || c.Target < 0 || c.Target > 1e9 {
			return nil, invalid("the target of a criterion is not valid")
		}
		if strings.HasSuffix(c.Metric, "_pct") && c.Target > 100 {
			return nil, invalid("a percentage target is between 0 and 100")
		}
		if c.Target == 0 && dir == AtLeast {
			return nil, invalid("a target of zero proves nothing: write the figure that would convince the committee")
		}
		out = append(out, Criterion{ID: "cr_" + newID(), Name: name, Metric: c.Metric, Direction: dir, Target: c.Target})
	}
	return out, nil
}

// Create opens a pilot. The decision date must be in the future and the people named must belong to the organization.
func (s *Service) Create(ctx context.Context, org, actor string, in Input) (Pilot, error) {
	name := clean(in.Name, NameMax)
	if len([]rune(name)) < 3 {
		return Pilot{}, invalid("the pilot needs a name")
	}
	start, ok := parseDay(in.StartDate)
	if !ok {
		return Pilot{}, invalid("the start date must look like 2026-12-31")
	}
	decision, ok := parseDay(in.DecisionDate)
	if !ok {
		return Pilot{}, invalid("the decision date must look like 2026-12-31")
	}
	today := s.today()
	if start.Before(today) {
		return Pilot{}, invalid("the pilot cannot start in the past")
	}
	if start.After(today.AddDate(0, 0, MaxStartAheadDay)) {
		return Pilot{}, invalid("the start date is too far away")
	}
	if !decision.After(today) {
		return Pilot{}, invalid("the decision date must be in the future")
	}
	if decision.Sub(start) < MinPilotDays*24*time.Hour {
		return Pilot{}, invalid("a pilot lasts at least %d days", MinPilotDays)
	}
	if decision.Sub(start) > MaxPilotDays*24*time.Hour {
		return Pilot{}, invalid("a pilot lasts at most %d days; extend it later if it is worth it", MaxPilotDays)
	}
	if in.BudgetUSD < 0 || in.BudgetUSD > MaxBudgetUSD || math.IsNaN(in.BudgetUSD) {
		return Pilot{}, invalid("the budget of the pilot is not valid")
	}
	offs, err := s.cleanOffices(ctx, org, in.Offices)
	if err != nil {
		return Pilot{}, err
	}
	sponsorName, ok := s.People.Member(ctx, org, in.SponsorID)
	if !ok {
		return Pilot{}, invalid("the sponsor must be a person of the company")
	}
	people, err := s.cleanPeople(ctx, org, in.Participants)
	if err != nil {
		return Pilot{}, err
	}
	crit, err := validCriteria(in.Criteria, s.newID)
	if err != nil {
		return Pilot{}, err
	}
	dh, keep, err := cleanData(in.DataHandling, in.KeepDays)
	if err != nil {
		return Pilot{}, err
	}
	restrict := true
	if in.Restrict != nil {
		restrict = *in.Restrict
	}
	now := s.now()
	p := Pilot{ID: "pl_" + s.newID(), Name: name, SponsorID: in.SponsorID, SponsorName: sponsorName, Status: StatusOpen, StartDate: dayOf(start),
		DecisionDate: dayOf(decision), BudgetUSD: in.BudgetUSD, Offices: offs, Participants: people, Criteria: crit, RestrictAccess: restrict, DataHandling: dh,
		KeepDays: keep, Note: clean(in.Note, NoteMax), Decisions: []Decision{}, CreatedBy: actor, CreatedAt: now, UpdatedAt: now}
	if err := s.Store.Put(ctx, org, p); err != nil {
		return Pilot{}, err
	}
	s.forget(org)
	s.audit(ctx, org, actor, "pilot.created", p.ID, map[string]any{"name": p.Name, "sponsor": p.SponsorID, "offices": strings.Join(p.Offices, ","),
		"people": len(p.Participants), "start": p.StartDate, "decision": p.DecisionDate, "budget_usd": p.BudgetUSD, "criteria": len(p.Criteria)})
	return p, nil
}

func cleanData(handling string, keep int) (string, int, error) {
	if handling == "" {
		handling = DataKeep // deleting is never the default
	}
	if !slices.Contains(DataHandlings, handling) {
		return "", 0, invalid("choose what happens to the data when the pilot ends")
	}
	if keep == 0 {
		keep = DefaultKeepDays
	}
	if keep < 0 || keep > MaxKeepDays {
		return "", 0, invalid("the days to keep the data must be between 1 and %d", MaxKeepDays)
	}
	return handling, keep, nil
}

func (s *Service) cleanOffices(ctx context.Context, org string, in []string) ([]string, error) {
	var out []string
	for _, o := range in {
		o = strings.TrimSpace(o)
		if o == "" || slices.Contains(out, o) {
			continue
		}
		if s.Tree != nil && !s.Tree.Exists(ctx, org, o) {
			return nil, invalid("choose departments that exist")
		}
		out = append(out, o)
	}
	if len(out) == 0 {
		return nil, invalid("choose the department or departments of the pilot")
	}
	if len(out) > MaxOffices {
		return nil, invalid("a pilot covers at most %d departments", MaxOffices)
	}
	return out, nil
}

func (s *Service) cleanPeople(ctx context.Context, org string, ids []string) ([]Person, error) {
	out := []Person{}
	seen := map[string]bool{}
	for _, id := range ids {
		id = strings.TrimSpace(id)
		if id == "" || seen[id] {
			continue
		}
		seen[id] = true
		name, ok := s.People.Member(ctx, org, id)
		if !ok {
			return nil, invalid("everybody named in the pilot must belong to the company")
		}
		out = append(out, Person{UserID: id, Name: name})
	}
	if len(out) == 0 {
		return nil, invalid("name the people of the pilot")
	}
	if len(out) > MaxParticipants {
		return nil, invalid("a pilot has at most %d people", MaxParticipants)
	}
	return out, nil
}

// Get returns one pilot.
func (s *Service) Get(ctx context.Context, org, id string) (Pilot, error) {
	return s.Store.Get(ctx, org, id)
}

// List returns the pilots, open first, then by date.
func (s *Service) List(ctx context.Context, org string) ([]Pilot, error) {
	ps, err := s.Store.List(ctx, org)
	if err != nil {
		return nil, err
	}
	sort.Slice(ps, func(i, j int) bool {
		if ps[i].Open() != ps[j].Open() {
			return ps[i].Open()
		}
		return ps[i].CreatedAt.After(ps[j].CreatedAt)
	})
	return ps, nil
}

// Update changes what may change while the pilot is open: the people (add or remove), the departments, the budget, the note
// and the data handling. The criteria and the dates are fixed: they were written before the start so nobody moves the goal.
type Update struct {
	Participants *[]string
	Offices      *[]string
	BudgetUSD    *float64
	Note         *string
	DataHandling *string
	KeepDays     *int
}

// Update applies a change.
func (s *Service) Update(ctx context.Context, org, actor, id string, in Update) (Pilot, error) {
	p, err := s.Store.Get(ctx, org, id)
	if err != nil {
		return Pilot{}, err
	}
	if !p.Open() {
		return Pilot{}, ErrNotOpen
	}
	if in.Participants != nil {
		people, err := s.cleanPeople(ctx, org, *in.Participants)
		if err != nil {
			return Pilot{}, err
		}
		p.Participants = people
	}
	if in.Offices != nil {
		offs, err := s.cleanOffices(ctx, org, *in.Offices)
		if err != nil {
			return Pilot{}, err
		}
		p.Offices = offs
	}
	if in.BudgetUSD != nil {
		if *in.BudgetUSD < 0 || *in.BudgetUSD > MaxBudgetUSD || math.IsNaN(*in.BudgetUSD) {
			return Pilot{}, invalid("the budget of the pilot is not valid")
		}
		p.BudgetUSD = *in.BudgetUSD
	}
	if in.Note != nil {
		p.Note = clean(*in.Note, NoteMax)
	}
	if in.DataHandling != nil || in.KeepDays != nil {
		h, k := p.DataHandling, p.KeepDays
		if in.DataHandling != nil {
			h = *in.DataHandling
		}
		if in.KeepDays != nil {
			k = *in.KeepDays
		}
		if p.DataHandling, p.KeepDays, err = cleanData(h, k); err != nil {
			return Pilot{}, err
		}
	}
	p.UpdatedAt = s.now()
	if err := s.Store.Put(ctx, org, p); err != nil {
		return Pilot{}, err
	}
	s.forget(org)
	s.audit(ctx, org, actor, "pilot.updated", p.ID, map[string]any{"people": len(p.Participants), "budget_usd": p.BudgetUSD})
	return p, nil
}

// RecordManual enters the value of a criterion that a person judges (satisfaction, quality by sampling).
func (s *Service) RecordManual(ctx context.Context, org, actor, id, criterionID string, value float64, note string) (Pilot, error) {
	p, err := s.Store.Get(ctx, org, id)
	if err != nil {
		return Pilot{}, err
	}
	if !p.Open() {
		return Pilot{}, ErrNotOpen
	}
	if math.IsNaN(value) || math.IsInf(value, 0) || value < 0 || value > 1e9 {
		return Pilot{}, invalid("the value is not valid")
	}
	found := false
	now := s.now()
	for i := range p.Criteria {
		c := &p.Criteria[i]
		if c.ID != criterionID {
			continue
		}
		if c.Metric != MetricManual {
			return Pilot{}, invalid("this criterion is measured by the platform")
		}
		v := value
		c.ManualValue, c.ManualNote, c.ManualBy, c.ManualAt = &v, clean(note, NoteMax), actor, &now
		found = true
	}
	if !found {
		return Pilot{}, ErrNotFound
	}
	p.UpdatedAt = now
	if err := s.Store.Put(ctx, org, p); err != nil {
		return Pilot{}, err
	}
	s.audit(ctx, org, actor, "pilot.manual_value", p.ID, map[string]any{"criterion": criterionID, "value": value})
	return p, nil
}

// DecideInput is the decision of the committee.
type DecideInput struct {
	Outcome string
	Note    string
	// NewDecisionDate for an extension.
	NewDecisionDate string
	// ByOwner is true when the person deciding is the owner of the company (the API checks the role).
	ByOwner bool
	// ConfirmName is the name of the company typed by the owner, required to end a pilot whose data is deleted.
	ConfirmName string
}

// Decide closes (convert, end) or extends an open pilot. The report of that moment is frozen into the decision.
func (s *Service) Decide(ctx context.Context, org, actor, id string, in DecideInput) (Pilot, error) {
	p, err := s.Store.Get(ctx, org, id)
	if err != nil {
		return Pilot{}, err
	}
	if !p.Open() {
		return Pilot{}, ErrNotOpen
	}
	now := s.now()
	note := clean(in.Note, NoteMax)
	d := Decision{Outcome: in.Outcome, By: actor, At: now, Note: note}
	switch in.Outcome {
	case DecideExtend:
		nd, ok := parseDay(in.NewDecisionDate)
		if !ok {
			return Pilot{}, invalid("the new decision date must look like 2026-12-31")
		}
		cur, _ := parseDay(p.DecisionDate)
		start, _ := parseDay(p.StartDate)
		switch {
		case p.Extensions >= MaxExtensions:
			return Pilot{}, invalid("a pilot is extended at most %d times: decide to convert it or end it", MaxExtensions)
		case !nd.After(s.today()):
			return Pilot{}, invalid("the new decision date must be in the future")
		case !nd.After(cur):
			return Pilot{}, invalid("the new decision date must be after the current one")
		case nd.Sub(start) > MaxTotalDays*24*time.Hour:
			return Pilot{}, invalid("a pilot lasts at most %d days in total", MaxTotalDays)
		}
		p.DecisionDate = dayOf(nd)
		p.Extensions++
	case DecideConvert, DecideEnd:
		if in.Outcome == DecideEnd {
			if err := s.guardDelete(ctx, org, p, in); err != nil {
				return Pilot{}, err
			}
		}
		rep, err := s.dashboard(ctx, org, p, now)
		if err != nil {
			rep = nil // the decision is the committee's even when the figures cannot be read right now
		}
		d.Report = rep
		p.Status = StatusConverted
		if in.Outcome == DecideEnd {
			p.Status = StatusEnded
		}
		p.ClosedAt = &now
	default:
		return Pilot{}, invalid("decide to extend, convert or end the pilot")
	}
	p.Decisions = append(p.Decisions, d)
	p.UpdatedAt = now
	if err := s.Store.Put(ctx, org, p); err != nil {
		return Pilot{}, err
	}
	s.forget(org)
	s.audit(ctx, org, actor, "pilot.decided", p.ID, map[string]any{"outcome": in.Outcome, "note": note, "decision_date": p.DecisionDate,
		"data_handling": p.DataHandling, "keep_days": p.KeepDays})
	if in.Outcome == DecideEnd {
		res := s.endData(ctx, org, actor, p)
		p.Decisions[len(p.Decisions)-1].Data = &res
		if err := s.Store.Put(ctx, org, p); err != nil && s.Logger != nil {
			s.Logger.Warn("pilots: the data handling was done but could not be recorded", "err", err)
		}
		if s.Ended != nil {
			s.Ended(ctx, org, p, res)
		}
	}
	return p, nil
}

// ---- gate ----

// Allowed says whether a person may use the platform: during a pilot only the named people (and the owner and the
// administrators, who run the company); when a pilot ended without conversion, only the administrators, to handle the data.
// It fails open on an error of the store (a failure of this feature must not lock a company out) but never opens a closed gate.
func (s *Service) Allowed(ctx context.Context, org, user string, admin bool) bool {
	if admin {
		return true
	}
	g, err := s.gate(ctx, org)
	if err != nil {
		return true
	}
	switch g.mode {
	case gateNamed:
		return g.ok[user]
	case gateClosed:
		return false
	}
	return true
}

func (s *Service) gate(ctx context.Context, org string) (gateEntry, error) {
	now := s.now()
	s.cacheMu.Lock()
	if g, ok := s.cache[org]; ok && now.Sub(g.at) < 20*time.Second {
		s.cacheMu.Unlock()
		return g, nil
	}
	s.cacheMu.Unlock()
	ps, err := s.Store.List(ctx, org)
	if err != nil {
		return gateEntry{}, err
	}
	g := gateEntry{at: now, mode: gateOpen, ok: map[string]bool{}}
	converted, ended := false, false
	for _, p := range ps {
		switch {
		case p.Status == StatusConverted:
			converted = true
		case p.Status == StatusEnded && p.RestrictAccess:
			ended = true
		case p.Open() && p.RestrictAccess:
			g.mode = gateNamed
			g.ok[p.SponsorID] = true
			for _, x := range p.Participants {
				g.ok[x.UserID] = true
			}
		}
	}
	switch {
	case converted:
		g.mode, g.ok = gateOpen, nil
	case g.mode == gateOpen && ended:
		g.mode = gateClosed
	}
	s.cacheMu.Lock()
	if s.cache == nil {
		s.cache = map[string]gateEntry{}
	}
	s.cache[org] = g
	s.cacheMu.Unlock()
	return g, nil
}

func (s *Service) forget(org string) {
	s.cacheMu.Lock()
	delete(s.cache, org)
	s.cacheMu.Unlock()
}

// ---- dashboard ----

// Dashboard computes where the pilot stands now.
func (s *Service) Dashboard(ctx context.Context, org, id string) (*Dashboard, error) {
	p, err := s.Store.Get(ctx, org, id)
	if err != nil {
		return nil, err
	}
	if !p.Open() {
		// a decided pilot shows the report frozen at the decision
		for i := len(p.Decisions) - 1; i >= 0; i-- {
			if r := p.Decisions[i].Report; r != nil {
				r.Pilot = p
				return r, nil
			}
		}
	}
	return s.dashboard(ctx, org, p, s.now())
}

func (s *Service) dashboard(ctx context.Context, org string, p Pilot, now time.Time) (*Dashboard, error) {
	start, _ := parseDay(p.StartDate)
	decision, _ := parseDay(p.DecisionDate)
	d := &Dashboard{Pilot: p, At: now, Phase: p.Phase(now), DaysLeft: p.DaysLeft(now), NamedTotal: len(p.Participants),
		DaysTotal: int(decision.Sub(start).Hours() / 24), Criteria: []Progress{}, Reminders: []string{}}
	if g := int(s.today().Sub(start).Hours() / 24); g > 0 {
		d.DaysGone = min(g, d.DaysTotal)
	}
	if s.Metrics == nil || d.Phase == PhasePlanned {
		for _, c := range p.Criteria {
			d.Criteria = append(d.Criteria, Progress{Criterion: c, Status: CriterionNoData, Value: manualOf(c)})
		}
		d.Recommendation = "not_enough_data"
		return d, nil
	}
	scope := map[string]bool{}
	if s.Tree != nil {
		var err error
		if scope, err = s.Tree.Scope(ctx, org, p.Offices); err != nil {
			return nil, err
		}
	} else {
		for _, o := range p.Offices {
			scope[o] = true
		}
	}
	to := now
	if p.ClosedAt != nil && p.ClosedAt.Before(to) {
		to = *p.ClosedAt
	}
	from := start
	named := make([]string, 0, len(p.Participants)+1)
	named = append(named, p.SponsorID)
	for _, x := range p.Participants {
		named = append(named, x.UserID)
	}
	now30 := start.AddDate(0, 0, -BaselineDays)
	cur, err := s.Metrics.Tasks(ctx, org, scope, from, to)
	if err != nil {
		return nil, err
	}
	base, err := s.Metrics.Tasks(ctx, org, scope, now30, start)
	if err != nil {
		return nil, err
	}
	use, err := s.Metrics.Usage(ctx, org, scope, named, from, to)
	if err != nil {
		return nil, err
	}
	baseUse, err := s.Metrics.Usage(ctx, org, scope, named, now30, start)
	if err != nil {
		return nil, err
	}
	d.SpendUSD = round2(use.SpendUSD)
	if p.BudgetUSD > 0 {
		v := round2(use.SpendUSD / p.BudgetUSD * 100)
		d.SpendPct = &v
	}
	for _, x := range p.Participants {
		if use.People[x.UserID] {
			d.Active++
		}
	}
	d.Cases = cur.Cases
	few := cur.Few
	for _, c := range p.Criteria {
		pr := Progress{Criterion: c, Status: CriterionNoData}
		switch c.Metric {
		case MetricCases:
			pr.Value, pr.Baseline = fptr(float64(cur.Cases)), fptr(float64(base.Cases))
		case MetricUnattended:
			pr.Value, pr.Baseline, pr.Few = cur.UnattendedPct, base.UnattendedPct, few
		case MetricExceptions:
			pr.Value, pr.Baseline, pr.Few = cur.ExceptionPct, base.ExceptionPct, few
		case MetricRework:
			pr.Value, pr.Baseline, pr.Few = cur.ReworkPct, base.ReworkPct, few
		case MetricCycle:
			pr.Value, pr.Baseline, pr.Few = cur.CycleMedianHours, base.CycleMedianHours, few
		case MetricOnTime:
			pr.Value, pr.Baseline, pr.Few = cur.OnTimePct, base.OnTimePct, few
		case MetricActive:
			pr.Value = fptr(float64(d.Active))
			n := 0
			for _, x := range p.Participants {
				if baseUse.People[x.UserID] {
					n++
				}
			}
			pr.Baseline = fptr(float64(n))
		case MetricSpend:
			pr.Value, pr.Baseline = fptr(round2(use.SpendUSD)), fptr(round2(baseUse.SpendUSD))
		case MetricManual:
			pr.Value = manualOf(c)
		}
		if pr.Few {
			pr.Value = nil // a small sample is never turned into a figure
		}
		if pr.Value != nil {
			pr.Status = CriterionNotMet
			if (c.Direction == AtLeast && *pr.Value >= c.Target) || (c.Direction == AtMost && *pr.Value <= c.Target) {
				pr.Status = CriterionMet
				d.Met++
			}
		}
		d.Criteria = append(d.Criteria, pr)
	}
	d.Recommendation = recommend(d)
	return d, nil
}

func recommend(d *Dashboard) string {
	withData := 0
	for _, c := range d.Criteria {
		if c.Status != CriterionNoData {
			withData++
		}
	}
	switch {
	case withData < len(d.Criteria) || len(d.Criteria) == 0:
		return "not_enough_data"
	case d.Met == len(d.Criteria):
		return "all_met"
	case d.Met == 0:
		return "none_met"
	}
	return "some_met"
}

func manualOf(c Criterion) *float64 {
	if c.Metric == MetricManual {
		return c.ManualValue
	}
	return nil
}

func fptr(v float64) *float64 { return &v }

func round2(v float64) float64 { return math.Round(v*100) / 100 }

// ---- reminders ----

// Due is a reminder that must go out now.
type Due struct {
	Pilot    Pilot
	Tier     string
	DaysLeft int
}

// Reminders returns the reminders of every open pilot of an organization that were not sent yet and sends them (marks them,
// audits them, tells the people who decide). Overdue pilots are reminded every day.
func (s *Service) Reminders(ctx context.Context, org string) ([]Due, error) {
	ps, err := s.Store.List(ctx, org)
	if err != nil {
		return nil, err
	}
	now := s.now()
	var out []Due
	for _, p := range ps {
		if !p.Open() || p.Phase(now) == PhasePlanned {
			continue
		}
		left := p.DaysLeft(now)
		tier := TierOf(left, now)
		if tier == "" {
			continue
		}
		first, err := s.Store.MarkReminded(ctx, org, p.ID, tier+"@"+p.DecisionDate, now)
		if err != nil {
			return out, err
		}
		if !first {
			continue
		}
		out = append(out, Due{Pilot: p, Tier: tier, DaysLeft: left})
		s.audit(ctx, org, "system", "pilot.reminder", p.ID, map[string]any{"tier": tier, "days_left": left, "decision_date": p.DecisionDate})
		if s.Remind != nil {
			s.Remind(ctx, org, p, tier, left)
		}
	}
	return out, nil
}

// Tick sends the due reminders of every organization.
func (s *Service) Tick(ctx context.Context) {
	if s.OrgIDs == nil {
		return
	}
	ids, err := s.OrgIDs(ctx)
	if err != nil {
		s.log().Warn("pilots: list organizations", "err", err)
		return
	}
	for _, org := range ids {
		if ctx.Err() != nil {
			return
		}
		if _, err := s.Reminders(ctx, org); err != nil {
			s.log().Warn("pilots: reminders", "org", org, "err", err)
		}
	}
}

// Start runs Tick every interval (default 6h) until ctx ends.
func (s *Service) Start(ctx context.Context, interval time.Duration) {
	if interval <= 0 {
		interval = 6 * time.Hour
	}
	go func() {
		select {
		case <-ctx.Done():
			return
		case <-time.After(90 * time.Second):
		}
		t := time.NewTicker(interval)
		defer t.Stop()
		for {
			s.Tick(ctx)
			select {
			case <-ctx.Done():
				return
			case <-t.C:
			}
		}
	}()
}

// Attention lists the open pilots that need a decision soon (14 days or less, or overdue): what «Te necesitan» shows.
func (s *Service) Attention(ctx context.Context, org string) ([]Pilot, error) {
	ps, err := s.Store.List(ctx, org)
	if err != nil {
		return nil, err
	}
	now := s.now()
	var out []Pilot
	for _, p := range ps {
		if p.Open() && p.Phase(now) != PhasePlanned && p.DaysLeft(now) <= 14 {
			out = append(out, p)
		}
	}
	return out, nil
}
