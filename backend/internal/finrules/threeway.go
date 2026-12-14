package finrules

import (
	"fmt"
	"math"
	"sort"
	"strings"
)

// Three-way match (purchase to pay): the purchase order, the goods receipt and the supplier invoice must agree line by
// line on quantities, prices and taxes, within the tolerances the company set. The result is one of three states:
//
//	matched            everything agrees (to the cent)
//	within_tolerance   something differs, but inside the tolerance of the company for that category
//	blocked            something differs beyond it (or cannot be compared): the invoice does not go to payment until
//	                   the person the authority matrix names decides it
//
// The match is written to be hard to dodge:
//   - the tolerance is applied to what was already invoiced against the order (PriorInvoicing), so ten invoices of
//     «a little over» do not add up to a lot over;
//   - an invoice in another currency needs the company's exchange rate: without it the match is blocked, never guessed;
//   - a repeated invoice (the same reference or the same supplier, total and date) is blocked.
//
// Everything is plain data: the callers load the documents from a CFDI, an Excel or a CSV (cfdi.go, matchtable.go).

// MatchStatus is the result of the match.
type MatchStatus string

const (
	MatchOK        MatchStatus = "matched"
	MatchTolerated MatchStatus = "within_tolerance"
	MatchBlocked   MatchStatus = "blocked"
)

func (s MatchStatus) rank() int {
	switch s {
	case MatchBlocked:
		return 2
	case MatchTolerated:
		return 1
	}
	return 0
}

// MatchLine is one line of a purchase order, a receipt or an invoice.
type MatchLine struct {
	Key         string  `json:"key"` // item code (SKU, part number); the description when there is none
	Description string  `json:"description,omitempty"`
	Category    string  `json:"category,omitempty"` // tolerances are per category
	Qty         float64 `json:"qty"`
	UnitPrice   float64 `json:"unit_price"`
	TaxRate     float64 `json:"tax_rate,omitempty"`   // 0.16 (a rate); 0 with TaxAmount 0 = no tax
	TaxAmount   float64 `json:"tax_amount,omitempty"` // the tax of the line, when the document states it
	Discount    float64 `json:"discount,omitempty"`   // an amount off the line
}

func (l MatchLine) net() float64 { return r2(l.Qty*l.UnitPrice - l.Discount) }

// tax is what the line pays of tax: the stated amount, otherwise the rate over the net.
func (l MatchLine) tax() float64 {
	if l.TaxAmount != 0 {
		return r2(l.TaxAmount)
	}
	return r2(l.net() * l.TaxRate)
}

// MatchDoc is a purchase order, a receipt or an invoice.
type MatchDoc struct {
	Ref      string      `json:"ref,omitempty"` // PO number, receipt number, invoice UUID or serie-folio
	Supplier string      `json:"supplier,omitempty"`
	TaxID    string      `json:"tax_id,omitempty"` // supplier tax id (RFC)
	Currency string      `json:"currency,omitempty"`
	Date     string      `json:"date,omitempty"` // YYYY-MM-DD
	Total    float64     `json:"total,omitempty"`
	Rate     float64     `json:"rate,omitempty"` // the exchange rate the document itself states (CFDI TipoCambio); informative
	Lines    []MatchLine `json:"lines"`
}

// Tolerance is how much a figure may differ and still pass. Percent is of the order's figure (2 = 2 %); Absolute is
// in the currency of the order. With Either, the larger of the two allows the difference; by default BOTH must hold
// (the stricter reading of «2 % or 50, whichever is lower»).
type Tolerance struct {
	Percent  float64 `json:"percent,omitempty"`
	Absolute float64 `json:"absolute,omitempty"`
	Either   bool    `json:"either,omitempty"`
}

func (t Tolerance) allows(diff, base float64) bool {
	diff = math.Abs(diff)
	if diff < 0.005 { // rounding to the cent
		return true
	}
	pct := math.Abs(base) * t.Percent / 100
	switch {
	case t.Percent == 0 && t.Absolute == 0:
		return false
	case t.Percent == 0:
		return diff <= t.Absolute+1e-9
	case t.Absolute == 0:
		return diff <= pct+1e-9
	case t.Either:
		return diff <= math.Max(pct, t.Absolute)+1e-9
	}
	return diff <= pct+1e-9 && diff <= t.Absolute+1e-9
}

// Rule is the tolerance of one category.
type Rule struct {
	Price Tolerance `json:"price"`
	Qty   Tolerance `json:"qty"` // billed above what was received (percent of the received quantity)
	Tax   Tolerance `json:"tax"` // per line
}

// Tolerances are the company's, with a rule per category (the key is the category folded to lower case).
type Tolerances struct {
	Default    Rule            `json:"default"`
	ByCategory map[string]Rule `json:"by_category,omitempty"`
	// FXPercent is how far the exchange rate of the invoice may drift from the company's (0 = 1 %).
	FXPercent float64 `json:"fx_percent,omitempty"`
	// OrderPercent is how far the cumulative invoiced total may exceed the order total (0 = the price tolerance).
}

// DefaultTolerances is what a company that never set its own gets: 2 % and 50 on the price (both), nothing over what
// was received, and the rounding of the cent per line on tax.
func DefaultTolerances() Tolerances {
	return Tolerances{Default: Rule{Price: Tolerance{Percent: 2, Absolute: 50}, Qty: Tolerance{}, Tax: Tolerance{Absolute: 0.05}}}
}

// Validate checks the company's own tolerances.
func (t Tolerances) Validate() error {
	chk := func(name string, x Tolerance) error {
		if x.Percent < 0 || x.Percent > 100 || x.Absolute < 0 || math.IsNaN(x.Percent) || math.IsNaN(x.Absolute) {
			return fmt.Errorf("la tolerancia de %s no es válida: el porcentaje va de 0 a 100 y el monto no es negativo", name)
		}
		return nil
	}
	rules := map[string]Rule{"": t.Default}
	for k, r := range t.ByCategory {
		rules[k] = r
	}
	for k, r := range rules {
		label := k
		if label == "" {
			label = "la regla general"
		}
		for n, x := range map[string]Tolerance{"precio": r.Price, "cantidad": r.Qty, "impuesto": r.Tax} {
			if err := chk(n+" ("+label+")", x); err != nil {
				return err
			}
		}
	}
	if t.FXPercent < 0 || t.FXPercent > 100 {
		return fmt.Errorf("la tolerancia del tipo de cambio no es válida")
	}
	return nil
}

func (t Tolerances) rule(category string) Rule {
	if r, ok := t.ByCategory[strings.ToLower(strings.TrimSpace(category))]; ok {
		return r
	}
	return t.Default
}

// PriorLine is what was already invoiced of one line of the order.
type PriorLine struct {
	Qty      float64 `json:"qty"`
	Base     float64 `json:"base"`     // the order's price of those units (qty x order price)
	Variance float64 `json:"variance"` // what was invoiced above the order's price (can be negative)
}

// PriorInvoicing is what was already invoiced against one order (the ledger the caller keeps per order).
type PriorInvoicing struct {
	Lines map[string]PriorLine `json:"lines,omitempty"`
	Total float64              `json:"total"` // invoiced so far, in the currency of the order
}

// SeenInvoice is an invoice already registered, to catch repeats.
type SeenInvoice struct {
	Ref      string  `json:"ref"`
	Supplier string  `json:"supplier"`
	Total    float64 `json:"total"`
	Currency string  `json:"currency,omitempty"`
	Date     string  `json:"date,omitempty"`
}

// MatchInput is everything a match needs.
type MatchInput struct {
	PO       MatchDoc
	Receipts []MatchDoc
	Invoice  MatchDoc
	Prior    PriorInvoicing
	Seen     []SeenInvoice
	// Rate converts the invoice currency into the order's (order units per 1 invoice unit), from the company's table.
	// 0 = none. Needed only when the currencies differ.
	Rate float64
	Tol  Tolerances
}

// Reason is one thing the match found.
type Reason struct {
	Code string `json:"code"`
	Line string `json:"line,omitempty"`
	// Args are the values the sentence of Code needs (positional: "1", "2"...): the screens write it in the language of
	// the person. Text is the Spanish sentence for logs and the reason of an approval; it is never sent to a screen.
	Args     map[string]string `json:"args,omitempty"`
	Text     string            `json:"-"`
	Status   MatchStatus       `json:"status"`
	Variance float64           `json:"variance,omitempty"` // in the currency of the order; 0 for a reason that has no amount
}

// LineMatch is the result of one invoice line.
type LineMatch struct {
	Key     string      `json:"key"`
	Status  MatchStatus `json:"status"`
	Reasons []Reason    `json:"reasons,omitempty"`
}

// MatchResult is the outcome.
type MatchResult struct {
	Status   MatchStatus `json:"status"`
	Lines    []LineMatch `json:"lines"`
	Reasons  []Reason    `json:"reasons"`  // every reason, with the ones that block first
	Summary  string      `json:"-"`        // Spanish, for logs; the screens write it from Status and the first blocking reason
	Currency string      `json:"currency"` // of the order; the variances are in it
	// ExceptionAmount is what the person who decides a blocked invoice is deciding: the sum of the numeric variances
	// when that is all there is, the whole invoice when something else blocked it (a repeat, a missing line...).
	ExceptionAmount float64 `json:"exception_amount"`
	InvoiceTotal    float64 `json:"invoice_total"`
	NeedsApprover   bool    `json:"needs_approver"`
	// Delta is what this invoice adds to the order's ledger once it is registered.
	Delta PriorInvoicing `json:"delta"`
}

func r2(x float64) float64 { return math.Round(x*100) / 100 }

func fold1(s string) string { return strings.ToLower(strings.Join(strings.Fields(Fold(s)), " ")) }

func lineKey(l MatchLine) string {
	if k := strings.TrimSpace(l.Key); k != "" {
		return fold1(k)
	}
	return fold1(l.Description)
}

// Add adds the delta of an invoice to the ledger of the order.
func (p PriorInvoicing) Add(d PriorInvoicing) PriorInvoicing {
	out := PriorInvoicing{Lines: map[string]PriorLine{}, Total: r2(p.Total + d.Total)}
	for k, v := range p.Lines {
		out.Lines[k] = v
	}
	for k, v := range d.Lines {
		o := out.Lines[k]
		out.Lines[k] = PriorLine{Qty: o.Qty + v.Qty, Base: r2(o.Base + v.Base), Variance: r2(o.Variance + v.Variance)}
	}
	return out
}

// Match runs the three-way match.
func Match(in MatchInput) MatchResult {
	tol := in.Tol
	if tol.Default == (Rule{}) && len(tol.ByCategory) == 0 {
		tol = DefaultTolerances()
	}
	res := MatchResult{Status: MatchOK, Currency: strings.ToUpper(strings.TrimSpace(in.PO.Currency)), InvoiceTotal: invoiceTotal(in.Invoice), Delta: PriorInvoicing{Lines: map[string]PriorLine{}}}
	var hard bool // a reason without an amount blocked the invoice
	add := func(lm *LineMatch, r Reason) {
		res.Reasons = append(res.Reasons, r)
		if lm != nil {
			lm.Reasons = append(lm.Reasons, r)
			if r.Status.rank() > lm.Status.rank() {
				lm.Status = r.Status
			}
		}
		if r.Status.rank() > res.Status.rank() {
			res.Status = r.Status
		}
		if r.Status == MatchBlocked && r.Variance == 0 {
			hard = true
		}
	}
	finish := func() MatchResult {
		sort.SliceStable(res.Reasons, func(i, j int) bool { return res.Reasons[i].Status.rank() > res.Reasons[j].Status.rank() })
		res.NeedsApprover = res.Status == MatchBlocked
		if res.NeedsApprover {
			if hard {
				res.ExceptionAmount = res.InvoiceTotal
			} else {
				// the variances of the lines; the order's total is only their consequence, so it counts alone
				var lineSum, orderSum float64
				for _, r := range res.Reasons {
					if r.Status != MatchBlocked {
						continue
					}
					if r.Line != "" {
						lineSum += math.Abs(r.Variance)
					} else {
						orderSum += math.Abs(r.Variance)
					}
				}
				res.ExceptionAmount = lineSum
				if lineSum == 0 {
					res.ExceptionAmount = orderSum
				}
			}
			res.ExceptionAmount = r2(res.ExceptionAmount)
		}
		res.Summary = matchSummary(res)
		return res
	}

	if len(in.Invoice.Lines) == 0 {
		add(nil, Reason{Code: "no_invoice_lines", Status: MatchBlocked, Text: "La factura no trae líneas: no se puede cotejar con el pedido."})
		return finish()
	}
	if len(in.PO.Lines) == 0 {
		add(nil, Reason{Code: "no_po", Status: MatchBlocked, Text: "No hay un pedido con líneas contra el cual cotejar la factura."})
		return finish()
	}

	// duplicates
	for _, s := range in.Seen {
		sameRef := strings.TrimSpace(s.Ref) != "" && strings.EqualFold(strings.TrimSpace(s.Ref), strings.TrimSpace(in.Invoice.Ref))
		sameSup := fold1(s.Supplier) == fold1(in.Invoice.Supplier) || in.Invoice.Supplier == "" || s.Supplier == ""
		if sameRef && sameSup {
			add(nil, Reason{Code: "duplicate_invoice", Status: MatchBlocked, Text: fmt.Sprintf("La factura %s ya se registró antes.", in.Invoice.Ref), Args: posArgs("La factura %s ya se registró antes.", in.Invoice.Ref)})
			break
		}
		if !sameRef && fold1(s.Supplier) == fold1(in.Invoice.Supplier) && s.Total != 0 && r2(s.Total) == r2(in.Invoice.Total) &&
			strings.EqualFold(s.Currency, in.Invoice.Currency) && s.Date != "" && s.Date == in.Invoice.Date {
			add(nil, Reason{Code: "possible_duplicate", Status: MatchBlocked, Text: "Ya hay una factura de este proveedor con el mismo total y la misma fecha (referencia " + s.Ref + "): parece repetida.", Args: map[string]string{"1": s.Ref}})
			break
		}
	}

	// supplier
	if a, b := fold1(in.PO.TaxID), fold1(in.Invoice.TaxID); a != "" && b != "" && a != b {
		add(nil, Reason{Code: "supplier_mismatch", Status: MatchBlocked, Text: "El RFC del proveedor de la factura no es el del pedido."})
	}

	// currency
	rate := 1.0
	poCur, invCur := strings.ToUpper(strings.TrimSpace(in.PO.Currency)), strings.ToUpper(strings.TrimSpace(in.Invoice.Currency))
	if poCur != "" && invCur != "" && poCur != invCur {
		if in.Rate <= 0 {
			add(nil, Reason{Code: "currency_no_rate", Status: MatchBlocked, Text: fmt.Sprintf("La factura está en %s y el pedido en %s, y no hay un tipo de cambio de la empresa para compararlas.", invCur, poCur), Args: posArgs("La factura está en %s y el pedido en %s, y no hay un tipo de cambio de la empresa para compararlas.", invCur, poCur)})
			return finish()
		}
		rate = in.Rate
		fx := tol.FXPercent
		if fx == 0 {
			fx = 1
		}
		// the rate the invoice states (CFDI TipoCambio) must be close to the company's: a favourable rate written by the
		// supplier does not decide what is paid
		if in.Invoice.Rate > 0 && math.Abs(in.Invoice.Rate-in.Rate)/in.Rate*100 > fx {
			add(nil, Reason{Code: "fx_drift", Status: MatchBlocked, Text: fmt.Sprintf("El tipo de cambio de la factura (%.4f) se aparta del de la empresa (%.4f) más de %.2g %%.", in.Invoice.Rate, in.Rate, fx), Args: posArgs("El tipo de cambio de la factura (%.4f) se aparta del de la empresa (%.4f) más de %.2g %%.", in.Invoice.Rate, in.Rate, fx)})
		}
	} else if poCur == "" || invCur == "" {
		// a missing currency on one side cannot be assumed equal when amounts are large; treat as the same but say so
		if poCur != invCur {
			add(nil, Reason{Code: "currency_unknown", Status: MatchTolerated, Text: "Uno de los documentos no dice su moneda: se comparó como si fuera la misma."})
		}
	}

	// internal consistency of the invoice
	if in.Invoice.Total != 0 {
		if d := math.Abs(sumDoc(in.Invoice) - in.Invoice.Total); d > 0.05*float64(len(in.Invoice.Lines))+0.01 {
			add(nil, Reason{Code: "invoice_total_mismatch", Status: MatchBlocked, Text: fmt.Sprintf("La suma de las líneas de la factura (%.2f) no es el total que dice (%.2f).", sumDoc(in.Invoice), in.Invoice.Total), Args: posArgs("La suma de las líneas de la factura (%.2f) no es el total que dice (%.2f).", sumDoc(in.Invoice), in.Invoice.Total)})
		}
	}

	poBy := map[string]MatchLine{}
	for _, l := range in.PO.Lines {
		k := lineKey(l)
		if o, ok := poBy[k]; ok { // the same item twice in the order: add them (same price assumed; the dearer one wins)
			o.Qty += l.Qty
			o.UnitPrice = math.Max(o.UnitPrice, l.UnitPrice)
			poBy[k] = o
			continue
		}
		poBy[k] = l
	}
	recvBy := map[string]float64{}
	for _, rc := range in.Receipts {
		for _, l := range rc.Lines {
			recvBy[lineKey(l)] += l.Qty
		}
	}
	if len(in.Receipts) == 0 {
		add(nil, Reason{Code: "no_receipt", Status: MatchBlocked, Text: "No hay recepción registrada del pedido: no se paga lo que no se ha recibido."})
	}

	// the same item on two invoice lines counts together
	billedNow := map[string]float64{}
	for _, l := range in.Invoice.Lines {
		billedNow[lineKey(l)] += l.Qty
	}
	seenLine := map[string]bool{}
	var invTotalPO, explained float64
	for _, il := range in.Invoice.Lines {
		k := lineKey(il)
		name := il.Description
		if name == "" {
			name = il.Key
		}
		lm := LineMatch{Key: k, Status: MatchOK}
		pl, ok := poBy[k]
		if !ok {
			add(&lm, Reason{Code: "line_not_in_po", Line: name, Status: MatchBlocked, Text: fmt.Sprintf("«%s» está en la factura pero no en el pedido.", name), Args: posArgs("«%s» está en la factura pero no en el pedido.", name)})
			res.Lines = append(res.Lines, lm)
			continue
		}
		rl := tol.rule(firstNonEmpty(pl.Category, il.Category))
		invPrice := il.UnitPrice * rate
		if il.Qty < 0 || il.UnitPrice < 0 {
			add(&lm, Reason{Code: "negative", Line: name, Status: MatchBlocked, Text: fmt.Sprintf("«%s» tiene cantidad o precio negativo: un abono se registra aparte, no como factura.", name), Args: posArgs("«%s» tiene cantidad o precio negativo: un abono se registra aparte, no como factura.", name)})
		}

		prior := in.Prior.Lines[k]
		// quantity: what is invoiced (before and now) against what was received (and against what was ordered)
		billedTotal := prior.Qty + billedNow[k]
		if !seenLine[k] && len(in.Receipts) > 0 {
			got := recvBy[k]
			over := billedTotal - got
			if over > 1e-9 {
				if rl.Qty.allows(over*pl.UnitPrice, got*pl.UnitPrice) && (rl.Qty.Percent > 0 || rl.Qty.Absolute > 0) {
					add(&lm, Reason{Code: "qty_over_received_tolerated", Line: name, Status: MatchTolerated, Variance: r2(over * pl.UnitPrice),
						Text: fmt.Sprintf("«%s»: se factura %s y se recibió %s; la diferencia entra en la tolerancia.", name, num(billedTotal), num(got)), Args: posArgs("«%s»: se factura %s y se recibió %s; la diferencia entra en la tolerancia.", name, num(billedTotal), num(got))})
				} else {
					add(&lm, Reason{Code: "qty_over_received", Line: name, Status: MatchBlocked, Variance: r2(over * pl.UnitPrice),
						Text: fmt.Sprintf("«%s»: se factura %s en total (con lo ya facturado) y solo se recibió %s.", name, num(billedTotal), num(got)), Args: posArgs("«%s»: se factura %s en total (con lo ya facturado) y solo se recibió %s.", name, num(billedTotal), num(got))})
				}
			}
			if got-pl.Qty > 1e-9 {
				add(&lm, Reason{Code: "received_over_order", Line: name, Status: MatchTolerated, Text: fmt.Sprintf("«%s»: se recibió %s y el pedido era de %s.", name, num(got), num(pl.Qty)), Args: posArgs("«%s»: se recibió %s y el pedido era de %s.", name, num(got), num(pl.Qty))})
			}
			if billedTotal-pl.Qty > 1e-9 && over <= 1e-9 { // received more than ordered and billed it all
				ex := (billedTotal - pl.Qty) * pl.UnitPrice
				if rl.Qty.allows(ex, pl.Qty*pl.UnitPrice) && (rl.Qty.Percent > 0 || rl.Qty.Absolute > 0) {
					add(&lm, Reason{Code: "qty_over_order_tolerated", Line: name, Status: MatchTolerated, Variance: r2(ex), Text: fmt.Sprintf("«%s»: se factura más de lo pedido, dentro de la tolerancia.", name), Args: posArgs("«%s»: se factura más de lo pedido, dentro de la tolerancia.", name)})
				} else {
					add(&lm, Reason{Code: "qty_over_order", Line: name, Status: MatchBlocked, Variance: r2(ex), Text: fmt.Sprintf("«%s»: se factura %s y el pedido era de %s.", name, num(billedTotal), num(pl.Qty)), Args: posArgs("«%s»: se factura %s y el pedido era de %s.", name, num(billedTotal), num(pl.Qty))})
				}
			}
		}
		seenLine[k] = true

		// price, on the cumulative: what was invoiced over the order's price before plus now
		varNow := r2((invPrice - pl.UnitPrice) * il.Qty)
		cumVar := prior.Variance + varNow
		if cumVar > 0 {
			explained += cumVar * (1 + il.TaxRate) // already judged on its own line
		}
		cumBase := prior.Base + pl.UnitPrice*il.Qty
		if varNow > 0.005 || cumVar > 0.005 {
			if rl.Price.allows(cumVar, cumBase) {
				add(&lm, Reason{Code: "price_tolerated", Line: name, Status: MatchTolerated, Variance: varNow,
					Text: fmt.Sprintf("«%s»: el precio de la factura (%.4g) es mayor al del pedido (%.4g); la diferencia, sumada a lo ya facturado, entra en la tolerancia.", name, invPrice, pl.UnitPrice), Args: posArgs("«%s»: el precio de la factura (%.4g) es mayor al del pedido (%.4g); la diferencia, sumada a lo ya facturado, entra en la tolerancia.", name, invPrice, pl.UnitPrice)})
			} else {
				add(&lm, Reason{Code: "price_over", Line: name, Status: MatchBlocked, Variance: math.Max(varNow, cumVar),
					Text: fmt.Sprintf("«%s»: el precio de la factura (%.4g) supera al del pedido (%.4g) más allá de la tolerancia (sumando lo ya facturado de este pedido).", name, invPrice, pl.UnitPrice), Args: posArgs("«%s»: el precio de la factura (%.4g) supera al del pedido (%.4g) más allá de la tolerancia (sumando lo ya facturado de este pedido).", name, invPrice, pl.UnitPrice)})
			}
		} else if varNow < -0.005 {
			add(&lm, Reason{Code: "price_under", Line: name, Status: MatchTolerated, Variance: 0, Text: fmt.Sprintf("«%s»: el precio de la factura es menor al del pedido.", name), Args: posArgs("«%s»: el precio de la factura es menor al del pedido.", name)})
		}

		// tax: against the order's rate (or its tax per unit)
		invTax := il.tax() * rate
		var wantTax float64
		switch {
		case pl.TaxRate != 0:
			wantTax = r2(il.net() * rate * pl.TaxRate)
		case pl.TaxAmount != 0 && pl.Qty != 0:
			wantTax = r2(pl.TaxAmount / pl.Qty * il.Qty)
		}
		if pl.TaxRate != 0 && il.TaxRate != 0 && math.Abs(pl.TaxRate-il.TaxRate) > 1e-6 {
			add(&lm, Reason{Code: "tax_rate", Line: name, Status: MatchBlocked, Variance: r2(math.Abs(invTax - wantTax)),
				Text: fmt.Sprintf("«%s»: la tasa de impuesto de la factura (%.2f %%) no es la del pedido (%.2f %%).", name, il.TaxRate*100, pl.TaxRate*100), Args: posArgs("«%s»: la tasa de impuesto de la factura (%.2f %%) no es la del pedido (%.2f %%).", name, il.TaxRate*100, pl.TaxRate*100)})
		} else if d := invTax - wantTax; math.Abs(d) >= 0.005 && (pl.TaxRate != 0 || pl.TaxAmount != 0) {
			if rl.Tax.allows(d, wantTax) {
				add(&lm, Reason{Code: "tax_tolerated", Line: name, Status: MatchTolerated, Variance: r2(math.Abs(d)), Text: fmt.Sprintf("«%s»: el impuesto difiere %.2f del esperado, dentro de la tolerancia.", name, math.Abs(d)), Args: posArgs("«%s»: el impuesto difiere %.2f del esperado, dentro de la tolerancia.", name, math.Abs(d))})
			} else {
				add(&lm, Reason{Code: "tax_diff", Line: name, Status: MatchBlocked, Variance: r2(math.Abs(d)), Text: fmt.Sprintf("«%s»: el impuesto de la factura (%.2f) no es el esperado (%.2f).", name, invTax, wantTax), Args: posArgs("«%s»: el impuesto de la factura (%.2f) no es el esperado (%.2f).", name, invTax, wantTax)})
			}
		} else if pl.TaxRate == 0 && pl.TaxAmount == 0 && invTax > 0.005 {
			add(&lm, Reason{Code: "tax_not_in_po", Line: name, Status: MatchBlocked, Variance: r2(invTax), Text: fmt.Sprintf("«%s»: la factura cobra impuesto y el pedido no lo traía.", name), Args: posArgs("«%s»: la factura cobra impuesto y el pedido no lo traía.", name)})
		}

		invTotalPO += il.net()*rate + invTax
		d := res.Delta.Lines[k]
		res.Delta.Lines[k] = PriorLine{Qty: d.Qty + il.Qty, Base: r2(d.Base + pl.UnitPrice*il.Qty), Variance: r2(d.Variance + varNow)}
		res.Lines = append(res.Lines, lm)
	}
	res.Delta.Total = r2(invTotalPO)

	// the order as a whole
	var poTotal float64
	for _, l := range poBy {
		poTotal += l.net() + l.tax()
	}
	if poTotal > 0 {
		cum := in.Prior.Total + invTotalPO
		// what the lines already explain (their accepted or blocked price variances, with tax) is not judged twice
		if over := cum - poTotal - explained; over > 0.05*float64(len(in.Invoice.Lines))+0.005 {
			t := tol.Default.Price
			if t.allows(over, poTotal) {
				add(nil, Reason{Code: "order_total_tolerated", Status: MatchTolerated, Variance: r2(over), Text: fmt.Sprintf("Lo facturado del pedido (%.2f) supera su total (%.2f), dentro de la tolerancia.", cum, poTotal), Args: posArgs("Lo facturado del pedido (%.2f) supera su total (%.2f), dentro de la tolerancia.", cum, poTotal)})
			} else {
				add(nil, Reason{Code: "order_total_over", Status: MatchBlocked, Variance: r2(over), Text: fmt.Sprintf("Lo facturado del pedido (%.2f, con esta factura) supera su total (%.2f).", cum, poTotal), Args: posArgs("Lo facturado del pedido (%.2f, con esta factura) supera su total (%.2f).", cum, poTotal)})
			}
		}
	}
	return finish()
}

// invoiceTotal is what the invoice says it adds up to; the sum of its lines when it does not say.
func invoiceTotal(d MatchDoc) float64 {
	if d.Total != 0 {
		return d.Total
	}
	return r2(sumDoc(d))
}

func sumDoc(d MatchDoc) float64 {
	var s float64
	for _, l := range d.Lines {
		s += l.net() + l.tax()
	}
	return s
}

func firstNonEmpty(a, b string) string {
	if strings.TrimSpace(a) != "" {
		return a
	}
	return b
}

func num(x float64) string {
	if x == math.Trunc(x) {
		return fmt.Sprintf("%.0f", x)
	}
	return fmt.Sprintf("%.2f", x)
}

func matchSummary(r MatchResult) string {
	switch r.Status {
	case MatchOK:
		return "La factura cuadra con el pedido y la recepción."
	case MatchTolerated:
		return "La factura cuadra dentro de la tolerancia de la empresa; se puede pagar."
	}
	for _, x := range r.Reasons {
		if x.Status == MatchBlocked {
			return "La factura se bloqueó: " + x.Text
		}
	}
	return "La factura se bloqueó."
}

// posArgs formats the arguments of a sentence the way the sentence shows them, keyed "1", "2"...: the screens
// write the same sentence in another language from the code and these values.
func posArgs(format string, a ...any) map[string]string {
	out := map[string]string{}
	n := 0
	for i := 0; i < len(format); i++ {
		if format[i] != '%' {
			continue
		}
		j := i + 1
		for j < len(format) && strings.ContainsRune("+-# 0123456789.", rune(format[j])) {
			j++
		}
		if j >= len(format) {
			break
		}
		if format[j] == '%' {
			i = j
			continue
		}
		if n < len(a) {
			n++
			out[fmt.Sprint(n)] = fmt.Sprintf(format[i:j+1], a[n-1])
		}
		i = j
	}
	return out
}
