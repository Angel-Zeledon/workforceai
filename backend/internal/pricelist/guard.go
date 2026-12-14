package pricelist

import (
	"context"
	"fmt"
	"strconv"
	"strings"

	"aiworkforce/backend/internal/sdoc"
)

var (
	skuKeys   = map[string]bool{"sku": true, "codigo": true, "código": true, "clave": true, "item_code": true, "product_code": true}
	priceKeys = map[string]bool{"price": true, "unit_price": true, "precio": true, "precio_unitario": true, "sale_price": true, "precio_venta": true}
	qtyKeys   = map[string]bool{"qty": true, "quantity": true, "cantidad": true}
	curKeys   = map[string]bool{"currency": true, "moneda": true}
	custKeys  = map[string]bool{"customer": true, "cliente": true, "account": true, "cuenta": true}
	segKeys   = map[string]bool{"segment": true, "segmento": true, "tipo_cliente": true, "customer_type": true}
)

func num(v any) (float64, bool) {
	switch t := v.(type) {
	case float64:
		return t, true
	case int:
		return float64(t), true
	case int64:
		return float64(t), true
	case string:
		x, err := ParseNumber(t)
		if err != nil {
			f, e2 := strconv.ParseFloat(strings.TrimSpace(t), 64)
			return f, e2 == nil
		}
		return x, true
	}
	return 0, false
}

// linesOf finds the quote lines an action states: an object with a SKU and a price, at any depth (up to 5).
func linesOf(v any, depth int, out *[]Line, cust *Customer) {
	if depth > 5 {
		return
	}
	switch t := v.(type) {
	case []any:
		for _, x := range t {
			linesOf(x, depth+1, out, cust)
		}
	case []map[string]any:
		for _, x := range t {
			linesOf(x, depth+1, out, cust)
		}
	case map[string]any:
		var ln Line
		hasSKU, hasPrice := false, false
		for k, x := range t {
			k = strings.ToLower(k)
			switch {
			case skuKeys[k]:
				if s, ok := x.(string); ok && strings.TrimSpace(s) != "" {
					ln.SKU, hasSKU = strings.TrimSpace(s), true
				}
			case priceKeys[k]:
				if f, ok := num(x); ok {
					ln.Offered, hasPrice = f, true
				}
			case qtyKeys[k]:
				if f, ok := num(x); ok {
					ln.Qty = f
				}
			case curKeys[k]:
				if s, ok := x.(string); ok {
					ln.Currency = s
				}
			case custKeys[k]:
				if s, ok := x.(string); ok && cust.Name == "" {
					cust.Name = s
				}
			case segKeys[k]:
				if s, ok := x.(string); ok && cust.Segment == "" {
					cust.Segment = s
				}
			}
		}
		if hasSKU && hasPrice {
			*out = append(*out, ln)
		}
		for _, x := range t {
			switch x.(type) {
			case []any, []map[string]any, map[string]any:
				linesOf(x, depth+1, out, cust)
			}
		}
	}
}

// Guard is the check the policy runs on every action of a department: the lines of a quote the action states must be
// backed by the current price list. It denies expired, unknown and below-floor prices and never allows anything. A
// department without a price list is not checked (the company does not use the feature).
func (s *Service) Guard(ctx context.Context, org, office string, args map[string]any) (deny bool, rule, reason string) {
	var lines []Line
	var cust Customer
	linesOf(args, 0, &lines, &cust)
	if len(lines) == 0 {
		return false, "", ""
	}
	lists, err := sdoc.ListJSON[List](ctx, s.Store, org, KindList)
	if err != nil {
		return false, "", ""
	}
	has := false
	for _, l := range lists {
		if l.Active && l.OfficeID == office {
			has = true
		}
	}
	if !has {
		return false, "", ""
	}
	qs, err := s.Quote(ctx, org, office, cust, "", lines)
	if err != nil {
		return false, "", ""
	}
	var msgs []string
	var first string
	for _, q := range qs {
		if q.Blocked() {
			if first == "" {
				first = q.Status
			}
			msgs = append(msgs, q.Message)
		}
	}
	if len(msgs) == 0 {
		return false, "", ""
	}
	return true, "org.price_list:" + first, fmt.Sprintf("La cotización no se puede enviar: %s", strings.Join(msgs, " "))
}
