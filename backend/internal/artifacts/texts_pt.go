package artifacts

// Portuguese (Brazil) texts of the templates and of the version summaries, keyed by the Spanish text: a text with no
// entry reads in Spanish, like everywhere else.
var ptTexts = map[string]string{
	"7. Penalidades: la penalidad será del 10% del monto mensual.": "7. Penalidades: a penalidade será de 10% do valor mensal.",
	"Actualización del agente":                                     "Atualização do agente",
	"Alcance, inversión y calendario.":                             "Escopo, investimento e cronograma.",
	"Cambio neto":                                                  "Variação líquida",
	"Cheques pendientes":                                           "Cheques pendentes",
	"Comentario":                                                   "Comentário",
	"Concepto":                                                     "Descrição",
	"Conciliación":                                                 "Conciliação",
	"Contratar 2 personas":                                         "Contratar 2 pessoas",
	"Contrato de servicios":                                        "Contrato de serviços",
	"Costo de ventas":                                              "Custo das vendas",
	"Cuentas por cobrar":                                           "Contas a receber",
	"Cuentas por pagar":                                            "Contas a pagar",
	"Depósitos en tránsito":                                        "Depósitos em trânsito",
	"Detalle":                                                      "Detalhe",
	"Deuda":                                                        "Dívida",
	"Documento sin título":                                         "Documento sem título",
	"Edición manual (fusionada)":                                   "Edição manual (mesclada)",
	"Edición manual":                                               "Edição manual",
	"Efectivo":                                                     "Caixa",
	"En curso":                                                     "Em andamento",
	"Evidencia":                                                    "Evidências",
	"Extracto bancario":                                            "Extrato bancário",
	"Extracto":                                                     "Extrato",
	"Flujo de financiamiento":                                      "Fluxo de financiamento",
	"Flujo de inversión":                                           "Fluxo de investimento",
	"Flujo operativo":                                              "Fluxo operacional",
	"Gastos operativos":                                            "Despesas operacionais",
	"Gráfica":                                                      "Gráfico",
	"Hallazgo":                                                     "Achado",
	"Hallazgos":                                                    "Achados",
	"Hecho":                                                        "Concluído",
	"Hoja 1":                                                       "Planilha 1",
	"Impuestos":                                                    "Impostos",
	"Ingresos":                                                     "Receitas",
	"Intereses":                                                    "Juros",
	"Inventario":                                                   "Estoque",
	"Las partes acuerdan lo siguiente.":                            "As partes acordam o seguinte.",
	"Los estados se preparan con base en devengado.": "As demonstrações são preparadas pelo regime de competência.",
	"Monto":                      "Valor",
	"Nombre":                     "Nome",
	"Nota":                       "Observação",
	"Otros gastos":               "Outras despesas",
	"PDF subido: ":               "PDF enviado: ",
	"Pasivo + capital":           "Passivo + patrimônio",
	"Penalidad desproporcionada": "Penalidade desproporcional",
	"Pendientes":                 "Pendentes",
	"Políticas contables":        "Políticas contábeis",
	"Por hacer":                  "A fazer",
	"Propuesta aceptada":         "Proposta aceita",
	"Propuesta comercial":        "Proposta comercial",
	"Recalculado por un cambio en una fuente": "Recalculado por uma mudança em uma fonte",
	"Recomendaciones":                         "Recomendações",
	"Recomendación":                           "Recomendação",
	"Renta":                                   "Aluguel",
	"Resumen":                                 "Resumo",
	"Riesgo":                                  "Risco",
	"Saldo según banco":                       "Saldo segundo o banco",
	"Severidad":                               "Gravidade",
	"Sin título":                              "Sem título",
	"Sueldos":                                 "Salários",
	"Total activos":                           "Total do ativo",
	"Utilidad bruta":                          "Lucro bruto",
	"Utilidad neta":                           "Lucro líquido",
	"Utilidad operativa":                      "Lucro operacional",
	"Versión inicial":                         "Versão inicial",
	"Versión restaurada":                      "Versão restaurada",

	// template titles
	"Conciliación bancaria":    "Conciliação bancária",
	"Estado de resultados":     "Demonstração de resultados",
	"Balance general":          "Balanço patrimonial",
	"Flujo de efectivo":        "Fluxo de caixa",
	"Matriz de riesgos":        "Matriz de riscos",
	"Pipeline de ventas":       "Funil de vendas",
	"Checklist de operación":   "Checklist de operação",
	"Tablero de KPIs":          "Painel de KPIs",
	"Bandeja del día":          "Caixa de entrada do dia",
	"Pipeline de contratación": "Funil de contratação",
}

// Lp is L with a Portuguese text written by hand, for texts that carry numbers or names.
func Lp(locale, es, en, pt string) string {
	switch locale {
	case "en":
		return en
	case "pt":
		return pt
	}
	return es
}

// ptOf is the Portuguese text of a Spanish one (the Spanish text when none was written).
func ptOf(es string) string {
	if v, ok := ptTexts[es]; ok {
		return v
	}
	return es
}
