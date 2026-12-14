package cycles

// The templates name the folder where a task leaves its result in Spanish; the screen and the instruction the agent
// receives name it in the language of the person (en, pt). A name with no entry stays as written.
var folderNames = map[string][2]string{ // es -> {en, pt}
	"Accesos":                      {"Access", "Acessos"},
	"Activos":                      {"Assets", "Ativos"},
	"Atención":                     {"Support", "Atendimento"},
	"Base de conocimiento":         {"Knowledge base", "Base de conhecimento"},
	"Calendario editorial":         {"Editorial calendar", "Calendário editorial"},
	"Calidad":                      {"Quality", "Qualidade"},
	"Cambios":                      {"Changes", "Mudanças"},
	"Campañas":                     {"Campaigns", "Campanhas"},
	"Capacitación y competencias":  {"Training and skills", "Capacitação e competências"},
	"Casos":                        {"Cases", "Casos"},
	"Cierre":                       {"Close", "Fechamento"},
	"Clientes":                     {"Customers", "Clientes"},
	"Contratos":                    {"Contracts", "Contratos"},
	"Controles y pruebas":          {"Controls and tests", "Controles e testes"},
	"Cumplimiento":                 {"Compliance", "Conformidade"},
	"Dirección":                    {"Management", "Diretoria"},
	"Entregas":                     {"Deliveries", "Entregas"},
	"Evaluaciones":                 {"Evaluations", "Avaliações"},
	"Extractos y posición de caja": {"Statements and cash position", "Extratos e posição de caixa"},
	"Facturas y recepciones":       {"Invoices and receipts", "Faturas e recebimentos"},
	"Hallazgos y acciones":         {"Findings and actions", "Achados e ações"},
	"Impuestos":                    {"Taxes", "Impostos"},
	"Inspecciones":                 {"Inspections", "Inspeções"},
	"Inventario":                   {"Inventory", "Inventário"},
	"Nómina":                       {"Payroll", "Folha de pagamento"},
	"Pagos y lotes":                {"Payments and batches", "Pagamentos e lotes"},
	"Plan de auditoría":            {"Audit plan", "Plano de auditoria"},
	"Políticas":                    {"Policies", "Políticas"},
	"Procedimientos vigentes":      {"Current procedures", "Procedimentos vigentes"},
	"Procedimientos":               {"Procedures", "Procedimentos"},
	"Pronóstico de caja":           {"Cash forecast", "Previsão de caixa"},
	"Proveedores":                  {"Suppliers", "Fornecedores"},
	"Runbooks":                     {"Runbooks", "Runbooks"},
	"Seguimiento comercial":        {"Sales follow-up", "Acompanhamento comercial"},
	"Vencimientos":                 {"Due dates", "Vencimentos"},
	"Órdenes de compra":            {"Purchase orders", "Ordens de compra"},
}

// FolderName is the name of a template folder in a language (es, en, pt).
func FolderName(es, loc string) string {
	n, ok := folderNames[es]
	if !ok {
		return es
	}
	switch Loc(loc) {
	case "en":
		return n[0]
	case "pt":
		return n[1]
	}
	return es
}
