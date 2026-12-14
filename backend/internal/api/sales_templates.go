package api

import (
	"bytes"
	"errors"
	"fmt"
	"net/http"

	"github.com/xuri/excelize/v2"

	"aiworkforce/backend/internal/doctemplate"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/pricelist"
	"aiworkforce/backend/internal/salesops"
)

// The quote and the forecast leave in the department's own format when it has one mapped in «Mi plantilla»: the
// template whose uses include "cotizacion" or "pronostico" (the closest one in the department tree wins). Without it, the
// default workbook. The names of the fields a template can map are:
//
//	cotizacion  values: cliente, fecha, moneda, subtotal, total   table «lineas»: sku, cantidad, precio, descuento_pct, importe, lista, fila
//	pronostico  values: fecha, cuota, cobertura                   tables «categorias»: categoria, esta_semana, semana_anterior, cambio
//	                                                              «oportunidades»: oportunidad, propietario, monto, categoria, cierre, siguiente_paso
//	                                                              «cambios»: tipo, oportunidad, de, a, monto
const (
	selQuote    = "cotizacion"
	selForecast = "pronostico"
)

func contentTypeOf(format string) string {
	if format == "docx" {
		return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
	}
	return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
}

// slTemplated fills the department's template for selector. ok is false when the department has none mapped (the caller
// then uses its default file); a template that exists but cannot take the data answers the error to the person.
func (s *server) slTemplated(w http.ResponseWriter, r *http.Request, office, selector, base string, in doctemplate.FillInput) (done, usedDefault bool) {
	h := s.Sales
	if h == nil || h.Templates == nil {
		return false, true
	}
	res, err := h.Templates.Fill(r.Context(), s.org(r), office, s.slActor(r), selector, in)
	if err != nil {
		if errors.Is(err, domain.ErrNotFound) {
			return false, true // no template mapped for this: the default file
		}
		codeErr(w, http.StatusUnprocessableEntity, "template_failed", "No pude llenar tu plantilla con estos datos. Revisa que sus columnas estén asignadas en «Mi plantilla».")
		return true, false
	}
	if res.Data == nil {
		codeErr(w, http.StatusUnprocessableEntity, "template_failed", "Tu plantilla no pudo recibir estos datos: "+res.Report.Summary())
		return true, false
	}
	w.Header().Set("Content-Type", contentTypeOf(res.Template.Format))
	w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="%s.%s"`, base, res.Template.Format))
	_, _ = w.Write(res.Data)
	return true, false
}

// quoteInput turns quoted lines into the values of the template. Only lines that can be quoted travel.
func quoteInput(customer, day, currency string, lines []pricelist.Quoted) doctemplate.FillInput {
	var rows []map[string]any
	sub := 0.0
	for _, q := range lines {
		ref := ""
		row := 0
		if q.Cite != nil {
			ref, row = q.Cite.ListName, q.Cite.Line
		}
		rows = append(rows, map[string]any{"sku": q.SKU, "cantidad": q.Qty, "precio": q.Price, "descuento_pct": q.DiscPct,
			"importe": q.Total, "lista": ref, "fila": row})
		sub += q.Total
	}
	return doctemplate.FillInput{
		Values: map[string]any{"cliente": customer, "fecha": day, "moneda": currency, "subtotal": sub, "total": sub},
		Tables: map[string][]map[string]any{"lineas": rows},
	}
}

// defaultQuoteXLSX is the quote when the department has no template.
func defaultQuoteXLSX(customer, day string, lines []pricelist.Quoted) ([]byte, error) {
	f := excelize.NewFile()
	defer f.Close()
	sh := "Cotización"
	_ = f.SetSheetName("Sheet1", sh)
	_ = f.SetSheetRow(sh, "A1", &[]string{"Cliente", customer, "Fecha", day})
	_ = f.SetSheetRow(sh, "A3", &[]string{"SKU", "Cantidad", "Precio", "Descuento %", "Importe", "Lista y fila"})
	total := 0.0
	for i, q := range lines {
		src := ""
		if q.Cite != nil {
			src = q.Cite.String()
		}
		_ = f.SetSheetRow(sh, fmt.Sprintf("A%d", i+4), &[]any{q.SKU, q.Qty, q.Price, q.DiscPct, q.Total, src})
		total += q.Total
	}
	_ = f.SetSheetRow(sh, fmt.Sprintf("A%d", len(lines)+5), &[]any{"Total (sin IVA)", "", "", "", total})
	var buf bytes.Buffer
	if err := f.Write(&buf); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}

// forecastInput turns the week's report into the values of the template.
func forecastInput(r salesops.Report, quota float64) doctemplate.FillInput {
	var cats, deals, moves []map[string]any
	for _, c := range r.Categories {
		prev := 0.0
		if r.Previous != nil {
			prev = r.Previous.Totals[c]
		}
		cats = append(cats, map[string]any{"categoria": c, "esta_semana": r.Snapshot.Totals[c], "semana_anterior": prev, "cambio": r.Delta[c]})
	}
	for _, d := range r.Snapshot.Deals {
		deals = append(deals, map[string]any{"oportunidad": d.Name, "propietario": d.Owner, "monto": d.Amount, "categoria": d.Category,
			"cierre": d.CloseDate, "siguiente_paso": d.NextStep})
	}
	for _, m := range r.Moves {
		moves = append(moves, map[string]any{"tipo": m.Kind, "oportunidad": m.Deal, "de": m.From, "a": m.To, "monto": m.Delta})
	}
	cov := 0.0
	if r.Coverage != nil {
		cov = *r.Coverage
	}
	return doctemplate.FillInput{
		Values: map[string]any{"fecha": r.Snapshot.At.Format("2006-01-02"), "cuota": quota, "cobertura": cov},
		Tables: map[string][]map[string]any{"categorias": cats, "oportunidades": deals, "cambios": moves},
	}
}
