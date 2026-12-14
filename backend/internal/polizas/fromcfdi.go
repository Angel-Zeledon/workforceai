package polizas

import (
	"fmt"
	"strings"

	"aiworkforce/backend/internal/cfdi"
	"aiworkforce/backend/internal/fincents"
)

// Accounts maps the concepts of an invoice to the company's chart of accounts. Nothing is guessed: a concept without
// account stops the entries that need it, with the name of the missing account.
type Accounts struct {
	Expense        string // gasto / compra (recibidas)
	VATCredit      string // IVA acreditable (recibidas)
	Payable        string // proveedores
	Revenue        string // ventas (emitidas)
	VATDebit       string // IVA trasladado (emitidas)
	Receivable     string // clientes
	WithholdingISR string // ISR retenido
	WithholdingVAT string // IVA retenido
}

// FromRegister builds provisional entries (diario) from the invoices of a CFDI register: for a received invoice debit expense
// and creditable VAT, credit the payable (total) and the withholdings; for an issued one the opposite side. Credit notes
// reverse it. Duplicates, invoices flagged without stamp or cancelled, payment complements, payroll and transfers are
// left out and listed in skipped with the reason. Foreign currency uses the invoice's own exchange rate; the payable
// absorbs the rounding so every entry balances to the cent.
func FromRegister(reg *cfdi.Register, acc Accounts) (entries []Entry, skipped []string, err error) {
	var missing []string
	need := func(name, v string) {
		if strings.TrimSpace(v) == "" {
			for _, m := range missing {
				if m == name {
					return
				}
			}
			missing = append(missing, name)
		}
	}
	for _, row := range reg.Rows {
		label := fmt.Sprintf("%s (fila %d)", row.Source, row.N)
		switch {
		case row.Duplicate:
			skipped = append(skipped, label+": duplicada.")
			continue
		case row.HasFlag(cfdi.FlagSinTimbre), row.HasFlag(cfdi.FlagCancelado):
			skipped = append(skipped, label+": sin timbre o cancelada.")
			continue
		case row.HasFlag(cfdi.FlagMonedaSinTC):
			skipped = append(skipped, label+": moneda extranjera sin tipo de cambio.")
			continue
		case row.Tipo != "I" && row.Tipo != "E" && row.Tipo != "O" && row.Tipo != "R":
			skipped = append(skipped, label+": no genera póliza de este tipo (pago, nómina o traslado).")
			continue
		case row.Direction == "ajena":
			skipped = append(skipped, label+": no es de esta empresa.")
			continue
		case row.Direction == "":
			skipped = append(skipped, label+": no se sabe si es emitida o recibida (falta el RFC de la empresa).")
			continue
		}
		rate := int64(1_000_000)
		if row.Moneda != row.Base() && row.Moneda != "XXX" {
			rate = row.TipoCambioMicro
		}
		conv := func(c int64) int64 {
			if rate == 1_000_000 {
				return c
			}
			return fincents.Mul(c, rate)
		}
		var vat, isrRet, vatRet, other int64
		for _, t := range row.Taxes {
			isVAT := t.Impuesto == "002" || (row.Country == "ES" && t.Impuesto == "01")
			switch {
			case t.Retencion && (t.Impuesto == "002"):
				vatRet += conv(t.Importe)
			case t.Retencion:
				isrRet += conv(t.Importe)
			case isVAT:
				vat += conv(t.Importe)
			default:
				other += conv(t.Importe) // IEPS and others are not creditable here: part of the cost
			}
		}
		net := conv(row.Subtotal - row.Descuento)
		recibida := row.Direction == "recibida"
		var lines []Line
		ref := strings.TrimSpace(row.Serie + row.Folio)
		concept := fmt.Sprintf("Factura %s %s", ref, row.EmisorNombre)
		if !recibida {
			concept = fmt.Sprintf("Factura %s %s", ref, row.ReceptorNombre)
		}
		ln := func(account string, debit, credit int64) {
			if debit == 0 && credit == 0 {
				return
			}
			lines = append(lines, Line{Account: account, Reference: ref, UUID: row.UUID, Debit: debit, Credit: credit, Concept: concept})
		}
		sign := int64(1)
		if row.Tipo == "E" {
			sign = -1 // credit note: the same entry on the opposite sides
		}
		d := func(c int64) (int64, int64) { // debit, credit for an amount that is normally a debit
			if sign > 0 {
				return c, 0
			}
			return 0, c
		}
		cr := func(c int64) (int64, int64) { // for an amount that is normally a credit
			if sign > 0 {
				return 0, c
			}
			return c, 0
		}
		if recibida {
			need("Gasto o compra", acc.Expense)
			need("Proveedores", acc.Payable)
			if vat != 0 {
				need("IVA acreditable", acc.VATCredit)
			}
			if isrRet != 0 {
				need("ISR retenido", acc.WithholdingISR)
			}
			if vatRet != 0 {
				need("IVA retenido", acc.WithholdingVAT)
			}
			expense := net + other
			debits := expense + vat
			payable := debits - isrRet - vatRet
			if row.Moneda != row.Base() && row.Moneda != "XXX" {
				if b, ok := row.TotalBase(); ok && fincents.Abs(b-payable) > 2 {
					skipped = append(skipped, fmt.Sprintf("%s: el total convertido (%s) difiere de la suma de sus partes (%s) más de 2 centavos; se usó la suma de las partes.", label, fincents.Format(b), fincents.Format(payable)))
				}
			}
			a, b := d(expense)
			ln(acc.Expense, a, b)
			a, b = d(vat)
			ln(acc.VATCredit, a, b)
			a, b = cr(isrRet)
			ln(acc.WithholdingISR, a, b)
			a, b = cr(vatRet)
			ln(acc.WithholdingVAT, a, b)
			a, b = cr(payable)
			ln(acc.Payable, a, b)
		} else {
			need("Ventas", acc.Revenue)
			need("Clientes", acc.Receivable)
			if vat != 0 {
				need("IVA trasladado", acc.VATDebit)
			}
			if isrRet != 0 {
				need("ISR retenido", acc.WithholdingISR)
			}
			if vatRet != 0 {
				need("IVA retenido", acc.WithholdingVAT)
			}
			revenue := net + other
			credits := revenue + vat
			receivable := credits - isrRet - vatRet
			a, b := cr(revenue)
			ln(acc.Revenue, a, b)
			a, b = cr(vat)
			ln(acc.VATDebit, a, b)
			a, b = d(isrRet)
			ln(acc.WithholdingISR, a, b)
			a, b = d(vatRet)
			ln(acc.WithholdingVAT, a, b)
			a, b = d(receivable)
			ln(acc.Receivable, a, b)
		}
		date := row.Fecha
		if len(date) != 10 {
			skipped = append(skipped, label+": fecha ilegible.")
			continue
		}
		entries = append(entries, Entry{Date: date, Kind: KindDiario, Concept: concept, Currency: row.Base(), Lines: lines, Source: label})
	}
	if len(missing) > 0 {
		return nil, skipped, fmt.Errorf("faltan cuentas contables en la configuración: %s", strings.Join(missing, ", "))
	}
	return entries, skipped, nil
}
