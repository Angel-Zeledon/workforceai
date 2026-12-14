package deptops

import (
	"context"
	"math"
	"strings"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

// Comparison of supplier quotations as a table (P1): the criteria and their weights, one column per quote, the weighted
// score computed in code, and a recommendation that cites the quotes it comes from. The score is recomputed every time
// it is read, from the data; nothing a screen sends can set a score. The recommendation is a proposal: a person decides
// and, when they choose a quote other than the recommended one, writes why.

// Criterion kinds: how a value turns into a score from 0 to 100.
const (
	CritLower  = "lower"  // the lowest value gets 100 (price, delivery days)
	CritHigher = "higher" // the highest value gets 100 (days of credit, warranty months)
	CritScore  = "score"  // a rating from 0 to 10 given by the buyer (quality, references)
)

// Criterion is one row of the comparison table. Key is a code the screens know (price, delivery_days, quality,
// payment_days) or a name the company typed.
type Criterion struct {
	Key    string  `json:"key"`
	Kind   string  `json:"kind"`
	Weight float64 `json:"weight"` // percent; the weights add up to 100
}

// Quote is one supplier's offer.
type Quote struct {
	SupplierID string             `json:"supplier_id,omitempty"` // a supplier of the file, to check its documents
	Supplier   string             `json:"supplier"`
	Source     Source             `json:"source"` // the offer it comes from: a file, an e-mail, a portal
	Values     map[string]float64 `json:"values"`
}

// Decision is what the person chose.
type Decision struct {
	Chosen        int    `json:"chosen"` // index of the quote
	Justification string `json:"justification,omitempty"`
	By            string `json:"by"`
	At            string `json:"at"`
}

// Comparison is the stored table.
type Comparison struct {
	ID          string      `json:"id"`
	OfficeID    string      `json:"office_id"`
	Title       string      `json:"title"`
	Currency    string      `json:"currency"`
	Criteria    []Criterion `json:"criteria"`
	Quotes      []Quote     `json:"quotes"`
	FewerReason string      `json:"fewer_reason,omitempty"` // why fewer than three quotes
	Decision    *Decision   `json:"decision,omitempty"`
	CreatedBy   string      `json:"created_by"`
}

// Scored is what the comparison says, computed.
type Scored struct {
	Scores      [][]float64 `json:"scores"`      // quote x criterion, 0-100
	Totals      []float64   `json:"totals"`      // weighted, 0-100
	Eligible    []bool      `json:"eligible"`    // false: the supplier of the file cannot be used today
	Issues      [][]string  `json:"issues"`      // supplier-file codes of each quote (doc_missing:tax_certificate...)
	Ranking     []int       `json:"ranking"`     // quote indexes, best first, eligible ones only
	Recommended int         `json:"recommended"` // -1: nobody is eligible
	Sources     []Source    `json:"sources"`     // what the recommendation rests on: the source of each quote
}

// ComparisonView is the comparison with its score.
type ComparisonView struct {
	Comparison
	Scored Scored `json:"scored"`
	Status string `json:"status"` // open | decided
}

// ComparisonInput creates a comparison.
type ComparisonInput struct {
	OfficeID    string      `json:"office_id"`
	Title       string      `json:"title"`
	Currency    string      `json:"currency"`
	Criteria    []Criterion `json:"criteria"`
	Quotes      []Quote     `json:"quotes"`
	FewerReason string      `json:"fewer_reason"`
}

// DefaultCriteria is the starting table.
var DefaultCriteria = []Criterion{
	{"price", CritLower, 50}, {"delivery_days", CritLower, 20}, {"quality", CritScore, 20}, {"payment_days", CritHigher, 10},
}

func validateComparison(c bizrec.Core, in *ComparisonInput) error {
	if len(in.Criteria) == 0 {
		in.Criteria = append([]Criterion(nil), DefaultCriteria...)
	}
	total, seen := 0.0, map[string]bool{}
	for i := range in.Criteria {
		cr := &in.Criteria[i]
		key, err := c.Clean("criterion", cr.Key, 60, true)
		if err != nil {
			return invalid("criterion_invalid")
		}
		cr.Key = key
		if cr.Kind != CritLower && cr.Kind != CritHigher && cr.Kind != CritScore {
			return invalid("criterion_invalid")
		}
		if cr.Weight <= 0 || cr.Weight > 100 || math.IsNaN(cr.Weight) {
			return invalid("weights_invalid")
		}
		if seen[bizrec.Fold(key)] {
			return invalid("criterion_invalid")
		}
		seen[bizrec.Fold(key)] = true
		total += cr.Weight
	}
	if math.Abs(total-100) > 0.01 {
		return invalid("weights_sum")
	}
	if len(in.Quotes) < 2 || len(in.Quotes) > 12 {
		return invalid("quotes_count")
	}
	if len(in.Quotes) < 3 {
		r, err := c.Clean("fewer_reason", in.FewerReason, 400, true)
		if err != nil {
			return invalid("fewer_reason_required")
		}
		in.FewerReason = r
	}
	for i := range in.Quotes {
		q := &in.Quotes[i]
		name, err := c.Clean("supplier", q.Supplier, 160, true)
		if err != nil {
			return invalid("supplier_required")
		}
		q.Supplier = name
		src, err := cleanSources(c, []Source{q.Source})
		if err != nil {
			return invalid("quote_source_required")
		}
		q.Source = src[0]
		for _, cr := range in.Criteria {
			v, ok := q.Values[cr.Key]
			if !ok || math.IsNaN(v) || math.IsInf(v, 0) {
				return invalid("value_missing", "criterion", cr.Key)
			}
			switch {
			case v < 0, cr.Kind == CritScore && v > 10, cr.Kind == CritLower && v == 0 && strings.EqualFold(cr.Key, "price"):
				return invalid("value_invalid", "criterion", cr.Key)
			}
		}
	}
	return nil
}

// Score computes the table. Pure: the same data always gives the same ranking.
func Score(crit []Criterion, quotes []Quote) ([][]float64, []float64) {
	n := len(quotes)
	scores := make([][]float64, n)
	totals := make([]float64, n)
	for i := range scores {
		scores[i] = make([]float64, len(crit))
	}
	for j, cr := range crit {
		minPos, max := math.Inf(1), math.Inf(-1)
		for _, q := range quotes {
			v := q.Values[cr.Key]
			if v > 0 {
				minPos = math.Min(minPos, v)
			}
			max = math.Max(max, v)
		}
		for i, q := range quotes {
			v := q.Values[cr.Key]
			var sc float64
			switch cr.Kind {
			case CritLower:
				if v <= 0 {
					sc = 100 // nothing to wait for (a zero price is refused when the table is made)
				} else {
					sc = minPos / v * 100
				}
			case CritHigher:
				if max > 0 {
					sc = v / max * 100
				}
			case CritScore:
				sc = v * 10
			}
			sc = math.Round(sc*100) / 100
			scores[i][j] = sc
			totals[i] += sc * cr.Weight / 100
		}
	}
	for i := range totals {
		totals[i] = math.Round(totals[i]*100) / 100
	}
	return scores, totals
}

func (s *Service) viewComparison(ctx context.Context, org string, c Comparison, status string) ComparisonView {
	sc, tot := Score(c.Criteria, c.Quotes)
	out := Scored{Scores: sc, Totals: tot, Eligible: make([]bool, len(c.Quotes)), Issues: make([][]string, len(c.Quotes)), Recommended: -1}
	td := today(s.Core)
	for i, q := range c.Quotes {
		out.Eligible[i], out.Issues[i] = true, []string{}
		if q.SupplierID != "" {
			if r, err := s.Store.Get(ctx, org, q.SupplierID); err == nil && r.Kind == KindSupplier {
				ev := s.evaluate(ctx, org, supplierOf(r), td)
				if ev.Blocked {
					out.Issues[i] = append(out.Issues[i], "supplier_blocked")
				}
				for _, t := range ev.Missing {
					out.Issues[i] = append(out.Issues[i], "doc_missing:"+t)
				}
				for _, t := range ev.Expired {
					out.Issues[i] = append(out.Issues[i], "doc_expired:"+t)
				}
				out.Eligible[i] = ev.Usable
			}
		}
	}
	idx := []int{}
	for i := range c.Quotes {
		if out.Eligible[i] {
			idx = append(idx, i)
		}
	}
	sortBy(idx, func(x, y int) bool {
		if tot[x] != tot[y] {
			return tot[x] > tot[y]
		}
		return x < y
	})
	out.Ranking = idx
	if len(idx) > 0 {
		out.Recommended = idx[0]
	}
	for _, q := range c.Quotes {
		out.Sources = append(out.Sources, q.Source)
	}
	return ComparisonView{Comparison: c, Scored: out, Status: status}
}

func comparisonOf(r bizrec.Record) Comparison {
	var c Comparison
	_ = r.Decode(&c)
	c.ID, c.OfficeID = r.ID, r.OfficeID
	return c
}

// CreateComparison stores a table of quotations. Members of the department. Weights must add up to 100; fewer than three
// quotes need the reason; every quote cites its source.
func (s *Service) CreateComparison(ctx context.Context, org string, a bizrec.Actor, in ComparisonInput) (ComparisonView, error) {
	if _, err := s.memberOf(ctx, org, a, in.OfficeID); err != nil {
		return ComparisonView{}, err
	}
	if err := validateComparison(s.Core, &in); err != nil {
		return ComparisonView{}, err
	}
	title, err := s.Clean("title", in.Title, 160, true)
	if err != nil {
		return ComparisonView{}, invalid("title_required")
	}
	cur := strings.ToUpper(strings.TrimSpace(in.Currency))
	if cur == "" {
		return ComparisonView{}, invalid("currency_invalid")
	}
	for i := range in.Quotes {
		if sid := in.Quotes[i].SupplierID; sid != "" {
			if sp, err := s.supplierFor(ctx, org, a, sid); err != nil || sp.OfficeID != in.OfficeID {
				return ComparisonView{}, notFound("supplier_not_found")
			}
		}
	}
	c := Comparison{ID: bizrec.NewID(), OfficeID: in.OfficeID, Title: title, Currency: cur, Criteria: in.Criteria, Quotes: in.Quotes, FewerReason: in.FewerReason, CreatedBy: a.ID}
	if err := s.putComparison(ctx, org, c, "open"); err != nil {
		return ComparisonView{}, err
	}
	s.Log(ctx, org, a, "deptops.quotes.create", c.ID, map[string]any{"quotes": len(c.Quotes)})
	return s.viewComparison(ctx, org, c, "open"), nil
}

func (s *Service) putComparison(ctx context.Context, org string, c Comparison, status string) error {
	return s.putRec(ctx, org, bizrec.Record{ID: c.ID, Kind: KindQuotes, OfficeID: c.OfficeID, Status: status, CreatedBy: c.CreatedBy, CreatedAt: s.Clock(), UpdatedAt: s.Clock()}, c)
}

// Comparisons lists the tables of a department, newest first.
func (s *Service) Comparisons(ctx context.Context, org string, a bizrec.Actor, office string) ([]ComparisonView, error) {
	if _, err := s.memberOf(ctx, org, a, office); err != nil {
		return nil, err
	}
	all, _, err := s.ListVisible(ctx, org, a, KindQuotes)
	if err != nil {
		return nil, err
	}
	out := []ComparisonView{}
	for _, r := range all {
		if c := comparisonOf(r); c.OfficeID == office {
			out = append(out, s.viewComparison(ctx, org, c, r.Status))
		}
	}
	return out, nil
}

// Decide records the choice of a person. Choosing a quote that is not the recommended one needs a justification; a quote
// whose supplier cannot be used today cannot be chosen at all.
func (s *Service) Decide(ctx context.Context, org string, a bizrec.Actor, id string, chosen int, justification string) (ComparisonView, error) {
	r, _, err := s.Load(ctx, org, a, KindQuotes, id)
	if err != nil {
		return ComparisonView{}, notFound("comparison_not_found")
	}
	c := comparisonOf(r)
	if _, err := s.memberOf(ctx, org, a, c.OfficeID); err != nil {
		return ComparisonView{}, err
	}
	if r.Status == "decided" {
		return ComparisonView{}, conflict("already_decided")
	}
	if chosen < 0 || chosen >= len(c.Quotes) {
		return ComparisonView{}, invalid("choice_invalid")
	}
	v := s.viewComparison(ctx, org, c, "open")
	if !v.Scored.Eligible[chosen] {
		return ComparisonView{}, conflict("supplier_not_eligible")
	}
	just, err := s.Clean("justification", justification, 600, chosen != v.Scored.Recommended)
	if err != nil {
		return ComparisonView{}, invalid("justification_required")
	}
	c.Decision = &Decision{Chosen: chosen, Justification: just, By: a.ID, At: s.Clock().Format(time.RFC3339)}
	if err := s.putComparison(ctx, org, c, "decided"); err != nil {
		return ComparisonView{}, err
	}
	s.Log(ctx, org, a, "deptops.quotes.decide", c.ID, map[string]any{"recommended": chosen == v.Scored.Recommended})
	return s.viewComparison(ctx, org, c, "decided"), nil
}
