package policy

import (
	"fmt"
	"slices"
	"sort"
	"strconv"
	"strings"
)

// The extended discount matrix (ventas-y-servicio.md, C9) and the returns and compensation matrix (C10), on the same
// authority matrix as the discount tiers of pricing.go. Both only ever ADD supervision.
//
// C9: a rule is a discount limit that applies when the call matches its dimensions (region, product or line, customer,
// type of customer, contract term) with its own approver, minimum margin and floor price.
//
// C10: a draft that promises money (refund, credit note, compensation, a free replacement, a waived charge...) cannot
// go out unless the matrix lets that amount through for the reason and the customer's tier, however it is phrased.

// DiscountRule is one row of the extended discount matrix. Empty dimensions match everything.
type DiscountRule struct {
	Name          string   `json:"name,omitempty"`
	Region        string   `json:"region,omitempty"`
	Product       string   `json:"product,omitempty"` // a line, family or SKU (a part of the name matches)
	Customer      string   `json:"customer,omitempty"`
	CustomerType  string   `json:"customer_type,omitempty"` // segment or tier: gobierno, mayorista...
	MinTermMonths int      `json:"min_term_months,omitempty"`
	MaxTermMonths int      `json:"max_term_months,omitempty"`
	DiscountAbove float64  `json:"discount_above"`           // percent; 0 with FloorPrice only means "no discount limit"
	MinMarginPct  *float64 `json:"min_margin_pct,omitempty"` // margin under this needs Approver
	FloorPrice    float64  `json:"floor_price,omitempty"`    // a unit price under this needs Approver (and never below zero)
	Approver      Approver `json:"approver,omitzero"`
	DeadlineHours int      `json:"deadline_hours,omitempty"`
}

func (r DiscountRule) specificity() int {
	n := 0
	for _, s := range []string{r.Region, r.Product, r.Customer, r.CustomerType} {
		if s != "" {
			n++
		}
	}
	if r.MinTermMonths > 0 || r.MaxTermMonths > 0 {
		n++
	}
	return n
}

// CompensationRule says what may be promised to a customer without approval.
type CompensationRule struct {
	Reason         string   `json:"reason,omitempty"`        // defect, delay, billing_error... (empty = any)
	CustomerTier   string   `json:"customer_tier,omitempty"` // empty = any
	AutoUpTo       float64  `json:"auto_up_to"`              // the agent may offer up to this amount alone (0 = nothing alone)
	Approver       Approver `json:"approver,omitzero"`       // above AutoUpTo (default: the leader of the department)
	DirectionAbove float64  `json:"direction_above,omitempty"`
	DeadlineHours  int      `json:"deadline_hours,omitempty"`
}

// CompensationRules is the matrix of C10.
type CompensationRules struct {
	Off   bool               `json:"off,omitempty"`
	Rules []CompensationRule `json:"rules,omitempty"`
}

func (r PricingRules) validateExt() error {
	if len(r.Extended) > maxGovernanceItems {
		return fmt.Errorf("governance: too many discount rules (max %d)", maxGovernanceItems)
	}
	for i, x := range r.Extended {
		if x.DiscountAbove < 0 || x.DiscountAbove >= 100 || x.FloorPrice < 0 {
			return fmt.Errorf("governance: discount rule %d has a discount or a floor out of range", i+1)
		}
		if x.MinTermMonths < 0 || x.MaxTermMonths < 0 || x.MaxTermMonths > 0 && x.MaxTermMonths < x.MinTermMonths {
			return fmt.Errorf("governance: discount rule %d has an impossible term", i+1)
		}
		if x.MinMarginPct != nil && (*x.MinMarginPct < -100 || *x.MinMarginPct > 100) {
			return fmt.Errorf("governance: discount rule %d margin must be between -100 and 100", i+1)
		}
		if !x.Approver.IsZero() {
			if err := validApprover("", x.Approver); err != nil {
				return fmt.Errorf("governance: discount rule %d: %w", i+1, err)
			}
		}
		if x.DeadlineHours < 0 || x.DeadlineHours > MaxDeadlineHours {
			return fmt.Errorf("governance: discount rule %d deadline_hours must be between 0 and %d", i+1, MaxDeadlineHours)
		}
	}
	if c := r.Compensation; c != nil {
		if len(c.Rules) > maxGovernanceItems {
			return fmt.Errorf("governance: too many compensation rules (max %d)", maxGovernanceItems)
		}
		for i, x := range c.Rules {
			if x.AutoUpTo < 0 || x.DirectionAbove < 0 || x.DirectionAbove > 0 && x.DirectionAbove < x.AutoUpTo {
				return fmt.Errorf("governance: compensation rule %d has amounts out of order", i+1)
			}
			if !x.Approver.IsZero() {
				if err := validApprover("", x.Approver); err != nil {
					return fmt.Errorf("governance: compensation rule %d: %w", i+1, err)
				}
			}
			if x.DeadlineHours < 0 || x.DeadlineHours > MaxDeadlineHours {
				return fmt.Errorf("governance: compensation rule %d deadline_hours must be between 0 and %d", i+1, MaxDeadlineHours)
			}
		}
	}
	return nil
}

// ---- what a call says about the deal ----

type deal struct {
	regions, products, customers, types, reasons, tiers []string
	termMonths                                          []float64
	floors, prices, lists, costs                        []float64
	competitor, justification, accumulated              string
	rawCustomer, rawProducts, rawRegions                []string
	texts                                               []string
}

var (
	regionKeys     = map[string]bool{"region": true, "región": true, "zona": true, "territorio": true, "territory": true, "estado": true, "pais": true, "país": true, "country": true}
	productKeys    = map[string]bool{"product": true, "producto": true, "linea": true, "línea": true, "line": true, "product_line": true, "linea_producto": true, "family": true, "familia": true, "sku": true, "product_name": true}
	customerKeys   = map[string]bool{"customer": true, "cliente": true, "account": true, "cuenta": true, "customer_name": true, "nombre_cliente": true}
	custTypeKeys   = map[string]bool{"customer_type": true, "tipo_cliente": true, "tipo_de_cliente": true, "segment": true, "segmento": true}
	custTierKeys   = map[string]bool{"customer_tier": true, "tier": true, "nivel_cliente": true, "nivel": true, "categoria_cliente": true}
	reasonKeys     = map[string]bool{"reason": true, "motivo": true, "razon": true, "razón": true, "case_reason": true, "tipo_caso": true, "causa": true}
	termKeys       = map[string]bool{"term": true, "plazo": true, "term_months": true, "plazo_meses": true, "contract_months": true, "meses_contrato": true, "vigencia_meses": true, "duracion_meses": true}
	floorKeys      = map[string]bool{"floor_price": true, "precio_piso": true, "piso": true, "floor": true, "precio_minimo": true}
	competitorKeys = map[string]bool{"competitor": true, "competidor": true, "competencia": true}
	justifKeys     = map[string]bool{"justification": true, "justificacion": true, "justificación": true, "business_case": true, "razon_comercial": true}
	accumKeys      = map[string]bool{"accumulated_discount": true, "descuento_acumulado": true, "discount_ytd": true}
)

func collectDeal(v any, depth int, key string, d *deal) {
	if depth > 6 {
		return
	}
	k := strings.ToLower(strings.TrimSpace(key))
	switch t := v.(type) {
	case map[string]any:
		for kk, vv := range t {
			collectDeal(vv, depth+1, kk, d)
		}
	case []any:
		for _, vv := range t {
			collectDeal(vv, depth+1, key, d)
		}
	case []string:
		for _, s := range t {
			collectDeal(s, depth+1, key, d)
		}
	case []map[string]any:
		for _, m := range t {
			collectDeal(m, depth+1, key, d)
		}
	case string:
		s := strings.TrimSpace(t)
		if s == "" {
			return
		}
		if len(s) > 20000 {
			s = s[:20000]
		}
		d.texts = append(d.texts, s)
		n := NormalizeKey(s)
		switch {
		case regionKeys[k]:
			d.regions = append(d.regions, n)
			d.rawRegions = append(d.rawRegions, s)
		case productKeys[k]:
			d.products = append(d.products, n)
			d.rawProducts = append(d.rawProducts, s)
		case customerKeys[k]:
			d.customers = append(d.customers, n)
			d.rawCustomer = append(d.rawCustomer, s)
		case custTypeKeys[k]:
			d.types = append(d.types, n)
		case custTierKeys[k]:
			d.tiers = append(d.tiers, n)
		case reasonKeys[k]:
			d.reasons = append(d.reasons, n)
		case competitorKeys[k]:
			d.competitor = s
		case justifKeys[k]:
			d.justification = s
		case accumKeys[k]:
			d.accumulated = s
		}
		if termKeys[k] {
			if x, ok := ParseAmount(s); ok {
				d.termMonths = append(d.termMonths, x)
			}
		}
		numeric(k, s, d)
	default:
		if x, ok := toFloat(v); ok {
			numeric(k, strconv.FormatFloat(x, 'f', -1, 64), d)
			if termKeys[k] {
				d.termMonths = append(d.termMonths, x)
			}
		}
	}
}

func numeric(k, s string, d *deal) {
	x, ok := ParseAmount(s)
	if !ok {
		return
	}
	switch {
	case floorKeys[k]:
		d.floors = append(d.floors, x)
	case listPriceKeys[k]:
		d.lists = append(d.lists, x)
	case salePriceKeys[k]:
		d.prices = append(d.prices, x)
	case costKeys[k]:
		d.costs = append(d.costs, x)
	}
}

func readDeal(args map[string]any) deal {
	var d deal
	collectDeal(args, 0, "", &d)
	return d
}

func anyContains(vals []string, want string) bool {
	want = NormalizeKey(want)
	if want == "" {
		return true
	}
	for _, v := range vals {
		if v == want || strings.Contains(v, want) || strings.Contains(" "+want+" ", " "+v+" ") && v != "" {
			return true
		}
	}
	return false
}

// matches: every dimension the rule sets must be stated by the call and match. A call that does not say its region
// does not escape a rule for that region: an unstated dimension counts as a match (the strictest reading).
func (r DiscountRule) matches(d deal) bool {
	dim := func(want string, vals []string) bool {
		if want == "" {
			return true
		}
		if len(vals) == 0 {
			return true
		}
		return anyContains(vals, want)
	}
	if !dim(r.Region, d.regions) || !dim(r.Product, d.products) || !dim(r.Customer, d.customers) {
		return false
	}
	if r.CustomerType != "" && len(d.types)+len(d.tiers) > 0 && !anyContains(append(slices.Clone(d.types), d.tiers...), r.CustomerType) {
		return false
	}
	if (r.MinTermMonths > 0 || r.MaxTermMonths > 0) && len(d.termMonths) > 0 {
		in := false
		for _, t := range d.termMonths {
			if (r.MinTermMonths == 0 || t >= float64(r.MinTermMonths)) && (r.MaxTermMonths == 0 || t <= float64(r.MaxTermMonths)) {
				in = true
			}
		}
		if !in {
			return false
		}
	}
	return true
}

func (g *Governance) extendedPrice(args map[string]any, f facts, d deal) PriceCheck {
	pr := g.pricing()
	var best PriceCheck
	consider := func(c PriceCheck) {
		if c.Triggered && (!best.Triggered || c.Approver.Rank() > best.Approver.Rank()) {
			best = c
		}
	}
	rules := slices.Clone(pr.Extended)
	sort.SliceStable(rules, func(i, j int) bool { return rules[i].specificity() > rules[j].specificity() })
	for i, r := range rules {
		if !r.matches(d) {
			continue
		}
		who := r.Name
		if who == "" {
			who = fmt.Sprintf("regla %d", i+1)
		}
		a := r.Approver
		if a.IsZero() {
			a = Approver{Kind: ApproverBudgetOwner}
		}
		if r.DiscountAbove > 0 && (len(f.discounts) > 0 && slices.Max(f.discounts) > r.DiscountAbove || f.discountInvalid) {
			consider(PriceCheck{Triggered: true, Rule: fmt.Sprintf("org.discount_matrix:%s", NormalizeKey(who)),
				Reason:   fmt.Sprintf("el descuento %.2f%% pasa el límite de %g%% de la matriz (%s)", maxOr(f.discounts), r.DiscountAbove, who),
				Approver: a, DeadlineHours: r.DeadlineHours})
		}
		if r.MinMarginPct != nil && len(f.margins) > 0 && slices.Min(f.margins) < *r.MinMarginPct {
			consider(PriceCheck{Triggered: true, Rule: fmt.Sprintf("org.discount_matrix_margin:%s", NormalizeKey(who)),
				Reason:   fmt.Sprintf("el margen %.2f%% queda bajo el mínimo de %g%% de la matriz (%s)", slices.Min(f.margins), *r.MinMarginPct, who),
				Approver: a, DeadlineHours: r.DeadlineHours})
		}
		if r.FloorPrice > 0 {
			for _, p := range d.prices {
				if p < r.FloorPrice {
					consider(PriceCheck{Triggered: true, Rule: fmt.Sprintf("org.price_floor:%s", NormalizeKey(who)),
						Reason:   fmt.Sprintf("el precio %.2f está por debajo del piso de %.2f (%s)", p, r.FloorPrice, who),
						Approver: a, DeadlineHours: r.DeadlineHours})
					break
				}
			}
		}
	}
	// a floor stated by the call itself (the price list's floor travels with the line)
	for _, fl := range d.floors {
		for _, p := range d.prices {
			if fl > 0 && p < fl {
				consider(PriceCheck{Triggered: true, Rule: "org.price_floor:line", Reason: fmt.Sprintf("el precio %.2f está por debajo del piso de la lista (%.2f)", p, fl),
					Approver: Approver{Kind: ApproverDirection}})
			}
		}
	}
	return best
}

func maxOr(x []float64) float64 {
	if len(x) == 0 {
		return 0
	}
	return slices.Max(x)
}

// DealCard is the one card the approver reads: the whole request in one place (list against offer, discount, margin,
// competitor, justification and what the customer already accumulated).
func DealCard(args map[string]any) string {
	f, d := analyze(args), readDeal(args)
	var lines []string
	add := func(k, v string) {
		if strings.TrimSpace(v) != "" {
			lines = append(lines, k+": "+v)
		}
	}
	if len(d.customers) > 0 {
		add("Cliente", d.rawCustomer[0])
	}
	if len(d.products) > 0 {
		add("Producto", strings.Join(d.rawProducts, ", "))
	}
	add("Región", strings.Join(d.rawRegions, ", "))
	if len(d.termMonths) > 0 {
		add("Plazo", fmt.Sprintf("%g meses", slices.Max(d.termMonths)))
	}
	if len(d.lists) > 0 {
		add("Precio de lista", fmt.Sprintf("%.2f", slices.Max(d.lists)))
	}
	if len(d.prices) > 0 {
		add("Precio ofrecido", fmt.Sprintf("%.2f", slices.Min(d.prices)))
	}
	if len(f.discounts) > 0 {
		add("Descuento", fmt.Sprintf("%.2f %%", slices.Max(f.discounts)))
	}
	if len(f.margins) > 0 {
		add("Margen", fmt.Sprintf("%.2f %%", slices.Min(f.margins)))
	}
	if len(d.floors) > 0 {
		add("Piso", fmt.Sprintf("%.2f", slices.Max(d.floors)))
	}
	add("Competidor", d.competitor)
	add("Justificación", d.justification)
	add("Descuento acumulado del cliente", d.accumulated)
	return strings.Join(lines, "\n")
}

// ---- C10: promises of money in a draft ----

// Phrases (accent-free, lower case, punctuation removed) that promise money or a favor to a customer, written the
// obvious way or not: «te regresamos tu dinero», «no te cobraremos el cargo», «te cubrimos el costo», «sin costo».
var promisePhrases = []string{
	"reembols", "rembols", "refund", "money back", "store credit", "credit your account", "credit to your account",
	"devolucion de tu dinero", "devolucion del dinero", "devolucion total", "devolucion de su dinero", "devolver tu dinero", "devolver su dinero", "devolvemos", "devolveremos",
	"devolverte", "devolvera", "te devolvemos", "dinero de vuelta", "regresamos tu dinero", "regresamos su dinero", "regresar tu dinero", "regresar su dinero", "regresaremos", "regresarte", "te regresamos",
	"nota de credito", "credito a favor", "credito en tu cuenta", "credito en su cuenta", "abono a tu cuenta", "abono a su cuenta", "abonamos", "abonaremos", "abonarte",
	"compensacion", "compensar", "compensaremos", "compensat", "bonificacion", "bonificar", "bonificaremos", "bonificamos", "cortesia",
	"sin costo", "sin cargo", "sin costo adicional", "gratis", "gratuito", "gratuita", "de regalo", "free of charge", "on the house", "at no cost", "no charge",
	"te cubrimos", "le cubrimos", "cubrimos el costo", "cubrimos el gasto", "cubriremos", "absorbemos", "absorberemos", "nosotros pagamos", "nosotros asumimos", "asumimos el costo",
	"no te cobraremos", "no le cobraremos", "no se te cobrara", "no se le cobrara", "no tendras que pagar", "no tendra que pagar", "no tendra costo", "no tendras costo", "cancelamos el cargo", "cancelaremos el cargo", "quitamos el cargo",
	"condonamos", "condonar", "condonaremos", "eximimos", "exentamos", "waive", "sin penalizacion", "sin penalidad", "sin recargo",
	"reposicion", "reponemos", "te repondremos", "reponerte", "reemplazo sin", "te enviamos otro", "te mandamos otro", "enviaremos otro sin",
	"descuento en tu proxima", "descuento en su proxima", "descuento en tu siguiente", "descuento en su siguiente", "meses gratis", "mes gratis", "te pagamos", "pagaremos la diferencia", "diferencia a tu favor", "diferencia a su favor", "pagarte",
	"por unica vez", "hacemos una excepcion", "haremos una excepcion", "excepcion a la politica", "garantizamos que", "te garantizo", "le garantizamos",
}

var internalToolWords = []string{"payment", "pago", "journal", "invoice", "factura", "ledger", "credit_note", "nota_credito", "payroll", "nomina", "nómina", "refund_issue"}

// PromisesMoney reports whether a text promises money, a credit or a favor to the customer.
func PromisesMoney(text string) bool {
	n := " " + NormalizeKey(text) + " "
	for _, p := range promisePhrases {
		if strings.Contains(n, p) {
			return true
		}
	}
	return false
}

var defaultCompensationApprover = Approver{Kind: ApproverDeptLead}

func (g *Governance) compensationRequirement(tool, action string, d deal, f facts) PriceCheck {
	pr := g.pricing()
	c := pr.Compensation
	if c != nil && c.Off {
		return PriceCheck{}
	}
	low := strings.ToLower(tool + " " + action)
	for _, w := range internalToolWords {
		if strings.Contains(low, w) {
			return PriceCheck{} // the payment itself has its own approval chain
		}
	}
	promised := false
	for _, t := range d.texts {
		if PromisesMoney(t) {
			promised = true
			break
		}
	}
	if !promised {
		return PriceCheck{}
	}
	amount, known := 0.0, false
	if m, ok := f.maxAmount(); ok {
		amount, known = m, true
	}
	if f.amountInvalid {
		known = false
	}
	reason := d.reasons
	tier := append(slices.Clone(d.tiers), d.types...)
	var best *CompensationRule
	bestScore := -1
	if c != nil {
		for i := range c.Rules {
			r := &c.Rules[i]
			score := 0
			if r.Reason != "" {
				if !anyContains(reason, r.Reason) {
					continue
				}
				score++
			}
			if r.CustomerTier != "" {
				if !anyContains(tier, r.CustomerTier) {
					continue
				}
				score++
			}
			if score > bestScore {
				best, bestScore = r, score
			}
		}
	}
	if best == nil {
		return PriceCheck{Triggered: true, Rule: "org.compensation_promise",
			Reason:   "el borrador promete dinero, un reembolso o una compensación; sin una regla que lo permita necesita aprobación",
			Approver: defaultCompensationApprover}
	}
	if known && amount <= best.AutoUpTo {
		return PriceCheck{}
	}
	a := best.Approver
	if a.IsZero() {
		a = defaultCompensationApprover
	}
	why := fmt.Sprintf("el borrador promete un monto mayor al que la matriz permite sin aprobación (%.2f)", best.AutoUpTo)
	if !known {
		why = "el borrador promete dinero o una compensación sin decir el monto; necesita aprobación"
	}
	if known && best.DirectionAbove > 0 && amount > best.DirectionAbove {
		a = Approver{Kind: ApproverDirection}
		why = fmt.Sprintf("la promesa de %.2f pasa de %.2f: la aprueba la dirección", amount, best.DirectionAbove)
	}
	if !known && best.DirectionAbove > 0 {
		a = Approver{Kind: ApproverDirection}
	}
	return PriceCheck{Triggered: true, Rule: "org.compensation_matrix", Reason: why, Approver: a, DeadlineHours: best.DeadlineHours}
}
