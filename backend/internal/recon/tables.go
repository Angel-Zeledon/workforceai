package recon

import "aiworkforce/backend/internal/fincents"

// Rebuild restores the lookups of a Result that was stored as JSON and read back (the review screen keeps a run between
// the visits of the person who confirms its suggestions).
func (r *Result) Rebuild() {
	r.byA, r.byB = map[string]*Item{}, map[string]*Item{}
	for i := range r.A {
		r.byA[r.A[i].ID] = &r.A[i]
	}
	for i := range r.B {
		r.byB[r.B[i].ID] = &r.B[i]
	}
}

// Field names of Tables: the vocabulary a department maps its own Excel template to («Mi plantilla»). A column of the
// template that is not one of these is simply left as the template has it.
//
//	tables "conciliados" and "sugeridos": pareja, capa, a_origen, a_fecha, a_referencia, a_descripcion, a_importe,
//	    b_origen, b_fecha, b_referencia, b_descripcion, b_importe, diferencia, dias, motivo, confirmada_por
//	tables "a_sin_conciliar" and "b_sin_conciliar": origen, fecha, referencia, descripcion, importe, codigo, motivo
//	values: etiqueta_a, etiqueta_b, total_a, total_b, diferencia_total, pendiente_de_explicar, conciliados,
//	    sugeridos, a_sin_conciliar, b_sin_conciliar
//
// (A is the bank or the counterparty statement, B the books.) Amounts are numbers computed in integer cents.
func (r *Result) Tables() (values map[string]any, tables map[string][]map[string]any) {
	t := r.Totals()
	values = map[string]any{
		"etiqueta_a": r.Opt.LabelA, "etiqueta_b": r.Opt.LabelB, "total_a": fincents.Float(t.SumA), "total_b": fincents.Float(t.SumB),
		"diferencia_total": fincents.Float(t.DifferenceTotal), "pendiente_de_explicar": fincents.Float(t.PendingDifference),
		"conciliados": float64(len(r.Matched)), "sugeridos": float64(len(r.Suggested)),
		"a_sin_conciliar": float64(t.UnmatchedCountA), "b_sin_conciliar": float64(t.UnmatchedCountB),
	}
	pairRows := func(ps []Pair) []map[string]any {
		out := make([]map[string]any, 0, len(ps))
		for _, p := range ps {
			as, ad, ar, at, aa := r.side(p.A, "A")
			bs, bd, br, bt, ba := r.side(p.B, "B")
			out = append(out, map[string]any{"pareja": p.ID, "capa": layerName(p.Layer), "a_origen": as, "a_fecha": ad, "a_referencia": ar, "a_descripcion": at,
				"a_importe": fincents.Float(aa), "b_origen": bs, "b_fecha": bd, "b_referencia": br, "b_descripcion": bt, "b_importe": fincents.Float(ba),
				"diferencia": fincents.Float(p.Diff), "dias": float64(p.DateDiff), "motivo": p.Reason, "confirmada_por": p.ConfirmBy})
		}
		return out
	}
	rest := func(us []Unmatched) []map[string]any {
		out := make([]map[string]any, 0, len(us))
		for _, u := range us {
			out = append(out, map[string]any{"origen": u.Item.Source, "fecha": u.Item.Date, "referencia": u.Item.Ref, "descripcion": u.Item.Text,
				"importe": fincents.Float(u.Item.Amount), "codigo": u.Code, "motivo": u.Reason})
		}
		return out
	}
	tables = map[string][]map[string]any{"conciliados": pairRows(r.Matched), "sugeridos": pairRows(r.Suggested), "a_sin_conciliar": rest(r.UnmatchedA), "b_sin_conciliar": rest(r.UnmatchedB)}
	return values, tables
}
