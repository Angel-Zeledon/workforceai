package recon

import (
	"fmt"
	"strings"

	"aiworkforce/backend/internal/fincents"
	"aiworkforce/backend/internal/officedoc"
)

// Column keys of the pair sheets. A Layout chooses which appear, in which order and with which header: this is the hook
// for «Mi plantilla» (the customer's own column names and order, mapped later); the default layout is ours.
const (
	ColLayer   = "layer"
	ColID      = "id"
	ColASource = "a_source"
	ColADate   = "a_date"
	ColARef    = "a_ref"
	ColAText   = "a_text"
	ColAAmount = "a_amount"
	ColBSource = "b_source"
	ColBDate   = "b_date"
	ColBRef    = "b_ref"
	ColBText   = "b_text"
	ColBAmount = "b_amount"
	ColDiff    = "diff"
	ColDays    = "days"
	ColReason  = "reason"
	ColBy      = "by"
	ColConfirm = "confirm"
)

// Layout of the pair sheets.
type Layout struct {
	Columns []string          // keys, in order
	Headers map[string]string // key -> header text (missing = default)
}

// DefaultLayout is the layout used when no customer template is mapped.
func DefaultLayout(opt Options) Layout {
	opt.defaults()
	return Layout{Columns: []string{ColID, ColLayer, ColASource, ColADate, ColARef, ColAText, ColAAmount, ColBSource, ColBDate, ColBRef, ColBText, ColBAmount, ColDiff, ColDays, ColReason, ColBy}}
}

func (l Layout) header(key string, opt Options) string {
	if h, ok := l.Headers[key]; ok && h != "" {
		return h
	}
	a, b := opt.LabelA, opt.LabelB
	switch key {
	case ColID:
		return "Pareja"
	case ColLayer:
		return "Capa"
	case ColASource:
		return a + ": origen"
	case ColADate:
		return a + ": fecha"
	case ColARef:
		return a + ": referencia"
	case ColAText:
		return a + ": descripción"
	case ColAAmount:
		return a + ": importe"
	case ColBSource:
		return b + ": origen"
	case ColBDate:
		return b + ": fecha"
	case ColBRef:
		return b + ": referencia"
	case ColBText:
		return b + ": descripción"
	case ColBAmount:
		return b + ": importe"
	case ColDiff:
		return "Diferencia"
	case ColDays:
		return "Días de diferencia"
	case ColReason:
		return "Motivo"
	case ColBy:
		return "Confirmó"
	case ColConfirm:
		return "¿Confirmar? (Sí/No)"
	}
	return key
}

func (r *Result) side(ids []string, which string) (src, date, ref, text string, amount int64) {
	var srcs, dates, refs, texts []string
	for _, id := range ids {
		it, _ := r.Item(which, id)
		srcs, dates, refs, texts = append(srcs, it.Source), append(dates, it.Date), append(refs, it.Ref), append(texts, it.Text)
		amount += it.Amount
	}
	j := func(x []string) string {
		var out []string
		for _, s := range x {
			if s != "" {
				out = append(out, s)
			}
		}
		return strings.Join(out, "; ")
	}
	return j(srcs), j(dates), j(refs), j(texts), amount
}

func (r *Result) pairRow(p Pair, l Layout) []any {
	as, ad, ar, at, aa := r.side(p.A, "A")
	bs, bd, br, bt, ba := r.side(p.B, "B")
	vals := map[string]any{
		ColID: p.ID, ColLayer: layerName(p.Layer), ColASource: as, ColADate: ad, ColARef: ar, ColAText: at, ColAAmount: fincents.Float(aa),
		ColBSource: bs, ColBDate: bd, ColBRef: br, ColBText: bt, ColBAmount: fincents.Float(ba),
		ColDiff: fincents.Float(p.Diff), ColDays: float64(p.DateDiff), ColReason: p.Reason, ColBy: p.ConfirmBy, ColConfirm: "",
	}
	row := make([]any, len(l.Columns))
	for i, k := range l.Columns {
		row[i] = vals[k]
	}
	return row
}

func layerName(l string) string {
	switch l {
	case LayerExact:
		return "Exacta"
	case LayerRules:
		return "Por reglas"
	case LayerSuggested:
		return "Sugerida (falta confirmar)"
	case LayerConfirmed:
		return "Confirmada por una persona"
	case LayerRejected:
		return "Rechazada"
	}
	return l
}

func (l Layout) columns(opt Options) []officedoc.Column {
	var cols []officedoc.Column
	for _, k := range l.Columns {
		c := officedoc.Column{Header: l.header(k, opt), Type: "text"}
		switch k {
		case ColAAmount, ColBAmount, ColDiff:
			c.Type, c.Format = "number", "#,##0.00"
		case ColDays:
			c.Type = "number"
		}
		cols = append(cols, c)
	}
	return cols
}

// Workbook builds the deliverable: summary (every figure with how it was computed), matched, suggested, and the
// unmatched of each side with their reasons. Items cut by the sheet limits are said in the summary.
func (r *Result) Workbook(l Layout) officedoc.Doc {
	if len(l.Columns) == 0 {
		l = DefaultLayout(r.Opt)
	}
	opt := r.Opt
	t := r.Totals()
	freeze := true
	cap := officedoc.MaxRows - 5
	var matched, sugg [][]any
	for _, p := range r.Matched {
		matched = append(matched, r.pairRow(p, l))
	}
	sl := l
	sl.Columns = append(append([]string{}, l.Columns...), ColConfirm)
	for _, p := range r.Suggested {
		sugg = append(sugg, r.pairRow(p, sl))
	}
	cut := ""
	trim := func(rows [][]any, name string) [][]any {
		if len(rows) > cap {
			cut += fmt.Sprintf(" «%s» muestra las primeras %d filas de %d.", name, cap, len(rows))
			return rows[:cap]
		}
		if rows == nil {
			return [][]any{}
		}
		return rows
	}
	un := func(us []Unmatched) [][]any {
		var rows [][]any
		for _, u := range us {
			rows = append(rows, []any{u.Item.Source, u.Item.Date, u.Item.Ref, u.Item.Text, u.Item.Party, fincents.Float(u.Item.Amount), u.Reason})
		}
		return rows
	}
	unCols := func(label string) []officedoc.Column {
		return []officedoc.Column{{Header: "Origen", Type: "text"}, {Header: "Fecha", Type: "text"}, {Header: "Referencia", Type: "text"}, {Header: "Descripción", Type: "text"}, {Header: "Contraparte", Type: "text"},
			{Header: "Importe", Type: "number", Format: "#,##0.00"}, {Header: "Por qué no hay pareja", Type: "text"}}
	}
	n := func(v int) any { return float64(v) }
	m := func(c int64) any { return fincents.Float(c) }
	sum := [][]any{
		{opt.LabelA + ": movimientos", n(t.CountA), "Cuenta de filas leídas del archivo"},
		{opt.LabelB + ": movimientos", n(t.CountB), "Cuenta de filas leídas del archivo"},
		{opt.LabelA + ": suma", m(t.SumA), "Suma de los importes de todas las filas"},
		{opt.LabelB + ": suma", m(t.SumB), "Suma de los importes de todas las filas"},
		{"Diferencia entre ambos lados", m(t.DifferenceTotal), "Suma " + opt.LabelA + " menos suma " + opt.LabelB},
		{"Conciliados (exactos, reglas y confirmados): " + opt.LabelA, m(t.MatchedA), fmt.Sprintf("%d movimientos en la hoja «Conciliadas»", t.MatchedCountA)},
		{"Conciliados (exactos, reglas y confirmados): " + opt.LabelB, m(t.MatchedB), fmt.Sprintf("%d movimientos en la hoja «Conciliadas»", t.MatchedCountB)},
		{"Sugeridos, falta que una persona confirme: " + opt.LabelA, m(t.SuggestedA), fmt.Sprintf("%d movimientos en la hoja «Sugeridas»", t.SuggestedCountA)},
		{"Sugeridos, falta que una persona confirme: " + opt.LabelB, m(t.SuggestedB), fmt.Sprintf("%d movimientos en la hoja «Sugeridas»", t.SuggestedCountB)},
		{"Sin conciliar: " + opt.LabelA, m(t.UnmatchedA), fmt.Sprintf("%d movimientos en la hoja «Sin conciliar %s»", t.UnmatchedCountA, opt.LabelA)},
		{"Sin conciliar: " + opt.LabelB, m(t.UnmatchedB), fmt.Sprintf("%d movimientos en la hoja «Sin conciliar %s»", t.UnmatchedCountB, opt.LabelB)},
		{"Diferencia pendiente de explicar", m(t.PendingDifference), "Sin conciliar " + opt.LabelA + " menos sin conciliar " + opt.LabelB + " (las parejas conciliadas se compensan entre sí cuando suman lo mismo)"},
	}
	check := "Sí: conciliados + sugeridos + sin conciliar = total, en importe y en cantidad, de los dos lados"
	if !t.Check {
		check = "NO: las partes no suman el total; no uses este archivo y avisa a quien lo mantiene"
	}
	sum = append(sum, []any{"¿Cuadra la suma de las partes con el total?", "", check})
	sum = append(sum, []any{"Reglas usadas", "", fmt.Sprintf("Tolerancia de importe %s; ventana de fechas %d días (reglas) y %d (sugeridas); referencia parecida desde %d %%", fincents.Format(opt.ToleranceCents), opt.DateWindowDays, opt.SuggestWindowDays, int(opt.FuzzyMin*100+0.5))})
	for _, w := range r.Warnings {
		sum = append(sum, []any{"Aviso", "", w})
	}
	if cut != "" {
		sum = append(sum, []any{"Aviso", "", "Hojas recortadas:" + cut})
	}
	sum = append(sum, []any{"Nota", "", "La conciliación la hizo el programa con reglas fijas; ningún importe lo escribió un modelo. Las parejas sugeridas no cuentan como conciliadas hasta que una persona las confirme."})
	return officedoc.Doc{Title: "Conciliación " + opt.LabelA + " contra " + opt.LabelB, Sheets: []officedoc.Sheet{
		{Name: "Resumen", Columns: []officedoc.Column{{Header: "Concepto", Type: "text"}, {Header: "Valor", Type: "number", Format: "#,##0.00"}, {Header: "De dónde sale", Type: "text"}}, Rows: sum, FreezeHeader: &freeze},
		{Name: "Conciliadas", Columns: l.columns(opt), Rows: trim(matched, "Conciliadas"), FreezeHeader: &freeze},
		{Name: "Sugeridas", Columns: sl.columns(opt), Rows: trim(sugg, "Sugeridas"), FreezeHeader: &freeze},
		{Name: "Sin conciliar " + sheetLabel(opt.LabelA), Columns: unCols(opt.LabelA), Rows: trim(un(r.UnmatchedA), "Sin conciliar "+opt.LabelA), FreezeHeader: &freeze},
		{Name: "Sin conciliar " + sheetLabel(opt.LabelB), Columns: unCols(opt.LabelB), Rows: trim(un(r.UnmatchedB), "Sin conciliar "+opt.LabelB), FreezeHeader: &freeze},
	}}
}

func sheetLabel(s string) string {
	s = strings.Map(func(r rune) rune {
		if strings.ContainsRune(`[]:*?/\`, r) {
			return -1
		}
		return r
	}, s)
	if len(s) > 12 {
		s = s[:12]
	}
	return s
}
