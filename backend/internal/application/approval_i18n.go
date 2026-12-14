package application

import (
	"strconv"
	"strings"
)

// The approval card is written when the approval is created, in the language of the run (the organization or the
// request), not always in Spanish: es, en and pt. Anything not translated falls back to Spanish, never to a code.

// ApprovalLocale normalizes a locale ("en-US", "pt_BR", "") to es, en or pt.
func ApprovalLocale(l string) string {
	l = strings.ToLower(strings.ReplaceAll(strings.TrimSpace(l), "_", "-"))
	switch {
	case l == "en" || strings.HasPrefix(l, "en-"):
		return "en"
	case l == "pt" || strings.HasPrefix(l, "pt-"):
		return "pt"
	}
	return "es"
}

func pick3(loc, es, en, pt string) string {
	switch ApprovalLocale(loc) {
	case "en":
		return en
	case "pt":
		return pt
	}
	return es
}

// ApprovalWord is one of the fixed phrases of the card in the language: "to", "subject", "account", "undo_no"...
func ApprovalWord(loc, key string) string {
	if m, ok := approvalWords[key]; ok {
		return pick3(loc, m[0], m[1], m[2])
	}
	return key
}

var approvalWords = map[string][3]string{
	"account":       {"Cuenta", "Account", "Conta"},
	"to":            {"Para", "To", "Para"},
	"subject":       {"Asunto", "Subject", "Assunto"},
	"undo_no":       {"Se puede deshacer: no", "Can be undone: no", "Pode ser desfeito: não"},
	"undo_yes":      {"Se puede deshacer: sí", "Can be undone: yes", "Pode ser desfeito: sim"},
	"action_type":   {"Tipo de acción", "Action type", "Tipo de ação"},
	"attachments":   {"Adjuntos", "Attachments", "Anexos"},
	"gaps":          {"Atención: el borrador tiene huecos sin rellenar", "Attention: the draft has blanks that are not filled in", "Atenção: o rascunho tem lacunas sem preencher"},
	"tool":          {"Herramienta", "Tool", "Ferramenta"},
	"arguments":     {"Argumentos", "Arguments", "Argumentos"},
	"empty":         {"(vacío)", "(empty)", "(vazio)"},
	"external_tool": {"Ejecutar una herramienta externa", "Run an external tool", "Executar uma ferramenta externa"},
	"class_draft":   {"Borrador", "Draft", "Rascunho"},
	"class_write":   {"Escritura", "Write", "Escrita"},
	"class_destr":   {"Destructiva (no se puede deshacer o llega a alguien de fuera)", "Destructive (cannot be undone or reaches someone outside)", "Destrutiva (não pode ser desfeita ou chega a alguém de fora)"},
	"class_read":    {"Lectura", "Read", "Leitura"},
}

// ApprovalHold is the line about the hold window after approving.
func ApprovalHold(loc string, secs int) string {
	n := strconv.Itoa(secs)
	return pick3(loc,
		"Tras aprobar, espera "+n+" s antes de salir: puedes cancelarlo en ese tiempo.",
		"After you approve, it waits "+n+" s before going out: you can cancel it during that time.",
		"Depois de aprovar, espera "+n+" s antes de sair: você pode cancelar nesse tempo.")
}

// ApprovalMore is the line that says how many arguments were left out.
func ApprovalMore(loc string, n int) string {
	return pick3(loc, "… ("+strconv.Itoa(n)+" más)", "… ("+strconv.Itoa(n)+" more)", "… ("+strconv.Itoa(n)+" a mais)")
}

// tool:action -> [es, en, pt]
var approvalVerbs3 = map[string][3]string{
	"email:send":          {"Enviar correo", "Send email", "Enviar e-mail"},
	"email:send_draft":    {"Enviar correo", "Send email", "Enviar e-mail"},
	"email:send_proposal": {"Enviar propuesta", "Send proposal", "Enviar proposta"},
	"email:reply":         {"Responder correo", "Reply to email", "Responder e-mail"},
	"fs:write":            {"Guardar archivo", "Save file", "Salvar arquivo"},
	"fs:delete":           {"Borrar archivo", "Delete file", "Apagar arquivo"},
	"fs:move":             {"Mover archivo", "Move file", "Mover arquivo"},
	"calendar:create":     {"Crear evento", "Create event", "Criar evento"},
	"calendar:invite":     {"Enviar invitación", "Send invitation", "Enviar convite"},
}

var actionVerbs3 = map[string][3]string{
	"create_proposal": {"Crear propuesta", "Create proposal", "Criar proposta"}, "send_proposal": {"Enviar propuesta", "Send proposal", "Enviar proposta"},
	"create_invoice": {"Crear factura", "Create invoice", "Criar fatura"}, "send_invoice": {"Enviar factura", "Send invoice", "Enviar fatura"},
	"create_contact": {"Crear contacto", "Create contact", "Criar contato"}, "update_contact": {"Actualizar contacto", "Update contact", "Atualizar contato"},
	"create_deal": {"Crear oportunidad", "Create deal", "Criar oportunidade"}, "update_deal": {"Actualizar oportunidad", "Update deal", "Atualizar oportunidade"},
	"post": {"Publicar", "Publish", "Publicar"}, "publish": {"Publicar", "Publish", "Publicar"}, "pay": {"Pagar", "Pay", "Pagar"},
	"transfer": {"Transferir", "Transfer", "Transferir"}, "prepare": {"Preparar", "Prepare", "Preparar"}, "draft": {"Redactar", "Draft", "Redigir"},
	"analyze": {"Analizar", "Analyze", "Analisar"}, "review": {"Revisar", "Review", "Revisar"}, "schedule": {"Programar", "Schedule", "Agendar"},
	"book": {"Reservar", "Book", "Reservar"}, "write_document": {"Guardar documento", "Save document", "Salvar documento"},
	"send": {"Enviar", "Send", "Enviar"}, "send_draft": {"Enviar borrador", "Send draft", "Enviar rascunho"}, "save_draft": {"Guardar borrador", "Save draft", "Salvar rascunho"},
	"reply": {"Responder", "Reply", "Responder"}, "delete": {"Borrar", "Delete", "Apagar"}, "create": {"Crear", "Create", "Criar"}, "update": {"Actualizar", "Update", "Atualizar"},
}

var approvalArgLabels3 = map[string][3]string{
	"to": {"Para", "To", "Para"}, "cc": {"Copia", "Cc", "Cópia"}, "bcc": {"Copia oculta", "Bcc", "Cópia oculta"}, "subject": {"Asunto", "Subject", "Assunto"},
	"path": {"Archivo", "File", "Arquivo"}, "title": {"Título", "Title", "Título"}, "when": {"Cuándo", "When", "Quando"}, "start": {"Inicio", "Start", "Início"},
	"end": {"Fin", "End", "Fim"}, "amount": {"Importe", "Amount", "Valor"}, "recipient": {"Destinatario", "Recipient", "Destinatário"},
	"company": {"Empresa", "Company", "Empresa"}, "client": {"Cliente", "Client", "Cliente"}, "customer": {"Cliente", "Customer", "Cliente"},
	"lines": {"Líneas", "Lines", "Linhas"}, "items": {"Conceptos", "Items", "Itens"}, "summary": {"Resumen", "Summary", "Resumo"},
	"notes": {"Notas", "Notes", "Notas"}, "note": {"Nota", "Note", "Nota"}, "terms": {"Condiciones", "Terms", "Condições"},
	"suggested_terms_note": {"Condiciones sugeridas", "Suggested terms", "Condições sugeridas"}, "description": {"Descripción", "Description", "Descrição"},
	"quantity": {"Cantidad", "Quantity", "Quantidade"}, "unit_price": {"Precio unitario", "Unit price", "Preço unitário"}, "total": {"Total", "Total", "Total"},
	"total_price": {"Precio total", "Total price", "Preço total"}, "estimated_total_cost": {"Coste total estimado", "Estimated total cost", "Custo total estimado"},
	"gross_margin": {"Margen bruto", "Gross margin", "Margem bruta"}, "gross_margin_percent": {"Margen bruto (%)", "Gross margin (%)", "Margem bruta (%)"},
	"currency": {"Moneda", "Currency", "Moeda"}, "due_date": {"Vencimiento", "Due date", "Vencimento"}, "date": {"Fecha", "Date", "Data"},
	"type": {"Tipo", "Type", "Tipo"}, "kind": {"Tipo", "Type", "Tipo"}, "outline": {"Esquema", "Outline", "Esquema"}, "sections": {"Secciones", "Sections", "Seções"},
	"intro": {"Introducción", "Introduction", "Introdução"}, "next_steps": {"Próximos pasos", "Next steps", "Próximos passos"}, "financials": {"Cifras", "Figures", "Números"},
	"conditions": {"Condiciones", "Conditions", "Condições"}, "scope": {"Alcance", "Scope", "Escopo"}, "goal": {"Objetivo", "Goal", "Objetivo"},
	"language": {"Idioma", "Language", "Idioma"}, "name": {"Nombre", "Name", "Nome"}, "email": {"Correo", "Email", "E-mail"}, "phone": {"Teléfono", "Phone", "Telefone"},
	"price": {"Precio", "Price", "Preço"}, "discount": {"Descuento", "Discount", "Desconto"}, "tax": {"Impuesto", "Tax", "Imposto"},
}

func idx(loc string) int {
	switch ApprovalLocale(loc) {
	case "en":
		return 1
	case "pt":
		return 2
	}
	return 0
}
