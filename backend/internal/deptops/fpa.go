package deptops

import (
	"context"
	"math"
	"strconv"
	"strings"

	"aiworkforce/backend/internal/bizrec"
)

// FP&A (F12): the budget each department captured against what was actually spent, consolidated up the tree of
// departments, with a written explanation for every variance that matters. The actuals are numbers a person of finance
// brings (a balance, a ledger export) and every one carries the SOURCE it came from; an explanation without a source is
// refused, because «explained» must mean «a person can check where it comes from». The report is computed in code from
// those records; nothing here invents a figure.

// Source says where a number or an explanation comes from.
type Source struct {
	Kind string `json:"kind"` // file | ledger | report | meeting | other
	Ref  string `json:"ref"`  // a path of the drive, a report name, a document number
	Note string `json:"note,omitempty"`
}

func cleanSources(c bizrec.Core, in []Source) ([]Source, error) {
	out := []Source{}
	for _, s := range in {
		ref, err := c.Clean("source", s.Ref, 300, true)
		if err != nil {
			return nil, invalid("source_required")
		}
		note, err := c.Clean("note", s.Note, 300, false)
		if err != nil {
			return nil, invalid("source_required")
		}
		kind := strings.TrimSpace(s.Kind)
		switch kind {
		case "file", "ledger", "report", "meeting", "other":
		default:
			kind = "other"
		}
		out = append(out, Source{Kind: kind, Ref: ref, Note: note})
	}
	if len(out) == 0 {
		return nil, invalid("source_required")
	}
	return out, nil
}

// BudgetRow is one category of a department's budget by month.
type BudgetRow struct {
	Category string      `json:"category"`
	Months   [12]float64 `json:"months"`
}

// BudgetReader reads the budget sheet of a department the actor may read (directionops). ok is false when there is none.
type BudgetReader interface {
	Rows(ctx context.Context, org string, a bizrec.Actor, office string, year int) (rows []BudgetRow, currency string, ok bool, err error)
}

// Actual is the real spending of one category of one department in one month.
type Actual struct {
	ID       string  `json:"id"`
	OfficeID string  `json:"office_id"`
	Year     int     `json:"year"`
	Month    int     `json:"month"`
	Category string  `json:"category"`
	Amount   float64 `json:"amount"`
	Source   Source  `json:"source"`
}

// ActualInput is one line of actuals.
type ActualInput struct {
	Category string  `json:"category"`
	Amount   float64 `json:"amount"`
	Source   Source  `json:"source"`
}

func catKey(s string) string { return bizrec.Fold(strings.TrimSpace(s)) }

func actualID(office string, year, month int, cat string) string {
	return "act:" + office + ":" + strconv.Itoa(year) + ":" + strconv.Itoa(month) + ":" + catKey(cat)
}

// PutActuals stores (replacing) the actuals of a department for a month. Members of the department.
func (s *Service) PutActuals(ctx context.Context, org string, a bizrec.Actor, office string, year, month int, lines []ActualInput) (int, error) {
	if _, err := s.memberOf(ctx, org, a, office); err != nil {
		return 0, err
	}
	if year < 2000 || year > 2100 || month < 1 || month > 12 {
		return 0, invalid("period_invalid")
	}
	if len(lines) == 0 || len(lines) > 500 {
		return 0, invalid("lines_invalid")
	}
	for _, l := range lines {
		if strings.TrimSpace(l.Category) == "" || math.IsNaN(l.Amount) || math.IsInf(l.Amount, 0) {
			return 0, invalid("line_invalid")
		}
		if _, err := cleanSources(s.Core, []Source{l.Source}); err != nil {
			return 0, err
		}
	}
	for _, l := range lines {
		src, _ := cleanSources(s.Core, []Source{l.Source})
		cat, err := s.Clean("category", l.Category, 80, true)
		if err != nil {
			return 0, invalid("line_invalid")
		}
		ac := Actual{ID: actualID(office, year, month, cat), OfficeID: office, Year: year, Month: month, Category: cat, Amount: round2(l.Amount), Source: src[0]}
		if err := s.putRec(ctx, org, bizrec.Record{ID: ac.ID, Kind: KindActual, OfficeID: office, ParentID: strconv.Itoa(year), CreatedBy: a.ID, CreatedAt: s.Clock(), UpdatedAt: s.Clock()}, ac); err != nil {
			return 0, err
		}
	}
	s.Log(ctx, org, a, "deptops.fpa.actuals", office, map[string]any{"year": year, "month": month, "lines": len(lines)})
	return len(lines), nil
}

func round2(f float64) float64 { return math.Round(f*100) / 100 }

// Variance is the written explanation of a variance, with its sources.
type Variance struct {
	ID       string   `json:"id"`
	OfficeID string   `json:"office_id"`
	Year     int      `json:"year"`
	Month    int      `json:"month"` // the variance is the year to date through this month
	Category string   `json:"category"`
	Text     string   `json:"text"`
	Sources  []Source `json:"sources"`
	By       string   `json:"by"`
}

// VarianceInput explains one variance.
type VarianceInput struct {
	OfficeID string   `json:"office_id"`
	Year     int      `json:"year"`
	Month    int      `json:"month"`
	Category string   `json:"category"`
	Text     string   `json:"text"`
	Sources  []Source `json:"sources"`
}

// Explain stores the explanation of a variance. At least one source is required: an explanation nobody can trace is not
// one. Members of the department.
func (s *Service) Explain(ctx context.Context, org string, a bizrec.Actor, in VarianceInput) (Variance, error) {
	if _, err := s.memberOf(ctx, org, a, in.OfficeID); err != nil {
		return Variance{}, err
	}
	if in.Year < 2000 || in.Year > 2100 || in.Month < 1 || in.Month > 12 || strings.TrimSpace(in.Category) == "" {
		return Variance{}, invalid("period_invalid")
	}
	text, err := s.Clean("text", in.Text, 1200, true)
	if err != nil {
		return Variance{}, invalid("text_required")
	}
	src, err := cleanSources(s.Core, in.Sources)
	if err != nil {
		return Variance{}, err
	}
	cat, err := s.Clean("category", in.Category, 80, true)
	if err != nil {
		return Variance{}, invalid("line_invalid")
	}
	v := Variance{ID: "var:" + in.OfficeID + ":" + strconv.Itoa(in.Year) + ":" + strconv.Itoa(in.Month) + ":" + catKey(cat), OfficeID: in.OfficeID, Year: in.Year, Month: in.Month, Category: cat, Text: text, Sources: src, By: a.ID}
	if err := s.putRec(ctx, org, bizrec.Record{ID: v.ID, Kind: KindVariance, OfficeID: in.OfficeID, ParentID: strconv.Itoa(in.Year), CreatedBy: a.ID, CreatedAt: s.Clock(), UpdatedAt: s.Clock()}, v); err != nil {
		return Variance{}, err
	}
	s.Log(ctx, org, a, "deptops.fpa.explain", v.ID, map[string]any{"sources": len(src)})
	return v, nil
}

// FPALine is one category of one department: budget and actual year to date, and the variance.
type FPALine struct {
	OfficeID    string    `json:"office_id"`
	Category    string    `json:"category"`
	Budget      float64   `json:"budget"`
	Actual      float64   `json:"actual"`
	Variance    float64   `json:"variance"`     // actual - budget: positive = overspent
	VariancePct float64   `json:"variance_pct"` // of the budget; 0 when there is no budget
	NoBudget    bool      `json:"no_budget,omitempty"`
	Material    bool      `json:"material"` // |variance| passes the threshold: it needs an explanation
	Explanation *Variance `json:"explanation,omitempty"`
	Unexplained bool      `json:"unexplained,omitempty"`
}

// FPAOffice is the total of one department.
type FPAOffice struct {
	OfficeID    string  `json:"office_id"`
	Budget      float64 `json:"budget"`
	Actual      float64 `json:"actual"`
	Variance    float64 `json:"variance"`
	VariancePct float64 `json:"variance_pct"`
	NoBudget    bool    `json:"no_budget,omitempty"` // the department has not submitted a budget for the year
}

// FPAReport is the consolidation of a department and everything under it, year to date through `Month`.
type FPAReport struct {
	OfficeID    string      `json:"office_id"`
	Year        int         `json:"year"`
	Month       int         `json:"month"`
	Currency    string      `json:"currency,omitempty"`
	ThresholdPc float64     `json:"threshold_pct"`
	Lines       []FPALine   `json:"lines"`
	Offices     []FPAOffice `json:"offices"`
	Total       FPAOffice   `json:"total"`
	Unexplained int         `json:"unexplained"`
	Hidden      int         `json:"hidden"` // departments of the branch the person may not read: not in the totals
}

// Consolidate reads the budget and the actuals of a department and of every department below it that the actor may
// read, and compares them year to date. thresholdPct is the variance (in %) from which an explanation is needed
// (default 10). A department the person may not read is counted in Hidden and left out: no figure of it is shown.
func (s *Service) Consolidate(ctx context.Context, org string, a bizrec.Actor, office string, year, month int, thresholdPct float64) (FPAReport, error) {
	v, err := s.memberOf(ctx, org, a, office)
	if err != nil {
		return FPAReport{}, err
	}
	if year < 2000 || year > 2100 || month < 1 || month > 12 {
		return FPAReport{}, invalid("period_invalid")
	}
	if thresholdPct <= 0 {
		thresholdPct = 10
	}
	ids := []string{office}
	if m := v.Model(); m != nil {
		ids = append(ids, m.Descendants(office)...)
	}
	rep := FPAReport{OfficeID: office, Year: year, Month: month, ThresholdPc: thresholdPct, Lines: []FPALine{}, Offices: []FPAOffice{}}
	acts, err := s.Store.List(ctx, org, KindActual)
	if err != nil {
		return rep, err
	}
	vars, err := s.Store.List(ctx, org, KindVariance)
	if err != nil {
		return rep, err
	}
	for _, oid := range ids {
		if !v.Member(a, oid) {
			rep.Hidden++
			continue
		}
		type acc struct {
			budget, actual float64
			label          string
			hasBudget      bool
		}
		cats := map[string]*acc{}
		get := func(label string) *acc {
			k := catKey(label)
			if cats[k] == nil {
				cats[k] = &acc{label: label}
			}
			return cats[k]
		}
		hasSheet := false
		if s.Budget != nil {
			rows, cur, ok, err := s.Budget.Rows(ctx, org, a, oid, year)
			if err == nil && ok {
				hasSheet = true
				if rep.Currency == "" {
					rep.Currency = cur
				}
				for _, r := range rows {
					c := get(r.Category)
					c.hasBudget = true
					for m := 0; m < month; m++ {
						c.budget += r.Months[m]
					}
				}
			}
		}
		for _, r := range acts {
			var ac Actual
			if r.OfficeID != oid || r.Decode(&ac) != nil || ac.Year != year || ac.Month > month {
				continue
			}
			get(ac.Category).actual += ac.Amount
		}
		of := FPAOffice{OfficeID: oid, NoBudget: !hasSheet}
		for _, c := range cats {
			ln := FPALine{OfficeID: oid, Category: c.label, Budget: round2(c.budget), Actual: round2(c.actual), NoBudget: !c.hasBudget}
			ln.Variance = round2(ln.Actual - ln.Budget)
			if ln.Budget != 0 {
				ln.VariancePct = round2(ln.Variance / ln.Budget * 100)
			}
			ln.Material = (ln.Budget == 0 && ln.Actual != 0) || math.Abs(ln.VariancePct) >= thresholdPct
			for _, r := range vars {
				var ex Variance
				if r.OfficeID == oid && r.Decode(&ex) == nil && ex.Year == year && ex.Month == month && catKey(ex.Category) == catKey(c.label) {
					e := ex
					ln.Explanation = &e
				}
			}
			ln.Unexplained = ln.Material && ln.Explanation == nil
			if ln.Unexplained {
				rep.Unexplained++
			}
			rep.Lines = append(rep.Lines, ln)
			of.Budget += ln.Budget
			of.Actual += ln.Actual
		}
		of.Budget, of.Actual = round2(of.Budget), round2(of.Actual)
		of.Variance = round2(of.Actual - of.Budget)
		if of.Budget != 0 {
			of.VariancePct = round2(of.Variance / of.Budget * 100)
		}
		rep.Offices = append(rep.Offices, of)
		rep.Total.Budget += of.Budget
		rep.Total.Actual += of.Actual
	}
	rep.Total.OfficeID = office
	rep.Total.Budget, rep.Total.Actual = round2(rep.Total.Budget), round2(rep.Total.Actual)
	rep.Total.Variance = round2(rep.Total.Actual - rep.Total.Budget)
	if rep.Total.Budget != 0 {
		rep.Total.VariancePct = round2(rep.Total.Variance / rep.Total.Budget * 100)
	}
	sortBy(rep.Lines, func(x, y FPALine) bool {
		if x.Unexplained != y.Unexplained {
			return x.Unexplained
		}
		return math.Abs(x.Variance) > math.Abs(y.Variance)
	})
	return rep, nil
}
