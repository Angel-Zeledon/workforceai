// Package recon matches two lists of money movements deterministically, in code: bank statement against ledger
// (auxiliar de bancos), or the ledger against a supplier's or customer's statement. The model never decides a match: it
// is only asked, later, to word the reason of a doubtful one.
//
// Three layers, in this order, each on what the previous ones left:
//
//  1. exacto:       same amount, same date and the same reference (after folding);
//  2. reglas:       amount within a tolerance, date within a window, reference similar enough (>= FuzzyMin);
//  3. sugeridas:    for a person: amount within the tolerance and date within a wider window with no reference
//     in common, or several items on one side that add up to one item on the other (grouped deposits).
//
// A person confirms or rejects every suggestion (Confirm/Reject); nothing suggested is ever counted as matched until then.
// What is left is unmatched, each item with the reason in plain Spanish. Every number is an integer in cents, and every
// item carries its source ("archivo / hoja / fila"), so any figure of the output can be traced to the rows it comes from.
// Same input in any order gives the same output.
package recon

import (
	"errors"
	"fmt"
	"sort"
	"strings"
	"unicode"

	"aiworkforce/backend/internal/fincents"
)

// Item is one movement. Amount: positive = money in, negative = money out, in the same convention on both sides (see
// SignHint for the common case of the opposite convention).
type Item struct {
	ID     string
	Source string // where it comes from: "extracto.csv · fila 12"
	Date   string // yyyy-mm-dd
	Amount int64
	Ref    string
	Text   string // description
	Party  string // counterparty, if known
	day    int    // days since 1970-01-01
	nref   string
	ftext  string
	tok    map[string]bool
}

// Options tune the rules. Zero values get the defaults.
type Options struct {
	ToleranceCents    int64   // layer 2 and 3 amount tolerance (default 0 = exact; a company usually sets 1 to 100)
	DateWindowDays    int     // layer 2 (default 3)
	SuggestWindowDays int     // layer 3 (default 10)
	FuzzyMin          float64 // layer 2 reference similarity (default 0.8)
	GroupMax          int     // most items grouped against one (default 3, max 4)
	LabelA, LabelB    string  // "Banco" / "Libros" ...
}

func (o *Options) defaults() {
	if o.DateWindowDays <= 0 {
		o.DateWindowDays = 3
	}
	if o.SuggestWindowDays < o.DateWindowDays {
		o.SuggestWindowDays = max(10, o.DateWindowDays)
	}
	if o.FuzzyMin <= 0 || o.FuzzyMin > 1 {
		o.FuzzyMin = 0.8
	}
	if o.GroupMax < 2 {
		o.GroupMax = 3
	}
	if o.GroupMax > 4 {
		o.GroupMax = 4
	}
	if o.ToleranceCents < 0 {
		o.ToleranceCents = 0
	}
	if o.LabelA == "" {
		o.LabelA = "Banco"
	}
	if o.LabelB == "" {
		o.LabelB = "Libros"
	}
}

// Layers of a pair.
const (
	LayerExact      = "exacto"
	LayerRules      = "reglas"
	LayerSuggested  = "sugerida"
	LayerConfirmed  = "confirmada"
	LayerRejected   = "rechazada"
	maxCandidates   = 50
	MaxItemsPerSide = 100_000
)

// Pair joins one or more items of A with one or more of B.
type Pair struct {
	ID       string
	Layer    string
	A, B     []string // item IDs
	SumA     int64
	SumB     int64
	Diff     int64 // SumA - SumB
	DateDiff int   // days, largest gap inside the pair
	RefScore float64
	Reason   string // why it matched / why it is only a suggestion (Spanish, for the workbook and the audit)
	// ReasonCode says why, for the screens: exact, similar_ref, same_amount, similar_ref_far or grouped. ReasonArgs hold its one number
	// (the reference similarity in %, or how many movements were grouped); the amount gap and the days are Diff and DateDiff.
	ReasonCode string
	ReasonArgs []string
	ConfirmBy  string
}

// Unmatched is an item with no pair and the reason.
type Unmatched struct {
	Item   Item
	Code   string
	Reason string // Spanish, for the workbook and the audit
	// Args are the values of the sentence of Code (the other side's label, a date, a source, an amount...): the screens word it.
	Args []string
}

// Result of a run.
type Result struct {
	Opt        Options
	A, B       []Item
	Matched    []Pair
	Suggested  []Pair
	Rejected   []Pair
	UnmatchedA []Unmatched
	UnmatchedB []Unmatched
	Warnings   []string

	byA, byB map[string]*Item
}

// Errors.
var (
	ErrTooMany  = errors.New("recon: too many items on one side")
	ErrBadItem  = errors.New("recon: an item has no valid date or an impossible amount")
	ErrNoPair   = errors.New("recon: no such suggestion")
	ErrDupIDs   = errors.New("recon: two items share an ID")
	ErrNotSugg  = errors.New("recon: the pair is not a pending suggestion")
	ErrNoPerson = errors.New("recon: a person must confirm a suggestion")
)

// Run matches a (e.g. the bank) against b (e.g. the ledger).
func Run(a, b []Item, opt Options) (Result, error) {
	opt.defaults()
	if len(a) > MaxItemsPerSide || len(b) > MaxItemsPerSide {
		return Result{}, ErrTooMany
	}
	prep := func(in []Item, side string) ([]Item, error) {
		out := make([]Item, len(in))
		seen := map[string]bool{}
		for i, it := range in {
			d, ok := dayNumber(it.Date)
			if !ok || fincents.Abs(it.Amount) > fincents.MaxAbs {
				return nil, fmt.Errorf("%w: %s %q (%s)", ErrBadItem, side, it.ID, it.Source)
			}
			if it.ID == "" {
				it.ID = fmt.Sprintf("%s%d", side, i+1)
			}
			if seen[it.ID] {
				return nil, fmt.Errorf("%w: %s", ErrDupIDs, it.ID)
			}
			seen[it.ID] = true
			it.day, it.nref = d, foldRef(it.Ref)
			it.ftext, it.tok = foldRef(it.Text), tokens(it.Ref+" "+it.Text)
			out[i] = it
		}
		sort.SliceStable(out, func(i, j int) bool {
			x, y := out[i], out[j]
			if x.day != y.day {
				return x.day < y.day
			}
			if x.Amount != y.Amount {
				return x.Amount < y.Amount
			}
			return x.ID < y.ID
		})
		return out, nil
	}
	A, err := prep(a, "A")
	if err != nil {
		return Result{}, err
	}
	B, err := prep(b, "B")
	if err != nil {
		return Result{}, err
	}
	r := Result{Opt: opt, A: A, B: B, byA: map[string]*Item{}, byB: map[string]*Item{}}
	for i := range r.A {
		r.byA[r.A[i].ID] = &r.A[i]
	}
	for i := range r.B {
		r.byB[r.B[i].ID] = &r.B[i]
	}
	usedA, usedB := make([]bool, len(A)), make([]bool, len(B))
	n := 0
	newID := func() string { n++; return fmt.Sprintf("P%d", n) }

	// 1. exact
	type key struct {
		amt int64
		day int
	}
	idx := map[key][]int{}
	for j, it := range B {
		idx[key{it.Amount, it.day}] = append(idx[key{it.Amount, it.day}], j)
	}
	for i, x := range A {
		if x.nref == "" {
			continue
		}
		for _, j := range idx[key{x.Amount, x.day}] {
			if usedB[j] || B[j].nref != x.nref {
				continue
			}
			usedA[i], usedB[j] = true, true
			r.Matched = append(r.Matched, r.coded(r.pair(newID(), LayerExact, []int{i}, []int{j}, 1, "Mismo importe, misma fecha y misma referencia."), ReasonExact))
			break
		}
	}

	// 2. rules
	sortedB := sortedByAmount(B)
	type cand struct {
		i, j     int
		score    float64
		dd       int
		ad       int64
		sameDay  bool
		sameAmt  bool
		refScore float64
	}
	var cands []cand
	for i, x := range A {
		if usedA[i] {
			continue
		}
		var local []cand
		eachInAmountRange(B, sortedB, x.Amount, opt.ToleranceCents, func(j int) {
			if usedB[j] {
				return
			}
			dd := absInt(x.day - B[j].day)
			if dd > opt.DateWindowDays {
				return
			}
			rs := refScore(x, B[j])
			if rs < opt.FuzzyMin {
				return
			}
			local = append(local, cand{i: i, j: j, refScore: rs, dd: dd, ad: fincents.Abs(x.Amount - B[j].Amount)})
		})
		sort.Slice(local, func(p, q int) bool {
			return candLess(local[p].refScore, local[p].dd, local[p].ad, local[p].j, local[q].refScore, local[q].dd, local[q].ad, local[q].j)
		})
		if len(local) > maxCandidates {
			local = local[:maxCandidates]
		}
		cands = append(cands, local...)
	}
	sort.SliceStable(cands, func(p, q int) bool {
		x, y := cands[p], cands[q]
		if x.refScore != y.refScore {
			return x.refScore > y.refScore
		}
		if x.ad != y.ad {
			return x.ad < y.ad
		}
		if x.dd != y.dd {
			return x.dd < y.dd
		}
		if x.i != y.i {
			return x.i < y.i
		}
		return x.j < y.j
	})
	for _, c := range cands {
		if usedA[c.i] || usedB[c.j] {
			continue
		}
		usedA[c.i], usedB[c.j] = true, true
		why := fmt.Sprintf("Referencia parecida (%d %%), %s.", int(c.refScore*100+0.5), diffWords(A[c.i].Amount-B[c.j].Amount, c.dd))
		r.Matched = append(r.Matched, r.coded(r.pair(newID(), LayerRules, []int{c.i}, []int{c.j}, c.refScore, why), ReasonSimilarRef, fmt.Sprint(int(c.refScore*100+0.5))))
	}

	// 3. suggestions: single pairs by amount and wider window (A in order, best free B for each), then groups
	for i, x := range A {
		if usedA[i] {
			continue
		}
		best, bestDD, bestAD, bestRS := -1, 0, int64(0), 0.0
		eachInAmountRange(B, sortedB, x.Amount, opt.ToleranceCents, func(j int) {
			if usedB[j] {
				return
			}
			dd := absInt(x.day - B[j].day)
			if dd > opt.SuggestWindowDays {
				return
			}
			ad := fincents.Abs(x.Amount - B[j].Amount)
			rs := refScore(x, B[j])
			better := best < 0
			if !better {
				switch {
				case ad != bestAD:
					better = ad < bestAD
				case dd != bestDD:
					better = dd < bestDD
				case rs != bestRS:
					better = rs > bestRS
				default:
					better = j < best
				}
			}
			if better {
				best, bestDD, bestAD, bestRS = j, dd, ad, rs
			}
		})
		if best < 0 {
			continue
		}
		usedA[i], usedB[best] = true, true
		why, code := fmt.Sprintf("Mismo importe%s pero %s y sin referencia en común: confírmalo tú.", tolWords(A[i].Amount-B[best].Amount), dateWords(bestDD)), ReasonSameAmount
		if bestRS >= opt.FuzzyMin {
			why, code = fmt.Sprintf("Referencia parecida pero %s.", dateWords(bestDD)), ReasonSimilarRefFar
		}
		r.Suggested = append(r.Suggested, r.coded(r.pair(newID(), LayerSuggested, []int{i}, []int{best}, bestRS, why), code))
	}
	r.groupSuggestions(usedA, usedB, newID)

	r.explain(usedA, usedB)
	r.signHint()
	return r, nil
}

func candLess(rs1 float64, dd1 int, ad1 int64, j1 int, rs2 float64, dd2 int, ad2 int64, j2 int) bool {
	if rs1 != rs2 {
		return rs1 > rs2
	}
	if ad1 != ad2 {
		return ad1 < ad2
	}
	if dd1 != dd2 {
		return dd1 < dd2
	}
	return j1 < j2
}

// Reason codes of a pair (Pair.ReasonCode): the screens have a sentence for each.
const (
	ReasonExact         = "exact"
	ReasonSimilarRef    = "similar_ref"
	ReasonSameAmount    = "same_amount"
	ReasonSimilarRefFar = "similar_ref_far"
	ReasonGrouped       = "grouped"
)

// coded gives a pair the reason code the screens word (see Pair.ReasonCode).
func (r *Result) coded(p Pair, code string, args ...string) Pair {
	p.ReasonCode, p.ReasonArgs = code, args
	return p
}

func (r *Result) pair(id, layer string, ai, bj []int, rs float64, reason string) Pair {
	p := Pair{ID: id, Layer: layer, RefScore: rs, Reason: reason}
	minD, maxD := 1<<30, -1<<30
	for _, i := range ai {
		p.A = append(p.A, r.A[i].ID)
		p.SumA += r.A[i].Amount
		minD, maxD = min(minD, r.A[i].day), max(maxD, r.A[i].day)
	}
	for _, j := range bj {
		p.B = append(p.B, r.B[j].ID)
		p.SumB += r.B[j].Amount
		minD, maxD = min(minD, r.B[j].day), max(maxD, r.B[j].day)
	}
	p.Diff = p.SumA - p.SumB
	p.DateDiff = maxD - minD
	return p
}

// groupSuggestions looks for one item of a side that equals the sum of 2..GroupMax items of the other side, all of the
// same sign, inside the suggestion window (grouped deposits, one payment for several invoices). Bounded search.
func (r *Result) groupSuggestions(usedA, usedB []bool, newID func() string) {
	opt := r.Opt
	try := func(single []Item, singleUsed []bool, multi []Item, multiUsed []bool, singleIsA bool) {
		for i, s := range single {
			if singleUsed[i] || s.Amount == 0 {
				continue
			}
			var pool []int
			for j, m := range multi {
				if multiUsed[j] || (m.Amount > 0) != (s.Amount > 0) || fincents.Abs(m.Amount) >= fincents.Abs(s.Amount) {
					continue
				}
				if absInt(m.day-s.day) <= opt.SuggestWindowDays {
					pool = append(pool, j)
				}
			}
			if len(pool) < 2 {
				continue
			}
			if len(pool) > 60 {
				pool = pool[:60]
			}
			if combo := findCombo(multi, pool, s.Amount, opt.ToleranceCents, opt.GroupMax); combo != nil {
				for _, j := range combo {
					multiUsed[j] = true
				}
				singleUsed[i] = true
				var p Pair
				why := fmt.Sprintf("%d movimientos suman el importe de uno solo del otro lado (depósito o pago agrupado): confírmalo tú.", len(combo))
				if singleIsA {
					p = r.pair(newID(), LayerSuggested, []int{i}, combo, 0, why)
				} else {
					p = r.pair(newID(), LayerSuggested, combo, []int{i}, 0, why)
				}
				r.Suggested = append(r.Suggested, r.coded(p, ReasonGrouped, fmt.Sprint(len(combo))))
			}
		}
	}
	try(r.A, usedA, r.B, usedB, true)
	try(r.B, usedB, r.A, usedA, false)
}

// findCombo finds 2..k indexes (of pool) whose amounts add up to target (± tol), preferring fewer items; deterministic
// (lexicographic) and bounded (at most 200k steps).
func findCombo(items []Item, pool []int, target, tol int64, k int) []int {
	steps := 0
	var best []int
	var rec func(start int, left int, sum int64, chosen []int) bool
	for size := 2; size <= k && best == nil; size++ {
		steps = 0
		rec = func(start, left int, sum int64, chosen []int) bool {
			if steps++; steps > 200_000 {
				return false
			}
			if left == 0 {
				if fincents.Abs(sum-target) <= tol {
					best = append([]int(nil), chosen...)
					return true
				}
				return false
			}
			for p := start; p < len(pool); p++ {
				if rec(p+1, left-1, sum+items[pool[p]].Amount, append(chosen, pool[p])) {
					return true
				}
			}
			return false
		}
		rec(0, size, 0, nil)
	}
	return best
}

// Confirm turns a pending suggestion into a confirmed match; by is the person (never empty).
func (r *Result) Confirm(pairID, by string) error {
	if strings.TrimSpace(by) == "" {
		return ErrNoPerson
	}
	for i, p := range r.Suggested {
		if p.ID == pairID {
			p.Layer, p.ConfirmBy = LayerConfirmed, by
			r.Matched = append(r.Matched, p)
			r.Suggested = append(r.Suggested[:i], r.Suggested[i+1:]...)
			return nil
		}
	}
	for _, p := range r.Matched {
		if p.ID == pairID {
			return ErrNotSugg
		}
	}
	return ErrNoPair
}

// Reject sends a suggestion back: its items become unmatched with the reason that a person rejected the pair.
func (r *Result) Reject(pairID, by string) error {
	if strings.TrimSpace(by) == "" {
		return ErrNoPerson
	}
	for i, p := range r.Suggested {
		if p.ID == pairID {
			p.Layer, p.ConfirmBy = LayerRejected, by
			r.Rejected = append(r.Rejected, p)
			r.Suggested = append(r.Suggested[:i], r.Suggested[i+1:]...)
			for _, id := range p.A {
				r.UnmatchedA = append(r.UnmatchedA, Unmatched{Item: *r.byA[id], Code: "rechazada", Reason: "La sugerencia fue rechazada por " + by + ".", Args: []string{by}})
			}
			for _, id := range p.B {
				r.UnmatchedB = append(r.UnmatchedB, Unmatched{Item: *r.byB[id], Code: "rechazada", Reason: "La sugerencia fue rechazada por " + by + ".", Args: []string{by}})
			}
			return nil
		}
	}
	return ErrNoPair
}

// ---- totals ----

// Totals are computed from the pairs and items in integers; Check says whether the parts add up to the whole.
type Totals struct {
	CountA, CountB                   int
	SumA, SumB                       int64
	MatchedA, MatchedB               int64
	SuggestedA, SuggestedB           int64
	UnmatchedA, UnmatchedB           int64
	MatchedCountA, MatchedCountB     int
	SuggestedCountA, SuggestedCountB int
	UnmatchedCountA, UnmatchedCountB int
	PendingDifference                int64 // unmatched A minus unmatched B: what explains the gap between both sides
	DifferenceTotal                  int64 // SumA - SumB
	Check                            bool  // matched + suggested + unmatched == total, on both sides
}

// Totals adds everything up.
func (r *Result) Totals() Totals {
	var t Totals
	t.CountA, t.CountB = len(r.A), len(r.B)
	for _, it := range r.A {
		t.SumA += it.Amount
	}
	for _, it := range r.B {
		t.SumB += it.Amount
	}
	for _, p := range r.Matched {
		t.MatchedA += p.SumA
		t.MatchedB += p.SumB
		t.MatchedCountA += len(p.A)
		t.MatchedCountB += len(p.B)
	}
	for _, p := range r.Suggested {
		t.SuggestedA += p.SumA
		t.SuggestedB += p.SumB
		t.SuggestedCountA += len(p.A)
		t.SuggestedCountB += len(p.B)
	}
	for _, u := range r.UnmatchedA {
		t.UnmatchedA += u.Item.Amount
		t.UnmatchedCountA++
	}
	for _, u := range r.UnmatchedB {
		t.UnmatchedB += u.Item.Amount
		t.UnmatchedCountB++
	}
	t.PendingDifference = t.UnmatchedA - t.UnmatchedB
	t.DifferenceTotal = t.SumA - t.SumB
	t.Check = t.MatchedA+t.SuggestedA+t.UnmatchedA == t.SumA && t.MatchedB+t.SuggestedB+t.UnmatchedB == t.SumB &&
		t.MatchedCountA+t.SuggestedCountA+t.UnmatchedCountA == t.CountA && t.MatchedCountB+t.SuggestedCountB+t.UnmatchedCountB == t.CountB
	return t
}

// Item returns an item of side A or B by ID.
func (r *Result) Item(side, id string) (Item, bool) {
	m := r.byA
	if side == "B" {
		m = r.byB
	}
	if it, ok := m[id]; ok {
		return *it, true
	}
	return Item{}, false
}

// ---- helpers ----

func absInt(x int) int {
	if x < 0 {
		return -x
	}
	return x
}

func foldRef(s string) string {
	var b strings.Builder
	for _, r := range strings.ToUpper(s) {
		if unicode.IsLetter(r) || unicode.IsDigit(r) {
			b.WriteRune(r)
		}
	}
	t := b.String()
	return strings.TrimLeft(t, "0") // 000123 == 123
}

func diffWords(diff int64, days int) string {
	d := ""
	switch {
	case diff == 0:
		d = "mismo importe"
	default:
		d = "diferencia de importe " + fincents.Format(diff)
	}
	return d + ", " + dateWords(days)
}

func tolWords(diff int64) string {
	if diff == 0 {
		return ""
	}
	return " (con diferencia de " + fincents.Format(diff) + ", dentro de la tolerancia)"
}

func dateWords(days int) string {
	switch days {
	case 0:
		return "misma fecha"
	case 1:
		return "1 día de diferencia"
	}
	return fmt.Sprintf("%d días de diferencia", days)
}

func sortedByAmount(items []Item) []int {
	idx := make([]int, len(items))
	for i := range idx {
		idx[i] = i
	}
	sort.SliceStable(idx, func(p, q int) bool { return items[idx[p]].Amount < items[idx[q]].Amount })
	return idx
}

// eachInAmountRange calls fn for every item whose amount is within tol of amt, in a deterministic order.
func eachInAmountRange(items []Item, sorted []int, amt, tol int64, fn func(j int)) {
	lo := sort.Search(len(sorted), func(k int) bool { return items[sorted[k]].Amount >= amt-tol })
	for k := lo; k < len(sorted) && items[sorted[k]].Amount <= amt+tol; k++ {
		fn(sorted[k])
	}
}

// dayNumber converts yyyy-mm-dd to days since 1970-01-01 (proleptic Gregorian), rejecting impossible dates.
func dayNumber(s string) (int, bool) {
	if len(s) != 10 || s[4] != '-' || s[7] != '-' {
		return 0, false
	}
	n := func(x string) (int, bool) {
		v := 0
		for _, c := range x {
			if c < '0' || c > '9' {
				return 0, false
			}
			v = v*10 + int(c-'0')
		}
		return v, true
	}
	y, ok1 := n(s[:4])
	m, ok2 := n(s[5:7])
	d, ok3 := n(s[8:])
	if !ok1 || !ok2 || !ok3 || m < 1 || m > 12 || d < 1 || y < 1900 || y > 2200 {
		return 0, false
	}
	dim := [...]int{31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31}[m-1]
	if m == 2 && (y%4 == 0 && (y%100 != 0 || y%400 == 0)) {
		dim = 29
	}
	if d > dim {
		return 0, false
	}
	// days from civil (Howard Hinnant)
	yy := y
	if m <= 2 {
		yy--
	}
	era := yy / 400
	yoe := yy - era*400
	mp := (m + 9) % 12
	doy := (153*mp+2)/5 + d - 1
	doe := yoe*365 + yoe/4 - yoe/100 + doy
	return era*146097 + doe - 719468, true
}
