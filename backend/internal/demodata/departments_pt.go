package demodata

import (
	"fmt"
	"strings"

	"aiworkforce/backend/internal/officedoc"
)

// Portuguese (Brazil) practice sets (see departments.go): the same files, structure, numbers and planted differences as the
// Spanish base, written in natural business Portuguese. Where a rule depends on the country the files say «confirme com seu assessor».

const practiceBannerPT = "DADOS DE EXEMPLO FICTÍCIOS: não correspondem a nenhuma empresa, pessoa ou operação real."

const practicePrefixPT = "exemplo_"

var deptGeneratorsPT = map[string]func(p Params) []File{
	"accounting":       genAccountingPracticePT,
	"procurement":      genProcurementPracticePT,
	"hr":               genHRPracticePT,
	"sales":            genSalesPracticePT,
	"support":          genSupportPracticePT,
	"legal":            genLegalPracticePT,
	"operations":       genOperationsPracticePT,
	"marketing":        genMarketingPracticePT,
	"it_support":       genITPracticePT,
	"direction":        genDirectionPracticePT,
	"treasury":         genTreasuryPracticePT,
	"compliance_audit": genComplianceAuditPracticePT,
	"quality_ehs":      genQualityEHSPracticePT,
}

func practiceReadmePT(files []File) string {
	var b strings.Builder
	b.WriteString("# Dados de exemplo para praticar\n\n" + practiceBannerPT + "\n\n")
	b.WriteString("Esta pasta é o «modo prática» do seu departamento: serve para testar cada pedido da primeira semana sem mexer nos seus arquivos reais. ")
	b.WriteString("Nada daqui entra nos relatórios nem nas métricas do seu departamento, e tudo se apaga de uma vez com «Remover os dados de exemplo».\n\n")
	b.WriteString("«Hoje» nestes dados é " + practiceNow + ".\n\n## O que há aqui\n")
	for _, f := range files {
		if f.Input != "" {
			b.WriteString("- Passo " + f.Input + ": `" + practicePrefixPT + strings.TrimPrefix(f.Name, practicePrefixPT) + "`\n")
		}
	}
	return b.String()
}

func mdDocPT(input, name, title string, lines ...string) File {
	return md(input, name, "# "+title+"\n\n"+practiceBannerPT+"\n\n"+strings.Join(lines, "\n")+"\n")
}

func bannerPT() officedoc.Block { return officedoc.Block{Type: "paragraph", Text: practiceBannerPT} }

// ---- Contabilidade ----

func genAccountingPracticePT(p Params) []File {
	r0 := newRNG(p, "dept-accounting")
	suppliers := []string{"Parafusos do Norte", "Papelaria Central", "Serviços Logísticos Andes", "Limpeza Total", "Tecnologia e Redes", "Móveis Ceiba", "Energia Verde", "Segurança Integral"}
	type po struct {
		id, sup       string
		units, price  int
		recv          int
		invAmount     cents
		hasPO         bool
		poAmountCents cents
	}
	var pos []po
	for i := 0; i < 12; i++ {
		u := 10 + r0.Intn(90)
		pr := 1500 + r0.Intn(9000)
		pos = append(pos, po{id: fmt.Sprintf("OC-%04d", 2301+i), sup: suppliers[i%len(suppliers)], units: u, price: pr, recv: u, hasPO: true})
		pos[i].poAmountCents = cents(u * pr)
		pos[i].invAmount = pos[i].poAmountCents
	}
	for _, i := range []int{2, 6, 9} { // invoice amount differs from the purchase order
		pos[i].invAmount += cents(500 + r0.Intn(4000))
	}
	for _, i := range []int{4, 10} { // fewer units received than invoiced
		pos[i].recv -= 3 + r0.Intn(5)
	}
	oc := [][]string{r("oc", "fornecedor", "unidades", "preco_unitario", "valor_oc")}
	rec := [][]string{r("oc", "unidades_recebidas", "data_recebimento")}
	inv := [][]string{r("numero_nota", "fornecedor", "oc", "data", "subtotal", "imposto_16", "total")}
	for i, x := range pos {
		oc = append(oc, r(x.id, x.sup, fmt.Sprint(x.units), fmtC(cents(x.price)), fmtC(x.poAmountCents)))
		rec = append(rec, r(x.id, fmt.Sprint(x.recv), fmt.Sprintf("2026-11-%02d", 3+i)))
		iva := frac(x.invAmount, 0.16)
		inv = append(inv, r(fmt.Sprintf("NF-%05d", 8100+i), x.sup, x.id, fmt.Sprintf("2026-11-%02d", 5+i), fmtC(x.invAmount), fmtC(iva), fmtC(x.invAmount+iva)))
	}
	inv = append(inv, r("NF-08113", "Consultores Associados Delta", "", "2026-11-28", "12500.00", "2000.00", "14500.00")) // no purchase order
	type mv struct {
		date, ref, concept string
		amt                cents
	}
	var common []mv
	for i := 0; i < 14; i++ {
		a := between(r0, 80_000, 2_400_000)
		if i%3 == 0 {
			a = -a
		}
		common = append(common, mv{fmt.Sprintf("2026-11-%02d", 2+i*2), fmt.Sprintf("REF%04d", 4100+i), []string{"Recebimento de cliente", "Pagamento a fornecedor", "Tarifa bancária", "Transferência"}[i%4], a})
	}
	bankOnly := []mv{{"2026-11-27", "REF9001", "Tarifa de manutenção de conta", -4_500}, {"2026-11-28", "REF9002", "Rendimento a favor", 1_820}, {"2026-11-29", "REF9003", "Débito automático sem lançamento", -38_900}, {"2026-11-30", "REF9004", "Depósito não identificado", 250_000}}
	ledgerOnly := []mv{{"2026-11-26", "CHQ0071", "Cheque 71 em trânsito", -120_000}, {"2026-11-27", "CHQ0072", "Cheque 72 em trânsito", -64_000}, {"2026-11-30", "DEP0310", "Depósito em trânsito", 310_000}}
	opening := cents(18_500_000)
	bank := [][]string{r("data", "referencia", "historico", "valor", "saldo")}
	ledger := [][]string{r("data", "referencia", "historico", "valor")}
	bal := opening
	for _, m := range append(append([]mv{}, common...), bankOnly...) {
		bal += m.amt
		bank = append(bank, r(m.date, m.ref, m.concept, fmtC(m.amt), fmtC(bal)))
	}
	for _, m := range append(append([]mv{}, common...), ledgerOnly...) {
		ledger = append(ledger, r(m.date, m.ref, m.concept, fmtC(m.amt)))
	}
	accounts := []string{"Salários e ordenados", "Aluguel de escritórios", "Serviços de TI", "Publicidade", "Viagens e deslocamentos", "Manutenção", "Honorários profissionais", "Seguros", "Material de escritório", "Treinamento", "Telefonia", "Energia", "Fretes", "Software", "Limpeza"}
	bud := officedoc.Sheet{Name: "Orçamento vs realizado", Columns: []officedoc.Column{{Header: "conta"}, {Header: "orcamento", Type: officedoc.TypeCurrency}, {Header: "realizado", Type: officedoc.TypeCurrency}, {Header: "variacao", Type: officedoc.TypeCurrency}}}
	budCSV := [][]string{r("conta", "orcamento", "realizado", "variacao")}
	for i, a := range accounts {
		b := between(r0, 4_000_000, 60_000_000)
		real := b + cents(float64(b)*(float64(i%5)-2)*0.045) + cents(r0.Intn(150_000))
		bud.Rows = append(bud.Rows, anyRow(a, float64(b)/100, float64(real)/100, float64(real-b)/100))
		budCSV = append(budCSV, r(a, fmtC(b), fmtC(real), fmtC(real-b)))
	}
	return []File{
		rowsCSV("1", "notas_recebidas.csv", inv),
		rowsCSV("2", "ordens_de_compra.csv", oc),
		rowsCSV("2", "recebimentos.csv", rec),
		mdDocPT("3", "checklist_fechamento_anterior.md", "Checklist do fechamento de outubro (exemplo)",
			"- [x] Conciliar bancos (responsável: Marta Vieira, dia 2)", "- [x] Registrar provisões de folha e serviços (Raul Ortega, dia 2)",
			"- [x] Fechar contas a pagar e receber notas pendentes (Ana Salgado, dia 3)", "- [x] Depreciação e amortização (Raul Ortega, dia 3)",
			"- [ ] Conciliação intercompanhia (Marta Vieira, dia 4): ficou pendente em outubro", "- [x] Revisão das variações contra o orçamento (Controller, dia 4)",
			"- [x] Impostos do mês: preparar o cálculo para revisão (Ana Salgado, dia 5)", "- [x] Aprovação final do fechamento (Controller, dia 6)", "",
			"Calendário fiscal do mês (de exemplo, **confirme com seu assessor** as datas do seu país): apuração mensal de impostos no dia 17; meta de fechamento contábil: 6 dias úteis."),
		officeFile("4", "orcamento_vs_realizado.xlsx", officedoc.Doc{Title: "Orçamento vs realizado, novembro (exemplo)", Sheets: []officedoc.Sheet{bud}}),
		rowsCSV("4", "orcamento_vs_realizado.csv", budCSV),
		rowsCSV("5", "extrato_bancario.csv", bank),
		rowsCSV("5", "razao_bancos.csv", ledger),
	}
}

// ---- Compras ----

func genProcurementPracticePT(p Params) []File {
	r0 := newRNG(p, "dept-procurement")
	type quote struct {
		sup      string
		lead     int
		pay      string
		warranty string
		unit     []int
	}
	items := []string{"Cadeira ergonômica modelo E2", "Mesa ajustável 140 cm", "Arquivo de aço de 4 gavetas"}
	qty := []int{40, 25, 12}
	quotes := []quote{
		{"Móveis Ceiba", 15, "30 dias", "24 meses", []int{2450, 4890, 1980}},
		{"Escritórios do Vale", 22, "45 dias", "12 meses", []int{2290, 5120, 1850}},
		{"Móveis Corporativos Andina", 10, "à vista", "36 meses", []int{2780, 4650, 2140}},
	}
	var out []File
	for i, q := range quotes {
		var total int
		var lines []string
		for k, it := range items {
			sub := qty[k] * q.unit[k]
			total += sub
			lines = append(lines, fmt.Sprintf("%s: %d unidades a %d cada, subtotal %d", it, qty[k], q.unit[k], sub))
		}
		d := officedoc.Doc{Title: "Cotação " + fmt.Sprintf("COT-%d", 7100+i) + " - " + q.sup, Blocks: []officedoc.Block{
			bannerPT(),
			{Type: "paragraph", Text: "Fornecedor: " + q.sup + ". Data: 2026-12-02. Validade da proposta: 30 dias."},
			{Type: "bullets", Items: lines},
			{Type: "paragraph", Text: fmt.Sprintf("Total sem impostos: %d. Prazo de entrega: %d dias. Condições de pagamento: %s. Garantia: %s.", total, q.lead, q.pay, q.warranty)},
		}}
		out = append(out, officeFile("1", fmt.Sprintf("cotacao_%c_%s.pdf", 'a'+i, slug(q.sup)), d))
	}
	out = append(out,
		mdDocPT("2", "requisicao.md", "Requisição REQ-0457 (exemplo)",
			"- Solicitante: Júlia Rendon, Operações (centro de custo 3100)", "- Necessidade: 40 cadeiras ergonômicas, 25 mesas ajustáveis e 12 arquivos para a nova fábrica, necessários em 5 semanas.",
			"- Orçamento aprovado: 270 000 sem impostos.", "- Critérios da área: garantia mínima de 24 meses, entrega no local, instalação incluída.", "- Fornecedores sugeridos: os da pasta de fornecedores aprovados."),
	)
	contracts := [][]string{r("fornecedor", "categoria", "preco_unitario_acordado", "vigencia_ate")}
	orders := [][]string{r("oc", "fornecedor", "categoria", "preco_unitario", "unidades", "contrato_marco")}
	cats := []struct {
		sup, cat string
		price    int
	}{{"Papelaria Central", "papel A4 caixa com 10 resmas", 890}, {"Limpeza Total", "galão de desinfetante 20 l", 640}, {"Tecnologia e Redes", "cabo de rede cat6 305 m", 2100}, {"Segurança Integral", "colete refletivo", 185}}
	for _, c := range cats {
		contracts = append(contracts, r(c.sup, c.cat, fmt.Sprint(c.price), "2027-06-30"))
	}
	for i := 0; i < 10; i++ {
		c := cats[i%len(cats)]
		price, frame := c.price, "sim"
		sup := c.sup
		if i == 3 { // outside the contract: other supplier, no framework
			sup, frame = "Distribuidora Rápida", "não"
			price = c.price + 140
		}
		if i == 7 { // the supplier of the contract at a price above the agreed one
			price, frame = c.price+95, "sim"
		}
		orders = append(orders, r(fmt.Sprintf("OC-%04d", 3300+i), sup, c.cat, fmt.Sprint(price), fmt.Sprint(5+r0.Intn(40)), frame))
	}
	out = append(out, rowsCSV("3", "ordens_do_mes.csv", orders), rowsCSV("3", "contratos_marco.csv", contracts))
	open := [][]string{r("oc", "fornecedor", "data_prometida", "valor", "situacao", "responsavel")}
	for i := 0; i < 9; i++ {
		d := 2 + i*3
		open = append(open, r(fmt.Sprintf("OC-%04d", 3100+i*7), []string{"Móveis Ceiba", "Papelaria Central", "Energia Verde", "Serviços Logísticos Andes"}[i%4], fmt.Sprintf("2026-12-%02d", d), fmtC(between(r0, 500_000, 9_000_000)), []string{"aberta", "parcial", "aberta"}[i%3], []string{"Júlia Rendon", "Pedro Alarcão"}[i%2]))
	}
	out = append(out, rowsCSV("4", "ocs_abertas.csv", open))
	out = append(out, mdDocPT("5", "documentos_do_fornecedor.md", "Dossiê da Serviços Logísticos Andes (exemplo)",
		"- Comprovante de situação cadastral: apresentado, vigente.", "- Certidão de regularidade fiscal: data 2026-08-14 (costuma-se exigir no máximo 3 meses de antiguidade: confirme com seu assessor).",
		"- Apólice de seguro de responsabilidade civil: vence em 2027-02-28.", "- Certificação de qualidade: vence em 2026-12-31.", "- Acordo de confidencialidade: assinado em 2025-05-10, vigência de 3 anos.",
		"- Comprovante de dados bancários: **faltando**.", "- Referências comerciais: 2 de 3 apresentadas.", "- Cadastro no catálogo de fornecedores: pendente até chegarem os documentos que faltam."))
	return out
}

// ---- Recursos Humanos ----

func genHRPracticePT(p Params) []File {
	cv := func(name, years, edu, exp, skills string) string {
		return "- Nome: " + name + "\n- Experiência: " + years + " anos\n- Formação: " + edu + "\n- Trajetória: " + exp + "\n- Ferramentas: " + skills
	}
	sys := [][]string{r("sistema", "para_que_serve", "afeta_pessoas", "decide_ou_apoia", "fornecedor", "supervisao_humana")}
	for _, s := range [][]string{
		r("Triagem de currículos", "Ordena candidaturas pela aderência à vaga", "sim, candidatos", "apoia", "Fornecedor fictício Talentia", "Uma pessoa de seleção decide cada etapa"),
		r("Assistente de políticas internas", "Responde dúvidas sobre férias e benefícios", "sim, colaboradores", "apoia", "Plataforma de agentes", "Cita a política; o RH revisa casos duvidosos"),
		r("Análise de rotatividade", "Prevê desligamentos por área", "sim, colaboradores", "apoia", "Fornecedor fictício Datum", "Apenas relatórios agregados"),
		r("Chat de suporte da folha", "Responde dúvidas sobre holerites", "sim, colaboradores", "apoia", "Plataforma de agentes", "A folha revisa cada correção"),
	} {
		sys = append(sys, s)
	}
	cut := [][]string{r("item", "periodicidade", "data_de_corte", "data_de_pagamento", "responsavel"),
		r("Folha quinzenal", "quinzenal", "2026-12-12", "2026-12-15", "Folha de pagamento"), r("Folha quinzenal", "quinzenal", "2026-12-27", "2026-12-30", "Folha de pagamento"),
		r("13º salário ou gratificação de fim de ano (conforme seu país)", "anual", "2026-12-10", "2026-12-18", "Folha de pagamento"), r("Admissões e desligamentos na previdência", "por evento", "5 dias úteis a partir do evento (confirme com seu assessor)", "", "Administração de pessoal"),
		r("Fechamento das ocorrências do mês", "mensal", "2026-12-24", "", "Administração de pessoal"), r("Contribuição previdenciária do mês", "mensal", "2027-01-17", "2027-01-17", "Folha de pagamento"),
	}
	return []File{
		mdDocPT("1", "perfil_da_vaga.md", "Perfil: Analista de contas a pagar (exemplo)",
			"- Área: Finanças › Contas a pagar. Reporta-se a: Responsável de contas a pagar.", "- Missão: lançar e conciliar notas de fornecedores nacionais e preparar o lote de pagamentos.",
			"- Requisitos: 2 anos de experiência em contas a pagar; domínio avançado de planilhas; experiência com conciliações.", "- Desejável: experiência em sistemas contábeis; inglês intermediário.",
			"- Modalidade: híbrida, 3 dias no escritório. Faixa salarial aprovada: 14 000 a 18 000 mensais brutos.", "- Importante: o anúncio deve usar linguagem neutra e mostrar a faixa salarial; não pergunte o salário anterior (confirme com seu assessor a regra do seu país)."),
		mdDocPT("2", "requisitos_da_vaga.md", "Requisitos para comparar candidaturas (exemplo)",
			"1. Experiência em contas a pagar (mínimo de 2 anos).", "2. Conciliações bancárias ou de fornecedores.", "3. Planilhas avançadas.", "4. Disponibilidade para o fechamento mensal.", "", "Regra: a ficha comparável resume cada candidatura em relação a estes requisitos; **quem decide é uma pessoa de seleção**, nunca o agente. Não se usam dados como idade, estado civil ou foto."),
		mdDocPT("2", "cv_candidata_a.md", "Candidata A (fictícia)", cv("Lúcia Ferreira Prado", "4", "Bacharelado em Ciências Contábeis", "Contas a pagar em uma distribuidora de médio porte; conciliações de fornecedores", "planilhas avançadas, sistema contábil, conciliações")),
		mdDocPT("2", "cv_candidato_b.md", "Candidato B (fictício)", cv("André Molina Ribas", "1", "Técnico em Administração", "Auxiliar administrativo; digitação de notas fiscais", "planilhas intermediárias")),
		mdDocPT("2", "cv_candidata_c.md", "Candidata C (fictícia)", cv("Camila Soares Navarro", "7", "Bacharelado em Administração e mestrado em finanças", "Responsável por tesouraria e contas a pagar em uma indústria; fechamentos mensais", "planilhas avançadas, ERP, conciliações, fechamento")),
		mdDocPT("3", "politicas_rh.md", "Políticas internas de RH (exemplo)",
			"## Política de férias (POL-RH-03)", "As férias são solicitadas com 15 dias de antecedência ao gestor. Podem ser divididas em períodos de no mínimo 3 dias. O saldo é consultado no portal do colaborador. Os dias mínimos por lei dependem do país: **confirme com seu assessor**.",
			"", "## Política de trabalho híbrido (POL-RH-07)", "Três dias no escritório e dois remotos por semana, combinados com o gestor. Exceções por motivo de saúde são tratadas com o RH.",
			"", "## Política de despesas de viagem (POL-FI-02)", "As viagens são aprovadas antes da compra. Hospedagem de até 1 800 por noite em cidades de nível A e 1 300 nas demais."),
		rowsCSV("3", "perguntas_dos_colaboradores.csv", [][]string{r("pergunta"), r("Com quantos dias de antecedência devo pedir minhas férias?"), r("Posso dividir minhas férias em vários períodos?"), r("Quantos dias posso trabalhar de casa?"), r("Quanto é reembolsado de hospedagem em uma viagem a uma cidade pequena?")}),
		rowsCSV("4", "datas_de_corte.csv", cut),
		rowsCSV("5", "inventario_sistemas_ia.csv", sys),
		mdDocPT("5", "nota_representacao.md", "Nota para o relatório à representação dos trabalhadores (exemplo)",
			"Em alguns países, a obrigação de informar a representação dos trabalhadores sobre algoritmos ou sistemas de IA que afetam decisões trabalhistas (por exemplo, o art. 64.4.d do Estatuto dos Trabalhadores na Espanha) é um exemplo de regra que **depende do país e do acordo coletivo: confirme com seu assessor** antes de usar o rascunho."),
	}
}

// ---- Vendas ----

func genSalesPracticePT(p Params) []File {
	prices := [][]string{r("produto", "descricao", "preco_de_tabela", "desconto_maximo_sem_aprovacao_pct")}
	for _, x := range []struct {
		n, d string
		pr   int
	}{{"Licença Plataforma Pro", "licença anual para 25 usuários", 48000}, {"Módulo de Análise", "complemento anual", 18500}, {"Implantação padrão", "40 horas de consultoria", 22000}, {"Suporte Premium", "suporte 24x7 anual", 9500}} {
		prices = append(prices, r(x.n, x.d, fmt.Sprint(x.pr), "10"))
	}
	opps := [][]string{r("oportunidade", "conta", "etapa", "valor", "fechamento_previsto", "ultima_atividade", "dias_sem_atividade")}
	for i, o := range []struct {
		n, c, e string
		m, days int
	}{{"Renovação 2027", "Grupo Hoteleiro Brisa", "negociação", 96000, 3}, {"Ampliação de licenças", "Construtora Lomas", "proposta", 54000, 21}, {"Piloto de análise", "Clínicas Vértice", "qualificação", 18500, 34}, {"Implantação fase 2", "Têxtil Pampa", "proposta", 71000, 12}, {"Novo contrato-marco", "Logística Delta", "negociação", 128000, 27}, {"Suporte Premium", "Alimentos Cima", "qualificação", 9500, 45}} {
		last := 15 - o.days
		var date string
		if last <= 0 {
			date = fmt.Sprintf("2026-11-%02d", 30+last)
		} else {
			date = fmt.Sprintf("2026-12-%02d", last)
		}
		opps = append(opps, r(fmt.Sprintf("OPP-%03d", 210+i), o.c, o.e, fmt.Sprint(o.m), fmt.Sprintf("2027-%02d-15", 1+i%3), date, fmt.Sprint(o.days)))
	}
	return []File{
		mdDocPT("1", "conta_grupo_hoteleiro_brisa.md", "Conta: Grupo Hoteleiro Brisa (exemplo)",
			"- Setor: hotelaria, 14 hotéis em 3 países. Cliente desde 2023.", "- Contrato atual: Licença Plataforma Pro, vence em 2027-02-28. Faturamento anual: 96 000.",
			"- Contatos: Sofia Lacerda (diretora de operações, decide), Ivan Prieto (TI, técnico).", "- Última reunião (2026-12-10): pedem ampliar para 40 usuários e perguntam pelo módulo de análise; preocupa-os o prazo de implantação.",
			"- Chamados abertos: 1 de severidade média (integração de relatórios).", "- Risco: um concorrente apresentou uma proposta em novembro."),
		mdDocPT("2", "notas_de_reuniao.md", "Notas da reunião com a Construtora Lomas (exemplo)",
			"Participantes: Marcos Aguiar (compras), Daniela Rocha (obra), nosso executivo e o pré-vendas.", "- Têm interesse em ampliar de 25 para 60 usuários antes de março.", "- Pedem desconto por volume; é preciso revisar com a diretoria comercial.", "- Nossos compromissos: enviar a proposta na sexta e uma demonstração do módulo de análise na terça seguinte.", "- Compromissos deles: confirmar o orçamento e compartilhar o cronograma da obra."),
		mdDocPT("3", "transcricao_ligacao.md", "Transcrição da ligação com a Clínicas Vértice (exemplo)",
			"Executivo: Obrigado por nos receber novamente. Entendo que o piloto de análise interessa a vocês.", "Cliente: Sim, mas primeiro precisamos tratar com o jurídico a questão dos dados de pacientes. O orçamento é decidido pelo comitê em janeiro.",
			"Executivo: O que vocês precisam para que o comitê avalie?", "Cliente: Uma proposta com escopo de 3 meses e um caso parecido de outra clínica. Somos umas 600 pessoas.", "Executivo: Envio os dois esta semana e agendamos uma ligação com o jurídico para a primeira quinzena de janeiro.",
			"", "Campos do CRM a propor: etapa, próximo passo com data, decisor, orçamento estimado, riscos."),
		rowsCSV("4", "lista_de_precos.csv", prices),
		mdDocPT("4", "requisitos_do_cliente.md", "Requisitos da Construtora Lomas (exemplo)",
			"- 60 usuários da Plataforma Pro (hoje têm 25).", "- Módulo de Análise incluído.", "- Implantação padrão (40 horas).", "- Suporte Premium.", "- Desconto solicitado: 18 %. **Regra de exemplo:** até 10 % é aprovado pelo executivo; acima desse percentual, pela diretoria comercial."),
		rowsCSV("5", "oportunidades.csv", opps),
	}
}

// ---- Atendimento ao cliente ----

func genSupportPracticePT(p Params) []File {
	tickets := [][]string{r("chamado", "cliente", "assunto", "mensagem")}
	for i, t := range []struct{ c, a, m string }{
		{"Mariana Ibarra", "Não consigo baixar minha nota fiscal", "Entro na minha conta e o botão de baixar a nota de novembro não faz nada. Preciso dela para amanhã."},
		{"Loja da Esquina", "Cobrança em duplicidade", "Cobraram duas vezes o plano mensal no dia 3. Preciso do estorno de uma delas."},
		{"Rodolfo Pinheiro", "Trocar o e-mail da minha conta", "Mudei de empresa e quero trocar o e-mail com que acesso. Como faço?"},
		{"Farmácias do Sul", "O app fecha ao abrir relatórios", "Desde a atualização de ontem, o aplicativo fecha toda vez que abro o módulo de relatórios. Somos 12 usuários afetados."},
		{"Helena Quiroga", "Quero cancelar o serviço", "Quero cancelar minha assinatura no fim do mês. Ninguém respondeu no chat."},
		{"Ferragens Central", "Dúvida sobre o plano anual", "O plano anual inclui suporte por telefone? Há desconto para pagamento antecipado?"},
	} {
		tickets = append(tickets, r(fmt.Sprintf("CAS-%04d", 5200+i), t.c, t.a, t.m))
	}
	complaints := [][]string{r("reclamacao", "cliente", "canal", "data_recebimento", "prazo_interno_dias_uteis", "situacao")}
	for i, c := range []struct {
		cl, ch, d string
		plazo     int
	}{{"Mariana Ibarra", "e-mail", "2026-12-01", 15}, {"Loja da Esquina", "formulário web", "2026-12-04", 15}, {"Farmácias do Sul", "telefone", "2026-12-09", 10}, {"Helena Quiroga", "chat", "2026-12-11", 15}, {"Ferragens Central", "e-mail", "2026-11-20", 15}} {
		complaints = append(complaints, r(fmt.Sprintf("REC-%03d", 80+i), c.cl, c.ch, c.d, fmt.Sprint(c.plazo), "aberta"))
	}
	closed := [][]string{r("chamado", "tema", "pergunta_do_cliente", "solucao_aplicada", "vezes_no_mes")}
	for i, c := range []struct {
		t, q, s string
		n       int
	}{{"Notas fiscais", "Como baixo minha nota em PDF e XML?", "Menu Faturamento > Histórico > ícone de download; se não aparecer, gerar novamente pelo suporte.", 14}, {"Acesso", "Não recebo o e-mail para redefinir a senha", "Verificar a caixa de spam e conferir se o e-mail está escrito igual ao do cadastro; reenviar pelo painel.", 9}, {"Pagamentos", "Cobraram duas vezes", "Verificar no processador; se for duplicidade, o segundo valor é estornado em 5 a 10 dias úteis.", 6}} {
		closed = append(closed, r(fmt.Sprintf("CAS-%04d", 5000+i), c.t, c.q, c.s, fmt.Sprint(c.n)))
	}
	return []File{
		rowsCSV("1", "chamados.csv", tickets),
		mdDocPT("1", "base_de_conhecimento.md", "Base de conhecimento (exemplo)",
			"## KB-101 Baixar notas fiscais", "Faturamento > Histórico > ícone de download. Se o botão não responder, limpar o cache do navegador e tentar de novo; se persistir, escalar para o Faturamento.",
			"", "## KB-102 Cobranças em duplicidade", "Uma cobrança duplicada é estornada em 5 a 10 dias úteis após a verificação no processador de pagamentos. Não se promete o estorno sem que o Faturamento confirme a duplicidade.",
			"", "## KB-103 Troca de e-mail da conta", "A troca é feita pelo administrador da conta em Configurações > Usuários. Se for o único administrador, a identidade é validada com a área de segurança.",
			"", "## KB-104 Cancelamento do serviço", "O cancelamento é solicitado em Configurações > Assinatura ou por escrito; vale ao fim do período pago. Nunca se cancela sem confirmar com o titular."),
		mdDocPT("2", "conversa_longa.md", "Conversa do caso CAS-5100 (exemplo)",
			"**Seg 09:10, cliente:** Desde sexta não consigo emitir notas, aparece erro ao autorizar.", "**Seg 09:40, suporte:** Entendido, vou verificar.", "**Seg 11:00, suporte:** Vejo que o certificado da sua conta venceu. É preciso renová-lo no seu portal fiscal e enviá-lo.",
			"**Seg 15:20, cliente:** Já renovei, mas continua igual.", "**Ter 09:05, suporte:** Enviou o arquivo de chave errado. Mando as instruções.", "**Ter 12:30, cliente:** Já enviei certo, mas agora diz que o CNPJ não confere.",
			"**Ter 16:00, suporte:** Vou verificar com o Faturamento.", "**Qua 10:15, Faturamento:** O CNPJ da conta estava com um dígito errado desde o cadastro; corrigimos.", "**Qua 10:40, cliente:** Funciona, obrigado. Perdi dois dias de faturamento."),
		rowsCSV("3", "emails_recebidos.csv", [][]string{r("email", "de", "texto"),
			r("C-1", "pedro@exemplo.test", "Urgente: não consigo entrar no sistema e tenho fechamento hoje."), r("C-2", "ana@exemplo.test", "Gostaria de saber os preços do plano para 50 usuários."),
			r("C-3", "luis@exemplo.test", "Vou fazer uma reclamação formal: faz três semanas que espero meu reembolso."), r("C-4", "sara@exemplo.test", "Sugestão: seria útil exportar os relatórios em PDF."), r("C-5", "tomas@exemplo.test", "Apareceu uma cobrança que não reconheço no valor de 2 400.")}),
		rowsCSV("4", "reclamacoes.csv", complaints),
		mdDocPT("4", "prazos_de_exemplo.md", "Prazos internos de exemplo",
			"Estes prazos são apenas um exemplo para praticar. Os prazos legais de reclamações **dependem de cada país e do tipo de produto: confirme com seu assessor** e configure-os no seu departamento antes de usá-los.", "", "- Confirmação de recebimento: 2 dias úteis.", "- Resposta de mérito (exemplo): 15 dias úteis, 10 se a reclamação for sobre uma cobrança."),
		rowsCSV("5", "casos_encerrados.csv", closed),
	}
}

// ---- Jurídico ----

func genLegalPracticePT(p Params) []File {
	repo := [][]string{r("contrato", "contraparte", "tipo", "inicio", "vence", "renovacao_automatica", "aviso_previo_dias", "multa_por_rescisao_antecipada")}
	for _, c := range []struct {
		n, cp, t, ini, v, ren string
		av                    int
		pen                   string
	}{
		{"Serviços de limpeza", "Limpeza Total", "serviços", "2024-02-01", "2027-01-31", "sim", 60, "2 meses de serviço"},
		{"Licença de software de folha", "Folhas Digitais", "licença", "2023-12-15", "2026-12-14", "sim", 90, "nenhuma"},
		{"Locação de escritórios", "Imóveis do Parque", "locação", "2022-03-01", "2027-02-28", "não", 120, "6 meses de aluguel"},
		{"Acordo de confidencialidade com a Delta", "Logística Delta", "NDA", "2025-05-10", "2028-05-09", "não", 0, "nenhuma"},
		{"Manutenção de equipamentos", "Tecnologia e Redes", "serviços", "2025-03-01", "2027-03-01", "sim", 45, "1 mês de serviço"},
		{"Transporte de mercadorias", "Serviços Logísticos Andes", "serviços", "2025-04-01", "2027-03-14", "sim", 30, "nenhuma"},
	} {
		repo = append(repo, r(c.n, c.cp, c.t, c.ini, c.v, c.ren, fmt.Sprint(c.av), c.pen))
	}
	ops := [][]string{r("data", "cliente", "operacao", "valor", "meio_de_pagamento")}
	for i := 0; i < 8; i++ {
		m := 85_000 + i*47_300
		ops = append(ops, r(fmt.Sprintf("2026-11-%02d", 2+i*3), []string{"Construtora Lomas", "Investimentos Farol", "Pessoa física (venda de equipamento)", "Grupo Hoteleiro Brisa"}[i%4], []string{"venda de equipamento", "serviço", "venda de equipamento", "serviço"}[i%4], fmt.Sprint(m), []string{"transferência", "dinheiro", "transferência", "cheque"}[i%4]))
	}
	return []File{
		officeFile("1", "nda_recebido.docx", officedoc.Doc{Title: "Acordo de confidencialidade entre Indústrias Ceiba e Nortec Soluções (exemplo)", Blocks: []officedoc.Block{
			bannerPT(),
			{Type: "heading", Level: 2, Text: "1. Definição de informação confidencial"},
			{Type: "paragraph", Text: "Considera-se informação confidencial toda aquela que uma parte revele à outra, por qualquer meio, inclusive a que não esteja marcada como confidencial."},
			{Type: "heading", Level: 2, Text: "2. Vigência e sobrevivência"},
			{Type: "paragraph", Text: "O acordo dura cinco anos e as obrigações de confidencialidade sobrevivem de forma indefinida ao seu término."},
			{Type: "heading", Level: 2, Text: "3. Obrigações da parte receptora"},
			{Type: "paragraph", Text: "A parte receptora usará a informação somente para avaliar a relação comercial e poderá compartilhá-la com seus empregados, assessores e subcontratados sem necessidade de aviso."},
			{Type: "heading", Level: 2, Text: "4. Lei aplicável e foro"},
			{Type: "paragraph", Text: "O acordo é regido pelas leis de um país diferente do das Indústrias Ceiba e as disputas serão resolvidas nos tribunais da contraparte."},
			{Type: "heading", Level: 2, Text: "5. Indenização"},
			{Type: "paragraph", Text: "A parte receptora indenizará sem limite quaisquer danos diretos ou indiretos decorrentes do descumprimento."},
		}}),
		mdDocPT("1", "playbook_nda.md", "Playbook de NDA (exemplo)",
			"| Cláusula | Posição aceitável | Semáforo |", "|---|---|---|", "| Definição | Apenas informação marcada ou razoavelmente confidencial | vermelho se abranger tudo sem limite |", "| Vigência | Até 3 anos; sobrevivência até 5 anos | amarelo se a vigência passar de 3 anos |",
			"| Subcontratados | Somente com aviso e obrigações equivalentes | vermelho se não houver aviso |", "| Lei e foro | Nossa lei ou uma neutra | vermelho se for a da contraparte sem acordo do Jurídico |", "| Indenização | Limitada a danos diretos e com teto | vermelho se for ilimitada |",
			"", "Este playbook é um exemplo; as posições reais são definidas pela sua equipe jurídica e as regras de cada país **exigem confirmação com seu assessor**."),
		mdDocPT("2", "contrato_assinado_servicos.md", "Contrato de serviços de manutenção (exemplo)",
			"Entre Indústrias Ceiba e Tecnologia e Redes.", "- Cláusula 3: vigência de 24 meses a partir de 1º de março de 2025, com renovação automática por períodos de 12 meses salvo aviso com 45 dias de antecedência.", "- Cláusula 7: multa por rescisão antecipada de um mês de serviço.",
			"- Cláusula 9: nível de serviço: resposta em 4 horas úteis; se descumprido duas vezes no mês, desconto de 5 % da mensalidade.", "- Cláusula 11: lei aplicável a das Indústrias Ceiba."),
		rowsCSV("3", "repositorio_de_contratos.csv", repo),
		mdDocPT("4", "politicas_internas.md", "Políticas internas (exemplo)",
			"## Política de brindes e cortesias (POL-CU-02)", "Podem ser aceitas cortesias de até 100 por ocasião, que devem ser registradas no registro de brindes. Nunca em dinheiro.", "",
			"## Política de conflito de interesses (POL-CU-05)", "Toda pessoa deve declarar por escrito qualquer relação com fornecedores ou clientes. As declarações são revisadas todo ano."),
		mdDocPT("4", "pergunta_interna.md", "Pergunta interna recebida (exemplo)", "Um fornecedor nos convidou para um jogo de futebol com ingressos de 180 cada. Podemos aceitar? Estamos em processo de renovar o contrato dele."),
		rowsCSV("5", "operacoes_do_mes.csv", ops),
		mdDocPT("5", "nota_comunicacao_operacoes.md", "Nota sobre a comunicação de operações (exemplo)",
			"As comunicações de operações que superam certo valor (por exemplo, de prevenção à lavagem de dinheiro) têm **limites, formatos e prazos que dependem do país e do tipo de atividade: confirme com seu assessor**. Neste exemplo o agente apenas agrupa as operações do mês e marca as que precisariam de revisão."),
	}
}

// ---- Operações ----

func genOperationsPracticePT(p Params) []File {
	r0 := newRNG(p, "dept-operations")
	deliveries := [][]string{r("pedido", "cliente", "data_compromisso", "situacao", "motivo_de_risco", "valor")}
	for i, d := range []struct{ c, e, m string }{
		{"Alimentos Cima", "em trânsito", ""}, {"Têxtil Pampa", "atrasado", "caminhão quebrado, reprogramado para amanhã"}, {"Farmácias do Sul", "pendente de separação", "faltam 40 unidades do SKU-1105"},
		{"Construtora Lomas", "em trânsito", ""}, {"Grupo Hoteleiro Brisa", "retido", "documentação aduaneira incompleta"}, {"Logística Delta", "pendente de separação", "fornecedor com 5 dias de atraso"}, {"Clínicas Vértice", "entregue", ""},
	} {
		deliveries = append(deliveries, r(fmt.Sprintf("PED-%05d", 9100+i), d.c, fmt.Sprintf("2026-12-%02d", 14+i%4), d.e, d.m, fmt.Sprint(20_000+r0.Intn(180_000))))
	}
	stock := [][]string{r("sku", "descricao", "estoque", "vendas_ultimos_90_dias", "custo_unitario")}
	for i := 0; i < 20; i++ {
		sales := int(float64(5000)/float64(i+1)) + r0.Intn(40)
		stock = append(stock, r(fmt.Sprintf("SKU-%04d", 1100+i), fmt.Sprintf("Item de exemplo %02d", i+1), fmt.Sprint(20+r0.Intn(600)), fmt.Sprint(sales), fmt.Sprintf("%d.%02d", 5+r0.Intn(180), r0.Intn(100))))
	}
	fc := [][]string{r("sku", "demanda_prevista_mes", "pedidos_confirmados", "estoque_inicial", "producao_ou_compra_planejada")}
	for i := 0; i < 6; i++ {
		fc = append(fc, r(fmt.Sprintf("SKU-%04d", 1100+i), fmt.Sprint(800-i*90), fmt.Sprint(500-i*70), fmt.Sprint(300+r0.Intn(200)), fmt.Sprint(400+r0.Intn(300))))
	}
	master := [][]string{r("fornecedor", "sku_fornecedor", "descricao", "unidade", "email_contato")}
	master = append(master,
		r("Parafusos do Norte", "TN-100", "Parafuso sextavado 1/2 pol", "peça", "vendas@parafusos.exemplo.test"),
		r("Parafusos do Norte S.A.", "TN-100", "Parafuso sextavado 1/2 pol", "peça", ""),
		r("Papelaria Central", "PC-210", "Papel A4 caixa com 10 resmas", "caixa", "pedidos@papelaria.exemplo.test"),
		r("Papelaria Central", "PC-211", "", "caixa", "pedidos@papelaria.exemplo.test"),
		r("Energia Verde", "EV-001", "Pacote de baterias 12 V", "pacote", ""),
		r("Energia Verde Ltda", "EV-001", "Pacote de baterias 12V", "pacote", "contato@energiaverde.exemplo.test"),
		r("Limpeza Total", "LT-040", "Desinfetante 20 l", "", "vendas@limpeza.exemplo.test"))
	return []File{
		rowsCSV("1", "entregas_e_pedidos.csv", deliveries),
		mdDocPT("2", "ordem_de_embarque.md", "Ordem de embarque OE-2210 (exemplo)",
			"- Origem: Fábrica de Campinas. Destino: Centro de distribuição de Curitiba. Data de saída: 2026-12-16.", "- Transportadora: Serviços Logísticos Andes (caminhão de 10 t).", "- Mercadoria: 640 caixas de papel A4 (12 t), 25 paletes.", "- Valor declarado: 410 000.",
			"", "O documento de transporte exigido em cada país (por exemplo, o conhecimento de transporte eletrônico) e seus campos **dependem da rota e da norma vigente: confirme com seu assessor**. O agente apenas prepara o rascunho; uma pessoa o revisa."),
		rowsCSV("3", "estoque_e_vendas.csv", stock),
		rowsCSV("4", "previsao_e_plano.csv", fc),
		rowsCSV("5", "cadastro_de_fornecedores_e_sku.csv", master),
	}
}

// ---- Marketing ----

func genMarketingPracticePT(p Params) []File {
	metrics := [][]string{r("campanha", "canal", "investimento", "impressoes", "cliques", "conversoes")}
	for _, m := range []struct {
		c, ch   string
		i, n, k int
		v       int
	}{{"Lançamento Aurora", "busca paga", 42000, 610000, 18300, 410}, {"Lançamento Aurora", "redes sociais", 28000, 1250000, 22400, 190}, {"Lançamento Aurora", "e-mail", 3500, 84000, 6100, 330}, {"Fim de ano", "busca paga", 36000, 480000, 11200, 260}, {"Fim de ano", "redes sociais", 24000, 980000, 9800, 110}, {"Fim de ano", "e-mail", 3000, 79000, 4300, 240}} {
		metrics = append(metrics, r(m.c, m.ch, fmt.Sprint(m.i), fmt.Sprint(m.n), fmt.Sprint(m.k), fmt.Sprint(m.v)))
	}
	mentions := [][]string{r("data", "fonte", "texto")}
	for i, t := range []string{"Adorei o atendimento da Indústrias Ceiba, resolveram minha dúvida em minutos.", "Faz uma semana que espero resposta da Indústrias Ceiba, muito decepcionante.", "Vi o novo anúncio da Aurora, é verdade que economiza 40 % de energia?", "Bom produto, mas a entrega demorou o dobro do prometido.", "A Indústrias Ceiba patrocina o torneio local, que bom para a comunidade.", "O suporte me pediu os dados três vezes, péssimo."} {
		mentions = append(mentions, r(fmt.Sprintf("2026-12-%02d", 8+i), []string{"rede social", "fórum", "rede social", "avaliação", "imprensa local", "avaliação"}[i], t))
	}
	return []File{
		mdDocPT("1", "plano_de_campanhas.md", "Plano de campanhas do primeiro trimestre (exemplo)",
			"1. **Lançamento Aurora** (janeiro a março): e-mail, redes sociais, busca paga e release de imprensa. Meta: 1 200 demonstrações solicitadas.", "2. **Aniversário de clientes** (fevereiro): newsletter e redes. Meta: 300 renovações antecipadas.",
			"3. **Conteúdo educativo** (todo o trimestre): um post de blog por semana e um vídeo por mês.", "- Canais: e-mail, redes sociais, blog e imprensa. Responsável: Valéria Ortiz. Revisão do Jurídico para toda peça com números ou comparações."),
		mdDocPT("2", "manual_de_marca.md", "Manual de marca (exemplo)",
			"- Tom: próximo, claro e sem tecnicismos; tratamento por «você»; frases curtas.", "- Termos permitidos: «solução», «equipe», «clientes». Termos proibidos: «o melhor», «garantido», «revolucionário», «número um».", "- O logotipo não se estica nem se usa sobre fundos com pouco contraste.",
			"- Não se fazem comparações com outras marcas pelo nome.", "- Todo número precisa de uma fonte aprovada na pasta de afirmações."),
		mdDocPT("2", "peca_para_revisar.md", "Peça: anúncio de redes sociais (exemplo)",
			"**Aurora, o sistema revolucionário que garante economizar 40 % de energia na sua casa.**", "É melhor do que qualquer outra marca do mercado e já é usado por milhares de famílias. Compre hoje e receba resultados garantidos desde o primeiro mês!"),
		rowsCSV("3", "metricas_de_campanhas.csv", metrics),
		rowsCSV("4", "mencoes_da_semana.csv", mentions),
		mdDocPT("5", "texto_gerado_com_ia.md", "Texto do post do blog (rascunho gerado com IA, exemplo)",
			"## Cinco hábitos para reduzir o consumo de energia em casa", "Desligar os aparelhos em espera, aproveitar a luz natural, revisar a vedação das janelas, usar programadores de temperatura e comparar o consumo mês a mês ajudam a reduzir a conta sem mudar sua rotina.",
			"", "Notas internas: rascunho redigido com ajuda de IA; revisado por Valéria Ortiz em 2026-12-14; destinado ao blog público em um país da União Europeia (o aviso de conteúdo gerado com IA e seus prazos **dependem do país: confirme com seu assessor**)."),
	}
}

// ---- TI e help desk ----

func genITPracticePT(p Params) []File {
	r0 := newRNG(p, "dept-it")
	tickets := [][]string{r("chamado", "solicitante", "resumo")}
	for i, t := range []struct{ s, r string }{
		{"Rafael Nunes", "Não consigo conectar na VPN de casa desde ontem."}, {"Beatriz Cardoso", "Preciso de acesso somente leitura à pasta de Finanças por causa do fechamento."},
		{"Equipe de Vendas", "A impressora do 3º andar não imprime e há 8 pessoas esperando."}, {"Hugo Paredes", "Recebi um e-mail pedindo minha senha do banco, parece falso."},
		{"Marina Soares", "Meu notebook desliga sozinho quando está na docking."}, {"Diretoria", "O sistema de relatórios está fora do ar para toda a empresa."}, {"Ismael Torres", "Podem instalar o programa de design no meu equipamento?"},
	} {
		tickets = append(tickets, r(fmt.Sprintf("TKT-%05d", 31000+i), t.s, t.r))
	}
	month := [][]string{r("chamado", "categoria", "prioridade", "aberto", "primeira_resposta_min", "resolvido_horas", "sla_resolucao_horas", "reaberto")}
	sla := map[string]int{"P1": 4, "P2": 8, "P3": 24, "P4": 72}
	for i := 0; i < 30; i++ {
		pr := []string{"P3", "P3", "P2", "P4", "P3", "P1"}[i%6]
		res := 1 + r0.Intn(int(float64(sla[pr])*1.3)+1)
		month = append(month, r(fmt.Sprintf("TKT-%05d", 30500+i), []string{"acesso", "equipamento", "rede", "software", "conta"}[i%5], pr, fmt.Sprintf("2026-11-%02d", 1+i%28), fmt.Sprint(5+r0.Intn(90)), fmt.Sprint(res), fmt.Sprint(sla[pr]), []string{"não", "não", "não", "sim"}[i%4]))
	}
	return []File{
		rowsCSV("1", "chamados.csv", tickets),
		mdDocPT("2", "conversa_longa_chamado.md", "Chamado TKT-30871: e-mail lento (exemplo)",
			"**Dia 1, 08:30, usuário:** O e-mail demora muito para abrir desde segunda.", "**Dia 1, 10:00, suporte:** Reiniciei o cliente e limpei o cache; tente de novo.", "**Dia 1, 16:20, usuário:** Continua igual.",
			"**Dia 2, 09:00, suporte:** Vejo que a caixa postal tem 48 GB; é o limite recomendado.", "**Dia 2, 11:30, suporte:** Arquivei e-mails antigos no arquivo online. Peço para testar.", "**Dia 2, 14:00, usuário:** Melhorou, mas às vezes trava.",
			"**Dia 3, 10:10, rede:** Há perda de pacotes no switch do 2º andar; vamos programar a troca de porta.", "**Dia 3, 17:40, rede:** Porta trocada; o usuário confirma que já funciona."),
		mdDocPT("3", "chamado_resolvido.md", "Chamado TKT-30622 resolvido: VPN não conecta (exemplo)",
			"- Sintoma: o cliente VPN mostra «tempo esgotado».", "- Causa: o usuário estava com o horário do equipamento defasado e o certificado era rejeitado.", "- Solução: sincronizar o horário automático e reconectar.", "- Tempo de resolução: 25 minutos. Repete-se 3 vezes por mês."),
		mdDocPT("4", "notas_do_engenheiro.md", "Notas do engenheiro: renovar o certificado do portal (exemplo)",
			"entrar no servidor de certificados, gerar a solicitação com o nome do portal, mandar para a entidade emissora (demora cerca de 1 hora), instalar o certificado novo no balanceador, atenção: não reiniciar em horário comercial, testar abrindo o portal de fora, se falhar voltar o certificado anterior que fica guardado na pasta de backups, avisar o help desk."),
		rowsCSV("5", "chamados_do_mes.csv", month),
	}
}

// ---- Direção e PMO ----

func genDirectionPracticePT(p Params) []File {
	proj := [][]string{r("projeto", "responsavel", "avanco_pct", "avanco_esperado_pct", "orcamento_gasto_pct", "proximo_marco", "data_marco", "risco")}
	for _, x := range [][]string{
		r("Nova fábrica de Campinas", "Júlia Rendon", "62", "70", "68", "Instalação de maquinário", "2027-01-20", "Atraso na entrega do maquinário"),
		r("Migração do ERP", "Rodrigo Salinas", "40", "40", "38", "Teste integrado", "2027-02-10", "Dados mestres sem limpeza"),
		r("Programa de compliance", "Helena Castro", "85", "80", "70", "Auditoria interna", "2027-01-15", ""),
		r("Lançamento Aurora", "Valéria Ortiz", "55", "75", "80", "Campanha de lançamento", "2027-01-31", "Gasto acima do avanço"),
	} {
		proj = append(proj, x)
	}
	okr := [][]string{r("objetivo", "resultado_chave", "meta", "atual", "unidade")}
	for _, x := range [][]string{
		r("Crescer com os clientes atuais", "Retenção anual de clientes", "92", "90", "%"), r("Crescer com os clientes atuais", "Receita de ampliações", "4500000", "3900000", "reais"),
		r("Operar com eficiência", "Dias de fechamento contábil", "6", "7", "dias"), r("Operar com eficiência", "Entregas no prazo", "95", "93", "%"), r("Atrair talentos", "Tempo médio de contratação", "35", "41", "dias"),
	} {
		okr = append(okr, x)
	}
	commitments := [][]string{r("ata", "compromisso", "responsavel", "data_compromisso", "situacao")}
	for _, x := range [][]string{
		r("Comitê 2026-10-28", "Entregar o plano de contingência da fábrica", "Júlia Rendon", "2026-11-15", "pendente"),
		r("Comitê 2026-10-28", "Apresentar o orçamento do ERP", "Rodrigo Salinas", "2026-11-10", "cumprido"),
		r("Comitê 2026-11-18", "Definir o responsável pelos dados mestres", "Marta Vieira", "2026-12-01", "pendente"),
		r("Comitê 2026-11-18", "Revisar a política de descontos", "Diretoria comercial", "2026-12-10", "pendente"),
		r("Comitê 2026-12-02", "Enviar o plano de comunicação do lançamento", "Valéria Ortiz", "2026-12-20", "pendente"),
	} {
		commitments = append(commitments, x)
	}
	return []File{
		mdDocPT("1", "documento_longo.md", "Relatório de estratégia de expansão 2027 (exemplo)",
			"## 1. Resumo do mercado", "Segundo o estudo de mercado interno (anexo A, p. 4), o segmento de clientes médios cresceu 12 % em 2026 e representa 38 % da receita.", "",
			"## 2. Capacidade", "O anexo B (p. 9) estima que a fábrica atual chegará a 94 % de uso no segundo trimestre de 2027. A nova fábrica de Campinas (avanço de 62 %) acrescenta 40 % de capacidade.", "",
			"## 3. Riscos", "O atraso do maquinário poderia levar a abertura da fábrica para o terceiro trimestre (anexo C, p. 2). O relatório não traz estimativa do custo do atraso.", "",
			"## 4. Decisão solicitada", "Aprovar o investimento adicional de 12 milhões para acelerar a chegada do maquinário e confirmar a abertura no segundo trimestre."),
		mdDocPT("2", "transcricao_comite.md", "Transcrição do comitê executivo de 2 de dezembro (exemplo)",
			"Participantes: Helena (direção geral), Rodrigo (TI), Valéria (marketing), Júlia (operações), Marta (finanças).", "",
			"Helena: Vamos começar com o ERP. Rodrigo, como estamos?", "Rodrigo: No prazo, mas precisamos que alguém assuma a responsabilidade pelos dados mestres.", "Helena: Marta, você pode assumir? Combinado, a Marta assume e confirma na semana que vem.",
			"Júlia: O maquinário de Campinas está atrasado. Se não aprovarmos a antecipação até o dia 20, abrimos no terceiro trimestre.", "Helena: Marta, prepare o impacto da antecipação. E Júlia, me mande o plano de contingência.",
			"Valéria: Para o lançamento preciso do plano de comunicação aprovado; eu envio antes do Natal.", "Helena: Combinado. Fechamos o dia 20 como data limite para tudo."),
		rowsCSV("3", "compromissos_das_atas.csv", commitments),
		rowsCSV("4", "situacao_dos_projetos.csv", proj),
		rowsCSV("5", "okr_do_trimestre.csv", okr),
		mdDocPT("5", "pedido_da_diretoria.md", "Pedido da diretoria (exemplo)",
			"Prepare o pacote para o conselho de 20 de janeiro: pauta, resumo de cada ponto com sua decisão, situação dos OKR e dos quatro projetos e o investimento adicional da fábrica. Entregável em documento (a apresentação final é montada por uma pessoa)."),
	}
}
