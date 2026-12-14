package cfdi

import (
	"fmt"
	"strings"
	"unicode"

	"aiworkforce/backend/internal/fincents"
)

// Flag codes (stable: the UI and tests use them).
const (
	FlagDuplicado         = "uuid_duplicado"
	FlagDuplicadoDistinto = "uuid_duplicado_distinto"
	FlagPosibleDuplicado  = "posible_duplicado"
	FlagPPDSinComplemento = "ppd_sin_complemento"
	FlagReceptor          = "receptor_distinto"
	FlagReceptorNombre    = "receptor_nombre"
	FlagReceptorRegimen   = "receptor_regimen"
	FlagReceptorCP        = "receptor_cp"
	FlagMonedaSinTC       = "moneda_sin_tipo_cambio"
	FlagMonedaExtranjera  = "moneda_extranjera"
	FlagTCInutil          = "tipo_cambio_sobra"
	FlagSinVerificar      = "cancelacion_sin_verificar"
	FlagCancelado         = "cancelado"
	FlagSinTimbre         = "sin_timbre"
	FlagVersion           = "version_no_vigente"
	FlagTotal             = "total_no_cuadra"
	FlagPagoDeMas         = "complemento_excede_saldo"
)

func (inv *Invoice) flag(code, level, msg string) {
	for _, f := range inv.Flags {
		if f.Code == code {
			return
		}
	}
	inv.Flags = append(inv.Flags, Flag{Code: code, Level: level, Message: msg})
}

// HasFlag reports whether the invoice carries the flag.
func (inv Invoice) HasFlag(code string) bool {
	for _, f := range inv.Flags {
		if f.Code == code {
			return true
		}
	}
	return false
}

// Base is the currency of the books for the invoice's country.
func (inv Invoice) Base() string {
	if inv.Country == "ES" {
		return "EUR"
	}
	return "MXN"
}

// Efecto is the sign an invoice has in a total: +1 income/expense invoices and payroll, -1 credit notes (egreso),
// 0 for payment complements and transfers, which move no amount of their own.
func (inv Invoice) Efecto() int64 {
	switch inv.Tipo {
	case "I", "N", "O", "R":
		return 1
	case "E":
		return -1
	}
	return 0
}

// TotalBase is the total in the books' currency: the total itself, or the total times the exchange rate written in
// the invoice. ok is false for a foreign currency without rate.
func (inv Invoice) TotalBase() (int64, bool) {
	if inv.Moneda == "" || inv.Moneda == inv.Base() || inv.Moneda == "XXX" {
		return inv.Total, true
	}
	if inv.TipoCambioMicro <= 0 {
		return 0, false
	}
	return fincents.Mul(inv.Total, inv.TipoCambioMicro), true
}

// finish adds the flags that depend on this invoice alone.
func finish(inv *Invoice) {
	if inv.Country == "MX" {
		switch {
		case inv.UUID == "":
			inv.flag(FlagSinTimbre, "revisar", "El archivo no trae timbre fiscal (UUID): no es una factura válida para registrar. Pide al proveedor el XML timbrado.")
		}
		if inv.Version != "" && inv.Version != "4.0" {
			inv.flag(FlagVersion, "revisar", fmt.Sprintf("Es un CFDI versión %s; la 4.0 es la única válida desde el 1 de abril de 2023 (según el informe de finanzas). Revisa con tu asesor.", inv.Version))
		}
	}
	// currency and exchange rate
	if m := inv.Moneda; m != "" && m != "XXX" {
		switch {
		case m != inv.Base() && inv.TipoCambioMicro <= 0:
			inv.flag(FlagMonedaSinTC, "revisar", fmt.Sprintf("La moneda es %s y no trae tipo de cambio: no se puede pasar a %s. Pídelo al proveedor o captúralo con su fuente.", m, inv.Base()))
		case m != inv.Base():
			inv.flag(FlagMonedaExtranjera, "aviso", fmt.Sprintf("Moneda %s: el total en %s usa el tipo de cambio escrito en el propio comprobante (%s).", m, inv.Base(), inv.TipoCambio))
		case inv.TipoCambioMicro > 0 && inv.TipoCambioMicro != 1_000_000:
			inv.flag(FlagTCInutil, "aviso", fmt.Sprintf("La moneda es %s pero trae tipo de cambio %s: revisa que sea correcto.", m, inv.TipoCambio))
		}
	}
	// the total must be explained by its parts (tolerance: one cent per tax line, rounding of each line)
	if inv.Tipo != "P" && inv.Tipo != "T" && inv.Tipo != "N" && inv.Total != 0 {
		want := inv.Subtotal - inv.Descuento + inv.Traslados - inv.Retenciones
		tol := int64(1 + len(inv.Taxes))
		if fincents.Abs(want-inv.Total) > tol {
			inv.flag(FlagTotal, "revisar", fmt.Sprintf("El total (%s) no coincide con subtotal - descuento + traslados - retenciones (%s).", fincents.Format(inv.Total), fincents.Format(want)))
		}
	}
	// the cancellation status needs the SAT: until a connector exists it stays unknown
	if inv.Country == "MX" && inv.UUID != "" {
		inv.flag(FlagSinVerificar, "aviso", "Sin verificar si está cancelado: no hay conexión con el SAT. Consulta el estatus antes de pagar o deducir.")
	}
}

// Company is who the register is made for (the department's company).
type Company struct {
	RFC     string
	Nombre  string
	Regimen string // optional
	CP      string // optional
}

// legal-form suffixes that CFDI 4.0 names must not carry
var legalSuffix = []string{"S DE R L DE C V", "S DE R L", "S A P I DE C V", "S A B DE C V", "S A S", "S L U", "S L", "S C", "A C", "SA DE CV", "S A DE C V", "SAPI DE CV", "S DE RL DE CV", "S DE RL", "SAS DE CV", "SAB DE CV", "SA", "SL", "SLU", "SAS", "SC", "AC", "SRL", "SAU"}

// NormName folds a company name for comparison: no accents, upper case, no punctuation, no legal-form suffix.
func NormName(s string) string {
	var b strings.Builder
	for _, r := range strings.ToUpper(s) {
		switch r {
		case 'Á', 'À', 'Ä', 'Â':
			r = 'A'
		case 'É', 'È', 'Ë', 'Ê':
			r = 'E'
		case 'Í', 'Ì', 'Ï', 'Î':
			r = 'I'
		case 'Ó', 'Ò', 'Ö', 'Ô':
			r = 'O'
		case 'Ú', 'Ù', 'Ü', 'Û':
			r = 'U'
		case 'Ñ':
			r = 'N'
		}
		if unicode.IsLetter(r) || unicode.IsDigit(r) {
			b.WriteRune(r)
		} else {
			b.WriteByte(' ')
		}
	}
	t := strings.Join(strings.Fields(b.String()), " ")
	for changed := true; changed; {
		changed = false
		for _, suf := range legalSuffix {
			if strings.HasSuffix(t, " "+suf) {
				t = strings.TrimSuffix(t, " "+suf)
				changed = true
			}
		}
	}
	return t
}
