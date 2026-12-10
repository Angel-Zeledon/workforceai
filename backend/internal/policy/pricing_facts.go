package policy

import (
	"regexp"
	"slices"
	"strconv"
	"strings"
	"unicode"

	"golang.org/x/text/runes"
	"golang.org/x/text/transform"
	"golang.org/x/text/unicode/norm"
)

// Pricing facts: the discount (% of the list price) and the margin (% of the price) that a proposal, a quote or an
// action states, either in a structured field or written in free text («10.000 con 35 % de descuento», «margen del
// 4 %»). They only ever ADD supervision: when the field and the text disagree, or a number can be read in two ways
// («0,35» is 35 % or 0,35 %), the reading that needs MORE approval is the one used (see PriceRequirement).

var discountKeys = map[string]bool{
	"discount": true, "discount_pct": true, "discount_percent": true, "discount_percentage": true, "discount_rate": true,
	"descuento": true, "descuento_pct": true, "descuento_porcentaje": true, "porcentaje_descuento": true, "dto": true,
}

var marginKeys = map[string]bool{
	"margin": true, "margin_pct": true, "margin_percent": true, "margin_percentage": true, "gross_margin": true,
	"margen": true, "margen_pct": true, "margen_porcentaje": true, "margen_bruto": true, "porcentaje_margen": true,
}

var (
	listPriceKeys = map[string]bool{"list_price": true, "precio_lista": true, "precio_de_lista": true}
	salePriceKeys = map[string]bool{"price": true, "unit_price": true, "sale_price": true, "precio": true, "precio_unitario": true, "precio_venta": true}
	costKeys      = map[string]bool{"cost": true, "unit_cost": true, "cost_price": true, "costo": true, "costo_unitario": true}
)

// freeTextKeys are text fields besides textKeys where amounts written in words are looked for.
var freeTextKeys = map[string]bool{
	"notes": true, "note": true, "nota": true, "notas": true, "comments": true, "comentarios": true, "terms": true,
	"condiciones": true, "summary": true, "resumen": true, "proposal": true, "propuesta": true, "message": true, "mensaje": true,
	"details": true, "detalle": true, "detalles": true, "content": true, "contenido": true,
}

// numCandidates reads a number written like «10.000,50», «10,000.50», «35», «0,35» or «1.234». The two separators
// are told apart when both appear (the last one is the decimal mark) or when one repeats (it groups thousands). A
// lone separator followed by exactly three digits («1.234», «1,234») is ambiguous and both readings are returned.
// Anything that is not a number returns nil.
func numCandidates(s string) []float64 {
	s = strings.TrimSpace(s)
	if s == "" || s[0] < '0' || s[0] > '9' || s[len(s)-1] < '0' || s[len(s)-1] > '9' {
		return nil
	}
	for _, r := range s {
		if (r < '0' || r > '9') && r != '.' && r != ',' {
			return nil
		}
	}
	// parse reads str with `group` as thousands mark (may be "") and `dec` as decimal mark.
	parse := func(group, dec, str string) []float64 {
		parts := strings.Split(str, dec)
		if len(parts) > 2 {
			return nil
		}
		intPart := parts[0]
		if group != "" {
			gs := strings.Split(intPart, group)
			if len(gs[0]) < 1 || len(gs[0]) > 3 {
				return nil
			}
			for _, g := range gs[1:] {
				if len(g) != 3 {
					return nil
				}
			}
			intPart = strings.Join(gs, "")
		}
		if len(parts) == 2 {
			if parts[1] == "" || strings.ContainsAny(parts[1], ".,") {
				return nil
			}
			intPart += "." + parts[1]
		} else if strings.ContainsAny(intPart, ".,") {
			return nil
		}
		x, err := strconv.ParseFloat(intPart, 64)
		if err != nil {
			return nil
		}
		return []float64{x}
	}
	dot, comma := strings.Count(s, "."), strings.Count(s, ",")
	switch {
	case dot == 0 && comma == 0:
		return parse("", ".", s)
	case dot > 0 && comma > 0:
		if strings.LastIndex(s, ",") > strings.LastIndex(s, ".") { // 10.000,50
			return parse(".", ",", s)
		}
		return parse(",", ".", s) // 10,000.50
	case comma > 0: // only commas
		if comma > 1 {
			return parse(",", ".", s) // 1,234,567
		}
		if len(s)-strings.Index(s, ",")-1 == 3 { // 1,234: thousands or a decimal with three digits
			return append(parse(",", ".", s), parse("", ",", s)...)
		}
		return parse("", ",", s)
	default: // only dots
		if dot > 1 {
			return parse(".", ",", s) // 1.234.567
		}
		if len(s)-strings.Index(s, ".")-1 == 3 {
			return append(parse(".", ",", s), parse("", ".", s)...)
		}
		return parse("", ".", s)
	}
}

const (
	numTok    = `-?−?\s?\d[\d.,]*`
	pctSuffix = `\s*(?:%|por\s*ciento|percent)`
)

var (
	// «35 % de descuento», «35% discount», «35 % dto»
	discountAfterRe = regexp.MustCompile(`(` + numTok + `)` + pctSuffix + `\s*(?:de\s+|of\s+)?(?:descuento|dto\b|discount|off\b|rebaja)`)
	// «descuento del 35 %», «discount: 35%», «descuento de 35 por ciento»
	discountBeforeRe = regexp.MustCompile(`(?:descuento|dto\.?|discount|rebaja)\s*(?:de|del|of|:|=|a|al)?\s*(?:un\s+|el\s+)?(` + numTok + `)` + pctSuffix)
	// «margen del 4 %», «margen bruto de 12%», «margin: 8 %», «margen negativo de 5 %»
	marginBeforeRe = regexp.MustCompile(`(?:margen|margin)(?:\s+(?:bruto|neto|comercial|operativo|gross|net|de\s+contribuci[oó]n))?\s*(?:de|del|of|:|=|es|is|a|al)?\s*(?:un\s+|el\s+)?(negativ[oa]\s+(?:de\s+|del\s+)?)?(` + numTok + `)` + pctSuffix)
	// «4 % de margen»
	marginAfterRe = regexp.MustCompile(`(` + numTok + `)` + pctSuffix + `\s*(?:de\s+)?(?:margen|margin)`)

	leadNumRe    = regexp.MustCompile(`^-?−?\s?\d[\d.,]*`)
	thousandsRe  = regexp.MustCompile(`^\d{1,3}[.,]\d{3}$`)
	textAmountRe = regexp.MustCompile(`(?i)(usd|us\$|\$|eur|€|mxn|cop|pen|clp|ars)?\s?(\d[\d.,]*)(\s*(?:mil\b|millones\b|k\b|m\b|usd|eur|mxn|d[oó]lares|pesos|euros))?(\s*%)?`)
)

// percentCandidates reads a percentage. hasPct says the text carried a «%» sign: then the number is already a
// percent. Without it a value between 0 and 1 may be a fraction («0,35» = 35 %), so both readings come back.
func percentCandidates(tok string, hasPct bool) []float64 {
	tok = strings.NewReplacer("−", "-", " ", "").Replace(strings.TrimSpace(tok))
	neg := strings.HasPrefix(tok, "-")
	tok = strings.TrimPrefix(tok, "-")
	var out []float64
	for _, x := range numCandidates(tok) {
		if neg {
			x = -x
		}
		out = append(out, x)
		if !hasPct && x > 0 && x < 1 {
			out = append(out, x*100)
		}
	}
	return out
}

func (f *facts) addDiscount(c []float64) {
	if len(c) == 0 {
		f.discountInvalid = true
		return
	}
	f.discounts = append(f.discounts, c...)
}

func (f *facts) addMargin(c []float64) {
	if len(c) == 0 {
		f.marginInvalid = true
		return
	}
	f.margins = append(f.margins, c...)
}

// pricingField reads a structured discount or margin field.
func pricingField(k string, v any, f *facts) {
	isD, isM := discountKeys[k], marginKeys[k]
	if !isD && !isM {
		return
	}
	var c []float64
	if s, ok := v.(string); ok {
		s = strings.ToLower(strings.TrimSpace(s))
		if s == "" {
			return
		}
		hasPct := strings.Contains(s, "%") || strings.Contains(s, "por ciento") || strings.Contains(s, "percent")
		tok := s
		if m := leadNumRe.FindString(s); m != "" {
			tok = m
		}
		c = percentCandidates(tok, hasPct)
	} else if x, ok := toFloat(v); ok {
		c = []float64{x}
		if x > 0 && x < 1 {
			c = append(c, x*100)
		}
	}
	if isM {
		f.addMargin(c)
		return
	}
	// a discount: negative is a surcharge (ignored); above 100 % cannot be read
	var ok []float64
	for _, x := range c {
		if x >= 0 && x <= 100 {
			ok = append(ok, x)
		}
	}
	if len(ok) == 0 && !slices.ContainsFunc(c, func(x float64) bool { return x < 0 }) {
		f.discountInvalid = true
		return
	}
	f.discounts = append(f.discounts, ok...)
}

func toFloat(v any) (float64, bool) {
	switch t := v.(type) {
	case float64:
		return t, true
	case float32:
		return float64(t), true
	case int:
		return float64(t), true
	case int32:
		return float64(t), true
	case int64:
		return float64(t), true
	case uint:
		return float64(t), true
	case uint64:
		return float64(t), true
	case interface{ Float64() (float64, error) }:
		x, err := t.Float64()
		return x, err == nil
	}
	return 0, false
}

// scanPricingText finds «35 % de descuento» and «margen del 4 %» written in free text.
func scanPricingText(s string, f *facts) {
	if len(s) > 20000 {
		s = s[:20000]
	}
	low := strings.ToLower(s)
	for _, m := range discountAfterRe.FindAllStringSubmatch(low, -1) {
		f.addDiscount(clampPct(percentCandidates(m[1], true)))
	}
	for _, m := range discountBeforeRe.FindAllStringSubmatch(low, -1) {
		f.addDiscount(clampPct(percentCandidates(m[1], true)))
	}
	for _, m := range marginBeforeRe.FindAllStringSubmatch(low, -1) {
		c := percentCandidates(m[2], true)
		if strings.TrimSpace(m[1]) != "" { // «margen negativo de 5 %»
			for i := range c {
				c[i] = -absf(c[i])
			}
		}
		f.addMargin(c)
	}
	for _, m := range marginAfterRe.FindAllStringSubmatch(low, -1) {
		f.addMargin(percentCandidates(m[1], true))
	}
}

func absf(x float64) float64 {
	if x < 0 {
		return -x
	}
	return x
}

func clampPct(c []float64) []float64 {
	var out []float64
	for _, x := range c {
		if x >= 0 && x <= 100 {
			out = append(out, x)
		}
	}
	return out
}

// scanTextAmounts finds amounts written in free text. Only numbers that look like money are taken: with a currency
// sign or word, with a multiplier («50 mil», «2k») or grouped in thousands («10.000», «10,000.50»). Percentages are
// never amounts. A text can only add an amount, never lower the one a structured field declared.
func scanTextAmounts(s string, f *facts) {
	if len(s) > 20000 {
		s = s[:20000]
	}
	for _, m := range textAmountRe.FindAllStringSubmatch(s, -1) {
		if strings.TrimSpace(m[4]) != "" {
			continue // a percentage
		}
		tok := strings.TrimRight(m[2], ".,")
		cur, suffix := strings.TrimSpace(m[1]), strings.ToLower(strings.TrimSpace(m[3]))
		c := numCandidates(tok)
		if len(c) == 0 {
			continue
		}
		grouped := strings.Count(tok, ",") > 1 || strings.Count(tok, ".") > 1 ||
			(strings.Contains(tok, ",") && strings.Contains(tok, ".")) || thousandsRe.MatchString(tok)
		if cur == "" && suffix == "" && !grouped {
			continue
		}
		x := slices.Max(c)
		switch suffix {
		case "mil", "k":
			x *= 1e3
		case "millones", "m":
			x *= 1e6
		}
		f.amounts = append(f.amounts, x)
	}
}

// derivePricing computes the discount and margin implied by prices in one object: (list - price) / list and
// (price - cost) / price. A price below its cost is a negative margin whatever the text says.
func derivePricing(m map[string]any, f *facts) {
	var list, sale, cost float64
	var hasList, hasSale, hasCost bool
	for k, v := range m {
		k = strings.ToLower(strings.TrimSpace(k))
		x, ok := ParseAmount(v)
		if !ok {
			continue
		}
		switch {
		case listPriceKeys[k]:
			list, hasList = x, true
		case salePriceKeys[k]:
			sale, hasSale = x, true
		case costKeys[k]:
			cost, hasCost = x, true
		}
	}
	if hasList && hasSale && list > 0 && sale < list {
		f.discounts = append(f.discounts, (list-sale)/list*100)
	}
	if hasSale && hasCost && sale > 0 && cost > 0 {
		f.margins = append(f.margins, (sale-cost)/sale*100)
	}
}

// NormalizeKey lowercases, strips accents and punctuation and collapses spaces: the form in which names of
// suppliers, people or periods are compared.
func NormalizeKey(s string) string {
	t := transform.Chain(norm.NFD, runes.Remove(runes.In(unicode.Mn)), norm.NFC)
	out, _, err := transform.String(t, strings.ToLower(s))
	if err != nil {
		out = strings.ToLower(s)
	}
	var b strings.Builder
	for _, r := range out {
		if unicode.IsLetter(r) || unicode.IsDigit(r) {
			b.WriteRune(r)
		} else {
			b.WriteRune(' ')
		}
	}
	return strings.Join(strings.Fields(b.String()), " ")
}
