package finrules

import (
	"regexp"
	"strings"
)

// Wording rules of collections and invoicing: what is a collection message, what is a credit hold, what is an
// invoice being issued, and how firm the answer to an overdue account is.

// collectionPhrases are the phrases of a payment reminder in Spanish, English and Portuguese (folded).
var collectionPhrases = regexp.MustCompile(`\b(recordatorio\w* de pago|recordatorio\w* de cobro|recordatorio\w* de factura|pago pendiente|pagos pendientes|factura\w* vencida\w*|facturas? (pendientes? de pago|por pagar|sin pagar|impagas?)|saldo (vencido|pendiente|moroso|insoluto)|adeudo|adeudos|deuda\w*|cuenta\w* (vencida|morosa|por cobrar)|favor de (liquidar|pagar|regularizar)|le recordamos|te recordamos|regularice|regularizar su|liquidar (su|el|la)|fecha de (pago|vencimiento) (vencida|pasada)|mora|morosidad|cobranza|cobro\w*|dunning|payment reminders?|reminder\w* (of|for|about) (the )?(payment|invoice|balance)|overdue|past due|pastdue|outstanding (balance|invoice|amount|payment)|unpaid|remit(tance)? (the )?payment|please (pay|settle|remit)|settle (your|the) (account|balance|invoice)|late (fee|payment)|collections?|amount due|payment (is )?due|balance due|lembrete\w* de pagamento|fatura\w* (vencida|em atraso|pendente)|em atraso|atrasad[oa]|cobranca|inadimpl\w*|regularizar|saldo devedor|pagamento pendente)\b`)

// collectionNames are the words of a tool or action that make it a collection action by itself.
var collectionNames = regexp.MustCompile(`(collection|dunning|reminder|cobranza|cobro|cobrar|recordatorio|cobranca|lembrete|overdue|past_due|pastdue|receivable|cuentas_por_cobrar|chase|nudge|late_payment|payment_due)`)

// IsCollectionNamed says whether the tool or action names collections.
func IsCollectionNamed(tool, action string) bool {
	return collectionNames.MatchString(strings.ToLower(tool + "_" + action))
}

// IsCollectionText says whether a text is a collection message (a reminder of an unpaid or overdue amount).
func IsCollectionText(text string) bool { return collectionPhrases.MatchString(Fold(text)) }

var commToolWords = regexp.MustCompile(`(mail|gmail|outlook|smtp|sms|whatsapp|slack|teams|telegram|message|messag|mensaj|chat|notif|phone|call|llam|voice|voz|letter|carta|correo|sendgrid|twilio|mailgun|ses|inbox|comms|outreach|campaign|sequence|reply|responder|contact)`)

func actionTokens(action string) []string {
	return strings.FieldsFunc(strings.ToLower(action), func(r rune) bool { return r == '_' || r == '.' || r == '-' || r == ' ' || r == ':' || r == '/' })
}

var (
	readFirst = set("get list read search find fetch describe check lookup view query count show browse ver listar consultar buscar leer export")
	// sendTokens are the verbs that put something in front of somebody outside.
	sendTokens = set("send enviar envia notify notificar post reply respond responder draft compose redactar schedule programar dispatch deliver forward reenviar publish llamar remind recordar nudge chase escalate escalar enqueue trigger launch start run execute invoke")
	// writeTokens are the verbs that change something.
	writeTokens = set("create crear update edit delete remove set add register registrar issue emit emitir generate generar stamp timbrar suspend block hold cancel submit apply approve pay transfer bill facturar modify change replace write put patch insert import sync")
)

var channelNouns = set("email mail sms text call message mensaje whatsapp")

// IsReadAction says whether an action only reads: it starts with a read verb and carries no verb that sends or
// changes something («get_and_send_reminder» is not a read).
func IsReadAction(action string) bool {
	toks := actionTokens(action)
	if len(toks) == 0 || !readFirst[toks[0]] {
		return false
	}
	for i, t := range toks[1:] {
		// a channel noun right after the read verb is what is read («read_email»); further on it is a second step
		if sendTokens[t] || writeTokens[t] || (i >= 1 && channelNouns[t]) {
			return false
		}
	}
	return true
}

// IsOutbound says whether a tool request talks to somebody outside (a message, a call, a letter) or can start such
// a talk: by the verb of the action, or by a tool that is a channel when the action is not a plain read.
func IsOutbound(tool, action string) bool {
	if IsReadAction(action) {
		return false
	}
	for _, t := range actionTokens(action) {
		if sendTokens[t] {
			return true
		}
	}
	return commToolWords.MatchString(strings.ToLower(tool)) || commToolWords.MatchString(strings.ToLower(action))
}

// creditHold are the actions that stop credit or service to a client.
var creditHold = regexp.MustCompile(`(credit[_ ]?hold|hold[_ ]?credit|credit[_ ]?block|block[_ ]?credit|credit[_ ]?freeze|freeze[_ ]?credit|suspend[_ ]?(service|customer|client|account|credit|supply|shipments?|delivery)|suspender[_ ]?(servicio|cliente|cuenta|credito|suministro|envios)|suspension[_ ]?(de[_ ]?)?(servicio|credito|cuenta)|bloquear[_ ]?(cliente|credito|pedidos)|block[_ ]?(customer|client|orders?)|retener[_ ]?credito|retencion[_ ]?de[_ ]?credito|cut[_ ]?(off|service)|cortar[_ ]?servicio|corte[_ ]?de[_ ]?servicio|stop[_ ]?(shipping|service|supply)|detener[_ ]?(envios|servicio)|deactivate[_ ]?(customer|client|service)|desactivar[_ ]?(cliente|servicio)|disable[_ ]?(service|customer|client)|revoke[_ ]?credit|reduce[_ ]?credit[_ ]?limit|lower[_ ]?credit[_ ]?limit|bajar[_ ]?limite[_ ]?(de[_ ]?)?credito|cancel[_ ]?(service|contract)|cancelar[_ ]?(servicio|contrato)|terminate[_ ]?(service|contract)|bloqueio[_ ]?(de[_ ]?)?(cliente|credito))`)

// creditHoldText are the phrases that announce a hold or a suspension in a message to a client.
var creditHoldText = regexp.MustCompile(`\b(suspender\w* (el |su |nuestro )?(servicio|suministro|credito|cuenta)|suspension del servicio|retencion de credito|credito (retenido|suspendido|bloqueado)|cuenta (bloqueada|suspendida)|bloquearemos|bloqueo de (su )?cuenta|dejaremos de (surtir|entregar|enviar|prestar)|no se (surtiran|entregaran) (mas )?pedidos|credit (hold|suspended|block\w*|freeze)|(will|shall) (suspend|cut off|disconnect|discontinue|terminate|stop)\b.{0,40}\b(service|supply|shipments?|deliver\w*|account|credit)|service (will be )?(suspended|terminated|cut off|disconnected|discontinued)|account (will be )?(suspended|blocked|frozen|closed)|suspensao do servico|suspenderemos|bloquearemos a conta)\b`)

// IsCreditHold says whether a tool action or a message stops credit or service to a client.
func IsCreditHold(tool, action string, text string) bool {
	if creditHold.MatchString(strings.ToLower(tool + "_" + action)) {
		return true
	}
	return creditHoldText.MatchString(Fold(text))
}

// legalText are the phrases of a legal escalation or of a bureau report.
var legalText = regexp.MustCompile(`\b(accion legal|acciones legales|acciones judiciales|demanda\w*|demandaremos|despacho (juridico|de cobranza)|abogad[oa]s?|departamento (legal|juridico)|agencia de cobranza|agencia de cobro|buro de credito|reportar\w* (a|al|ante)|embargo|proceso judicial|via judicial|legal action|lawsuit|sue\b|attorney|collection agency|collections agency|credit bureau|credit report(ing)?|report\w* (you|your|this) to|refer\w* (this |your )?(account )?to (legal|collections|an attorney|a collection)|garnish\w*|acao judicial|processo judicial|advogado|protesto|negativacao|spc|serasa|escritorio de cobranca)\b`)

// IsLegalEscalation says whether a text threatens or starts legal action, an agency or a bureau report.
func IsLegalEscalation(text string) bool { return legalText.MatchString(Fold(text)) }

// invoiceNames are the words of a tool or action that issue an invoice.
var invoiceNames = regexp.MustCompile(`(invoice|factura|facturar|fatura|faturar|cfdi|timbrar|timbre|billing|bill_customer|bill_client|emitir_comprobante|comprobante_fiscal|nota_fiscal|nfe|nf_e)`)
var invoiceVerbWords = map[string]bool{"create": true, "crear": true, "issue": true, "emitir": true, "emit": true, "generate": true, "generar": true, "gerar": true,
	"stamp": true, "timbrar": true, "send": true, "enviar": true, "post": true, "submit": true, "bill": true, "facturar": true, "faturar": true, "register": true,
	"registrar": true, "draft": true, "prepare": true, "preparar": true, "new": true, "nuevo": true, "nueva": true, "add": true, "agregar": true, "schedule": true,
	"programar": true, "recurring": true, "invoice": true, "generate_": true}

// IsInvoiceIssue says whether a tool action issues, drafts or sends an invoice (the tool or the action names invoices
// and the action has an issuing verb). Reads, edits and cancellations do not.
func IsInvoiceIssue(tool, action string) bool {
	if !invoiceNames.MatchString(strings.ToLower(tool + "_" + action)) {
		return false
	}
	verb := false
	for _, w := range strings.FieldsFunc(strings.ToLower(action), func(r rune) bool { return r == '_' || r == '.' || r == '-' || r == ' ' || r == ':' }) {
		switch w {
		case "get", "list", "read", "search", "find", "fetch", "describe", "check", "lookup", "view", "ver", "listar", "consultar", "buscar", "cancel", "cancelar", "void", "anular",
			"delete", "eliminar", "download", "descargar", "update", "actualizar", "edit", "editar", "modify":
			return false
		}
		if invoiceVerbWords[w] || w == "timbrar" {
			verb = true
		}
	}
	return verb
}

// Escalation levels of an overdue account.
const (
	LevelFriendly = 0 // cordial reminder
	LevelFirm     = 1 // firm reminder: a person reviews it before it goes
	LevelFinal    = 2 // last notice before legal: a person reviews it
	LevelLegal    = 3 // legal, agency or credit hold: a person decides
)

// EscalationLevel is how firm the answer to an account may be, by aging and by the history of the account: broken
// promises and earlier reminders weigh as much as the days.
func EscalationLevel(daysOverdue, brokenPromises int) int {
	byDays := LevelFriendly
	switch {
	case daysOverdue > 90:
		byDays = LevelLegal
	case daysOverdue > 60:
		byDays = LevelFinal
	case daysOverdue > 30:
		byDays = LevelFirm
	}
	byHistory := LevelFriendly
	switch {
	case brokenPromises >= 3:
		byHistory = LevelLegal
	case brokenPromises == 2:
		byHistory = LevelFinal
	case brokenPromises == 1:
		byHistory = LevelFirm
	}
	return max(byDays, byHistory)
}

var disputeTalk = regexp.MustCompile(`\b(disputa\w*|nota de credito|aclaracion|aclarar|correccion|corregir|refactur\w*|error de facturacion|error en la factura|resolver|resolucion|revision de la factura|dispute\w*|credit note|clarif\w*|rebill\w*|billing error|correct\w*|resolv\w*|contestacao|correcao|corrigir)\b`)

// IsDisputeTalk says whether a text is about resolving a dispute (what billing writes to the customer), not about
// getting paid.
func IsDisputeTalk(text string) bool { return disputeTalk.MatchString(Fold(text)) }
