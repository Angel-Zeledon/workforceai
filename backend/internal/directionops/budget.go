package directionops

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"math"
	"sort"
	"strings"
	"time"

	"github.com/xuri/excelize/v2"

	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/domain"
)

// Budget capture (C15): every department fills the same template (concept by month), the sheet is checked (the sums
// of each line and of the sheet), and the consolidation adds the departments, lists who is missing and compares with
// the previous year. This is the BUSINESS budget of the department, not the AI spending cap of budgetcaps.

// BudgetLine is one concept of a department's budget: twelve months and the total the person wrote.
type BudgetLine struct {
	Category string       `json:"category"`
	Concept  string       `json:"concept"`
	Months   [12]*float64 `json:"months"`          // nil = the cell was left empty
	Total    *float64     `json:"total,omitempty"` // the total column as written, to compare with the months
	Note     string       `json:"note,omitempty"`
}

// BudgetSheet is the capture of one department for one year.
type BudgetSheet struct {
	ID            string       `json:"id"`
	OfficeID      string       `json:"office_id"`
	Year          int          `json:"year"`
	Currency      string       `json:"currency"`
	Lines         []BudgetLine `json:"lines"`
	DeclaredTotal *float64     `json:"declared_total,omitempty"`
	Submitted     bool         `json:"submitted"`
	SubmittedBy   string       `json:"submitted_by,omitempty"`
	CreatedBy     string       `json:"created_by"`
	UpdatedAt     time.Time    `json:"updated_at"`
}

// BudgetIssue is one finding of the sum checks.
type BudgetIssue struct {
	Line int    `json:"line"` // 1-based; 0 = the sheet
	Kind string `json:"kind"` // line_total | sheet_total | empty_month | negative | no_lines
	Text string `json:"text"`
}

func sum(l *BudgetLine) float64 {
	t := 0.0
	for _, m := range l.Months {
		if m != nil {
			t += *m
		}
	}
	return t
}

// SheetTotal is the sum of the months of every line.
func (b BudgetSheet) SheetTotal() float64 {
	t := 0.0
	for i := range b.Lines {
		t += sum(&b.Lines[i])
	}
	return round2(t)
}

func round2(f float64) float64 { return math.Round(f*100) / 100 }

// CheckSheet runs the sum checks: each line's written total against its months, the sheet's written total against its
// lines, months left empty and negative amounts.
func CheckSheet(b BudgetSheet) []BudgetIssue {
	var out []BudgetIssue
	if len(b.Lines) == 0 {
		return []BudgetIssue{{Kind: "no_lines", Text: "La hoja no tiene ninguna línea."}}
	}
	for i := range b.Lines {
		l := &b.Lines[i]
		empty := 0
		for m, v := range l.Months {
			if v == nil {
				empty++
			} else if *v < 0 {
				out = append(out, BudgetIssue{Line: i + 1, Kind: "negative", Text: fmt.Sprintf("«%s»: el mes %d es negativo.", l.Concept, m+1)})
			}
		}
		if empty > 0 && empty < 12 {
			out = append(out, BudgetIssue{Line: i + 1, Kind: "empty_month", Text: fmt.Sprintf("«%s»: faltan %d meses por llenar.", l.Concept, empty)})
		}
		if l.Total != nil && math.Abs(*l.Total-sum(l)) > 0.01 {
			out = append(out, BudgetIssue{Line: i + 1, Kind: "line_total", Text: fmt.Sprintf("«%s»: el total escrito (%.2f) no coincide con la suma de los meses (%.2f).", l.Concept, *l.Total, round2(sum(l)))})
		}
	}
	if b.DeclaredTotal != nil && math.Abs(*b.DeclaredTotal-b.SheetTotal()) > 0.01 {
		out = append(out, BudgetIssue{Kind: "sheet_total", Text: fmt.Sprintf("El total de la hoja (%.2f) no coincide con la suma de las líneas (%.2f).", *b.DeclaredTotal, b.SheetTotal())})
	}
	return out
}

// BudgetTemplateXLSX builds the template every department fills: category, concept, twelve months and a total
// column with the formula, plus a total row. Same layout for everybody, so the consolidation never rebuilds it.
func BudgetTemplateXLSX(officeName string, year int, categories []string) ([]byte, error) {
	f := excelize.NewFile()
	defer f.Close()
	sh := "Presupuesto"
	f.SetSheetName("Sheet1", sh)
	head := []any{"Categoría", "Concepto"}
	for m := 1; m <= 12; m++ {
		head = append(head, time.Month(m).String()[:3])
	}
	head = append(head, "Total", "Nota")
	_ = f.SetSheetRow(sh, "A3", &head)
	_ = f.SetCellValue(sh, "A1", fmt.Sprintf("Presupuesto %d - %s", year, officeName))
	if len(categories) == 0 {
		categories = []string{"Nómina", "Servicios", "Proveedores", "Viajes", "Otros"}
	}
	row := 4
	for _, c := range categories {
		_ = f.SetCellValue(sh, fmt.Sprintf("A%d", row), c)
		_ = f.SetCellFormula(sh, fmt.Sprintf("O%d", row), fmt.Sprintf("SUM(C%d:N%d)", row, row))
		row++
	}
	_ = f.SetCellValue(sh, fmt.Sprintf("B%d", row), "TOTAL")
	_ = f.SetCellFormula(sh, fmt.Sprintf("O%d", row), fmt.Sprintf("SUM(O4:O%d)", row-1))
	var buf bytes.Buffer
	if err := f.Write(&buf); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}

func cellFloat(s string) *float64 {
	s = strings.TrimSpace(strings.NewReplacer("$", "", ",", "", " ", "").Replace(s))
	if s == "" {
		return nil
	}
	var v float64
	if _, err := fmt.Sscanf(s, "%g", &v); err != nil {
		return nil
	}
	return &v
}

// ParseBudgetXLSX reads a filled template: the header is on row 3, lines follow until the row «TOTAL». Written
// totals are read from the values the file stores (a formula's last result).
func ParseBudgetXLSX(data []byte) (BudgetSheet, error) {
	f, err := excelize.OpenReader(bytes.NewReader(data))
	if err != nil {
		return BudgetSheet{}, bizrec.Invalid("the workbook could not be opened")
	}
	defer f.Close()
	sheets := f.GetSheetList()
	if len(sheets) == 0 {
		return BudgetSheet{}, bizrec.Invalid("the workbook has no sheets")
	}
	rows, err := f.GetRows(sheets[0])
	if err != nil {
		return BudgetSheet{}, bizrec.Invalid("the sheet could not be read")
	}
	b := BudgetSheet{Currency: "MXN"}
	for i, r := range rows {
		if i < 3 {
			continue
		}
		get := func(c int) string {
			if c < len(r) {
				return r[c]
			}
			return ""
		}
		if strings.EqualFold(strings.TrimSpace(get(1)), "total") {
			b.DeclaredTotal = cellFloat(get(14))
			break
		}
		if strings.TrimSpace(get(0)) == "" && strings.TrimSpace(get(1)) == "" {
			continue
		}
		if len(b.Lines) >= 300 {
			return b, bizrec.Invalid("too many lines")
		}
		l := BudgetLine{Category: strings.TrimSpace(get(0)), Concept: strings.TrimSpace(get(1)), Total: cellFloat(get(14)), Note: strings.TrimSpace(get(15))}
		if l.Concept == "" {
			l.Concept = l.Category
		}
		for m := 0; m < 12; m++ {
			l.Months[m] = cellFloat(get(2 + m))
		}
		b.Lines = append(b.Lines, l)
	}
	return b, nil
}

func sheetOf(r bizrec.Record) BudgetSheet {
	var b BudgetSheet
	_ = r.Decode(&b)
	b.ID, b.OfficeID, b.UpdatedAt = r.ID, r.OfficeID, r.UpdatedAt
	b.Submitted = r.Status == "submitted"
	return b
}

// SaveSheet stores the capture of an office for a year (one per office and year: the last save wins until it is
// submitted). It returns the sum checks; a sheet with findings is saved as a draft and cannot be submitted.
func (s *Service) SaveSheet(ctx context.Context, org string, a bizrec.Actor, office string, year int, b BudgetSheet) (BudgetSheet, []BudgetIssue, error) {
	v := s.View(ctx, org)
	if office == "" || !v.Member(a, office) {
		return b, nil, bizrec.Forbidden("you capture the budget of your own department")
	}
	if year < 2000 || year > 2100 {
		return b, nil, bizrec.Invalid("year is not valid")
	}
	id := fmt.Sprintf("budget-%s-%d", office, year)
	now := s.Clock()
	status, created := "draft", now
	if old, err := s.Store.Get(ctx, org, id); err == nil {
		if old.Status == "submitted" {
			return b, nil, bizrec.Invalid("the budget was already submitted: ask the finance team to reopen it")
		}
		created = old.CreatedAt
	}
	for i := range b.Lines {
		var err error
		if b.Lines[i].Concept, err = s.Clean("concept", b.Lines[i].Concept, 160, true); err != nil {
			return b, nil, err
		}
		if b.Lines[i].Category, err = s.Clean("category", b.Lines[i].Category, 80, false); err != nil {
			return b, nil, err
		}
	}
	if len(b.Lines) > 300 {
		return b, nil, bizrec.Invalid("too many lines")
	}
	b.ID, b.OfficeID, b.Year, b.CreatedBy, b.UpdatedAt, b.Submitted = id, office, year, a.ID, now, false
	if b.Currency == "" {
		b.Currency = "MXN"
	}
	r := bizrec.Record{ID: id, Kind: bizrec.KindBudgetSheet, OfficeID: office, Status: status, CreatedBy: a.ID, CreatedAt: created, UpdatedAt: now}
	if err := r.Encode(b); err != nil {
		return b, nil, err
	}
	if err := s.Store.Put(ctx, org, r); err != nil {
		return b, nil, err
	}
	s.Log(ctx, org, a, "budget.saved", id, map[string]any{"lines": len(b.Lines)})
	return b, CheckSheet(b), nil
}

// Sheet returns the capture of a department for a year (an empty draft when nothing was saved), for the people who may read
// it (the department's members; the direction reads the consolidation).
func (s *Service) Sheet(ctx context.Context, org string, a bizrec.Actor, office string, year int) (BudgetSheet, []BudgetIssue, error) {
	if year < 2000 || year > 2100 {
		return BudgetSheet{}, nil, bizrec.Invalid("year is not valid")
	}
	r, _, err := s.Load(ctx, org, a, bizrec.KindBudgetSheet, fmt.Sprintf("budget-%s-%d", office, year))
	if err != nil {
		if errors.Is(err, domain.ErrNotFound) {
			return BudgetSheet{ID: fmt.Sprintf("budget-%s-%d", office, year), OfficeID: office, Year: year, Currency: "MXN", Lines: []BudgetLine{}}, nil, nil
		}
		return BudgetSheet{}, nil, err
	}
	b := sheetOf(r)
	return b, CheckSheet(b), nil
}

// SubmitSheet closes the capture of the department; refused while the sum checks find anything.
func (s *Service) SubmitSheet(ctx context.Context, org string, a bizrec.Actor, office string, year int) (BudgetSheet, error) {
	id := fmt.Sprintf("budget-%s-%d", office, year)
	r, v, err := s.Load(ctx, org, a, bizrec.KindBudgetSheet, id)
	if err != nil {
		return BudgetSheet{}, err
	}
	if !v.Lead(a, office) {
		return BudgetSheet{}, bizrec.Forbidden("the leader of the department submits the budget")
	}
	b := sheetOf(r)
	if issues := CheckSheet(b); len(issues) > 0 {
		return b, bizrec.Invalid(fmt.Sprintf("the sheet has %d things to fix before it can be submitted", len(issues)))
	}
	r.Status, r.UpdatedAt = "submitted", s.Clock()
	b.SubmittedBy, b.Submitted = a.ID, true
	if err := r.Encode(b); err != nil {
		return b, err
	}
	if err := s.Store.Put(ctx, org, r); err != nil {
		return b, err
	}
	s.Log(ctx, org, a, "budget.submitted", id, nil)
	return b, nil
}

// Consolidated is the sum of the departments.
type Consolidated struct {
	Year         int                      `json:"year"`
	ByOffice     map[string]float64       `json:"by_office"`
	ByCategory   map[string]float64       `json:"by_category"`
	ByMonth      [12]float64              `json:"by_month"`
	Total        float64                  `json:"total"`
	Missing      []string                 `json:"missing"` // departments expected that submitted nothing
	Draft        []string                 `json:"draft"`   // departments with a sheet that is not submitted
	Issues       map[string][]BudgetIssue `json:"issues,omitempty"`
	PreviousYear float64                  `json:"previous_year_total,omitempty"`
	DeltaPct     *float64                 `json:"delta_pct,omitempty"`
	SumCheckOK   bool                     `json:"sum_check_ok"` // total by office = total by category = total by month
}

// Consolidate adds the sheets of the departments the person may read. expected are the departments that must
// submit (a department of the list without a sheet is reported missing). Only submitted sheets count in the total;
// drafts are listed apart.
func (s *Service) Consolidate(ctx context.Context, org string, a bizrec.Actor, year int, expected []string) (Consolidated, error) {
	rs, _, err := s.ListVisible(ctx, org, a, bizrec.KindBudgetSheet)
	if err != nil {
		return Consolidated{}, err
	}
	c := Consolidated{Year: year, ByOffice: map[string]float64{}, ByCategory: map[string]float64{}, Missing: []string{}, Draft: []string{}, Issues: map[string][]BudgetIssue{}}
	have := map[string]bool{}
	prev := 0.0
	for _, r := range rs {
		b := sheetOf(r)
		if b.Year == year-1 && b.Submitted {
			prev += b.SheetTotal()
		}
		if b.Year != year {
			continue
		}
		have[b.OfficeID] = true
		if iss := CheckSheet(b); len(iss) > 0 {
			c.Issues[b.OfficeID] = iss
		}
		if !b.Submitted {
			c.Draft = append(c.Draft, b.OfficeID)
			continue
		}
		c.ByOffice[b.OfficeID] += b.SheetTotal()
		for i := range b.Lines {
			l := &b.Lines[i]
			cat := l.Category
			if cat == "" {
				cat = "Sin categoría"
			}
			c.ByCategory[cat] += sum(l)
			for m, v := range l.Months {
				if v != nil {
					c.ByMonth[m] += *v
				}
			}
		}
	}
	for _, e := range expected {
		if !have[e] {
			c.Missing = append(c.Missing, e)
		}
	}
	sort.Strings(c.Missing)
	sort.Strings(c.Draft)
	to, tc, tm := 0.0, 0.0, 0.0
	for k, v := range c.ByOffice {
		c.ByOffice[k] = round2(v)
		to += v
	}
	for k, v := range c.ByCategory {
		c.ByCategory[k] = round2(v)
		tc += v
	}
	for i, v := range c.ByMonth {
		c.ByMonth[i] = round2(v)
		tm += v
	}
	c.Total = round2(to)
	c.SumCheckOK = math.Abs(to-tc) < 0.01 && math.Abs(to-tm) < 0.01
	if prev > 0 {
		c.PreviousYear = round2(prev)
		d := round2((to - prev) / prev * 100)
		c.DeltaPct = &d
	}
	return c, nil
}
