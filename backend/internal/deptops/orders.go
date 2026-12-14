package deptops

import (
	"context"
	"sort"
	"strconv"
	"strings"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

// Framework contracts and the purchase orders placed against them (P6), and the spend against the budget (P8).
//
// A framework contract has a ceiling. Its consumption is NOT a counter that a screen updates: it is the sum of the
// committed orders that name the framework, read again at every order, in one step with the commitment (a lock), so
// that ten small orders cannot add up to more than the ceiling and two orders at once cannot both take the last
// amount. An order is also refused when the supplier cannot be used that day (a required document missing or expired,
// or the supplier blocked).
//
// This package keeps the register of commitments for the control of the file and of the framework; who approves an
// order and up to what amount is the authority chain of the approvals (policy), not decided here.

// Reason is one thing the check found. Severity block stops the order; warn lets a person decide.
type Reason struct {
	Code     string            `json:"code"`
	Severity string            `json:"severity"` // block | warn
	Params   map[string]string `json:"params,omitempty"`
}

// Price is the price agreed in a framework contract for an item.
type Price struct {
	Item      string `json:"item"`
	UnitPrice int64  `json:"unit_price"` // cents
}

// Framework is a framework contract with a supplier.
type Framework struct {
	ID         string   `json:"id"`
	OfficeID   string   `json:"office_id"`
	SupplierID string   `json:"supplier_id"`
	Name       string   `json:"name"`
	Ref        string   `json:"ref,omitempty"` // contract number or path
	Categories []string `json:"categories,omitempty"`
	Ceiling    int64    `json:"ceiling"` // cents
	Currency   string   `json:"currency"`
	From       string   `json:"from"`
	To         string   `json:"to"`
	Prices     []Price  `json:"prices,omitempty"`
	Closed     bool     `json:"closed,omitempty"`
	// filled when reading
	Consumed  int64   `json:"consumed"`
	Remaining int64   `json:"remaining"`
	UsedPct   float64 `json:"used_pct"`
	Status    string  `json:"status"` // active | expiring | expired | exhausted | closed | not_started
	Orders    int     `json:"orders"`
}

// FrameworkInput creates a framework contract.
type FrameworkInput struct {
	OfficeID   string   `json:"office_id"`
	SupplierID string   `json:"supplier_id"`
	Name       string   `json:"name"`
	Ref        string   `json:"ref"`
	Categories []string `json:"categories"`
	Ceiling    int64    `json:"ceiling"`
	Currency   string   `json:"currency"`
	From       string   `json:"from"`
	To         string   `json:"to"`
	Prices     []Price  `json:"prices"`
}

// Line is a line of an order.
type Line struct {
	Item      string `json:"item"`
	Qty       int64  `json:"qty,omitempty"`
	UnitPrice int64  `json:"unit_price"` // cents
}

// Order is a purchase commitment.
type Order struct {
	ID          string   `json:"id"`
	OfficeID    string   `json:"office_id"`
	SupplierID  string   `json:"supplier_id"`
	DeptID      string   `json:"dept_id"` // the department the spend is charged to
	Category    string   `json:"category"`
	Amount      int64    `json:"amount"` // cents
	Currency    string   `json:"currency"`
	Date        string   `json:"date"`
	FrameworkID string   `json:"framework_id,omitempty"`
	Ref         string   `json:"ref,omitempty"` // the number of the order in the ERP
	Lines       []Line   `json:"lines,omitempty"`
	Status      string   `json:"status"` // committed | cancelled
	By          string   `json:"by"`
	Warnings    []Reason `json:"warnings,omitempty"` // what was flagged when it was placed and a person let through
}

// OrderInput asks for a check or a commitment.
type OrderInput struct {
	OfficeID    string `json:"office_id"`
	SupplierID  string `json:"supplier_id"`
	DeptID      string `json:"dept_id"`
	Category    string `json:"category"`
	Amount      int64  `json:"amount"`
	Currency    string `json:"currency"`
	Date        string `json:"date"`
	FrameworkID string `json:"framework_id"`
	Ref         string `json:"ref"`
	Lines       []Line `json:"lines"`
	// AcceptWarnings: the person saw the warnings (not the blocks) and places the order anyway; they are kept with it.
	AcceptWarnings bool `json:"accept_warnings"`
}

// OrderResult is the answer of a check or a commitment.
type OrderResult struct {
	Committed bool       `json:"committed"`
	Blocked   bool       `json:"blocked"`
	Reasons   []Reason   `json:"reasons"`
	Order     *Order     `json:"order,omitempty"`
	Framework *Framework `json:"framework,omitempty"`
}

func frameworkOf(r bizrec.Record) Framework {
	var f Framework
	_ = r.Decode(&f)
	f.ID, f.OfficeID = r.ID, r.OfficeID
	return f
}

func orderOf(r bizrec.Record) Order {
	var o Order
	_ = r.Decode(&o)
	o.ID, o.OfficeID, o.Status = r.ID, r.OfficeID, r.Status
	return o
}

func (s *Service) ordersOf(ctx context.Context, org string) ([]Order, error) {
	all, err := s.Store.List(ctx, org, KindOrder)
	if err != nil {
		return nil, err
	}
	out := make([]Order, 0, len(all))
	for _, r := range all {
		out = append(out, orderOf(r))
	}
	return out, nil
}

// fill computes the consumption of a framework from the committed orders (never stored).
func fill(f Framework, orders []Order, on time.Time) Framework {
	f.Consumed, f.Orders = 0, 0
	for _, o := range orders {
		if o.FrameworkID == f.ID && o.Status == "committed" {
			f.Consumed += o.Amount
			f.Orders++
		}
	}
	f.Remaining = f.Ceiling - f.Consumed
	if f.Ceiling > 0 {
		f.UsedPct = float64(f.Consumed) * 100 / float64(f.Ceiling)
	}
	from, _ := parseDay(f.From)
	to, _ := parseDay(f.To)
	switch {
	case f.Closed:
		f.Status = "closed"
	case on.Before(from):
		f.Status = "not_started"
	case on.After(to):
		f.Status = "expired"
	case f.Remaining <= 0:
		f.Status = "exhausted"
	case to.Sub(on).Hours()/24 <= ExpiringDays:
		f.Status = "expiring"
	default:
		f.Status = "active"
	}
	return f
}

// SaveFramework creates a framework contract for a supplier of the department. Leaders only: a ceiling is a commitment of the company.
func (s *Service) SaveFramework(ctx context.Context, org string, a bizrec.Actor, in FrameworkInput) (Framework, error) {
	if _, err := s.leadOf(ctx, org, a, in.OfficeID); err != nil {
		return Framework{}, err
	}
	sp, err := s.supplierFor(ctx, org, a, in.SupplierID)
	if err != nil || sp.OfficeID != in.OfficeID {
		return Framework{}, notFound("supplier_not_found")
	}
	name, err := s.Clean("name", in.Name, 160, true)
	if err != nil {
		return Framework{}, invalid("name_required")
	}
	ref, err := s.Clean("ref", in.Ref, 300, false)
	if err != nil {
		return Framework{}, invalid("doc_invalid")
	}
	from, ok1 := parseDay(in.From)
	to, ok2 := parseDay(in.To)
	if !ok1 || !ok2 || to.Before(from) {
		return Framework{}, invalid("date_invalid")
	}
	if in.Ceiling <= 0 || strings.TrimSpace(in.Currency) == "" {
		return Framework{}, invalid("ceiling_invalid")
	}
	f := Framework{ID: bizrec.NewID(), OfficeID: in.OfficeID, SupplierID: sp.ID, Name: name, Ref: ref, Ceiling: in.Ceiling,
		Currency: strings.ToUpper(strings.TrimSpace(in.Currency)), From: fmtDay(from), To: fmtDay(to)}
	for _, c := range in.Categories {
		if c = strings.TrimSpace(c); c != "" {
			f.Categories = append(f.Categories, c)
		}
	}
	for _, p := range in.Prices {
		if strings.TrimSpace(p.Item) == "" || p.UnitPrice <= 0 {
			return Framework{}, invalid("price_invalid")
		}
		f.Prices = append(f.Prices, Price{Item: strings.TrimSpace(p.Item), UnitPrice: p.UnitPrice})
	}
	if err := s.putFramework(ctx, org, a, f); err != nil {
		return Framework{}, err
	}
	s.Log(ctx, org, a, "deptops.framework.save", f.ID, map[string]any{"ceiling": f.Ceiling, "currency": f.Currency})
	return f, nil
}

func (s *Service) putFramework(ctx context.Context, org string, a bizrec.Actor, f Framework) error {
	st := "active"
	if f.Closed {
		st = "closed"
	}
	f.Consumed, f.Remaining, f.UsedPct, f.Status, f.Orders = 0, 0, 0, "", 0
	return s.putRec(ctx, org, bizrec.Record{ID: f.ID, Kind: KindFramework, OfficeID: f.OfficeID, Status: st, ParentID: f.SupplierID, CreatedBy: a.ID, CreatedAt: s.Clock(), UpdatedAt: s.Clock()}, f)
}

// CloseFramework closes a framework: no more orders go against it. Leaders only.
func (s *Service) CloseFramework(ctx context.Context, org string, a bizrec.Actor, id string) (Framework, error) {
	r, _, err := s.Load(ctx, org, a, KindFramework, id)
	if err != nil {
		return Framework{}, notFound("framework_not_found")
	}
	f := frameworkOf(r)
	if _, err := s.leadOf(ctx, org, a, f.OfficeID); err != nil {
		return Framework{}, err
	}
	f.Closed = true
	if err := s.putFramework(ctx, org, a, f); err != nil {
		return Framework{}, err
	}
	s.Log(ctx, org, a, "deptops.framework.close", f.ID, nil)
	os, _ := s.ordersOf(ctx, org)
	return fill(f, os, today(s.Core)), nil
}

// Frameworks lists the framework contracts of a department with their consumption.
func (s *Service) Frameworks(ctx context.Context, org string, a bizrec.Actor, office string) ([]Framework, error) {
	if _, err := s.memberOf(ctx, org, a, office); err != nil {
		return nil, err
	}
	all, _, err := s.ListVisible(ctx, org, a, KindFramework)
	if err != nil {
		return nil, err
	}
	os, err := s.ordersOf(ctx, org)
	if err != nil {
		return nil, err
	}
	out := []Framework{}
	for _, r := range all {
		if f := frameworkOf(r); f.OfficeID == office {
			out = append(out, fill(f, os, today(s.Core)))
		}
	}
	sortBy(out, func(x, y Framework) bool { return x.To < y.To })
	return out, nil
}

func covers(f Framework, category string) bool {
	if len(f.Categories) == 0 {
		return true
	}
	for _, c := range f.Categories {
		if bizrec.Fold(c) == bizrec.Fold(category) {
			return true
		}
	}
	return false
}

// check is the single set of rules of an order. It reads the state it is given; the caller holds the lock when it commits.
func (s *Service) check(ctx context.Context, org string, a bizrec.Actor, in *OrderInput, orders []Order) ([]Reason, *Framework, Supplier, error) {
	var reasons []Reason
	blk := func(code string, kv ...string) {
		reasons = append(reasons, Reason{Code: code, Severity: "block", Params: kvMap(kv)})
	}
	wrn := func(code string, kv ...string) {
		reasons = append(reasons, Reason{Code: code, Severity: "warn", Params: kvMap(kv)})
	}

	sp, err := s.supplierFor(ctx, org, a, in.SupplierID)
	if err != nil || sp.OfficeID != in.OfficeID {
		return nil, nil, Supplier{}, notFound("supplier_not_found")
	}
	on := today(s.Core)
	if strings.TrimSpace(in.Date) != "" {
		d, ok := parseDay(in.Date)
		if !ok {
			return nil, nil, sp, invalid("date_invalid")
		}
		on = d
	}
	ev := s.evaluate(ctx, org, sp, on)
	if ev.Blocked {
		blk("supplier_blocked")
	}
	for _, t := range ev.Missing {
		blk("doc_missing", "type", t)
	}
	for _, t := range ev.Expired {
		blk("doc_expired", "type", t)
	}
	for _, t := range ev.Expiring {
		wrn("doc_expiring", "type", t)
	}
	if in.Amount <= 0 {
		return nil, nil, sp, invalid("amount_invalid")
	}
	cur := strings.ToUpper(strings.TrimSpace(in.Currency))
	if cur == "" {
		return nil, nil, sp, invalid("currency_invalid")
	}
	// the lines, when given, must explain the amount
	if len(in.Lines) > 0 {
		var sum int64
		for _, l := range in.Lines {
			q := l.Qty
			if q <= 0 {
				q = 1
			}
			sum += q * l.UnitPrice
		}
		if sum != in.Amount {
			blk("lines_total_mismatch")
		}
	}
	var fw *Framework
	if in.FrameworkID == "" {
		// An order that does not name a framework is still charged to the framework the supplier has for that category:
		// otherwise leaving the name out would be a way around the ceiling. Only when no framework applies is it «out of
		// contract» (a warning when the supplier had one that has ended).
		var best *Framework
		ended := false
		for _, r := range allOfKind(ctx, s, org, KindFramework) {
			f := fill(frameworkOf(r), orders, on)
			if f.SupplierID != sp.ID || f.OfficeID != sp.OfficeID || !covers(f, in.Category) || f.Currency != cur {
				continue
			}
			switch f.Status {
			case "active", "expiring", "exhausted":
				if best == nil || f.To < best.To {
					fc := f
					best = &fc
				}
			default:
				ended = true
			}
		}
		if best != nil {
			in.FrameworkID = best.ID
		} else if ended {
			wrn("out_of_contract")
		}
	}
	if in.FrameworkID != "" {
		r, _, err := s.Load(ctx, org, a, KindFramework, in.FrameworkID)
		if err != nil {
			return nil, nil, sp, notFound("framework_not_found")
		}
		f := fill(frameworkOf(r), orders, on)
		fw = &f
		switch {
		case f.SupplierID != sp.ID:
			blk("framework_supplier_mismatch")
		case f.Closed:
			blk("framework_closed")
		case f.Status == "expired":
			blk("framework_expired", "to", f.To)
		case f.Status == "not_started":
			blk("framework_not_started", "from", f.From)
		}
		if f.SupplierID == sp.ID {
			if !covers(f, in.Category) {
				blk("framework_category")
			}
			if f.Currency != cur {
				blk("framework_currency", "currency", f.Currency)
			} else if f.Consumed+in.Amount > f.Ceiling {
				blk("framework_ceiling", "ceiling", i64(f.Ceiling), "consumed", i64(f.Consumed), "remaining", i64(f.Remaining), "currency", f.Currency)
			}
			for _, l := range in.Lines {
				for _, p := range f.Prices {
					if bizrec.Fold(p.Item) == bizrec.Fold(l.Item) && l.UnitPrice > p.UnitPrice {
						wrn("price_over_contract", "item", l.Item, "agreed", i64(p.UnitPrice), "ordered", i64(l.UnitPrice))
					}
				}
			}
		}
	}
	return reasons, fw, sp, nil
}

func allOfKind(ctx context.Context, s *Service, org, kind string) []bizrec.Record {
	l, _ := s.Store.List(ctx, org, kind)
	return l
}

func kvMap(kv []string) map[string]string {
	if len(kv) < 2 {
		return nil
	}
	m := map[string]string{}
	for i := 0; i+1 < len(kv); i += 2 {
		m[kv[i]] = kv[i+1]
	}
	return m
}

func i64(n int64) string { return strconv.FormatInt(n, 10) }

func blocked(rs []Reason) bool {
	for _, r := range rs {
		if r.Severity == "block" {
			return true
		}
	}
	return false
}

func hasWarn(rs []Reason) bool {
	for _, r := range rs {
		if r.Severity == "warn" {
			return true
		}
	}
	return false
}

// CheckOrder says what would stop or flag an order, without placing it.
func (s *Service) CheckOrder(ctx context.Context, org string, a bizrec.Actor, in OrderInput) (OrderResult, error) {
	if _, err := s.memberOf(ctx, org, a, in.OfficeID); err != nil {
		return OrderResult{}, err
	}
	orders, err := s.ordersOf(ctx, org)
	if err != nil {
		return OrderResult{}, err
	}
	rs, fw, _, err := s.check(ctx, org, a, &in, orders)
	if err != nil {
		return OrderResult{}, err
	}
	return OrderResult{Blocked: blocked(rs), Reasons: nonNil(rs), Framework: fw}, nil
}

func nonNil(r []Reason) []Reason {
	if r == nil {
		return []Reason{}
	}
	return r
}

// PlaceOrder checks and commits an order in one step. A blocked order is not stored. A warned order needs the person to
// accept the warnings, and they are kept with it.
func (s *Service) PlaceOrder(ctx context.Context, org string, a bizrec.Actor, in OrderInput) (OrderResult, error) {
	if _, err := s.memberOf(ctx, org, a, in.OfficeID); err != nil {
		return OrderResult{}, err
	}
	if strings.TrimSpace(in.DeptID) == "" || strings.TrimSpace(in.Category) == "" {
		return OrderResult{}, invalid("dept_category_required")
	}
	if m := s.View(ctx, org).Model(); m != nil {
		if _, ok := m.Office(in.DeptID); !ok {
			return OrderResult{}, invalid("dept_unknown")
		}
	}
	// the ceiling is checked and consumed in one step, under the lock of the supplier (across server instances)
	var res OrderResult
	err := s.locked(ctx, org, in.SupplierID, func() error {
		var e error
		res, e = s.placeLocked(ctx, org, a, in)
		return e
	})
	return res, err
}

// locked runs fn holding the lock of a supplier: a row lock in the database when the store offers it (so two server
// instances cannot both spend the last of a ceiling), the in-process mutex otherwise.
func (s *Service) locked(ctx context.Context, org, supplierID string, fn func() error) error {
	if l, ok := s.Store.(bizrec.RowLocker); ok && supplierID != "" {
		return l.WithRowLock(ctx, org, supplierID, func(context.Context) error { return fn() })
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	return fn()
}

func (s *Service) placeLocked(ctx context.Context, org string, a bizrec.Actor, in OrderInput) (OrderResult, error) {
	orders, err := s.ordersOf(ctx, org)
	if err != nil {
		return OrderResult{}, err
	}
	rs, fw, _, err := s.check(ctx, org, a, &in, orders)
	if err != nil {
		return OrderResult{}, err
	}
	res := OrderResult{Reasons: nonNil(rs), Framework: fw}
	if blocked(rs) {
		res.Blocked = true
		s.Log(ctx, org, a, "deptops.order.blocked", in.SupplierID, map[string]any{"reasons": reasonCodes(rs)})
		return res, nil
	}
	if hasWarn(rs) && !in.AcceptWarnings {
		return res, nil // not committed: the person looks at the warnings and asks again
	}
	date := in.Date
	if date == "" {
		date = fmtDay(today(s.Core))
	}
	cat, err := s.Clean("category", in.Category, 80, true)
	if err != nil {
		return OrderResult{}, invalid("dept_category_required")
	}
	ref, err := s.Clean("ref", in.Ref, 80, false)
	if err != nil {
		return OrderResult{}, invalid("doc_invalid")
	}
	o := Order{ID: bizrec.NewID(), OfficeID: in.OfficeID, SupplierID: in.SupplierID, DeptID: in.DeptID, Category: cat, Amount: in.Amount,
		Currency: strings.ToUpper(strings.TrimSpace(in.Currency)), Date: date, FrameworkID: in.FrameworkID, Ref: ref, Lines: in.Lines, Status: "committed", By: a.ID, Warnings: warnsOf(rs)}
	if err := s.putRec(ctx, org, bizrec.Record{ID: o.ID, Kind: KindOrder, OfficeID: o.OfficeID, Status: "committed", ParentID: o.FrameworkID, CreatedBy: a.ID, CreatedAt: s.Clock(), UpdatedAt: s.Clock()}, o); err != nil {
		return OrderResult{}, err
	}
	s.Log(ctx, org, a, "deptops.order.commit", o.ID, map[string]any{"amount": o.Amount, "framework": o.FrameworkID != "", "warnings": len(o.Warnings)})
	res.Committed, res.Order = true, &o
	if fw != nil {
		f := *fw
		f.Consumed += o.Amount
		f.Remaining -= o.Amount
		res.Framework = &f
	}
	return res, nil
}

func warnsOf(rs []Reason) []Reason {
	var w []Reason
	for _, r := range rs {
		if r.Severity == "warn" {
			w = append(w, r)
		}
	}
	return w
}

func reasonCodes(rs []Reason) []string {
	out := []string{}
	for _, r := range rs {
		out = append(out, r.Code)
	}
	return out
}

// CancelOrder frees an order (and its consumption). Who placed it, or a leader.
func (s *Service) CancelOrder(ctx context.Context, org string, a bizrec.Actor, id string) (Order, error) {
	r, _, err := s.Load(ctx, org, a, KindOrder, id)
	if err != nil {
		return Order{}, notFound("order_not_found")
	}
	o := orderOf(r)
	if o.By != a.ID && !s.View(ctx, org).Lead(a, o.OfficeID) {
		return Order{}, forbidden("leaders_only")
	}
	o.Status = "cancelled"
	if err := s.locked(ctx, org, o.SupplierID, func() error {
		return s.putRec(ctx, org, bizrec.Record{ID: o.ID, Kind: KindOrder, OfficeID: o.OfficeID, Status: "cancelled", ParentID: o.FrameworkID, CreatedBy: o.By, CreatedAt: r.CreatedAt, UpdatedAt: s.Clock()}, o)
	}); err != nil {
		return Order{}, err
	}
	s.Log(ctx, org, a, "deptops.order.cancel", o.ID, nil)
	return o, nil
}

// Orders lists the orders of a department, newest first.
func (s *Service) Orders(ctx context.Context, org string, a bizrec.Actor, office string) ([]Order, error) {
	if _, err := s.memberOf(ctx, org, a, office); err != nil {
		return nil, err
	}
	all, _, err := s.ListVisible(ctx, org, a, KindOrder)
	if err != nil {
		return nil, err
	}
	out := []Order{}
	for _, r := range all {
		if o := orderOf(r); o.OfficeID == office {
			out = append(out, o)
		}
	}
	return out, nil
}

// ---- spend against budget ----

// ProcBudget is the budget of a department for a category of purchases in a year.
type ProcBudget struct {
	ID       string `json:"id"`
	OfficeID string `json:"office_id"`
	DeptID   string `json:"dept_id"`
	Category string `json:"category"`
	Year     int    `json:"year"`
	Amount   int64  `json:"amount"` // cents
	Currency string `json:"currency"`
}

// PutProcBudget sets the budget of (department, category, year). Leaders only.
func (s *Service) PutProcBudget(ctx context.Context, org string, a bizrec.Actor, b ProcBudget) (ProcBudget, error) {
	if _, err := s.leadOf(ctx, org, a, b.OfficeID); err != nil {
		return ProcBudget{}, err
	}
	cat, err := s.Clean("category", b.Category, 80, true)
	if err != nil || b.Year < 2000 || b.Year > 2100 || b.Amount < 0 || strings.TrimSpace(b.DeptID) == "" || strings.TrimSpace(b.Currency) == "" {
		return ProcBudget{}, invalid("budget_invalid")
	}
	b.Category, b.Currency = cat, strings.ToUpper(strings.TrimSpace(b.Currency))
	b.ID = "pb:" + b.OfficeID + ":" + b.DeptID + ":" + strconv.Itoa(b.Year) + ":" + bizrec.Fold(cat) + ":" + b.Currency
	if err := s.putRec(ctx, org, bizrec.Record{ID: b.ID, Kind: KindProcBudget, OfficeID: b.OfficeID, ParentID: strconv.Itoa(b.Year), CreatedBy: a.ID, CreatedAt: s.Clock(), UpdatedAt: s.Clock()}, b); err != nil {
		return ProcBudget{}, err
	}
	s.Log(ctx, org, a, "deptops.procbudget.put", b.ID, map[string]any{"amount": b.Amount})
	return b, nil
}

// SpendRow is the budget and the commitments of one department in one category.
type SpendRow struct {
	DeptID    string  `json:"dept_id"`
	Category  string  `json:"category"`
	Currency  string  `json:"currency"`
	Budget    int64   `json:"budget"`
	Committed int64   `json:"committed"`
	Remaining int64   `json:"remaining"`
	UsedPct   float64 `json:"used_pct"`
	NoBudget  bool    `json:"no_budget,omitempty"` // spending in a category nobody budgeted
	Status    string  `json:"status"`              // ok | warn (80 %) | over
}

// SpendReport is the spend against budget of a year, by department and category, per currency.
type SpendReport struct {
	OfficeID string     `json:"office_id"`
	Year     int        `json:"year"`
	Rows     []SpendRow `json:"rows"`
	Over     int        `json:"over"`
}

// Spend compares the committed orders of a year with the budget by department and category. Members of the department.
func (s *Service) Spend(ctx context.Context, org string, a bizrec.Actor, office string, year int) (SpendReport, error) {
	if _, err := s.memberOf(ctx, org, a, office); err != nil {
		return SpendReport{}, err
	}
	rep := SpendReport{OfficeID: office, Year: year, Rows: []SpendRow{}}
	type key struct{ dept, cat, cur string }
	rows := map[key]*SpendRow{}
	get := func(d, c, cur string) *SpendRow {
		k := key{d, bizrec.Fold(c), cur}
		if rows[k] == nil {
			rows[k] = &SpendRow{DeptID: d, Category: c, Currency: cur}
		}
		return rows[k]
	}
	budgets, _, err := s.ListVisible(ctx, org, a, KindProcBudget)
	if err != nil {
		return rep, err
	}
	for _, r := range budgets {
		var b ProcBudget
		if r.OfficeID == office && r.Decode(&b) == nil && b.Year == year {
			get(b.DeptID, b.Category, b.Currency).Budget += b.Amount
		}
	}
	orders, err := s.Orders(ctx, org, a, office)
	if err != nil {
		return rep, err
	}
	for _, o := range orders {
		if o.Status != "committed" || !strings.HasPrefix(o.Date, strconv.Itoa(year)) {
			continue
		}
		get(o.DeptID, o.Category, o.Currency).Committed += o.Amount
	}
	for _, r := range rows {
		r.Remaining = r.Budget - r.Committed
		r.NoBudget = r.Budget == 0 && r.Committed > 0
		if r.Budget > 0 {
			r.UsedPct = float64(r.Committed) * 100 / float64(r.Budget)
		}
		switch {
		case r.NoBudget || r.Committed > r.Budget:
			r.Status = "over"
			rep.Over++
		case r.UsedPct >= 80:
			r.Status = "warn"
		default:
			r.Status = "ok"
		}
		rep.Rows = append(rep.Rows, *r)
	}
	sort.Slice(rep.Rows, func(i, j int) bool {
		if rep.Rows[i].Status != rep.Rows[j].Status {
			return rep.Rows[i].Status == "over" || (rep.Rows[i].Status == "warn" && rep.Rows[j].Status == "ok")
		}
		if rep.Rows[i].DeptID != rep.Rows[j].DeptID {
			return rep.Rows[i].DeptID < rep.Rows[j].DeptID
		}
		return rep.Rows[i].Category < rep.Rows[j].Category
	})
	return rep, nil
}
