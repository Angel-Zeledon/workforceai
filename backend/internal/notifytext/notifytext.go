// Package notifytext turns the CODES the services put in a reminder (title = code, body = arguments joined by "|") into the
// sentence of a push in the language of the company (es, en, pt). A service never writes the sentence itself; a code this
// package does not know is returned as not rendered so the caller keeps its own text.
package notifytext

import "strings"

type tri struct{ es, en, pt string }

// code -> template. {1}, {2}, {3} are the arguments of the body, in order; an argument that is itself a known term (a
// close task, a document type, an activity) is translated first.
var templates = map[string]tri{
	"close_task_overdue":    {"Cierre {2}: la tarea «{1}» está atrasada", "Close {2}: the task «{1}» is late", "Fechamento {2}: a tarefa «{1}» está atrasada"},
	"supplier_doc_expiring": {"{1}: el documento «{2}» vence el {3}", "{1}: the document «{2}» expires on {3}", "{1}: o documento «{2}» vence em {3}"},
	"supplier_doc_expired":  {"{1}: el documento «{2}» venció el {3}", "{1}: the document «{2}» expired on {3}", "{1}: o documento «{2}» venceu em {3}"},
	"pld_due":               {"Aviso PLD de {1} ({2}) por presentar antes del {3}", "AML notice for {1} ({2}) due before {3}", "Aviso PLD de {1} ({2}) a apresentar antes de {3}"},
	"pld_missed":            {"Aviso PLD de {1} ({2}) vencido desde el {3}: sigue sin presentarse", "AML notice for {1} ({2}) overdue since {3}: still not filed", "Aviso PLD de {1} ({2}) vencido desde {3}: ainda não apresentado"},
	"repse_expiring":        {"REPSE de {1}: la vigencia termina el {2}", "REPSE of {1}: validity ends on {2}", "REPSE de {1}: a vigência termina em {2}"},
	"repse_expired":         {"REPSE de {1}: la vigencia terminó el {2}", "REPSE of {1}: validity ended on {2}", "REPSE de {1}: a vigência terminou em {2}"},
}

var terms = map[string]tri{
	"bank_recs": {"Conciliaciones bancarias", "Bank reconciliations", "Conciliações bancárias"}, "ap_cutoff": {"Corte de cuentas por pagar", "Accounts payable cut-off", "Corte de contas a pagar"},
	"ar_cutoff": {"Corte de cuentas por cobrar", "Accounts receivable cut-off", "Corte de contas a receber"}, "payroll_entries": {"Pólizas de nómina", "Payroll entries", "Lançamentos de folha"},
	"accruals": {"Provisiones", "Accruals", "Provisões"}, "fixed_assets": {"Activos fijos", "Fixed assets", "Ativos fixos"}, "intercompany": {"Operaciones entre empresas", "Intercompany", "Operações entre empresas"},
	"tax_provisions": {"Provisión de impuestos", "Tax provisions", "Provisão de impostos"}, "variance_review": {"Revisión de variaciones", "Variance review", "Revisão de variações"},
	"controller_signoff": {"Visto bueno del contralor", "Controller sign-off", "Aprovação do controller"},
	"tax_certificate":    {"Constancia fiscal", "Tax certificate", "Certidão fiscal"}, "insurance": {"Seguro", "Insurance", "Seguro"}, "repse": {"REPSE", "REPSE", "REPSE"},
	"contract": {"Contrato", "Contract", "Contrato"}, "bank_certificate": {"Carátula bancaria", "Bank certificate", "Comprovante bancário"}, "other": {"Otro", "Other", "Outro"},
	"real_estate": {"inmuebles", "real estate", "imóveis"}, "vehicles": {"vehículos", "vehicles", "veículos"}, "jewelry_metals": {"joyas y metales", "jewelry and metals", "joias e metais"},
	"art_antiques": {"arte y antigüedades", "art and antiques", "arte e antiguidades"}, "donations": {"donativos", "donations", "doações"}, "gaming": {"juegos y sorteos", "gaming", "jogos e sorteios"},
	"credit_cards_services": {"tarjetas y servicios", "cards and services", "cartões e serviços"}, "armoring": {"blindaje", "armoring", "blindagem"},
	"professional_services": {"servicios profesionales", "professional services", "serviços profissionais"}, "systematic_communication": {"comunicación sistemática", "systematic communication", "comunicação sistemática"},
	"suspicion_communication": {"comunicación por indicio", "suspicion communication", "comunicação por indício"},
}

func pick(t tri, locale string) string {
	switch strings.ToLower(strings.TrimSpace(locale)) {
	case "en", "en-us", "en-gb":
		return t.en
	case "pt", "pt-br", "pt-pt":
		return t.pt
	}
	return t.es
}

// Render writes the sentence of a notice. ok is false when the title is not one of the codes here.
func Render(locale, title, body string) (string, bool) {
	t, ok := templates[title]
	if !ok {
		return "", false
	}
	out := pick(t, locale)
	for i, a := range strings.Split(body, "|") {
		if i >= 8 {
			break
		}
		if term, known := terms[a]; known {
			a = pick(term, locale)
		}
		out = strings.ReplaceAll(out, "{"+string(rune('1'+i))+"}", a)
	}
	return out, true
}
