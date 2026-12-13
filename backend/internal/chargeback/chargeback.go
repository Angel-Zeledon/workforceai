// Package chargeback is «Imputación»: the showback / chargeback of the AI consumption. Finance gives every department a
// cost-centre code (and, if it wants, a GL account), and every month this package says how much each cost centre and
// department consumed, in the CURRENCY OF THE CONTRACT (the model's cost for us never leaves the package: the contract's
// internal rate turns it into the unit the customer pays), split by agent and by kind of cost, with the shared cost of
// General allocated by the rule Finance picked. Finance then closes the month: the figures freeze (stored, so a later
// usage or a later change of the rate never moves them) and can be exported (CSV, JSON) for the ERP.
//
// The package decides nothing about who may see what: the API layer does (Finance and business direction see all, a
// leader sees the branch they lead, an employee nothing).
package chargeback

import (
	"context"
	"errors"
	"fmt"
	"math"
	"math/big"
	"regexp"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/contract"
)

// GeneralID is the office of the whole company: its own cost is the shared cost.
const GeneralID = "general"

// Rules for the shared (General) cost.
type SharedRule string

const (
	RuleNone        SharedRule = "none"         // «no se imputa»: it stays on General
	RuleByUsage     SharedRule = "by_usage"     // in proportion to what each department consumed on its own
	RuleByHeadcount SharedRule = "by_headcount" // in proportion to the people of each department
)

// Valid reports whether r is a known rule.
func (r SharedRule) Valid() bool { return r == RuleNone || r == RuleByUsage || r == RuleByHeadcount }

// Kinds of cost of a line. Our own agents are the only one with a source today; external agents (when a registry of
// them exists) and the paid connections come through Source with their Class.
const (
	KindAgents      = "agents"
	KindExternal    = "external"
	KindConnections = "connections"
	KindShared      = "shared"     // a share of the shared cost of General that this department receives
	KindSharedOut   = "shared_out" // what General passed on to the departments (negative)
	KindLate        = "late"       // usage of a closed month that arrived after the close: it goes to this month
)

// Statuses of a period.
const (
	StatusOpen   = "open"
	StatusClosed = "closed"
)

var (
	ErrInvalid       = errors.New("chargeback: invalid")
	ErrNotFound      = errors.New("chargeback: not found")
	ErrNoContract    = errors.New("chargeback: the organization has no contract")
	ErrNotEnded      = errors.New("chargeback: the month has not ended")
	ErrAlreadyClosed = errors.New("chargeback: the period is already closed")
	ErrNotClosed     = errors.New("chargeback: the period is not closed")
	ErrNotLatest     = errors.New("chargeback: a later period is closed")
)

var (
	periodRe = regexp.MustCompile(`^[0-9]{4}-(0[1-9]|1[0-2])$`)
	codeRe   = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._/:-]{0,31}$`)
)

// ---- ports --------------------------------------------------------------------------------------------------------

// Dept is a department as the allocation sees it.
type Dept struct {
	ID        string
	Name      string
	ParentID  string
	Headcount int
}

// Use is one consumption of the ledger, in our cost.
type Use struct {
	AgentID  string
	OfficeID string  // the office whose request caused it ("" = unknown: the agent's own office)
	Class    string  // KindAgents (default), KindExternal or KindConnections
	CostUSD  float64 // our cost; it never leaves the package
	// RequestID is the request that caused it (the Source may re-attribute the work of a shared service to the department
	// that asked: cmd/server/chargeback.go).
	RequestID string
}

// Source is what the allocation reads from the rest of the product.
type Source interface {
	// Departments lists every office, General first, in the order they should be shown.
	Departments(ctx context.Context, org string) ([]Dept, error)
	// Usage is the ledger of [from, to).
	Usage(ctx context.Context, org string, from, to time.Time) ([]Use, error)
	// AgentOffice is the office of an agent ("" = unknown).
	AgentOffice(ctx context.Context, org, agentID string) string
	// AgentName is the name an agent is shown with ("" = unknown).
	AgentName(ctx context.Context, org, agentID string) string
}

// Centre is the cost centre of a department.
type Centre struct {
	DepartmentID string `json:"department_id"`
	Code         string `json:"code"`
	GLAccount    string `json:"gl_account"`
}

// LogEntry is one close or re-open of a period.
type LogEntry struct {
	ID       string    `json:"id"`
	Period   string    `json:"period"`
	Action   string    `json:"action"` // "close" | "reopen"
	Actor    string    `json:"actor"`
	Reason   string    `json:"reason,omitempty"`
	Total    float64   `json:"total"`
	Currency string    `json:"currency"`
	At       time.Time `json:"at"`
}

// Store keeps the cost centres, the rule, the frozen periods and their log.
type Store interface {
	Centres(ctx context.Context, org string) (map[string]Centre, error)
	// PutCentre saves the centre; an empty code removes it.
	PutCentre(ctx context.Context, org string, c Centre, by string) error
	Rule(ctx context.Context, org string) (SharedRule, error)
	PutRule(ctx context.Context, org string, r SharedRule, by string) error
	// Closed returns the frozen report of a period.
	Closed(ctx context.Context, org, period string) (Report, bool, error)
	// ClosedPeriods lists the closed periods, oldest first (without their rows).
	ClosedPeriods(ctx context.Context, org string) ([]Report, error)
	// Close stores the frozen report and its log entry together; ErrAlreadyClosed when it was closed.
	Close(ctx context.Context, org string, r Report, by string, e LogEntry) error
	// Reopen deletes the frozen report and stores the log entry together; ErrNotClosed when it was not.
	Reopen(ctx context.Context, org, period string, e LogEntry) error
	Log(ctx context.Context, org string) ([]LogEntry, error)
}

// ---- report ---------------------------------------------------------------------------------------------------------

// Line is one amount of a department: by agent and kind, a share of the shared cost, or late usage.
type Line struct {
	DepartmentID   string  `json:"department_id"`
	DepartmentName string  `json:"department_name"`
	AgentID        string  `json:"agent_id,omitempty"`
	AgentName      string  `json:"agent_name,omitempty"`
	Kind           string  `json:"kind"`
	Amount         float64 `json:"amount"`
}

// DeptLine is the total of one department.
type DeptLine struct {
	ID        string  `json:"id"`
	Name      string  `json:"name"`
	ParentID  string  `json:"parent_id,omitempty"`
	Centre    string  `json:"centre"`
	GLAccount string  `json:"gl_account"`
	Headcount int     `json:"headcount"`
	Direct    float64 `json:"direct"` // what its own agents consumed
	Shared    float64 `json:"shared"` // its share of the shared cost (General: minus what it passed on)
	Late      float64 `json:"late"`   // usage of the closed month before that arrived late
	Total     float64 `json:"total"`
}

// CentreTotal groups the departments that carry the same cost-centre code.
type CentreTotal struct {
	Code        string   `json:"code"`
	GLAccount   string   `json:"gl_account"`
	Departments []string `json:"departments"` // ids
	Total       float64  `json:"total"`
}

// Report is the allocation of one month.
type Report struct {
	Period      string        `json:"period"`
	From        time.Time     `json:"from"`
	To          time.Time     `json:"to"`
	Currency    string        `json:"currency"`
	Status      string        `json:"status"`
	ClosedAt    *time.Time    `json:"closed_at,omitempty"`
	ClosedBy    string        `json:"closed_by,omitempty"`
	Rule        SharedRule    `json:"rule"`
	Total       float64       `json:"total"`
	SharedPool  float64       `json:"shared_pool"` // what General consumed on its own, before the rule
	Unallocated float64       `json:"unallocated"` // the part of it that stays on General
	Missing     int           `json:"missing"`     // departments with an amount and no cost centre
	Depts       []DeptLine    `json:"departments"`
	Lines       []Line        `json:"lines"`
	Centres     []CentreTotal `json:"centres"`
	// Rate is the contract's rate when the figures were made: ours, never shown, kept with a closed period so late usage
	// of it is measured with the same rate.
	Rate float64 `json:"-"`
}

func cents(f float64) int64 { return int64(math.Round(f * 100)) }
func money(c int64) float64 { return float64(c) / 100 }

// PeriodOf is the period (YYYY-MM, UTC) a time falls in.
func PeriodOf(t time.Time) string { return t.UTC().Format("2006-01") }

// Bounds is [from, to) of a period.
func Bounds(period string) (from, to time.Time, err error) {
	if !periodRe.MatchString(period) {
		return from, to, fmt.Errorf("%w: the period is YYYY-MM", ErrInvalid)
	}
	from, err = time.Parse("2006-01", period)
	if err != nil {
		return from, to, fmt.Errorf("%w: the period is YYYY-MM", ErrInvalid)
	}
	return from, from.AddDate(0, 1, 0), nil
}

// Previous is the period before.
func Previous(period string) string {
	from, _, err := Bounds(period)
	if err != nil {
		return ""
	}
	return PeriodOf(from.AddDate(0, -1, 0))
}

// Apportion splits total (cents) among the keys of weights in proportion to them with the largest-remainder method, so
// the parts add up to total exactly; ties go to the key that comes first in order. nil when there is nothing to split
// by (no positive weight) or nothing to split.
func Apportion(total int64, weights map[string]int64, order []string) map[string]int64 {
	var sum int64
	for _, w := range weights {
		if w > 0 {
			sum += w
		}
	}
	if total <= 0 || sum <= 0 {
		return nil
	}
	type part struct {
		key string
		rem *big.Int
		idx int
	}
	out := map[string]int64{}
	var parts []part
	var given int64
	bt, bs := big.NewInt(total), big.NewInt(sum)
	for i, k := range order {
		w := weights[k]
		if w <= 0 {
			continue
		}
		num := new(big.Int).Mul(bt, big.NewInt(w))
		q, r := new(big.Int).QuoRem(num, bs, new(big.Int))
		out[k] = q.Int64()
		given += q.Int64()
		parts = append(parts, part{k, r, i})
	}
	sort.SliceStable(parts, func(a, b int) bool {
		if c := parts[a].rem.Cmp(parts[b].rem); c != 0 {
			return c > 0
		}
		return parts[a].idx < parts[b].idx
	})
	for i := int64(0); i < total-given && int(i) < len(parts); i++ {
		out[parts[i].key]++
	}
	return out
}

// Restrict keeps only the given departments (a leader's branch): their lines, their totals and nothing of the rest of the
// company (no centres list, no shared pool).
func (r Report) Restrict(allowed map[string]bool) Report {
	out := r
	out.Depts, out.Lines, out.Centres = []DeptLine{}, []Line{}, []CentreTotal{}
	var total int64
	for _, d := range r.Depts {
		if allowed[d.ID] {
			out.Depts = append(out.Depts, d)
			total += cents(d.Total)
		}
	}
	for _, l := range r.Lines {
		if allowed[l.DepartmentID] {
			out.Lines = append(out.Lines, l)
		}
	}
	out.Total, out.SharedPool, out.Unallocated, out.Missing = money(total), 0, 0, 0
	return out
}

// ---- service ------------------------------------------------------------------------------------------------------

// Service computes, closes and exports the allocation.
type Service struct {
	Store     Store
	Src       Source
	Contracts contract.Store
	// Legacy (optional) gives the cost-centre code the org chart has for a department; it is used while Finance has not
	// set one.
	Legacy func(ctx context.Context, org string) map[string]string
	// Audit (optional) records every change in the audit trail.
	Audit func(ctx context.Context, org, action, entity, id string, details map[string]any)
	Now   func() time.Time
	NewID func() string
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now()
	}
	return time.Now()
}

func (s *Service) audit(ctx context.Context, org, action, id string, d map[string]any) {
	if s.Audit != nil {
		s.Audit(ctx, org, action, "chargeback", id, d)
	}
}

func (s *Service) id() string {
	if s.NewID != nil {
		return s.NewID()
	}
	return fmt.Sprintf("cbl_%d", time.Now().UnixNano())
}

// contractOf is the contract of the organization; ErrNoContract when there is none.
func (s *Service) contractOf(ctx context.Context, org string) (contract.Contract, error) {
	if s.Contracts == nil {
		return contract.Contract{}, ErrNoContract
	}
	c, ok, err := s.Contracts.GetContract(ctx, org)
	if err != nil {
		return c, err
	}
	if !ok {
		return c, ErrNoContract
	}
	return c, nil
}

// SetCentre sets the cost-centre code and GL account of a department; an empty code removes them.
func (s *Service) SetCentre(ctx context.Context, org, dept, code, gl, by string) (Centre, error) {
	code, gl = strings.TrimSpace(code), strings.TrimSpace(gl)
	depts, err := s.Src.Departments(ctx, org)
	if err != nil {
		return Centre{}, err
	}
	known := false
	for _, d := range depts {
		if d.ID == dept {
			known = true
		}
	}
	if !known {
		return Centre{}, ErrNotFound
	}
	if code == "" {
		gl = ""
	} else if !codeRe.MatchString(code) || (gl != "" && !codeRe.MatchString(gl)) {
		return Centre{}, fmt.Errorf("%w: the code is 1-32 letters, digits, dot, dash, slash or colon", ErrInvalid)
	}
	c := Centre{DepartmentID: dept, Code: code, GLAccount: gl}
	if err := s.Store.PutCentre(ctx, org, c, by); err != nil {
		return Centre{}, err
	}
	s.audit(ctx, org, "chargeback.centre_set", dept, map[string]any{"code": code, "gl_account": gl})
	return c, nil
}

// SetRule picks the rule of the shared cost.
func (s *Service) SetRule(ctx context.Context, org string, r SharedRule, by string) error {
	if !r.Valid() {
		return fmt.Errorf("%w: unknown rule", ErrInvalid)
	}
	if err := s.Store.PutRule(ctx, org, r, by); err != nil {
		return err
	}
	s.audit(ctx, org, "chargeback.rule_set", "rule", map[string]any{"rule": string(r)})
	return nil
}

// Report is the allocation of a period: the frozen figures when it is closed, the live ones otherwise.
func (s *Service) Report(ctx context.Context, org, period string) (Report, error) {
	from, to, err := Bounds(period)
	if err != nil {
		return Report{}, err
	}
	if r, ok, err := s.Store.Closed(ctx, org, period); err != nil {
		return Report{}, err
	} else if ok {
		return r, nil
	}
	c, err := s.contractOf(ctx, org)
	if err != nil {
		return Report{}, err
	}
	rule, err := s.Store.Rule(ctx, org)
	if err != nil {
		return Report{}, err
	}
	centres, err := s.Store.Centres(ctx, org)
	if err != nil {
		return Report{}, err
	}
	depts, err := s.Src.Departments(ctx, org)
	if err != nil {
		return Report{}, err
	}
	legacy := map[string]string{}
	if s.Legacy != nil {
		legacy = s.Legacy(ctx, org)
	}
	b := builder{s: s, org: org, depts: depts, rate: c.RatePerCostUSD}
	direct, err := b.direct(ctx, from, to)
	if err != nil {
		return Report{}, err
	}
	// usage of the month before that arrived after it was closed goes to this month
	late := map[string]int64{}
	if prev, ok, err := s.Store.Closed(ctx, org, Previous(period)); err != nil {
		return Report{}, err
	} else if ok {
		pf, pt, _ := Bounds(prev.Period)
		pb := builder{s: s, org: org, depts: depts, rate: prev.Rate}
		if pb.rate <= 0 {
			pb.rate = c.RatePerCostUSD
		}
		now, err := pb.direct(ctx, pf, pt)
		if err != nil {
			return Report{}, err
		}
		frozen := map[string]int64{}
		for _, d := range prev.Depts {
			frozen[d.ID] = cents(d.Direct)
		}
		for id, v := range pb.totals(now) {
			if diff := v - frozen[id]; diff > 0 { // measured at the old rate, shown at today's
				late[id] = cents(money(diff) * c.RatePerCostUSD / pb.rate)
			}
		}
	}
	return b.report(ctx, period, from, to, c.Currency, rule, centres, legacy, direct, late), nil
}

type bucket struct {
	dept, agent, class string
	cents              int64
}

type builder struct {
	s     *Service
	org   string
	depts []Dept
	rate  float64
}

// direct sums the ledger of [from, to) per department, agent and class, in cents of the contract's currency.
func (b *builder) direct(ctx context.Context, from, to time.Time) ([]bucket, error) {
	uses, err := b.s.Src.Usage(ctx, b.org, from, to)
	if err != nil {
		return nil, err
	}
	known := map[string]bool{GeneralID: true}
	for _, d := range b.depts {
		known[d.ID] = true
	}
	agentOffice := map[string]string{}
	type key struct{ dept, agent, class string }
	usd := map[key]float64{}
	for _, u := range uses {
		if u.CostUSD <= 0 {
			continue
		}
		dept := GeneralID
		switch {
		case u.OfficeID == GeneralID:
		case u.OfficeID != "" && known[u.OfficeID]:
			dept = u.OfficeID
		default:
			o, ok := agentOffice[u.AgentID]
			if !ok {
				o = b.s.Src.AgentOffice(ctx, b.org, u.AgentID)
				agentOffice[u.AgentID] = o
			}
			if known[o] {
				dept = o
			}
		}
		class := u.Class
		if class == "" {
			class = KindAgents
		}
		usd[key{dept, u.AgentID, class}] += u.CostUSD
	}
	out := make([]bucket, 0, len(usd))
	for k, v := range usd {
		if c := cents(v * b.rate); c != 0 {
			out = append(out, bucket{k.dept, k.agent, k.class, c})
		}
	}
	return out, nil
}

func (b *builder) totals(bs []bucket) map[string]int64 {
	out := map[string]int64{}
	for _, x := range bs {
		out[x.dept] += x.cents
	}
	return out
}

func (b *builder) report(ctx context.Context, period string, from, to time.Time, currency string, rule SharedRule, centres map[string]Centre,
	legacy map[string]string, direct []bucket, late map[string]int64) Report {
	order := make([]string, 0, len(b.depts))
	byID := map[string]Dept{}
	for _, d := range b.depts {
		order = append(order, d.ID)
		byID[d.ID] = d
	}
	if _, ok := byID[GeneralID]; !ok {
		byID[GeneralID] = Dept{ID: GeneralID, Name: "General"}
		order = append([]string{GeneralID}, order...)
	}
	own := b.totals(direct)
	pool := own[GeneralID]

	// the shared cost: General's own consumption, passed on by the rule to the other departments
	weights := map[string]int64{}
	var receivers []string
	for _, id := range order {
		if id == GeneralID {
			continue
		}
		receivers = append(receivers, id)
		switch rule {
		case RuleByUsage:
			weights[id] = own[id]
		case RuleByHeadcount:
			weights[id] = int64(byID[id].Headcount)
		}
	}
	var shares map[string]int64
	if rule == RuleByUsage || rule == RuleByHeadcount {
		shares = Apportion(pool, weights, receivers)
	}
	var passed int64
	for _, v := range shares {
		passed += v
	}

	r := Report{Period: period, From: from, To: to, Currency: currency, Status: StatusOpen, Rule: rule, Rate: b.rate,
		SharedPool: money(pool), Unallocated: money(pool - passed), Depts: []DeptLine{}, Lines: []Line{}, Centres: []CentreTotal{}}
	names := map[string]string{}
	name := func(id string) string {
		if id == "" {
			return ""
		}
		if n, ok := names[id]; ok {
			return n
		}
		n := b.s.Src.AgentName(ctx, b.org, id)
		if n == "" {
			n = id
		}
		names[id] = n
		return n
	}
	sort.SliceStable(direct, func(i, j int) bool {
		if direct[i].cents != direct[j].cents {
			return direct[i].cents > direct[j].cents
		}
		return direct[i].agent < direct[j].agent
	})
	var grand int64
	for _, id := range order {
		d := byID[id]
		ln := DeptLine{ID: id, Name: d.Name, ParentID: d.ParentID, Headcount: d.Headcount}
		if c, ok := centres[id]; ok && c.Code != "" {
			ln.Centre, ln.GLAccount = c.Code, c.GLAccount
		} else if code := legacy[id]; code != "" {
			ln.Centre = code
		}
		var dc int64
		for _, x := range direct {
			if x.dept != id {
				continue
			}
			dc += x.cents
			r.Lines = append(r.Lines, Line{DepartmentID: id, DepartmentName: d.Name, AgentID: x.agent, AgentName: name(x.agent), Kind: x.class, Amount: money(x.cents)})
		}
		sc := shares[id]
		if id == GeneralID {
			sc = -passed
		}
		if sc != 0 {
			kind := KindShared
			if id == GeneralID {
				kind = KindSharedOut
			}
			r.Lines = append(r.Lines, Line{DepartmentID: id, DepartmentName: d.Name, Kind: kind, Amount: money(sc)})
		}
		if lc := late[id]; lc != 0 {
			r.Lines = append(r.Lines, Line{DepartmentID: id, DepartmentName: d.Name, Kind: KindLate, Amount: money(lc)})
		}
		ln.Direct, ln.Shared, ln.Late = money(dc), money(sc), money(late[id])
		tc := dc + sc + late[id]
		ln.Total = money(tc)
		grand += tc
		if tc != 0 && ln.Centre == "" {
			r.Missing++
		}
		r.Depts = append(r.Depts, ln)
	}
	r.Total = money(grand)

	// the cost centres: departments with the same code add up
	idx := map[string]int{}
	totals := map[string]int64{}
	for _, d := range r.Depts {
		if d.Centre == "" {
			continue
		}
		i, ok := idx[d.Centre]
		if !ok {
			i = len(r.Centres)
			idx[d.Centre] = i
			r.Centres = append(r.Centres, CentreTotal{Code: d.Centre, GLAccount: d.GLAccount})
		}
		if r.Centres[i].GLAccount == "" {
			r.Centres[i].GLAccount = d.GLAccount
		}
		r.Centres[i].Departments = append(r.Centres[i].Departments, d.ID)
		totals[d.Centre] += cents(d.Total)
	}
	for i := range r.Centres {
		r.Centres[i].Total = money(totals[r.Centres[i].Code])
	}
	return r
}

// Close freezes a month that has ended: the figures are stored as they are now. Usage that arrives later for that month
// goes to the next one.
func (s *Service) Close(ctx context.Context, org, period, by string) (Report, error) {
	_, to, err := Bounds(period)
	if err != nil {
		return Report{}, err
	}
	if to.After(s.now()) {
		return Report{}, ErrNotEnded
	}
	if _, ok, err := s.Store.Closed(ctx, org, period); err != nil {
		return Report{}, err
	} else if ok {
		return Report{}, ErrAlreadyClosed
	}
	r, err := s.Report(ctx, org, period)
	if err != nil {
		return Report{}, err
	}
	at := s.now().UTC()
	r.Status, r.ClosedAt, r.ClosedBy = StatusClosed, &at, by
	e := LogEntry{ID: s.id(), Period: period, Action: "close", Actor: by, Total: r.Total, Currency: r.Currency, At: at}
	if err := s.Store.Close(ctx, org, r, by, e); err != nil {
		return Report{}, err
	}
	s.audit(ctx, org, "chargeback.period_closed", period, map[string]any{"total": r.Total, "currency": r.Currency, "departments": len(r.Depts)})
	return r, nil
}

// Reopen opens a closed month again; the reason is required and the whole thing is audited. Only the latest closed month
// can be opened (the later ones were allocated on top of it).
func (s *Service) Reopen(ctx context.Context, org, period, reason, by string) error {
	reason = strings.TrimSpace(reason)
	if len([]rune(reason)) < 5 {
		return fmt.Errorf("%w: a reason is required to open a closed period", ErrInvalid)
	}
	if len([]rune(reason)) > 500 {
		return fmt.Errorf("%w: the reason is too long", ErrInvalid)
	}
	r, ok, err := s.Store.Closed(ctx, org, period)
	if err != nil {
		return err
	}
	if !ok {
		return ErrNotClosed
	}
	closed, err := s.Store.ClosedPeriods(ctx, org)
	if err != nil {
		return err
	}
	for _, c := range closed {
		if c.Period > period {
			return ErrNotLatest
		}
	}
	e := LogEntry{ID: s.id(), Period: period, Action: "reopen", Actor: by, Reason: reason, Total: r.Total, Currency: r.Currency, At: s.now().UTC()}
	if err := s.Store.Reopen(ctx, org, period, e); err != nil {
		return err
	}
	s.audit(ctx, org, "chargeback.period_reopened", period, map[string]any{"reason": reason, "total": r.Total, "currency": r.Currency})
	return nil
}

// Closed is the frozen report of a period; ErrNotClosed when it is open (only a closed period is exported).
func (s *Service) Closed(ctx context.Context, org, period string) (Report, error) {
	if _, _, err := Bounds(period); err != nil {
		return Report{}, err
	}
	r, ok, err := s.Store.Closed(ctx, org, period)
	if err != nil {
		return Report{}, err
	}
	if !ok {
		return Report{}, ErrNotClosed
	}
	return r, nil
}
