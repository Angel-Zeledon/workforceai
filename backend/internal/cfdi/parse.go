// Package cfdi reads electronic invoices (Mexico CFDI 3.3/4.0, Spain Facturae 3.2.x) into one invoice register with
// flags for what a finance team checks by hand: duplicate folio fiscal (UUID), PPD invoices without a payment
// complement, a receiver that is not the company, currency without exchange rate, cancellation not verified.
//
// Everything is computed in code from the XML; an agent never types a number. The reader refuses DOCTYPE/entities,
// bounds size, depth and element counts (internal/safexml) and keeps money in integer cents (internal/fincents).
//
// The field names follow the public Anexo 20 structure (Comprobante, Emisor, Receptor, Conceptos, Impuestos,
// Complemento: TimbreFiscalDigital, Pagos 2.0, Nomina 1.2). The report that motivated this package only verified the
// structure in part, so the flags that depend on SAT rules are shown as help, not as a legal opinion («revisa con tu asesor»).
package cfdi

import (
	"errors"
	"fmt"
	"strings"

	"aiworkforce/backend/internal/fincents"
	"aiworkforce/backend/internal/safexml"
)

// Limits of one invoice.
const (
	MaxConceptos = 2000 // lines kept per invoice (the rest is counted)
	MaxPagos     = 500
	MaxRelated   = 2000
)

// Tax is one tax line of the invoice header (Impuestos/Traslados|Retenciones).
type Tax struct {
	Impuesto   string // 001 ISR, 002 IVA, 003 IEPS
	TipoFactor string // Tasa, Cuota, Exento
	Tasa       string // as written: "0.160000"
	Base       int64
	Importe    int64
	Retencion  bool
}

// Concepto is one invoice line.
type Concepto struct {
	ClaveProdServ string
	ClaveUnidad   string
	Descripcion   string
	Cantidad      string
	ValorUnitario string
	Importe       int64
	Descuento     int64
}

// Related is a document settled by a payment complement.
type Related struct {
	UUID          string
	Moneda        string
	Parcialidad   string
	SaldoAnterior int64
	Pagado        int64
	SaldoInsoluto int64
}

// Pago is one payment of a payment complement (Pagos 1.0/2.0).
type Pago struct {
	Fecha      string
	FormaPago  string
	Moneda     string
	TipoCambio string
	Monto      int64
	Related    []Related
}

// Nomina holds the basic fields of the payroll complement 1.2 (receiver data is limited to what a register needs).
type Nomina struct {
	Tipo              string // O ordinaria, E extraordinaria
	FechaPago         string
	FechaInicial      string
	FechaFinal        string
	DiasPagados       string
	TotalPercepciones int64
	TotalDeducciones  int64
	TotalOtrosPagos   int64
	NumEmpleado       string
	Curp              string // receiver of the complement (nomina12:Receptor)
	CuentaBancaria    string
	Puesto            string
}

// Invoice is one electronic invoice, in the register's terms. Amounts are in cents of Moneda.
type Invoice struct {
	Country string // MX | ES
	Source  string // file name (inside a ZIP: "archivo.zip!factura.xml")
	Version string
	Tipo    string // I ingreso, E egreso, P pago, N nómina, T traslado (ES: O original, R rectificativa)
	Serie   string
	Folio   string
	Fecha   string // yyyy-mm-dd
	UUID    string // folio fiscal (MX); empty for Facturae
	// Key identifies the document for duplicate detection: the UUID, or for Facturae seller NIF + series + number.
	Key string

	EmisorRFC, EmisorNombre, EmisorRegimen        string
	ReceptorRFC, ReceptorNombre, ReceptorRegimen  string
	ReceptorCP, UsoCFDI                           string
	FormaPago, MetodoPago, CondicionesPago, Lugar string
	Moneda                                        string
	TipoCambio                                    string // as written
	TipoCambioMicro                               int64  // millionths; 0 when absent
	Subtotal, Descuento, Total                    int64
	Traslados, Retenciones                        int64 // totals of the header tax lines
	Taxes                                         []Tax
	Conceptos                                     []Concepto
	ConceptosTotal                                int // lines in the file (Conceptos may be capped)
	Relacionados                                  []string
	TipoRelacion                                  string
	Pagos                                         []Pago
	Nomina                                        *Nomina
	FechaTimbrado, RfcPAC                         string
	Exportacion                                   string
	MontoPagosTotal                               int64
	Vencimiento                                   string   // Facturae: first installment due date
	Notes                                         []string // facts the reader noticed (not flags)
	Flags                                         []Flag
}

// Flag is something a person should look at.
type Flag struct {
	Code    string
	Level   string // aviso | revisar
	Message string // Spanish, plain
}

// Errors.
var (
	ErrNotInvoice = errors.New("cfdi: the file is not a CFDI or Facturae invoice")
	ErrNoUUID     = errors.New("cfdi: the invoice has no stamp (TimbreFiscalDigital) so it has no folio fiscal")
)

// Parse reads one CFDI XML. source is only a label. A CFDI without stamp is returned with the flag sin_timbre.
func Parse(source string, data []byte) (Invoice, error) {
	inv := Invoice{Country: "MX", Source: source}
	var cur *Pago
	var rootSeen bool
	lim := safexml.DefaultLimits
	err := safexml.Walk(data, lim, func(e safexml.Event) error {
		if e.Kind != safexml.Start {
			if e.Kind == safexml.End && e.Name == "Pago" {
				cur = nil
			}
			return nil
		}
		a := e.Attrs
		if !rootSeen {
			rootSeen = true
			if e.Name != "Comprobante" {
				if e.Name == "Facturae" || strings.HasPrefix(e.Name, "Facturae") {
					return errFacturae
				}
				return ErrNotInvoice
			}
			inv.Version = firstNonEmpty(a["Version"], a["version"])
			inv.Tipo = firstNonEmpty(a["TipoDeComprobante"], a["tipoDeComprobante"])
			inv.Serie, inv.Folio = a["Serie"], firstNonEmpty(a["Folio"], a["folio"])
			inv.Fecha = dateOnly(firstNonEmpty(a["Fecha"], a["fecha"]))
			inv.FormaPago = firstNonEmpty(a["FormaPago"], a["formaDePago"])
			inv.MetodoPago = firstNonEmpty(a["MetodoPago"], a["metodoDePago"])
			inv.CondicionesPago = firstNonEmpty(a["CondicionesDePago"], a["condicionesDePago"])
			inv.Lugar = a["LugarExpedicion"]
			inv.Moneda = firstNonEmpty(a["Moneda"], a["moneda"])
			inv.TipoCambio = firstNonEmpty(a["TipoCambio"], a["tipoCambio"])
			inv.Exportacion = a["Exportacion"]
			inv.Subtotal = cents(a, "SubTotal", "subTotal")
			inv.Descuento = cents(a, "Descuento", "descuento")
			inv.Total = cents(a, "Total", "total")
			if m, ok := fincents.ParseMicro(inv.TipoCambio); ok {
				inv.TipoCambioMicro = m
			}
			return nil
		}
		parent := e.Parent()
		switch e.Name {
		case "Emisor":
			if parent == "Comprobante" {
				inv.EmisorRFC, inv.EmisorNombre, inv.EmisorRegimen = up(firstNonEmpty(a["Rfc"], a["rfc"])), firstNonEmpty(a["Nombre"], a["nombre"]), a["RegimenFiscal"]
			}
		case "Receptor":
			if parent == "Comprobante" {
				inv.ReceptorRFC, inv.ReceptorNombre = up(firstNonEmpty(a["Rfc"], a["rfc"])), firstNonEmpty(a["Nombre"], a["nombre"])
				inv.ReceptorRegimen, inv.ReceptorCP, inv.UsoCFDI = a["RegimenFiscalReceptor"], a["DomicilioFiscalReceptor"], a["UsoCFDI"]
			} else if parent == "Nomina" && inv.Nomina != nil {
				inv.Nomina.NumEmpleado, inv.Nomina.Puesto = a["NumEmpleado"], a["Puesto"]
				inv.Nomina.Curp, inv.Nomina.CuentaBancaria = up(a["Curp"]), strings.ReplaceAll(a["CuentaBancaria"], " ", "")
			}
		case "Concepto":
			if parent == "Conceptos" {
				inv.ConceptosTotal++
				if len(inv.Conceptos) < MaxConceptos {
					inv.Conceptos = append(inv.Conceptos, Concepto{ClaveProdServ: a["ClaveProdServ"], ClaveUnidad: a["ClaveUnidad"], Descripcion: a["Descripcion"],
						Cantidad: a["Cantidad"], ValorUnitario: a["ValorUnitario"], Importe: cents(a, "Importe"), Descuento: cents(a, "Descuento")})
				}
			}
		case "Traslado", "Retencion":
			// Only the header's Impuestos (a child of Comprobante); each Concepto repeats its own and would double count.
			if e.In("Concepto") || e.In("Complemento") {
				return nil
			}
			t := Tax{Impuesto: a["Impuesto"], TipoFactor: a["TipoFactor"], Tasa: a["TasaOCuota"], Base: cents(a, "Base"), Importe: cents(a, "Importe"), Retencion: e.Name == "Retencion"}
			if t.Impuesto != "" || t.Importe != 0 {
				inv.Taxes = append(inv.Taxes, t)
			}
		case "CfdiRelacionados":
			inv.TipoRelacion = a["TipoRelacion"]
		case "CfdiRelacionado":
			if len(inv.Relacionados) < MaxRelated {
				inv.Relacionados = append(inv.Relacionados, up(a["UUID"]))
			}
		case "TimbreFiscalDigital":
			inv.UUID, inv.FechaTimbrado, inv.RfcPAC = up(a["UUID"]), a["FechaTimbrado"], a["RfcProvCert"]
		case "Pagos":
			if t, ok := fincents.ParseXML(a["MontoTotalPagos"]); ok {
				inv.MontoPagosTotal = t
			}
		case "Totales":
			if t, ok := fincents.ParseXML(a["MontoTotalPagos"]); ok {
				inv.MontoPagosTotal = t
			}
		case "Pago":
			if len(inv.Pagos) < MaxPagos {
				inv.Pagos = append(inv.Pagos, Pago{Fecha: dateOnly(a["FechaPago"]), FormaPago: a["FormaDePagoP"], Moneda: a["MonedaP"], TipoCambio: a["TipoCambioP"], Monto: cents(a, "Monto")})
				cur = &inv.Pagos[len(inv.Pagos)-1]
			}
		case "DoctoRelacionado":
			if cur != nil && len(cur.Related) < MaxRelated {
				cur.Related = append(cur.Related, Related{UUID: up(a["IdDocumento"]), Moneda: a["MonedaDR"], Parcialidad: a["NumParcialidad"],
					SaldoAnterior: cents(a, "ImpSaldoAnt"), Pagado: cents(a, "ImpPagado"), SaldoInsoluto: cents(a, "ImpSaldoInsoluto")})
			}
		case "Nomina":
			n := &Nomina{Tipo: a["TipoNomina"], FechaPago: dateOnly(a["FechaPago"]), FechaInicial: dateOnly(a["FechaInicialPago"]), FechaFinal: dateOnly(a["FechaFinalPago"]), DiasPagados: a["NumDiasPagados"]}
			n.TotalPercepciones, n.TotalDeducciones, n.TotalOtrosPagos = cents(a, "TotalPercepciones"), cents(a, "TotalDeducciones"), cents(a, "TotalOtrosPagos")
			inv.Nomina = n
		}
		return nil
	})
	if errors.Is(err, errFacturae) {
		return inv, errFacturae
	}
	if err != nil {
		if errors.Is(err, ErrNotInvoice) {
			return inv, err
		}
		return inv, fmt.Errorf("cfdi: %s: %w", source, err)
	}
	if !rootSeen {
		return inv, ErrNotInvoice
	}
	for _, t := range inv.Taxes {
		if t.Retencion {
			inv.Retenciones += t.Importe
		} else {
			inv.Traslados += t.Importe
		}
	}
	inv.Key = inv.UUID
	finish(&inv)
	return inv, nil
}

var errFacturae = errors.New("facturae")

func cents(a map[string]string, names ...string) int64 {
	for _, n := range names {
		if v, ok := a[n]; ok && v != "" {
			c, _ := fincents.ParseXML(v)
			return c
		}
	}
	return 0
}

func firstNonEmpty(s ...string) string {
	for _, v := range s {
		if v != "" {
			return v
		}
	}
	return ""
}

func up(s string) string { return strings.ToUpper(strings.TrimSpace(s)) }

func dateOnly(s string) string {
	if len(s) >= 10 && s[4] == '-' && s[7] == '-' {
		return s[:10]
	}
	return s
}
