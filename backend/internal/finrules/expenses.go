package finrules

import (
	"fmt"
	"math"
	"sort"
	"strings"
)

// Expenses and viáticos: the policy of the company per country (limit per category and per day, receipts required)
// applied to an expense report. The fiscal rules are marked «revisa con tu asesor»: the system flags, it never rules.

// AdvisorNote is attached to every fiscal rule: the law changes and each company has its own situation.
const AdvisorNote = "revisa con tu asesor"

// ExpenseRule is the limit of one category (comida, hospedaje, transporte...) in a country.
type ExpenseRule struct {
	Category     string  `json:"category"`
	PerDay       float64 `json:"per_day,omitempty"`      // 0 = no daily limit
	PerItem      float64 `json:"per_item,omitempty"`     // 0 = no limit per receipt
	ReceiptAbove float64 `json:"receipt_above"`          // a receipt is required above this amount (0 = always)
	FiscalAbove  float64 `json:"fiscal_above,omitempty"` // a fiscal invoice (CFDI, factura) is required above this amount (0 = not required)
	Currency     string  `json:"currency"`
	Fiscal       string  `json:"fiscal_note,omitempty"` // how the country treats it; always «revisa con tu asesor»
}

// ExpensePolicy is the policy of one country.
type ExpensePolicy struct {
	Country  string        `json:"country"`
	Currency string        `json:"currency"`
	Rules    []ExpenseRule `json:"rules"`
	// MaxAgeDays: an expense older than this at the date of the report is late (0 = not checked).
	MaxAgeDays int `json:"max_age_days,omitempty"`
}

// ExpenseLine is one line of an expense report.
type ExpenseLine struct {
	Row         int     `json:"row"`
	Person      string  `json:"person"`
	Date        string  `json:"date"` // YYYY-MM-DD
	Category    string  `json:"category"`
	Amount      float64 `json:"amount"`
	Currency    string  `json:"currency"`
	Receipt     bool    `json:"receipt"` // there is a file or a receipt number
	Fiscal      bool    `json:"fiscal"`  // there is a CFDI / factura (UUID or number)
	Description string  `json:"description,omitempty"`
}

// ExpenseFinding is one violation or doubt for the independent auditor.
type ExpenseFinding struct {
	Row      int     `json:"row"`
	Person   string  `json:"person"`
	Kind     string  `json:"kind"`     // over_day, over_item, no_receipt, no_fiscal, unknown_category, currency, duplicate, weekend, round_amount
	Severity string  `json:"severity"` // block | review
	Amount   float64 `json:"amount"`
	Limit    float64 `json:"limit,omitempty"`
	// Args are the values the sentence of Kind needs (positional: "1", "2"...); the screens write it in the language of
	// the person. Message is the Spanish sentence for logs; it is never sent to a screen.
	Args    map[string]string `json:"args,omitempty"`
	Message string            `json:"-"`
	Advisor bool              `json:"advisor,omitempty"` // fiscal rule: «revisa con tu asesor»
}

// ExpenseResult is the review of a report.
type ExpenseResult struct {
	Lines    int              `json:"lines"`
	Total    float64          `json:"total"`
	Findings []ExpenseFinding `json:"findings"`
}

// DefaultExpensePolicy gives a starting point per country the company edits; it is never silently applied: the
// report says which policy it used.
func DefaultExpensePolicy(country string) ExpensePolicy {
	switch strings.ToUpper(strings.TrimSpace(country)) {
	case "MX":
		note := "En México, para deducir el gasto normalmente se necesita un CFDI; " + AdvisorNote + "."
		return ExpensePolicy{Country: "MX", Currency: "MXN", MaxAgeDays: 30, Rules: []ExpenseRule{
			{Category: "comida", PerDay: 750, ReceiptAbove: 0, FiscalAbove: 1, Currency: "MXN", Fiscal: note},
			{Category: "hospedaje", PerDay: 2500, ReceiptAbove: 0, FiscalAbove: 1, Currency: "MXN", Fiscal: note},
			{Category: "transporte", PerDay: 1500, ReceiptAbove: 0, FiscalAbove: 1, Currency: "MXN", Fiscal: note},
			{Category: "otros", PerItem: 1000, ReceiptAbove: 0, FiscalAbove: 1, Currency: "MXN", Fiscal: note},
		}}
	case "ES":
		note := "En España basta una factura simplificada (ticket) hasta cierto importe; " + AdvisorNote + "."
		return ExpensePolicy{Country: "ES", Currency: "EUR", MaxAgeDays: 30, Rules: []ExpenseRule{
			{Category: "comida", PerDay: 45, ReceiptAbove: 0, FiscalAbove: 400, Currency: "EUR", Fiscal: note},
			{Category: "hospedaje", PerDay: 150, ReceiptAbove: 0, FiscalAbove: 400, Currency: "EUR", Fiscal: note},
			{Category: "transporte", PerDay: 100, ReceiptAbove: 0, FiscalAbove: 400, Currency: "EUR", Fiscal: note},
			{Category: "otros", PerItem: 100, ReceiptAbove: 0, FiscalAbove: 400, Currency: "EUR", Fiscal: note},
		}}
	case "CO", "CL", "PE", "AR", "BR", "US":
		cur := map[string]string{"CO": "COP", "CL": "CLP", "PE": "PEN", "AR": "ARS", "BR": "BRL", "US": "USD"}[strings.ToUpper(country)]
		note := "La regla de comprobante fiscal de este país debe confirmarse: " + AdvisorNote + "."
		return ExpensePolicy{Country: strings.ToUpper(country), Currency: cur, MaxAgeDays: 30, Rules: []ExpenseRule{
			{Category: "otros", ReceiptAbove: 0, Currency: cur, Fiscal: note},
		}}
	}
	return ExpensePolicy{}
}

// Validate refuses a policy that cannot be applied.
func (p ExpensePolicy) Validate() error {
	if strings.TrimSpace(p.Currency) == "" {
		return fmt.Errorf("La política necesita la moneda en que están los límites.")
	}
	seen := map[string]bool{}
	for _, r := range p.Rules {
		k := fold1(r.Category)
		if k == "" {
			return fmt.Errorf("Cada regla necesita una categoría.")
		}
		if seen[k] {
			return fmt.Errorf("La categoría «%s» está repetida.", r.Category)
		}
		seen[k] = true
		if r.PerDay < 0 || r.PerItem < 0 || r.ReceiptAbove < 0 || r.FiscalAbove < 0 {
			return fmt.Errorf("Los límites de «%s» no pueden ser negativos.", r.Category)
		}
	}
	return nil
}

var catAlias = map[string]string{
	"alimentos": "comida", "comidas": "comida", "restaurante": "comida", "meal": "comida", "meals": "comida", "food": "comida", "desayuno": "comida", "cena": "comida",
	"hotel": "hospedaje", "alojamiento": "hospedaje", "lodging": "hospedaje",
	"taxi": "transporte", "uber": "transporte", "vuelo": "transporte", "avion": "transporte", "gasolina": "transporte", "transport": "transporte", "caseta": "transporte", "peaje": "transporte",
}

func canonCategory(c string) string {
	k := fold1(c)
	if a, ok := catAlias[k]; ok {
		return a
	}
	return k
}

// ReviewExpenses applies the policy of the country to the lines. Amounts in another currency are not converted
// without a rate: they go to review (never silently accepted).
func ReviewExpenses(p ExpensePolicy, lines []ExpenseLine, rates map[string]float64) ExpenseResult {
	res := ExpenseResult{Lines: len(lines), Findings: []ExpenseFinding{}}
	rules := map[string]ExpenseRule{}
	for _, r := range p.Rules {
		rules[canonCategory(r.Category)] = r
	}
	type dayKey struct{ person, day, cat string }
	perDay := map[dayKey]float64{}
	perDayFirst := map[dayKey]int{}
	seen := map[string]int{}
	add := func(l ExpenseLine, kind, sev string, limit float64, msg string, args map[string]string, advisor bool) {
		res.Findings = append(res.Findings, ExpenseFinding{Row: l.Row, Person: l.Person, Kind: kind, Severity: sev, Amount: l.Amount, Limit: limit, Message: msg, Args: args, Advisor: advisor})
	}
	for _, l := range lines {
		amount := l.Amount
		cur := strings.ToUpper(strings.TrimSpace(l.Currency))
		if cur != "" && !strings.EqualFold(cur, p.Currency) {
			r, ok := rates[cur]
			if !ok || r <= 0 {
				add(l, "currency", "review", 0, fmt.Sprintf("El gasto está en %s y no hay tipo de cambio a %s: un revisor debe convertirlo.", cur, p.Currency), posArgs("El gasto está en %s y no hay tipo de cambio a %s: un revisor debe convertirlo.", cur, p.Currency), false)
				res.Total += 0
				continue
			}
			amount = math.Ceil(amount*r*100) / 100 // rounded up: never under-count
		}
		res.Total += amount
		cat := canonCategory(l.Category)
		rule, known := rules[cat]
		if !known {
			add(l, "unknown_category", "review", 0, fmt.Sprintf("La categoría «%s» no está en la política de %s.", l.Category, p.Country), posArgs("La categoría «%s» no está en la política de %s.", l.Category, p.Country), false)
			continue
		}
		if amount < 0 {
			add(l, "negative", "review", 0, "Importe negativo.", nil, false)
			continue
		}
		if rule.PerItem > 0 && amount > rule.PerItem {
			add(l, "over_item", "block", rule.PerItem, fmt.Sprintf("%.2f supera el límite de %.2f por comprobante en %s.", amount, rule.PerItem, rule.Category), posArgs("%.2f supera el límite de %.2f por comprobante en %s.", amount, rule.PerItem, rule.Category), false)
		}
		if amount > rule.ReceiptAbove && !l.Receipt && !l.Fiscal {
			add(l, "no_receipt", "block", rule.ReceiptAbove, "Falta el comprobante.", nil, false)
		}
		if rule.FiscalAbove > 0 && amount >= rule.FiscalAbove && !l.Fiscal {
			add(l, "no_fiscal", "review", rule.FiscalAbove, "Falta la factura (CFDI o factura simplificada según el país): "+AdvisorNote+".", nil, true)
		}
		if rule.PerDay > 0 {
			k := dayKey{fold1(l.Person), l.Date, cat}
			if _, ok := perDayFirst[k]; !ok {
				perDayFirst[k] = l.Row
			}
			perDay[k] += amount
			if perDay[k] > rule.PerDay {
				add(l, "over_day", "block", rule.PerDay, fmt.Sprintf("Con este gasto, %s de %s el %s suma %.2f y el límite por día es %.2f.", rule.Category, l.Person, l.Date, perDay[k], rule.PerDay), posArgs("Con este gasto, %s de %s el %s suma %.2f y el límite por día es %.2f.", rule.Category, l.Person, l.Date, perDay[k], rule.PerDay), false)
			}
		}
		// the same person, day, category and amount twice is a probable duplicate
		dk := fmt.Sprintf("%s|%s|%s|%.2f", fold1(l.Person), l.Date, cat, amount)
		if first, ok := seen[dk]; ok {
			add(l, "duplicate", "review", 0, fmt.Sprintf("Mismo importe, día y categoría que la fila %d.", first), posArgs("Mismo importe, día y categoría que la fila %d.", first), false)
		} else {
			seen[dk] = l.Row
		}
	}
	sort.SliceStable(res.Findings, func(i, j int) bool { return res.Findings[i].Row < res.Findings[j].Row })
	return res
}

// ExpenseLinesFromTable reads the lines of a report from the rows of an Excel or CSV (first row = headers).
func ExpenseLinesFromTable(rows [][]string) ([]ExpenseLine, error) {
	if len(rows) < 2 {
		return nil, fmt.Errorf("El archivo no tiene filas de gastos.")
	}
	col := map[string]int{}
	want := map[string][]string{
		"person": {"persona", "empleado", "nombre", "employee", "person"},
		"date":   {"fecha", "date"},
		"cat":    {"categoria", "concepto", "tipo", "category"},
		"amount": {"importe", "monto", "total", "amount"},
		"cur":    {"moneda", "currency"},
		"rcpt":   {"comprobante", "recibo", "ticket", "receipt"},
		"fiscal": {"cfdi", "uuid", "factura", "invoice"},
		"desc":   {"descripcion", "detalle", "description"},
	}
	for i, h := range rows[0] {
		for k, syn := range want {
			for _, s := range syn {
				if _, ok := col[k]; !ok && fold1(h) == s {
					col[k] = i
				}
			}
		}
	}
	for _, k := range []string{"person", "date", "cat", "amount"} {
		if _, ok := col[k]; !ok {
			return nil, fmt.Errorf("Falta la columna de %s en el reporte de gastos.", map[string]string{"person": "persona", "date": "fecha", "cat": "categoría", "amount": "importe"}[k])
		}
	}
	get := func(r []string, k string) string {
		if i, ok := col[k]; ok && i < len(r) {
			return strings.TrimSpace(r[i])
		}
		return ""
	}
	has := func(s string) bool {
		f := fold1(s)
		return f != "" && f != "no" && f != "0" && f != "false" && f != "n/a" && f != "-"
	}
	var out []ExpenseLine
	for i, r := range rows[1:] {
		if strings.TrimSpace(strings.Join(r, "")) == "" {
			continue
		}
		amt, ok := ParseNumber(get(r, "amount"))
		if !ok {
			return nil, fmt.Errorf("La fila %d tiene un importe que no se entiende.", i+2)
		}
		out = append(out, ExpenseLine{Row: i + 2, Person: get(r, "person"), Date: normDate(get(r, "date")), Category: get(r, "cat"), Amount: amt,
			Currency: get(r, "cur"), Receipt: has(get(r, "rcpt")), Fiscal: has(get(r, "fiscal")), Description: get(r, "desc")})
	}
	return out, nil
}

// normDate turns dd/mm/yyyy and yyyy-mm-dd(...) into yyyy-mm-dd; anything else is returned as it came.
func normDate(s string) string {
	s = strings.TrimSpace(s)
	if len(s) >= 10 && s[4] == '-' && s[7] == '-' {
		return s[:10]
	}
	p := strings.Split(strings.Fields(s + " ")[0], "/")
	if len(p) == 3 && len(p[2]) == 4 {
		return fmt.Sprintf("%s-%02s-%02s", p[2], p[1], p[0])
	}
	return s
}
