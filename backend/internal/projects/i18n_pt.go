package projects

import "strings"

// Portuguese (Brazil) texts of the built-in templates and of what a project says while it runs (approvals, budget
// warning, copy suffix). A key with no text here reads in Spanish (see tr). The long catalogs (multinational group,
// cash close, giant templates, launch and input templates) still read in Spanish: see the report of this change.
var ptI18n = map[string]string{
	"proj.fc.name": "Fechamento financeiro do trimestre", "proj.fc.desc": "O contador monta o balanço patrimonial e, em paralelo, a demonstração de resultados; depois tudo é revisado e entregue.",
	"proj.fc.o1": "Preparar as informações contábeis", "proj.fc.w1": "Dados base", "proj.fc.n1": "Reunir o balancete de verificação", "proj.fc.n2": "Conciliar as contas bancárias",
	"proj.fc.o2": "Demonstrações financeiras", "proj.fc.w2": "Balanço patrimonial", "proj.fc.a1": "Classificar ativos e passivos", "proj.fc.a2": "Calcular o patrimônio líquido (usa o lucro líquido)",
	"proj.fc.a3": "Montar o balanço patrimonial", "proj.fc.a3s": "Confirmar o estoque físico", "proj.fc.w3": "Demonstração de resultados", "proj.fc.b1": "Consolidar as receitas",
	"proj.fc.b2": "Consolidar custos e despesas", "proj.fc.b3": "Calcular o lucro líquido", "proj.fc.b4": "Montar a demonstração de resultados", "proj.fc.o3": "Revisão e entrega",
	"proj.fc.w4": "Fechamento", "proj.fc.c1": "Conciliar o balanço com os resultados", "proj.fc.c2": "Revisar a conformidade fiscal", "proj.fc.g1": "Aprovação do responsável pelo fechamento",
	"proj.fc.c3":   "Redigir o relatório executivo",
	"proj.bo.name": "Abertura da filial {city}", "proj.bo.desc": "Licenças, equipe e lançamento de uma nova filial.", "proj.bo.param.city": "Cidade",
	"proj.bo.o1": "Imóvel e licenças em {city}", "proj.bo.w1": "Trâmites legais", "proj.bo.n1": "Listar as licenças exigidas em {city}", "proj.bo.n2": "Enviar o contrato de locação",
	"proj.bo.n3": "Aguardar a decisão sobre as licenças", "proj.bo.w2": "Imóvel e orçamento", "proj.bo.p1": "Avaliar o imóvel e a logística", "proj.bo.p2": "Orçar a adequação",
	"proj.bo.o2": "Equipe", "proj.bo.w3": "Contratação", "proj.bo.h1": "Definir perfis e vagas", "proj.bo.h2": "Recrutar e selecionar", "proj.bo.o3": "Lançamento",
	"proj.bo.w4": "Campanha de abertura", "proj.bo.m1": "Criar a campanha de abertura", "proj.bo.m2": "Filial pronta para abrir", "proj.bo.m3": "Consolidar o relatório de abertura",
	"proj.gen.name": "Projeto livre", "proj.gen.desc": "Plano genérico: pesquisar, executar e revisar.", "proj.gen.o1": "Entender e preparar: {goal}", "proj.gen.w1": "Pesquisa",
	"proj.gen.r1": "Pesquisar o contexto e os dados", "proj.gen.r2": "Avaliar a viabilidade operacional", "proj.gen.o2": "Executar", "proj.gen.w2": "Execução",
	"proj.gen.e1": "Elaborar a proposta principal", "proj.gen.e2": "Calcular o impacto financeiro", "proj.gen.o3": "Revisar e entregar", "proj.gen.w3": "Entrega",
	"proj.gen.v1": "Aprovar o plano", "proj.gen.v2": "Consolidar o relatório final",

	"pv.action.publish_statement": "Publicar: {node}", "pv.action.approve_close": "Aprovar: {node}", "pv.action.approve_plan": "Aprovar: {node}",
	"pv.action.send_contract": "Enviar: {node}", "pv.action.extend_budget": "Ampliar o orçamento do projeto (+25 %)", "pv.action.plan_change": "Mudança de plano: {node}", "pv.action.generic": "Aprovar: {node}",
	"pv.approval.details":       "Uma pessoa precisa autorizar esta tarefa antes que o projeto continue: {node}",
	"pv.approval.budgetDetails": "O projeto atingiu o limite de orçamento e está em pausa. Aprove uma ampliação de 25 % para continuar ou rejeite para cancelar o projeto.",
	"project.delegated":         "Delegado a partir de: {node}",
	"pv.suggest.reason":         "Tarefas sugeridas pelo agente ao concluir «{node}»",
	"pv.replan.reason":          "Replanejamento do ramo que falhou «{node}»",
	"pv.replan.fallbackTitle":   "Abordagem alternativa: {node}",
	"pv.planchange.details":     "Mudança proposta no plano em andamento: {summary}. Variação estimada de custo: {cost} USD.",
	"pv.budgetWarn.text":        "O projeto \"{name}\" já usou {pct} % do orçamento.",
	"tpl.copySuffix":            "(cópia)",
}

func init() {
	i18n["pt"] = ptI18n
}

// countriesPT are the country names of the multinational template in Portuguese, in the order of countries.
var countriesPT = []string{"México", "Colômbia", "Chile", "Peru", "Espanha", "Brasil", "Argentina", "Costa Rica", "Panamá",
	"Guatemala", "Equador", "Uruguai", "Estados Unidos", "Canadá", "Alemanha", "França", "Reino Unido",
	"Itália", "Portugal", "República Dominicana"}

// isPT tells whether a locale is Portuguese ("pt", "pt-BR").
func isPT(locale string) bool {
	l := strings.ToLower(strings.TrimSpace(locale))
	return l == "pt" || strings.HasPrefix(l, "pt-") || strings.HasPrefix(l, "pt_")
}
