package roles

import (
	"slices"
	"strings"

	"aiworkforce/backend/internal/domain"
)

// Professions (docs/architecture/equipos-oficinas.md §4 and §6): what a person answers to "what do you do?" at sign-up or
// in an invitation. A profession only SUGGESTS agents: the roles below are created for the person's organization when
// they join (always with the assistant), and nothing else is granted. A new organization no longer gets the 7 fixed
// agents; it starts with the agents of its people's work.

// Profession is one answer to "what do you do?".
type Profession struct {
	Key string
	// Roles are the role templates suggested for this work, the assistant excluded (SuggestedRoles adds it).
	Roles []string
	// teams is the default team (department) name per locale: es, en, pt.
	teams map[string]string
}

// AssistantRole is the role every organization keeps: it receives requests and coordinates the others.
const AssistantRole = "assistant"

// ProfessionOther is the answer for any other work: only the assistant.
const ProfessionOther = "other"

var professions = []Profession{
	{Key: "legal", Roles: []string{"legal"}, teams: map[string]string{"es": "Legal", "en": "Legal", "pt": "Jurídico"}},
	{Key: "sales", Roles: []string{"sales", "analyst"}, teams: map[string]string{"es": "Ventas", "en": "Sales", "pt": "Vendas"}},
	{Key: "accounting", Roles: []string{"accounting", "analyst"}, teams: map[string]string{"es": "Contabilidad", "en": "Accounting", "pt": "Contabilidade"}},
	// Marketing has its own specialty (brand voice, claims review, editorial calendar); the analyst measures the campaigns.
	{Key: "marketing", Roles: []string{"marketing", "analyst"}, teams: map[string]string{"es": "Marketing", "en": "Marketing", "pt": "Marketing"}},
	{Key: "operations", Roles: []string{"operations", "project_manager"}, teams: map[string]string{"es": "Operaciones", "en": "Operations", "pt": "Operações"}},
	// Procurement and customer support are departments of their own in a company (docs/superpowers/specs/
	// 2026-12-07-uso-corporativo-de-la-ia.md sec. 5 and 6): each has its own specialty (role template).
	{Key: "procurement", Roles: []string{"procurement"}, teams: map[string]string{"es": "Compras", "en": "Procurement", "pt": "Compras"}},
	{Key: "support", Roles: []string{"support"}, teams: map[string]string{"es": "Atención al cliente", "en": "Customer support", "pt": "Atendimento ao cliente"}},
	// IT and the service desk: tickets, joiner/mover/leaver access, change requests (CAB) and the asset inventory.
	{Key: "it_support", Roles: []string{"it_support"}, teams: map[string]string{"es": "TI y mesa de ayuda", "en": "IT and service desk", "pt": "TI e service desk"}},
	{Key: "hr", Roles: []string{"hr"}, teams: map[string]string{"es": "Recursos Humanos", "en": "People", "pt": "Recursos Humanos"}},
	{Key: "direction", Roles: []string{"analyst", "project_manager"}, teams: map[string]string{"es": "Dirección", "en": "Management", "pt": "Direção"}},
	// Treasury, compliance/risk/internal audit and quality/EHS are departments of a large company with their own work.
	{Key: "treasury", Roles: []string{"finance_treasury"}, teams: map[string]string{"es": "Tesorería", "en": "Treasury", "pt": "Tesouraria"}},
	{Key: "compliance_audit", Roles: []string{"internal_auditor"}, teams: map[string]string{"es": "Cumplimiento, riesgos y auditoría interna", "en": "Compliance, risk and internal audit", "pt": "Compliance, riscos e auditoria interna"}},
	{Key: "quality_ehs", Roles: []string{"quality_ehs"}, teams: map[string]string{"es": "Calidad y EHS", "en": "Quality and EHS", "pt": "Qualidade e EHS"}},
	{Key: "education", Roles: nil, teams: map[string]string{"es": "Capacitación", "en": "Training", "pt": "Treinamento"}},
	{Key: ProfessionOther, Roles: nil, teams: map[string]string{"es": "General", "en": "General", "pt": "Geral"}},
}

// Professions returns the catalog in the order the forms show it.
func Professions() []Profession { return slices.Clone(professions) }

// ProfessionOf returns a profession by key.
func ProfessionOf(key string) (Profession, bool) {
	for _, p := range professions {
		if p.Key == key {
			return p, true
		}
	}
	return Profession{}, false
}

// ValidProfession reports whether key is in the catalog.
func ValidProfession(key string) bool { _, ok := ProfessionOf(key); return ok }

// TeamName is the default name of a team of this profession (es, en, pt; Spanish otherwise).
func (p Profession) TeamName(loc string) string {
	l := strings.ToLower(loc)
	switch {
	case strings.HasPrefix(l, "en"):
		return p.teams["en"]
	case strings.HasPrefix(l, "pt"):
		return p.teams["pt"]
	}
	return p.teams["es"]
}

// officeFolders is the folder template of an office per profession and locale (es, en, pt). The professions that are not
// listed use defaultFolders.
var officeFolders = map[string]map[string][]string{
	"accounting": {
		"es": {"Clientes", "Proveedores", "Bancos y conciliaciones", "Impuestos", "Cierres mensuales", "Políticas"},
		"en": {"Clients", "Suppliers", "Banks and reconciliations", "Taxes", "Monthly closings", "Policies"},
		"pt": {"Clientes", "Fornecedores", "Bancos e conciliações", "Impostos", "Fechamentos mensais", "Políticas"},
	},
	"legal": {
		"es": {"Casos", "Contratos", "Plantillas de escritos", "Plazos", "Políticas"},
		"en": {"Cases", "Contracts", "Filing templates", "Deadlines", "Policies"},
		"pt": {"Casos", "Contratos", "Modelos de petições", "Prazos", "Políticas"},
	},
	"hr": {
		"es": {"Colaboradores", "Reclutamiento", "Planillas", "Políticas", "Capacitación"},
		"en": {"People", "Recruiting", "Payroll", "Policies", "Training"},
		"pt": {"Colaboradores", "Recrutamento", "Folha de pagamento", "Políticas", "Treinamento"},
	},
	"sales": {
		"es": {"Clientes", "Propuestas", "Cotizaciones", "Seguimiento comercial", "Políticas"},
		"en": {"Clients", "Proposals", "Quotes", "Sales follow-up", "Policies"},
		"pt": {"Clientes", "Propostas", "Cotações", "Acompanhamento comercial", "Políticas"},
	},
	"operations": {
		"es": {"Procedimientos", "Inventario", "Entregas", "Riesgos", "Políticas"},
		"en": {"Procedures", "Inventory", "Deliveries", "Risks", "Policies"},
		"pt": {"Procedimentos", "Estoque", "Entregas", "Riscos", "Políticas"},
	},
	"procurement": {
		"es": {"Proveedores", "Cotizaciones", "Órdenes de compra", "Facturas y recepciones", "Contratos", "Políticas"},
		"en": {"Suppliers", "Quotes", "Purchase orders", "Invoices and receipts", "Contracts", "Policies"},
		"pt": {"Fornecedores", "Cotações", "Ordens de compra", "Faturas e recebimentos", "Contratos", "Políticas"},
	},
	"support": {
		"es": {"Casos", "Base de conocimiento", "Plantillas de respuesta", "Escalamientos", "Políticas"},
		"en": {"Cases", "Knowledge base", "Reply templates", "Escalations", "Policies"},
		"pt": {"Casos", "Base de conhecimento", "Modelos de resposta", "Escalonamentos", "Políticas"},
	},
	"marketing": {
		"es": {"Manual de marca", "Calendario editorial", "Campañas", "Piezas para aprobar", "Afirmaciones aprobadas", "Políticas"},
		"en": {"Brand guide", "Editorial calendar", "Campaigns", "Pieces to approve", "Approved claims", "Policies"},
		"pt": {"Manual de marca", "Calendário editorial", "Campanhas", "Peças para aprovar", "Afirmações aprovadas", "Políticas"},
	},
	"it_support": {
		"es": {"Tickets", "Altas, cambios y bajas", "Solicitudes de cambio", "Inventario de activos", "Runbooks", "Políticas"},
		"en": {"Tickets", "Joiners, movers and leavers", "Change requests", "Asset inventory", "Runbooks", "Policies"},
		"pt": {"Tickets", "Admissões, mudanças e desligamentos", "Solicitações de mudança", "Inventário de ativos", "Runbooks", "Políticas"},
	},
	"direction": {
		"es": {"Paquetes del consejo", "Actas y acuerdos", "OKR", "Resúmenes ejecutivos", "Estatus de proyectos", "Políticas"},
		"en": {"Board packs", "Minutes and actions", "OKRs", "Executive summaries", "Project status", "Policies"},
		"pt": {"Pacotes do conselho", "Atas e ações", "OKRs", "Resumos executivos", "Status de projetos", "Políticas"},
	},
	"treasury": {
		"es": {"Extractos y posición de caja", "Pronóstico de caja", "Pagos y lotes", "Cuentas bancarias y poderes", "Divisas", "Políticas"},
		"en": {"Statements and cash position", "Cash forecast", "Payments and batches", "Bank accounts and signatories", "Foreign exchange", "Policies"},
		"pt": {"Extratos e posição de caixa", "Previsão de caixa", "Pagamentos e lotes", "Contas bancárias e procuradores", "Câmbio", "Políticas"},
	},
	"compliance_audit": {
		"es": {"Registro de riesgos", "Controles y pruebas", "Plan de auditoría", "Hallazgos y acciones", "Atestación de políticas", "Políticas"},
		"en": {"Risk register", "Controls and testing", "Audit plan", "Findings and actions", "Policy attestation", "Policies"},
		"pt": {"Registro de riscos", "Controles e testes", "Plano de auditoria", "Achados e ações", "Atestação de políticas", "Políticas"},
	},
	"quality_ehs": {
		"es": {"No conformidades y CAPA", "Incidentes", "Inspecciones", "Procedimientos vigentes", "Capacitación y competencias", "Políticas"},
		"en": {"Non-conformities and CAPA", "Incidents", "Inspections", "Procedures in force", "Training and competence", "Policies"},
		"pt": {"Não conformidades e CAPA", "Incidentes", "Inspeções", "Procedimentos vigentes", "Treinamento e competências", "Políticas"},
	},
	"education": {
		"es": {"Programas de capacitación", "Evaluaciones", "Rúbricas", "Resultados"},
		"en": {"Training programs", "Assessments", "Rubrics", "Results"},
		"pt": {"Programas de treinamento", "Avaliações", "Rubricas", "Resultados"},
	},
}

var defaultFolders = map[string][]string{
	"es": {"Documentos", "Políticas"},
	"en": {"Documents", "Policies"},
	"pt": {"Documentos", "Políticas"},
}

// Folders is the template of subfolders the office folder of this profession starts with (es, en, pt; Spanish
// otherwise). The returned slice is a copy.
func (p Profession) Folders(loc string) []string {
	l := strings.ToLower(loc)
	key := "es"
	switch {
	case strings.HasPrefix(l, "en"):
		key = "en"
	case strings.HasPrefix(l, "pt"):
		key = "pt"
	}
	byLoc, ok := officeFolders[p.Key]
	if !ok {
		byLoc = defaultFolders
	}
	return slices.Clone(byLoc[key])
}

// SuggestedRoles returns the roles a person of this profession starts with, the assistant last. An unknown or empty
// profession gets only the assistant.
func SuggestedRoles(profession string) []string {
	p, _ := ProfessionOf(profession)
	return append(slices.Clone(p.Roles), AssistantRole)
}

// SeedAgentsFor returns the seed agents (fixed id and name, as every organization used to get them) of the given roles,
// with their texts in the locale. Roles without a seed identity are skipped: they are hired like any template.
func SeedAgentsFor(roleIDs []string, loc string) []domain.Agent {
	ensure()
	var out []domain.Agent
	for _, id := range roleIDs {
		t, ok := byID[id]
		if !ok || t.Seed == nil {
			continue
		}
		a := Instantiate(t, loc, t.Seed.AgentID, t.Seed.Name)
		a.Autonomy = t.Autonomy.Default
		out = append(out, a)
	}
	return out
}
