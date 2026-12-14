// Package handoffs are the ready-made forms for what Sales and Service ask of Finance, Legal and Operations
// (ventas-y-servicio.md, C11): credit note, refund, new customer, credit approval, non-standard contract, delivery
// escalation... Each is a request type of internal/xreq with MANDATORY fields, so the other department receives the case
// complete and nothing bounces back for a missing data. They travel through the existing requests between departments:
// state, deadline, approval and delivery are the ones of xreq, visible to whoever asked.
package handoffs

import (
	"context"
	"strings"

	"aiworkforce/backend/internal/sdoc"
	"aiworkforce/backend/internal/xreq"
)

// Destination of a form.
const (
	Finance    = "finance"
	Legal      = "legal"
	Operations = "operations"
)

// Preset is one form.
type Preset struct {
	Key         string       `json:"key"`
	Dest        string       `json:"dest"`
	Title       string       `json:"title"`
	Description string       `json:"description"`
	Fields      []xreq.Field `json:"fields"`
	Attachments bool         `json:"allow_attachments"`
	Approval    bool         `json:"needs_approval"`
	Days        int          `json:"turnaround_days"`
}

func req(key, label, kind string) xreq.Field {
	return xreq.Field{Key: key, Label: label, Kind: kind, Required: true}
}
func opt(key, label, kind string) xreq.Field { return xreq.Field{Key: key, Label: label, Kind: kind} }

// Presets returns the forms.
func Presets() []Preset {
	return []Preset{
		{Key: "credit_note", Dest: Finance, Title: "Nota de crédito", Description: "Pedir a Finanzas una nota de crédito para un cliente.", Attachments: true, Approval: true, Days: 3,
			Fields: []xreq.Field{req("customer", "Cliente", xreq.KindText), req("invoice", "Factura o folio que se corrige", xreq.KindText), req("amount", "Monto (con moneda)", xreq.KindText),
				req("reason", "Motivo", xreq.KindLongText), req("case", "Número de caso o pedido", xreq.KindText), opt("approved_by", "Quién aprobó la compensación", xreq.KindText)}},
		{Key: "refund", Dest: Finance, Title: "Reembolso a cliente", Description: "Pedir a Finanzas que pague un reembolso ya aprobado.", Attachments: true, Approval: true, Days: 5,
			Fields: []xreq.Field{req("customer", "Cliente", xreq.KindText), req("amount", "Monto (con moneda)", xreq.KindText), req("payment_ref", "Pago original (referencia o factura)", xreq.KindText),
				req("reason", "Motivo", xreq.KindLongText), req("approved_by", "Quién aprobó el reembolso", xreq.KindText), req("case", "Número de caso", xreq.KindText)}},
		{Key: "new_customer", Dest: Finance, Title: "Alta de cliente", Description: "Dar de alta un cliente nuevo para poder facturarle.", Attachments: true, Approval: false, Days: 2,
			Fields: []xreq.Field{req("legal_name", "Razón social", xreq.KindText), req("tax_id", "RFC o identificador fiscal", xreq.KindText), req("fiscal_address", "Domicilio fiscal", xreq.KindLongText),
				req("contact", "Contacto de facturación (nombre y correo)", xreq.KindText), req("payment_terms", "Condiciones de pago pactadas", xreq.KindText), opt("cfdi_use", "Uso de CFDI", xreq.KindText)}},
		{Key: "credit_approval", Dest: Finance, Title: "Autorización de crédito", Description: "Pedir a Finanzas un límite de crédito para un cliente.", Attachments: true, Approval: true, Days: 3,
			Fields: []xreq.Field{req("customer", "Cliente", xreq.KindText), req("amount", "Línea de crédito solicitada (con moneda)", xreq.KindText), req("terms", "Plazo de pago solicitado", xreq.KindText),
				req("deal", "Operación que lo motiva", xreq.KindText), opt("references", "Referencias comerciales", xreq.KindLongText)}},
		{Key: "invoice_correction", Dest: Finance, Title: "Corrección o cancelación de factura", Description: "Corregir, cancelar o refacturar una factura emitida.", Attachments: true, Approval: false, Days: 3,
			Fields: []xreq.Field{req("invoice", "Factura o folio", xreq.KindText), req("change", "Qué debe cambiar", xreq.KindLongText), req("reason", "Motivo", xreq.KindText), req("customer", "Cliente", xreq.KindText)}},
		{Key: "nonstandard_contract", Dest: Legal, Title: "Contrato no estándar", Description: "Revisar condiciones fuera de la plantilla (garantías, penalidades, exclusividad, plazos).", Attachments: true, Approval: true, Days: 5,
			Fields: []xreq.Field{req("customer", "Cliente", xreq.KindText), req("amount", "Valor del contrato (con moneda)", xreq.KindText), req("clauses", "Cláusulas que se apartan del estándar", xreq.KindLongText),
				req("deadline", "Fecha en que se necesita firmado", xreq.KindDate), req("counterparty_draft", "¿El borrador es del cliente? (sí o no)", xreq.KindText)}},
		{Key: "consumer_complaint", Dest: Legal, Title: "Queja ante autoridad de consumo", Description: "Pasar a Legal una queja formal (PROFECO) con sus fechas.", Attachments: true, Approval: false, Days: 1,
			Fields: []xreq.Field{req("complaint", "Número de expediente o queja", xreq.KindText), req("customer", "Consumidor", xreq.KindText), req("hearing", "Fecha de audiencia", xreq.KindDate),
				req("report_due", "Fecha límite del informe", xreq.KindDate), req("summary", "Qué reclama", xreq.KindLongText)}},
		{Key: "delivery_escalation", Dest: Operations, Title: "Escalamiento de entrega", Description: "Un pedido retrasado o con problema de entrega.", Attachments: true, Approval: false, Days: 1,
			Fields: []xreq.Field{req("order", "Pedido", xreq.KindText), req("customer", "Cliente", xreq.KindText), req("promised", "Fecha prometida", xreq.KindDate),
				req("problem", "Qué pasa", xreq.KindLongText), req("urgency", "Qué pasa si no se resuelve hoy", xreq.KindText)}},
		{Key: "technical_escalation", Dest: Operations, Title: "Escalamiento técnico", Description: "Un problema del producto que Servicio no puede resolver.", Attachments: true, Approval: false, Days: 2,
			Fields: []xreq.Field{req("case", "Número de caso", xreq.KindText), req("product", "Producto o servicio", xreq.KindText), req("symptoms", "Síntomas y qué ya se probó", xreq.KindLongText),
				req("customer", "Cliente", xreq.KindText), req("impact", "Impacto para el cliente", xreq.KindText)}},
	}
}

// Get finds a preset by key.
func Get(key string) (Preset, bool) {
	for _, p := range Presets() {
		if p.Key == strings.ToLower(strings.TrimSpace(key)) {
			return p, true
		}
	}
	return Preset{}, false
}

// Install publishes the chosen forms as request types of the RECEIVING department (one per key; installing twice
// does not duplicate: an existing type with the same title is kept).
func Install(ctx context.Context, svc *xreq.Service, org, office, by string, keys []string) ([]xreq.Type, error) {
	existing, err := svc.Store.ListTypes(ctx, org)
	if err != nil {
		return nil, err
	}
	var out []xreq.Type
	for _, k := range keys {
		p, ok := Get(k)
		if !ok {
			return out, sdoc.Invalid("handoff_unknown", "Ese formulario no existe.")
		}
		dup := false
		for _, t := range existing {
			if xreq.SameOffice(t.OfficeID, office) && strings.EqualFold(t.Title, p.Title) {
				out, dup = append(out, t), true
				break
			}
		}
		if dup {
			continue
		}
		t, err := svc.CreateType(ctx, org, office, by, xreq.TypeInput{Title: p.Title, Description: p.Description, Fields: p.Fields,
			AllowAttachments: p.Attachments, NeedsApproval: p.Approval, TurnaroundDays: p.Days, Active: true})
		if err != nil {
			return out, err
		}
		out = append(out, t)
	}
	return out, nil
}
