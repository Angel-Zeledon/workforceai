package treasuryops

import (
	"context"
	"errors"
	"sort"
	"strconv"
	"strings"
	"time"

	"aiworkforce/backend/internal/bankstmt"
	"aiworkforce/backend/internal/bizrec"
)

// The 13-week cash forecast (audit T2). It is arithmetic over three inputs the department owns, with the assumptions
// written next to the numbers: the opening balance (from the bank statement), what will be collected (receivables) and
// what will be paid (payables, payroll, taxes, debt), plus the recurring items. No model, no guess: the same inputs
// always give the same table, and every assumption that moved a date is listed.

// Item kinds of a cash movement.
const (
	ItemAR        = "ar"
	ItemAP        = "ap"
	ItemPayroll   = "payroll"
	ItemTax       = "tax"
	ItemDebt      = "debt"
	ItemOther     = "other"
	ItemRecurring = "recurring"
)

// CashItem is one expected movement: positive collects, negative pays.
type CashItem struct {
	Date   string `json:"date"`
	Amount int64  `json:"amount"` // cents
	Kind   string `json:"kind"`
	Ref    string `json:"ref,omitempty"`
	Party  string `json:"party,omitempty"`
}

// Recurring is a movement that repeats (payroll every other Friday, rent on the 1st).
type Recurring struct {
	Label  string `json:"label"`
	Amount int64  `json:"amount"`
	Every  string `json:"every"` // weekly | monthly
	Day    int    `json:"day"`   // weekly: 0 = Sunday .. 6; monthly: day of the month (31 = the last day)
	Kind   string `json:"kind,omitempty"`
}

// ForecastInput is what the department gives.
type ForecastInput struct {
	OfficeID       string      `json:"office_id"`
	Name           string      `json:"name"`
	Start          string      `json:"start"` // the Monday of week 1 ("" = the Monday of this week)
	Currency       string      `json:"currency"`
	Opening        int64       `json:"opening"` // cents
	OpeningSource  string      `json:"opening_source,omitempty"`
	Items          []CashItem  `json:"items"`
	Recurring      []Recurring `json:"recurring"`
	MinBuffer      int64       `json:"min_buffer"`       // cents: the closing balance the department does not want to go under
	OverdueARWeeks int         `json:"overdue_ar_weeks"` // assumption: an overdue receivable is collected this many weeks after the start (default 4)
	Assumptions    []string    `json:"assumptions"`
}

// Week is one week of the table.
type Week struct {
	N        int    `json:"n"`
	From     string `json:"from"`
	To       string `json:"to"`
	Inflows  int64  `json:"inflows"`
	Outflows int64  `json:"outflows"` // negative
	Net      int64  `json:"net"`
	Closing  int64  `json:"closing"`
	Items    int    `json:"items"`
}

// Moved is an item the assumptions moved (an overdue one) or dropped (after week 13).
type Moved struct {
	Item  CashItem `json:"item"`
	Rule  string   `json:"rule"` // overdue_ap_week1 | overdue_ar_delayed | after_horizon
	ToDay string   `json:"to,omitempty"`
}

// ForecastResult is the table and what to look at.
type ForecastResult struct {
	Weeks      []Week  `json:"weeks"`
	Opening    int64   `json:"opening"`
	MinClosing int64   `json:"min_closing"`
	MinWeek    int     `json:"min_week"`
	Shortfall  []int   `json:"shortfall_weeks"` // weeks that close under the buffer
	Moved      []Moved `json:"moved"`
}

// Forecast is the saved record.
type Forecast struct {
	bizrec.Meta
	Input      ForecastInput  `json:"input"`
	Result     ForecastResult `json:"result"`
	ApprovedBy string         `json:"approved_by,omitempty"`
}

func monday(t time.Time) time.Time {
	t = time.Date(t.Year(), t.Month(), t.Day(), 0, 0, 0, 0, time.UTC)
	off := (int(t.Weekday()) + 6) % 7
	return t.AddDate(0, 0, -off)
}

func lastDayOfMonth(y int, m time.Month) int { return time.Date(y, m+1, 0, 0, 0, 0, 0, time.UTC).Day() }

// expand turns the recurring items into dated items inside the horizon.
func expand(rs []Recurring, from, to time.Time) []CashItem {
	var out []CashItem
	for _, r := range rs {
		kind := r.Kind
		if kind == "" {
			kind = ItemRecurring
		}
		switch r.Every {
		case "weekly":
			for d := from; d.Before(to); d = d.AddDate(0, 0, 1) {
				if int(d.Weekday()) == r.Day {
					out = append(out, CashItem{Date: d.Format(day), Amount: r.Amount, Kind: kind, Party: r.Label})
				}
			}
		case "monthly":
			for m := time.Date(from.Year(), from.Month(), 1, 0, 0, 0, 0, time.UTC); m.Before(to); m = m.AddDate(0, 1, 0) {
				dd := r.Day
				if l := lastDayOfMonth(m.Year(), m.Month()); dd > l || dd < 1 {
					dd = l
				}
				d := time.Date(m.Year(), m.Month(), dd, 0, 0, 0, 0, time.UTC)
				if !d.Before(from) && d.Before(to) {
					out = append(out, CashItem{Date: d.Format(day), Amount: r.Amount, Kind: kind, Party: r.Label})
				}
			}
		}
	}
	return out
}

// Compute builds the 13 weeks. It is a pure function: it needs no store and no clock beyond `today`.
func Compute(in ForecastInput, today time.Time) (ForecastResult, error) {
	var res ForecastResult
	start := monday(today)
	if in.Start != "" {
		t, ok := parseDay(in.Start)
		if !ok {
			return res, bizrec.BadInput("ofi_bad_date")
		}
		start = monday(t)
	}
	end := start.AddDate(0, 0, 13*7)
	delay := in.OverdueARWeeks
	if delay <= 0 || delay > 12 {
		delay = 4
	}
	res.Opening = in.Opening
	res.Weeks = make([]Week, 13)
	for i := range res.Weeks {
		f := start.AddDate(0, 0, i*7)
		res.Weeks[i] = Week{N: i + 1, From: f.Format(day), To: f.AddDate(0, 0, 6).Format(day)}
	}
	items := append(append([]CashItem{}, in.Items...), expand(in.Recurring, start, end)...)
	sort.SliceStable(items, func(i, j int) bool { return items[i].Date < items[j].Date })
	for _, it := range items {
		d, ok := parseDay(it.Date)
		if !ok || it.Amount == 0 {
			return res, bizrec.BadInput("tre_bad_item")
		}
		switch {
		case d.Before(start) && it.Amount < 0:
			res.Moved = append(res.Moved, Moved{Item: it, Rule: "overdue_ap_week1", ToDay: start.Format(day)})
			d = start
		case d.Before(start):
			d = start.AddDate(0, 0, (delay-1)*7)
			res.Moved = append(res.Moved, Moved{Item: it, Rule: "overdue_ar_delayed", ToDay: d.Format(day)})
		case !d.Before(end):
			res.Moved = append(res.Moved, Moved{Item: it, Rule: "after_horizon"})
			continue
		}
		w := int(d.Sub(start).Hours() / 24 / 7)
		if it.Amount > 0 {
			res.Weeks[w].Inflows += it.Amount
		} else {
			res.Weeks[w].Outflows += it.Amount
		}
		res.Weeks[w].Items++
	}
	bal := in.Opening
	res.MinClosing, res.MinWeek = 0, 0
	for i := range res.Weeks {
		w := &res.Weeks[i]
		w.Net = w.Inflows + w.Outflows
		bal += w.Net
		w.Closing = bal
		if i == 0 || bal < res.MinClosing {
			res.MinClosing, res.MinWeek = bal, w.N
		}
		if bal < in.MinBuffer {
			res.Shortfall = append(res.Shortfall, w.N)
		}
	}
	return res, nil
}

// SaveForecast computes and saves a forecast. It needs the assumptions in writing: a forecast without them is a number
// nobody can discuss.
func (s *Service) SaveForecast(ctx context.Context, org string, a bizrec.Actor, in ForecastInput) (Forecast, error) {
	var f Forecast
	if _, err := s.RequireOffice(ctx, org, a, in.OfficeID); err != nil {
		return f, err
	}
	var err error
	if in.Name, err = s.Text(in.Name, 120, true); err != nil {
		return f, err
	}
	if len(in.Items) > 5000 || len(in.Recurring) > 100 || len(in.Assumptions) > 30 {
		return f, bizrec.BadInput("ofi_too_many")
	}
	clean := []string{}
	for _, x := range in.Assumptions {
		t, err := s.Text(x, 300, false)
		if err != nil {
			return f, err
		}
		if t != "" {
			clean = append(clean, t)
		}
	}
	if len(clean) == 0 {
		return f, bizrec.BadInput("tre_assumptions_required")
	}
	in.Assumptions = clean
	in.Currency = strings.ToUpper(strings.TrimSpace(in.Currency))
	if len(in.Currency) != 3 {
		return f, bizrec.BadInput("tre_bad_currency")
	}
	for i := range in.Recurring {
		if in.Recurring[i].Label, err = s.Text(in.Recurring[i].Label, 80, true); err != nil {
			return f, err
		}
		if e := in.Recurring[i].Every; e != "weekly" && e != "monthly" {
			return f, bizrec.BadInput("tre_bad_item")
		}
	}
	if in.OpeningSource, err = s.Text(in.OpeningSource, 200, false); err != nil {
		return f, err
	}
	res, err := Compute(in, s.Clock())
	if err != nil {
		return f, err
	}
	f.Meta = s.NewMeta(a, in.OfficeID, "draft")
	f.Input, f.Result = in, res
	if err := s.Save(ctx, org, KindForecast, &f); err != nil {
		return f, err
	}
	s.Log(ctx, org, a, "treasury.forecast_saved", f.ID, map[string]any{"office": f.OfficeID, "min_week": res.MinWeek, "items": len(in.Items), "shortfall_weeks": len(res.Shortfall)})
	return f, nil
}

// ApproveForecast is the review of the leader (not the person who prepared it).
func (s *Service) ApproveForecast(ctx context.Context, org string, a bizrec.Actor, id string) (Forecast, error) {
	f, v, err := bizrec.ReadTyped[Forecast](ctx, s.Core, org, a, KindForecast, id)
	if err != nil {
		return f, err
	}
	if !v.Lead(a, f.OfficeID) {
		return f, bizrec.NotAllowed("ofi_leader_only")
	}
	if a.ID == f.CreatedBy {
		return f, bizrec.NotAllowed("tre_sod")
	}
	f.Status, f.ApprovedBy = "approved", a.ID
	if err := s.Save(ctx, org, KindForecast, &f); err != nil {
		return f, err
	}
	s.Log(ctx, org, a, "treasury.forecast_approved", f.ID, nil)
	return f, nil
}

// Forecasts lists the forecasts of the departments of the actor.
func (s *Service) Forecasts(ctx context.Context, org string, a bizrec.Actor, office string) ([]Forecast, error) {
	all, _, err := bizrec.ListTyped[Forecast](ctx, s.Core, org, a, KindForecast)
	if err != nil {
		return nil, err
	}
	return inOffice(all, office, func(x Forecast) string { return x.OfficeID }), nil
}

// GetForecast returns one forecast.
func (s *Service) GetForecast(ctx context.Context, org string, a bizrec.Actor, id string) (Forecast, error) {
	f, _, err := bizrec.ReadTyped[Forecast](ctx, s.Core, org, a, KindForecast, id)
	return f, err
}

// Tables is the forecast as values and rows for the department's own template («Mi plantilla»): the weeks by name.
func (f Forecast) Tables() (map[string]any, map[string][]map[string]any) {
	vals := map[string]any{"nombre": f.Input.Name, "moneda": f.Input.Currency, "saldo_inicial": money(f.Result.Opening), "saldo_minimo": money(f.Result.MinClosing), "semana_minima": f.Result.MinWeek, "colchon": money(f.Input.MinBuffer)}
	rows := make([]map[string]any, 0, len(f.Result.Weeks))
	for _, w := range f.Result.Weeks {
		rows = append(rows, map[string]any{"semana": w.N, "desde": w.From, "hasta": w.To, "entradas": money(w.Inflows), "salidas": money(-w.Outflows), "neto": money(w.Net), "saldo_final": money(w.Closing)})
	}
	return vals, map[string][]map[string]any{"semanas": rows}
}

func money(c int64) float64 { return float64(c) / 100 }

// ---- inputs from files ----

// ReadStatement reads a bank statement of any supported format (MT940, CAMT.053, Norma 43, CSV or table text).
func ReadStatement(data []byte) (bankstmt.Statement, error) {
	if sts, err := bankstmt.ParseStructured(data); err == nil && len(sts) > 0 {
		return sts[0], nil
	}
	rows, err := bankstmt.ReadDelimited(data)
	if err != nil {
		return bankstmt.Statement{}, err
	}
	g, err := bankstmt.GuessMapping(rows)
	if err != nil {
		return bankstmt.Statement{}, bizrec.BadInput("tre_statement_unreadable")
	}
	st, err := bankstmt.Parse(rows, g.Mapping)
	if err != nil {
		return bankstmt.Statement{}, bizrec.BadInput("tre_statement_unreadable")
	}
	return st, nil
}

// OpeningFrom is the closing balance of a statement (cents), its currency and the date it is as of. A statement without a
// closing balance gives none: the department types it.
func OpeningFrom(st bankstmt.Statement) (cents int64, currency, asOf string, ok bool) {
	switch {
	case st.Closing != nil:
		return *st.Closing, st.Currency, st.ClosingDate, true
	case st.Opening != nil:
		return *st.Opening + st.Sum(), st.Currency, st.ClosingDate, true
	}
	return 0, st.Currency, "", false
}

var ErrNoColumns = errors.New("treasuryops: columns not recognised")

func headerIndex(h []string, names ...string) int {
	for i, c := range h {
		n := bizrec.Fold(strings.TrimSpace(c))
		for _, w := range names {
			if n == w || strings.HasPrefix(n, w) {
				return i
			}
		}
	}
	return -1
}

// ParseMoney reads a number the way people write it: «1,234.56», «1.234,56», «$ 1 234,56», «(500.00)».
func ParseMoney(s string) (int64, bool) {
	s = strings.TrimSpace(s)
	neg := strings.HasPrefix(s, "(") && strings.HasSuffix(s, ")")
	var b strings.Builder
	for _, r := range s {
		switch {
		case r >= '0' && r <= '9', r == '.', r == ',':
			b.WriteRune(r)
		case r == '-':
			neg = true
		}
	}
	t := b.String()
	if t == "" {
		return 0, false
	}
	lc, ld := strings.LastIndex(t, ","), strings.LastIndex(t, ".")
	dec := -1
	switch {
	case lc >= 0 && ld >= 0:
		dec = max(lc, ld)
	case lc >= 0 && len(t)-lc-1 != 3 && strings.Count(t, ",") == 1:
		dec = lc
	case ld >= 0 && len(t)-ld-1 != 3 && strings.Count(t, ".") == 1:
		dec = ld
	}
	whole, frac := t, ""
	if dec >= 0 {
		whole, frac = t[:dec], t[dec+1:]
	}
	whole = strings.NewReplacer(",", "", ".", "").Replace(whole)
	if len(frac) > 2 {
		frac = frac[:2]
	}
	for len(frac) < 2 {
		frac += "0"
	}
	n, err := strconv.ParseInt(whole+frac, 10, 64)
	if err != nil {
		return 0, false
	}
	if neg {
		n = -n
	}
	return n, true
}

// ParseItems reads a list of receivables or payables (a table with a date, an amount and optionally a document and a party)
// and returns the cash items: receivables collect, payables pay. Rows that cannot be read are counted, not guessed.
func ParseItems(data []byte, kind string) (items []CashItem, skipped int, err error) {
	rows, err := bankstmt.ReadDelimited(data)
	if err != nil || len(rows) < 2 {
		return nil, 0, bizrec.BadInput("tre_items_unreadable")
	}
	h := rows[0]
	di := headerIndex(h, "fecha", "vencimiento", "due", "date", "vence")
	ai := headerIndex(h, "importe", "monto", "total", "amount", "saldo", "valor")
	ri := headerIndex(h, "factura", "folio", "referencia", "ref", "documento", "invoice")
	pi := headerIndex(h, "cliente", "proveedor", "contraparte", "nombre", "name", "party")
	if di < 0 || ai < 0 {
		return nil, 0, bizrec.BadInput("tre_items_unreadable")
	}
	at := func(r []string, i int) string {
		if i >= 0 && i < len(r) {
			return strings.TrimSpace(r[i])
		}
		return ""
	}
	for _, r := range rows[1:] {
		cents, ok := ParseMoney(at(r, ai))
		d, dok := bankstmt.ParseDate(at(r, di), "")
		if !ok || !dok || cents == 0 {
			skipped++
			continue
		}
		if cents < 0 {
			cents = -cents
		}
		if kind == ItemAP || kind == ItemTax || kind == ItemPayroll || kind == ItemDebt {
			cents = -cents
		}
		items = append(items, CashItem{Date: d, Amount: cents, Kind: kind, Ref: at(r, ri), Party: at(r, pi)})
		if len(items) >= 5000 {
			break
		}
	}
	if len(items) == 0 {
		return nil, skipped, bizrec.BadInput("tre_items_unreadable")
	}
	return items, skipped, nil
}
