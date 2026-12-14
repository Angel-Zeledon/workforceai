package cfdi

import (
	"errors"
	"fmt"
	"strings"

	"aiworkforce/backend/internal/fincents"
	"aiworkforce/backend/internal/safexml"
)

// ErrFacturae is returned by Parse when the file is a Facturae invoice: use ParseAny.
var ErrFacturae = errFacturae

// ParseAny reads a CFDI (one invoice) or a Facturae 3.2.x file (one or more invoices). The Facturae layout used here is
// the public AEB/Ministerio structure (FileHeader, Parties, Invoices); it has NOT been verified against the official XSD
// in this round: a Facturae with a different version still loads whatever fields it has and says so in Notes.
func ParseAny(source string, data []byte) ([]Invoice, error) {
	inv, err := Parse(source, data)
	if err == nil {
		return []Invoice{inv}, nil
	}
	if errors.Is(err, errFacturae) {
		return ParseFacturae(source, data)
	}
	return nil, err
}

// ParseFacturae reads a Facturae file into the same register as CFDI. There is no folio fiscal: duplicates are detected by
// seller NIF + series + number.
func ParseFacturae(source string, data []byte) ([]Invoice, error) {
	var out []Invoice
	var version string
	var seller, buyer party
	var cur *Invoice
	var tax *Tax
	var inWithheld bool
	rootSeen := false
	err := safexml.Walk(data, safexml.DefaultLimits, func(e safexml.Event) error {
		switch e.Kind {
		case safexml.Start:
			if !rootSeen {
				rootSeen = true
				if !strings.HasPrefix(e.Name, "Facturae") {
					return ErrNotInvoice
				}
			}
			switch e.Name {
			case "SellerParty":
				seller = party{}
			case "BuyerParty":
				buyer = party{}
			case "Invoice":
				if e.Parent() == "Invoices" {
					cur = &Invoice{Country: "ES", Source: source, Version: version, Moneda: "EUR", Tipo: "O"}
					cur.EmisorRFC, cur.EmisorNombre = seller.nif, seller.name
					cur.ReceptorRFC, cur.ReceptorNombre, cur.ReceptorCP = buyer.nif, buyer.name, buyer.cp
				}
			case "TaxesWithheld":
				inWithheld = true
			case "TaxesOutputs":
				inWithheld = false
			case "Tax":
				if cur != nil && !e.In("Items") {
					tax = &Tax{Retencion: inWithheld, TipoFactor: "Tasa"}
				}
			case "InvoiceLine":
				if cur != nil {
					cur.ConceptosTotal++
					if len(cur.Conceptos) < MaxConceptos {
						cur.Conceptos = append(cur.Conceptos, Concepto{})
					}
				}
			}
		case safexml.End:
			switch e.Name {
			case "Tax":
				if cur != nil && tax != nil {
					cur.Taxes = append(cur.Taxes, *tax)
					if tax.Retencion {
						cur.Retenciones += tax.Importe
					} else {
						cur.Traslados += tax.Importe
					}
					tax = nil
				}
			case "TaxesWithheld":
				inWithheld = false
			case "Invoice":
				if cur != nil && e.Parent() == "Invoices" {
					cur.Key = "ES|" + cur.EmisorRFC + "|" + cur.Serie + "|" + cur.Folio
					finish(cur)
					out = append(out, *cur)
					cur = nil
				}
			}
		case safexml.Text:
			n := e.Path[len(e.Path)-1]
			p := e.Path
			has := func(names ...string) bool { return pathHas(p, names...) }
			switch {
			case n == "SchemaVersion":
				version = e.Text
			case has("SellerParty", "TaxIdentification", "TaxIdentificationNumber"):
				seller.nif = strings.ToUpper(e.Text)
			case has("BuyerParty", "TaxIdentification", "TaxIdentificationNumber"):
				buyer.nif = strings.ToUpper(e.Text)
			case has("SellerParty", "LegalEntity", "CorporateName"), has("SellerParty", "Individual", "Name"):
				seller.name = joinName(seller.name, e.Text)
			case has("BuyerParty", "LegalEntity", "CorporateName"), has("BuyerParty", "Individual", "Name"):
				buyer.name = joinName(buyer.name, e.Text)
			case has("BuyerParty", "Individual", "FirstSurname"), has("BuyerParty", "Individual", "SecondSurname"):
				buyer.name = joinName(buyer.name, e.Text)
			case has("SellerParty", "Individual", "FirstSurname"), has("SellerParty", "Individual", "SecondSurname"):
				seller.name = joinName(seller.name, e.Text)
			case has("BuyerParty", "PostCode"):
				buyer.cp = e.Text
			case cur == nil:
			case n == "InvoiceNumber" && has("InvoiceHeader", "InvoiceNumber"):
				cur.Folio = e.Text
			case n == "InvoiceSeriesCode":
				cur.Serie = e.Text
			case n == "InvoiceClass":
				if e.Text == "OR" || e.Text == "CR" {
					cur.Tipo = "R"
				}
			case n == "IssueDate" && has("InvoiceIssueData", "IssueDate"):
				cur.Fecha = e.Text
			case n == "InvoiceCurrencyCode":
				cur.Moneda = strings.ToUpper(e.Text)
			case n == "ExchangeRate":
				cur.TipoCambio = e.Text
				if m, ok := fincents.ParseMicro(e.Text); ok {
					cur.TipoCambioMicro = m
				}
			case tax != nil && n == "TaxTypeCode":
				tax.Impuesto = e.Text
			case tax != nil && n == "TaxRate":
				tax.Tasa = e.Text
			case tax != nil && has("TaxableBase", "TotalAmount"):
				tax.Base, _ = fincents.ParseXML(e.Text)
			case tax != nil && has("TaxAmount", "TotalAmount"):
				tax.Importe, _ = fincents.ParseXML(e.Text)
			case has("InvoiceTotals", "TotalGrossAmountBeforeTaxes"):
				cur.Subtotal, _ = fincents.ParseXML(e.Text)
			case has("InvoiceTotals", "InvoiceTotal"):
				cur.Total, _ = fincents.ParseXML(e.Text)
			case n == "InstallmentDueDate" && cur.Vencimiento == "":
				cur.Vencimiento = e.Text
			case n == "PaymentMeans" && cur.FormaPago == "":
				cur.FormaPago = e.Text
			case has("InvoiceLine", "ItemDescription"):
				if l := lastConcepto(cur); l != nil {
					l.Descripcion = e.Text
				}
			case has("InvoiceLine", "Quantity"):
				if l := lastConcepto(cur); l != nil {
					l.Cantidad = e.Text
				}
			case has("InvoiceLine", "UnitPriceWithoutTax"):
				if l := lastConcepto(cur); l != nil {
					l.ValorUnitario = e.Text
				}
			case has("InvoiceLine", "GrossAmount"):
				if l := lastConcepto(cur); l != nil {
					l.Importe, _ = fincents.ParseXML(e.Text)
				}
			}
		}
		return nil
	})
	if err != nil {
		if errors.Is(err, ErrNotInvoice) {
			return nil, err
		}
		return nil, fmt.Errorf("facturae: %s: %w", source, err)
	}
	if len(out) == 0 {
		return nil, ErrNotInvoice
	}
	for i := range out {
		if !strings.HasPrefix(out[i].Version, "3.2") {
			out[i].Notes = append(out[i].Notes, "Facturae de versión "+out[i].Version+": solo se verificó la estructura de la 3.2.x")
		}
	}
	return out, nil
}

type party struct{ nif, name, cp string }

func joinName(cur, add string) string {
	if cur == "" {
		return add
	}
	return cur + " " + add
}

func lastConcepto(inv *Invoice) *Concepto {
	if inv == nil || len(inv.Conceptos) == 0 {
		return nil
	}
	return &inv.Conceptos[len(inv.Conceptos)-1]
}

// pathHas reports whether the open elements end with the given names, allowing other elements between the first and the
// last: has(p, "SellerParty", "TaxIdentification", "TaxIdentificationNumber") means the last name is the current element
// and the others appear in that order among its ancestors.
func pathHas(path []string, names ...string) bool {
	if len(path) == 0 || len(names) == 0 || path[len(path)-1] != names[len(names)-1] {
		return false
	}
	i := len(names) - 2
	for j := len(path) - 2; j >= 0 && i >= 0; j-- {
		if path[j] == names[i] {
			i--
		}
	}
	return i < 0
}
