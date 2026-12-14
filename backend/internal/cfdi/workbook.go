package cfdi

import (
	"fmt"
	"strings"

	"aiworkforce/backend/internal/fincents"
	"aiworkforce/backend/internal/officedoc"
)

// Sheet names (Spanish: what the finance team sees).
const (
	SheetRegister = "Registro de facturas"
	SheetPayments = "Complementos de pago"
	SheetReview   = "Para revisar"
	SheetSummary  = "Resumen"
)

func f(c int64) any { return fincents.Float(c) }

func ivaColumns(inv Invoice) (iva16, iva8, iva0, exento, otros, ret int64) {
	for _, t := range inv.Taxes {
		if t.Retencion {
			ret += t.Importe
			continue
		}
		if t.Impuesto == "002" || t.Impuesto == "IVA" {
			switch {
			case t.TipoFactor == "Exento":
				exento += t.Base
			case strings.HasPrefix(t.Tasa, "0.16"):
				iva16 += t.Importe
			case strings.HasPrefix(t.Tasa, "0.08"):
				iva8 += t.Importe
			case t.Tasa != "" && isZero(t.Tasa):
				iva0 += t.Base
			default:
				otros += t.Importe
			}
			continue
		}
		otros += t.Importe // IEPS, and the Spanish IVA (21/10/4 %), which do not fit the Mexican columns
	}
	return
}

func isZero(s string) bool {
	for _, c := range s {
		if c != '0' && c != '.' {
			return false
		}
	}
	return true
}

// Workbook builds the register as an Excel document: the register (one row per invoice), the payment complements, what to
// review, and a summary whose every figure is a sum computed here from the register rows (and says so).
func (r *Register) Workbook() officedoc.Doc {
	text := func(h string) officedoc.Column { return officedoc.Column{Header: h, Type: "text"} }
	num := func(h string) officedoc.Column {
		return officedoc.Column{Header: h, Type: "number", Format: "#,##0.00"}
	}
	cols := []officedoc.Column{
		{Header: "N.º", Type: "number"}, text("Archivo"), text("Estado"), text("Tipo"), text("Dirección"), text("Serie"), text("Folio"), text("Folio fiscal (UUID)"),
		text("Fecha"), text("RFC emisor"), text("Emisor"), text("RFC receptor"), text("Receptor"), text("Régimen receptor"), text("C.P. receptor"),
		text("Uso CFDI"), text("Forma de pago"), text("Método de pago"), text("Moneda"), text("Tipo de cambio"),
		num("Subtotal"), num("Descuento"), num("IVA 16 %"), num("IVA 8 %"), num("Otros traslados"), num("Retenciones"), num("Total"), num("Total en moneda base"),
		text("Estatus SAT"), text("Banderas"),
	}
	var rows [][]any
	var review [][]any
	var pays [][]any
	shown := r.Rows
	truncated := false
	if len(shown) > officedoc.MaxRows-5 {
		shown, truncated = shown[:officedoc.MaxRows-5], true
	}
	known := map[string]bool{}
	for _, row := range r.Rows {
		if row.UUID != "" {
			known[row.UUID] = true
		}
	}
	for _, row := range shown {
		iva16, iva8, _, _, otros, ret := ivaColumns(row.Invoice)
		estado := "Incluida"
		if row.Duplicate {
			estado = "Duplicada (no suma)"
		}
		if len(row.Flags) > 0 && !row.Duplicate && hasLevel(row.Flags, "revisar") {
			estado = "Para revisar"
		}
		var base any = ""
		if b, ok := row.TotalBase(); ok {
			base = f(b)
		}
		var names []string
		for _, fl := range row.Flags {
			names = append(names, flagTitle(fl.Code))
			review = append(review, []any{float64(row.N), row.Source, row.UUID, fl.Level, flagTitle(fl.Code), fl.Message})
		}
		rows = append(rows, []any{float64(row.N), row.Source, estado, tipoName(row.Tipo), row.Direction, row.Serie, row.Folio, row.UUID,
			row.Fecha, row.EmisorRFC, row.EmisorNombre, row.ReceptorRFC, row.ReceptorNombre, row.ReceptorRegimen, row.ReceptorCP,
			row.UsoCFDI, row.FormaPago, row.MetodoPago, row.Moneda, row.TipoCambio,
			f(row.Subtotal), f(row.Descuento), f(iva16), f(iva8), f(otros), f(ret), f(row.Total), base, row.Estatus, strings.Join(names, "; ")})
		for _, p := range row.Pagos {
			for _, d := range p.Related {
				found := "No está en los archivos"
				if known[d.UUID] {
					found = "Sí"
				}
				pays = append(pays, []any{float64(row.N), row.Source, row.UUID, p.Fecha, p.FormaPago, p.Moneda, f(p.Monto), d.UUID, d.Parcialidad, f(d.Pagado), f(d.SaldoInsoluto), found})
			}
		}
	}
	for _, s := range r.Skipped {
		review = append(review, []any{"", s.Source, "", "revisar", "Archivo no leído", s.Reason})
	}
	if rows == nil {
		rows = [][]any{}
	}
	if review == nil {
		review = [][]any{}
	}
	if pays == nil {
		pays = [][]any{}
	}
	var sum [][]any
	sum = append(sum, []any{"Facturas leídas", float64(len(r.Rows)), "Cuenta de filas del registro"})
	dup := 0
	for _, row := range r.Rows {
		if row.Duplicate {
			dup++
		}
	}
	sum = append(sum, []any{"Duplicadas (no suman)", float64(dup), "Mismo folio fiscal dentro de los archivos o ya registrado"})
	sum = append(sum, []any{"Archivos que no se pudieron leer", float64(len(r.Skipped)), "Detalle en «" + SheetReview + "»"})
	for _, t := range r.Totals() {
		src := fmt.Sprintf("Suma de %d facturas del registro (columnas Subtotal-Descuento, IVA, Retenciones, Total); las notas de crédito restan", t.Facturas)
		sum = append(sum, []any{"Moneda " + t.Moneda + ": subtotal neto", f(t.Subtotal), src})
		sum = append(sum, []any{"Moneda " + t.Moneda + ": traslados", f(t.Traslado), src})
		sum = append(sum, []any{"Moneda " + t.Moneda + ": retenciones", f(t.Retenido), src})
		sum = append(sum, []any{"Moneda " + t.Moneda + ": total", f(t.Total), src})
	}
	counts := r.FlagCounts()
	for _, code := range flagOrder {
		if n := counts[code]; n > 0 {
			sum = append(sum, []any{"Banderas: " + flagTitle(code), float64(n), "Filas con esta bandera"})
		}
	}
	for _, n := range r.Notes {
		sum = append(sum, []any{"Nota", "", n})
	}
	if truncated {
		sum = append(sum, []any{"Nota", "", fmt.Sprintf("El Excel muestra las primeras %d facturas; el resto no cabe en una hoja.", len(shown))})
	}
	sum = append(sum, []any{"Nota", "", "Las cifras salen de los XML y se suman en código; ningún importe lo escribió un modelo. Esta lista es ayuda: revisa con tu asesor antes de presentar o deducir."})
	freeze := true
	return officedoc.Doc{Title: "Registro de facturas (CFDI y Facturae)", Sheets: []officedoc.Sheet{
		{Name: SheetRegister, Columns: cols, Rows: rows, FreezeHeader: &freeze},
		{Name: SheetPayments, Columns: []officedoc.Column{{Header: "N.º", Type: "number"}, text("Archivo"), text("UUID del complemento"), text("Fecha de pago"), text("Forma de pago"), text("Moneda"), num("Monto"),
			text("UUID de la factura pagada"), text("Parcialidad"), num("Importe pagado"), num("Saldo insoluto"), text("¿Está la factura en el registro?")}, Rows: pays, FreezeHeader: &freeze},
		{Name: SheetReview, Columns: []officedoc.Column{{Header: "N.º", Type: "number"}, text("Archivo"), text("UUID"), text("Nivel"), text("Qué pasa"), text("Detalle")}, Rows: review, FreezeHeader: &freeze},
		{Name: SheetSummary, Columns: []officedoc.Column{text("Concepto"), {Header: "Valor", Type: "number", Format: "#,##0.00"}, text("De dónde sale")}, Rows: sum, FreezeHeader: &freeze},
	}}
}

func hasLevel(fl []Flag, level string) bool {
	for _, f := range fl {
		if f.Level == level {
			return true
		}
	}
	return false
}

func tipoName(t string) string {
	switch t {
	case "I":
		return "Ingreso"
	case "E":
		return "Egreso (nota de crédito)"
	case "P":
		return "Pago"
	case "N":
		return "Nómina"
	case "T":
		return "Traslado"
	case "O":
		return "Factura"
	case "R":
		return "Rectificativa"
	}
	return t
}

var flagOrder = []string{FlagDuplicado, FlagDuplicadoDistinto, FlagPosibleDuplicado, FlagPPDSinComplemento, FlagPagoDeMas, FlagReceptor, FlagReceptorNombre, FlagReceptorRegimen, FlagReceptorCP,
	FlagMonedaSinTC, FlagMonedaExtranjera, FlagTCInutil, FlagCancelado, FlagSinVerificar, FlagSinTimbre, FlagVersion, FlagTotal}

func flagTitle(code string) string {
	switch code {
	case FlagDuplicado:
		return "Folio fiscal repetido"
	case FlagDuplicadoDistinto:
		return "Folio fiscal repetido con otros datos"
	case FlagPosibleDuplicado:
		return "Posible duplicado"
	case FlagPPDSinComplemento:
		return "PPD sin complemento de pago"
	case FlagPagoDeMas:
		return "Complementos suman más que la factura"
	case FlagReceptor:
		return "Receptor distinto de la empresa"
	case FlagReceptorNombre:
		return "Nombre del receptor distinto"
	case FlagReceptorRegimen:
		return "Régimen del receptor distinto"
	case FlagReceptorCP:
		return "C.P. del receptor distinto"
	case FlagMonedaSinTC:
		return "Moneda sin tipo de cambio"
	case FlagMonedaExtranjera:
		return "Moneda extranjera"
	case FlagTCInutil:
		return "Tipo de cambio inesperado"
	case FlagCancelado:
		return "Cancelado"
	case FlagSinVerificar:
		return "Cancelación sin verificar"
	case FlagSinTimbre:
		return "Sin timbre fiscal"
	case FlagVersion:
		return "Versión no vigente"
	case FlagTotal:
		return "El total no cuadra"
	}
	return code
}
