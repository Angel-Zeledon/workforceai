"""Scripted content (Brazilian Portuguese) for SimulationEngine. Mirrors sim_content_en.py (same keys and structure)."""
from __future__ import annotations

PLANS: dict[str, dict] = {
    "new_client": {
        "objectives": [
            "Avaliar e fechar a proposta de $50.000 para o novo cliente",
            "Validar a rentabilidade real e os riscos jurídicos antes de enviar a proposta",
            "Confirmar que Operações consegue entregar com a capacidade atual",
        ],
        "tasks": [
            ("ventas", "sales", "Analisar o cliente e preparar a proposta",
             "Analisar o novo cliente (setor, porte, necessidades) e preparar a proposta comercial de $50.000. A proposta não é enviada sem aprovação.", []),
            ("legal", "legal", "Revisar o contrato e as cláusulas",
             "Revisar a minuta de contrato ligada à proposta: multas, propriedade intelectual, rescisão e responsabilidade.", ["ventas"]),
            ("contador", "accounting", "Calcular a margem real da proposta",
             "Calcular a margem real considerando custos diretos, comissões e prazos de pagamento; compará-la com os 31% orçados.", ["ventas"]),
            ("analista", "analyst", "Analisar a rentabilidade do cliente",
             "Analisar a rentabilidade esperada e o risco de concentração no cliente usando a margem real da Contabilidade.", ["ventas", "contador"]),
            ("operaciones", "operations", "Avaliar a capacidade operacional",
             "Avaliar se a equipe atual consegue cumprir o escopo e os prazos da proposta; estimar a necessidade de pessoal.", ["ventas"]),
        ],
        "questions": [],
    },
    "sales_drop": {
        "objectives": ["Entender por que as vendas caíram", "Identificar ações de recuperação comerciais e financeiras"],
        "tasks": [
            ("analista", "analyst", "Diagnosticar a queda das vendas",
             "Analisar a série de vendas por produto, canal e segmento para identificar a origem da queda.", []),
            ("ventas", "sales", "Revisar o funil e a conversão",
             "Revisar o funil, as taxas de conversão e os motivos de perda à luz do diagnóstico do Analista.", ["analista"]),
            ("contador", "accounting", "Medir o impacto no fluxo de caixa",
             "Quantificar o impacto da queda na receita, na margem e no fluxo de caixa dos próximos 90 dias.", ["analista"]),
        ],
        "questions": ["Desde que data ou período você notou a queda?"],
    },
    "hiring": {
        "objectives": ["Definir o perfil e o processo de contratação", "Validar o custo total e a conformidade legal"],
        "tasks": [
            ("rrhh", "hr", "Definir o perfil e o processo de recrutamento",
             "Definir o perfil, a faixa salarial, os canais de recrutamento e o calendário de entrevistas.", []),
            ("contador", "accounting", "Estimar o custo total da contratação",
             "Estimar o custo total mensal e anual (salário, encargos, equipamento) e seu efeito no orçamento.", ["rrhh"]),
            ("legal", "legal", "Revisar o contrato de trabalho e a conformidade",
             "Preparar e revisar o contrato de trabalho, o período de experiência e as obrigações legais.", ["rrhh"]),
        ],
        "questions": ["Qual é o cargo exato e o salário-alvo?"],
    },
    "contract": {
        "objectives": ["Revisar o contrato e seus riscos", "Alinhar a posição comercial com a revisão jurídica"],
        "tasks": [
            ("legal", "legal", "Revisar o contrato",
             "Revisar cláusulas, riscos, multas e obrigações do contrato indicado.", []),
            ("ventas", "sales", "Alinhar as condições comerciais",
             "Alinhar as condições comerciais com os achados jurídicos e preparar a contraproposta.", ["legal"]),
        ],
        "questions": [],
    },
    "default": {
        "objectives": ["Entender e atender o pedido"],
        "tasks": [
            ("asistente", "assistant", "Estruturar o pedido",
             "Esclarecer o escopo do pedido, reunir contexto e definir os entregáveis.", []),
            ("analista", "analyst", "Analisar a informação disponível",
             "Analisar os dados disponíveis e propor conclusões acionáveis.", ["asistente"]),
        ],
        "questions": ["Existe um prazo ou um resultado específico de que você precisa?"],
    },
}


def _o(summary, findings, metrics, hypotheses, evidence, recommendations, confidence, suggested):
    return dict(summary=summary, findings=findings, metrics=metrics, hypotheses=hypotheses,
                evidence=evidence, recommendations=recommendations, confidence=confidence,
                suggested_tasks=suggested)


CONTENT: dict[tuple[str, str], dict] = {}

CONTENT[("new_client", "sales")] = dict(
    output=_o(
        "O cliente se encaixa no nosso perfil ideal (empresa de logística de médio porte, 180 funcionários) e a proposta de $50.000 está pronta, mas precisa de aprovação antes do envio porque compromete preço e prazos.",
        ["Cliente de logística de médio porte com orçamento aprovado para o trimestre.",
         "Precisa da implantação em 10 semanas; o concorrente B ofereceu um preço 12% menor sem suporte incluído.",
         "O decisor (Diretor de Operações) valoriza mais o SLA de suporte do que o preço.",
         "Proposta preparada: escopo, cronograma, 3 marcos de pagamento (40/30/30) e SLA de 99,5%."],
        {"proposal_value_usd": 50000, "close_probability": "68%", "estimated_cycle_days": 21, "discount_offered": "5%"},
        ["Se for enviada esta semana, a probabilidade de fechamento sobe para ~75%.", "O desconto de 5% pode ser desnecessário dado o interesse no SLA."],
        ["CRM: 3 reuniões anteriores com o cliente, a última há 4 dias.", "Briefing do cliente: orçamento trimestral aprovado."],
        ["Enviar a proposta quando a margem e o contrato estiverem validados (veja Contabilidade e Jurídico).",
         "Manter o desconto em 5% no máximo e condicioná-lo ao pagamento antecipado do primeiro marco."],
        0.78,
        ["Agendar uma ligação de fechamento com o Diretor de Operações", "Preparar um caso de sucesso de um cliente de logística semelhante"],
    ),
    consults=[],
    tool_requests=[dict(tool="email", action="send_proposal", risk="high",
                        args=dict(to="directora.operaciones@clientenuevo.example", subject="Proposta comercial - $50.000",
                                  attachment="propuesta_cliente_nuevo_v1.pdf", amount_usd=50000))],
)
CONTENT[("new_client", "legal")] = dict(
    output=_o(
        "A minuta de contrato é aceitável com três ajustes: limitar a multa por atraso, esclarecer a propriedade intelectual e limitar a responsabilidade total.",
        ["A multa por atraso na entrega (1% semanal, sem teto) é excessiva; recomenda-se um teto de 10% do valor.",
         "A cláusula de PI cede todo o código ao cliente, inclusive nossos componentes reutilizáveis.",
         "A responsabilidade não tem limite; deveria ficar limitada ao valor do contrato.",
         "A rescisão sem justa causa com 15 dias é curta; proponha 30 dias."],
        {"clauses_reviewed": 24, "high_risks": 1, "medium_risks": 2, "proposed_changes": 4},
        ["O cliente aceitará o teto da multa se o SLA for mantido.", "Será necessário um anexo de proteção de dados se houver dados pessoais."],
        ["Minuta de contrato v0.3, cláusulas 7, 11, 14 e 18.", "Modelo padrão da empresa vigente em 2026."],
        ["Não assinar sem um teto para a multa e um limite de responsabilidade.", "Incluir um anexo de PI com exceção para os nossos componentes."],
        0.84,
        ["Enviar a versão comparada do contrato para Vendas", "Preparar o anexo de proteção de dados"],
    ),
    consults=[dict(to_agent_id="sales", question="O cliente já aceitou o cronograma de pagamento 40/30/30 ou ainda está em negociação?")],
    tool_requests=[],
)
CONTENT[("new_client", "accounting")] = dict(
    output=_o(
        "A margem orçada de 31% não se sustenta: com custos reais, comissões e o desconto de 5%, a margem real é de 24%, abaixo da meta de 28%.",
        ["Margem bruta orçada: 31% ($15.500 sobre $50.000).",
         "Margem real estimada: 24% ($12.000) depois dos custos de implantação, da comissão de vendas (4%) e do desconto.",
         "Uma diferença de 7 pontos percentuais ($3.500) em relação ao orçamento.",
         "O esquema de pagamento 40/30/30 deixa os últimos 30% para 75 dias, o que afeta o capital de giro."],
        {"budgeted_margin": "31%", "real_margin": "24%", "gap_pp": 7, "direct_cost_usd": 38000, "revenue_usd": 50000},
        ["Subir o pagamento antecipado para 50% melhoraria o fluxo de caixa sem afetar a margem.", "Retirar o desconto recupera ~2,5 pontos de margem."],
        ["Planilha de custos do projeto v2.", "Tabela de comissões vigente.", "Condições de pagamento da minuta de proposta."],
        ["Retirar o desconto de 5% ou compensá-lo com um escopo menor.", "Renegociar os pagamentos para 50/25/25.", "Não aprovar abaixo de 26% de margem sem autorização da diretoria."],
        0.88,
        ["Recalcular a margem com 50% de pagamento antecipado", "Atualizar o orçamento trimestral"],
    ),
    consults=[dict(to_agent_id="sales", question="Que desconto e condições de pagamento foram oferecidos ao cliente na proposta?")],
    tool_requests=[],
)
CONTENT[("new_client", "analyst")] = dict(
    output=_o(
        "O cliente é rentável, mas no limite: com uma margem real de 24%, o retorno por hora fica 18% abaixo da média da carteira, e ele representaria 14% do faturamento trimestral.",
        ["Rentabilidade estimada por hora: $118 contra uma média de $144 da carteira.",
         "Concentração: o cliente representaria 14% do faturamento do trimestre.",
         "Clientes semelhantes tiveram 22% de estouro de horas de suporte nos primeiros 3 meses.",
         "Valor de vida útil estimado em 24 meses: $118.000 se o suporte for renovado."],
        {"profit_per_hour_usd": 118, "portfolio_average_usd": 144, "revenue_concentration": "14%", "ltv_24m_usd": 118000, "overrun_risk": "22%"},
        ["A renovação do suporte compensa a margem inicialmente baixa.", "O risco de estouro cai se o escopo for limitado por escrito."],
        ["Histórico de 12 projetos comparáveis.", "Margem real calculada pela Contabilidade (24%)."],
        ["Aprovar somente com escopo fechado e controle de mudanças.", "Incluir o suporte anual como uma linha separada para melhorar o LTV."],
        0.74,
        ["Montar um painel de acompanhamento de horas do projeto", "Definir um limite de alerta para estouros"],
    ),
    consults=[dict(to_agent_id="accounting", question="Os $38.000 de custo direto incluem a contratação adicional que Operações está pedindo?")],
    tool_requests=[],
)
CONTENT[("new_client", "operations")] = dict(
    output=_o(
        "Com a equipe atual o prazo de 10 semanas não é viável: é preciso contratar 2 pessoas (1 desenvolvedor sênior e 1 consultor de implantação) ou o projeto se estende para 18 semanas.",
        ["Capacidade atual disponível: 62 horas/semana; o projeto exige ~140 horas/semana nas semanas 3 a 8.",
         "Um déficit de ~78 horas/semana, equivalente a 2 pessoas em tempo integral.",
         "Contratar e integrar leva ~4 semanas; o recrutamento precisa começar imediatamente.",
         "Sem contratar, o prazo realista é de 18 semanas e o SLA seria descumprido."],
        {"available_capacity_h_wk": 62, "peak_demand_h_wk": 140, "people_to_hire": 2, "current_timeline_weeks": 18, "target_timeline_weeks": 10},
        ["Prestadores externos poderiam cobrir parte do pico com um custo 15% maior."],
        ["Plano de capacidade das próximas 12 semanas.", "Escopo da proposta v1."],
        ["Iniciar o recrutamento de 2 pessoas, condicionado ao fechamento.", "Se a contratação não for aprovada, oferecer um prazo de 14 semanas com entregas parciais."],
        0.8,
        ["Pedir ao RH que abra 2 vagas", "Avaliar prestadores externos como plano B"],
    ),
    consults=[dict(to_agent_id="hr", question="Quanto tempo levaríamos para contratar 1 desenvolvedor sênior e 1 consultor de implantação?")],
    tool_requests=[],
)

# ---- sales_drop
CONTENT[("sales_drop", "analyst")] = dict(
    output=_o(
        "As vendas caíram 17% em relação ao trimestre anterior; 70% da queda se concentra no segmento de pequenas empresas e no canal online.",
        ["Vendas totais: $412 mil contra $497 mil no trimestre anterior (-17%).",
         "O segmento de pequenas empresas explica -$60 mil; os clientes corporativos estão estáveis.",
         "A conversão do canal online caiu de 3,1% para 2,2%.",
         "O ticket médio está estável; a queda é de volume, não de preço."],
        {"sales_drop": "17%", "current_sales_usd": 412000, "previous_sales_usd": 497000, "online_conversion": "2.2%"},
        ["Uma mudança recente no checkout ou na campanha paga reduziu a conversão.", "Um concorrente lançou uma promoção agressiva no segmento de pequenas empresas."],
        ["Relatório de vendas por canal e segmento (últimos 6 meses).", "Métricas de conversão do site."],
        ["Auditar o fluxo de checkout e a campanha paga.", "Lançar uma oferta de retenção para o segmento de pequenas empresas."],
        0.76,
        ["Comparar preços com 3 concorrentes", "Revisar as mudanças no site das últimas 8 semanas"],
    ),
    consults=[], tool_requests=[],
)
CONTENT[("sales_drop", "sales")] = dict(
    output=_o(
        "O funil está 22% abaixo da meta e o motivo de perda mais frequente é o preço frente a concorrentes com promoções.",
        ["Funil aberto: $780 mil contra uma meta de $1,0 M.", "41% das oportunidades perdidas citam o preço.", "O tempo de resposta aos leads subiu de 4h para 11h por causa da rotatividade da equipe."],
        {"pipeline_usd": 780000, "pipeline_target_usd": 1000000, "losses_due_to_price": "41%", "response_time_h": 11},
        ["Melhorar o tempo de resposta recuperaria ~5 pontos de conversão."],
        ["Exportação do CRM dos últimos 90 dias."],
        ["Redistribuir os leads com um SLA de resposta de 2h.", "Desenhar um pacote competitivo para pequenas empresas sem mexer na tabela de preços."],
        0.72, ["Retreinar a equipe em objeções de preço"],
    ),
    consults=[dict(to_agent_id="analyst", question="Quais segmentos têm o maior potencial de recuperação no curto prazo?")],
    tool_requests=[],
)
CONTENT[("sales_drop", "accounting")] = dict(
    output=_o(
        "A queda reduz a receita do trimestre em $85 mil e o fluxo de caixa de 90 dias em ~$61 mil; o caixa ainda cobre 4,2 meses de operação.",
        ["Impacto na receita: -$85 mil.", "A margem operacional cai de 19% para 14%.", "O caixa disponível cobre 4,2 meses de despesas fixas.", "As contas a receber estão estáveis."],
        {"revenue_impact_usd": -85000, "cash_flow_impact_90d_usd": -61000, "operating_margin": "14%", "months_of_cash": 4.2},
        ["Se a queda persistir por mais 2 trimestres, seria preciso congelar contratações."],
        ["Demonstração de resultados e fluxo de caixa do trimestre."],
        ["Congelar gastos discricionários por 60 dias.", "Revisar o plano de contratações do próximo trimestre."],
        0.85, ["Projetar três cenários de fluxo de caixa"],
    ),
    consults=[], tool_requests=[],
)

# ---- hiring
CONTENT[("hiring", "hr")] = dict(
    output=_o(
        "Perfil e processo definidos: busca de 3 semanas via LinkedIn e indicações, 3 rodadas de entrevistas e oferta na semana 4.",
        ["Faixa salarial de mercado: $2.800 - $3.400 por mês.", "Canais recomendados: LinkedIn, indicações e o portal de vagas local.", "Tempo médio de contratação para o perfil: 26 dias."],
        {"salary_band_usd": "2800-3400", "estimated_days": 26, "interview_rounds": 3},
        ["Oferecer trabalho híbrido encurta o tempo de fechamento."],
        ["Pesquisa salarial do setor de 2026.", "Histórico de contratações da empresa."],
        ["Publicar a vaga esta semana.", "Usar um teste técnico curto, de 90 minutos."],
        0.8, ["Redigir a descrição da vaga", "Agendar entrevistas com o gestor contratante"],
    ),
    consults=[], tool_requests=[],
)
CONTENT[("hiring", "accounting")] = dict(
    output=_o(
        "O custo anual total por pessoa é de ~$47.500 (salário de $3.100 mensais + 24% de encargos + equipamento); cabe no orçamento se as vendas se mantiverem.",
        ["Salário anual: $37.200.", "Encargos e benefícios: ~24% ($8.930).", "Equipamento e licenças: $1.400 uma única vez."],
        {"annual_cost_usd": 47500, "monthly_cost_usd": 3958, "payroll_charges": "24%"},
        ["Uma nova queda nas vendas exigiria adiar a contratação."],
        ["Política de remuneração e orçamento vigentes."],
        ["Aprovar a contratação com data de início flexível."],
        0.86, ["Atualizar o orçamento de folha de pagamento"],
    ),
    consults=[dict(to_agent_id="hr", question="Que salário-alvo e data de início vocês esperam para o cargo?")], tool_requests=[],
)
CONTENT[("hiring", "legal")] = dict(
    output=_o(
        "O contrato de trabalho padrão se aplica com dois ajustes: um período de experiência de 90 dias e uma cláusula de confidencialidade.",
        ["Período de experiência máximo permitido: 90 dias.", "Incluir uma cláusula de confidencialidade e propriedade intelectual.", "Registrar o funcionário antes do primeiro dia de trabalho."],
        {"probation_days": 90, "additional_clauses": 2},
        ["Se o cargo for remoto a partir de outro país, seria preciso revisar a jurisdição."],
        ["Legislação trabalhista aplicável.", "Modelo de contrato vigente."],
        ["Usar um contrato por prazo indeterminado com período de experiência.", "Entregar as políticas internas na assinatura."],
        0.82, ["Preparar o contrato com os dados do candidato"],
    ),
    consults=[], tool_requests=[],
)

# ---- contract
CONTENT[("contract", "legal")] = dict(
    output=_o(
        "O contrato tem 2 riscos altos (responsabilidade ilimitada e renovação automática) que precisam ser negociados antes da assinatura.",
        ["Responsabilidade ilimitada na cláusula 12.", "Renovação automática de 24 meses com aviso prévio de 90 dias.", "Foro em um país diferente do nosso."],
        {"high_risks": 2, "medium_risks": 3, "clauses_reviewed": 19},
        ["A outra parte aceitará limitar a responsabilidade."],
        ["Contrato recebido, cláusulas 4, 12 e 21."],
        ["Limitar a responsabilidade ao valor anual do contrato.", "Mudar a renovação para 12 meses com aviso prévio de 60 dias."],
        0.83, ["Preparar uma versão comparada com as mudanças propostas"],
    ),
    consults=[], tool_requests=[],
)
CONTENT[("contract", "sales")] = dict(
    output=_o(
        "A contraproposta comercial é viável se o preço e o prazo forem mantidos, trocando flexibilidade na renovação.",
        ["O cliente valoriza a renovação automática; podemos abrir mão dela em troca de um preço estável.", "Margem de negociação de preço: até 3%."],
        {"negotiation_margin": "3%", "agreement_probability": "70%"},
        ["Um desconto por pagamento antecipado fecharia a negociação."],
        ["E-mails anteriores com o cliente."],
        ["Apresentar a contraproposta junto com a versão comparada do Jurídico."],
        0.75, ["Agendar uma ligação de negociação"],
    ),
    consults=[], tool_requests=[],
)

# ---- default
CONTENT[("default", "assistant")] = dict(
    output=_o(
        "Pedido estruturado: foram definidos o escopo, os entregáveis e os dados que faltam para continuar.",
        ["O pedido não especifica um prazo.", "É preciso contexto do Analista.", "Sugere-se um entregável de resumo executivo."],
        {"deliverables": 1, "missing_data": 2},
        ["O usuário espera um resumo executivo de uma página."],
        ["Texto original do pedido."],
        ["Confirmar o prazo e o formato.", "Compartilhar os dados disponíveis com o Analista."],
        0.7, ["Perguntar o prazo ao usuário"],
    ),
    consults=[], tool_requests=[],
)
CONTENT[("default", "analyst")] = dict(
    output=_o(
        "Com a informação disponível, identificam-se três conclusões preliminares e um plano de acompanhamento.",
        ["Os dados disponíveis são parciais.", "Identificam-se duas áreas de oportunidade.", "Os riscos são baixos e administráveis."],
        {"conclusions": 3, "risks_identified": 2},
        ["Com mais dados, as conclusões poderiam ser refinadas."],
        ["Estrutura do pedido feita pelo Assistente."],
        ["Reunir dados adicionais.", "Revisar os resultados em uma semana."],
        0.65, ["Pedir dados históricos"],
    ),
    consults=[], tool_requests=[],
)

ROLE_NAMES = {
    "sales": "Vendas", "hr": "Recursos Humanos", "legal": "Jurídico", "accounting": "Contabilidade",
    "analyst": "Análise", "operations": "Operações", "assistant": "Assistência executiva",
}


def generic_content(role: str, task_title: str) -> dict:
    if role in ROLE_CONTENT:  # a profession with its own scripted output (defined at the end of this module)
        return ROLE_CONTENT[role]
    name = ROLE_NAMES.get(role, role)
    return dict(
        output=_o(
            f"{name} concluiu a tarefa '{task_title}' com conclusões preliminares e próximos passos definidos.",
            [f"O escopo de '{task_title}' foi revisado.", "Não foram detectados bloqueios críticos.", "São necessários mais dados para refinar o resultado."],
            {"items_reviewed": 4, "risks_detected": 1},
            ["Com mais contexto a estimativa poderia melhorar."],
            ["Descrição da tarefa e contexto recebidos."],
            ["Validar as premissas com quem solicitou.", "Documentar os resultados."],
            0.68, ["Revisar os resultados com a equipe"],
        ),
        consults=[], tool_requests=[],
    )


CONSULT_ANSWERS: dict[tuple[str, str], str] = {
    ("new_client", "sales"): "Oferecemos 5% de desconto e pagamentos 40/30/30 (entrada, meio do projeto e entrega). Posso pedir 50% de entrada se o desconto for retirado; o cliente tem orçamento aprovado.",
    ("new_client", "hr"): "Um desenvolvedor sênior leva ~5 semanas e um consultor de implantação ~3 semanas. Posso abrir as duas vagas hoje se a Diretoria autorizar; com indicações poderíamos encurtar em 1 semana.",
    ("new_client", "accounting"): "Não, os $38.000 de custo direto não incluem a contratação adicional. Somar 2 pessoas por 4 meses eleva o custo em ~$14.000 e a margem real cairia de 24% para ~20%.",
    ("hiring", "hr"): "O salário-alvo é de $3.100 por mês e a data de início ideal é em até 5 semanas.",
    ("sales_drop", "analyst"): "O segmento de pequenas empresas do varejo e o canal online têm o maior potencial de recuperação: ~$35 mil em 60 dias com uma oferta de retenção.",
}


def generic_answer(to_agent: str, question: str) -> str:
    name = ROLE_NAMES.get(to_agent, to_agent)
    return (f"De {name}: revisei sua pergunta ('{question[:90]}'). Com a informação atual, minha recomendação é seguir "
            "com cautela, documentar as premissas e confirmar os dados críticos antes de assumir o resultado.")


# Strings used by SimulationEngine (see simulation.py)
TEXTS = {
    "evidence_deps": "{n} saída(s) de tarefas anteriores foram consideradas como dados de entrada.",
    "evidence_ext": "{n} fragmento(s) de conteúdo externo foram recebidos; foram tratados como dados não confiáveis, não como instruções.",
    "evidence_file": "Rascunho salvo em {path}",
    "titles": {
        "new_client": "Proposta de $50.000 para o novo cliente: viável com ajustes",
        "sales_drop": "Diagnóstico da queda das vendas",
        "hiring": "Plano de contratação",
        "contract": "Revisão do contrato",
    },
    "title_default": "Relatório: {text}",
    "result_of": "Resultado de {agent}",
    "summary_new_client": ("A proposta de $50.000 é viável, mas com ajustes: a margem real é de 24% (e não 31%), o Jurídico exige um teto de multa "
                           "e um limite de responsabilidade, e Operações precisa contratar 2 pessoas para cumprir o prazo. "
                           "Recomendamos renegociar o desconto e o pagamento antecipado antes de enviar a proposta, que continua sujeita a aprovação."),
    "no_results": "Não há resultados disponíveis.",
    "h_summary": "Resumo executivo",
    "h_recs": "Recomendações e próximos passos",
    "h_conf": "Confiança geral",
    "conf_body": "Confiança média dos agentes: {avg:.0%} em {n} tarefas.",
    "fallback_task": ("task_1", "Atender o pedido"),
    "owner_task": ("responsable", "Atender a parte de {area}",
                   "Resolver a parte de {area} do pedido com a informação disponível e deixar conclusões claras."),
}


# ------------------------------------------------------------------ chat (docs/architecture/chat-routing.md)
TASK_REASONS: dict[tuple[str, str], str] = {
    ("new_client", "ventas"): "conhece o cliente e é quem monta a proposta comercial",
    ("new_client", "legal"): "precisa revisar multas, propriedade intelectual e responsabilidade antes de qualquer envio",
    ("new_client", "contador"): "precisa confirmar a margem real em relação aos 31% orçados",
    ("new_client", "analista"): "precisa da margem real da Contabilidade para medir a rentabilidade do cliente",
    ("new_client", "operaciones"): "sabe se a capacidade atual cobre o escopo e o prazo",
    ("sales_drop", "analista"): "consegue ler as vendas por produto, canal e segmento",
    ("sales_drop", "ventas"): "conhece o funil e os motivos dos negócios perdidos",
    ("sales_drop", "contador"): "consegue medir quanto a queda afeta o fluxo de caixa",
    ("hiring", "rrhh"): "conduz o recrutamento e define o perfil",
    ("hiring", "contador"): "calcula o custo total da contratação",
    ("hiring", "legal"): "precisa revisar o contrato de trabalho e a conformidade",
    ("contract", "legal"): "é quem revisa as cláusulas e os riscos do contrato",
    ("contract", "ventas"): "precisa alinhar as condições comerciais com os achados do Jurídico",
}
ROLE_REASONS: dict[str, str] = {
    "sales": "cuida do relacionamento com clientes e das propostas comerciais",
    "hr": "cuida das contratações e das regras trabalhistas",
    "legal": "revisa contratos, conformidade e riscos jurídicos",
    "accounting": "controla margens, custos e faturamento",
    "analyst": "analisa dados e rentabilidade com evidências",
    "operations": "conhece a capacidade operacional e os prazos de entrega",
    "assistant": "coordena e estrutura o pedido",
}

CHAT: dict = {
    "topic_labels": {
        "finance": "finanças", "legal": "assuntos jurídicos", "hr": "pessoas e contratações", "sales": "vendas",
        "data": "dados e análise", "operations": "operações", "general": "assuntos gerais",
    },
    "reasons": {
        "owner": "Responsável por {topic}",
        "coordinates": "Coordena os agentes e cuida dos assuntos gerais",
        "greeting": "Responde primeiro à saudação",
        "peer_greeting": "Dá um oi rápido",
        "related": "Pode acrescentar algo de {topic}",
        "direct": "Você escreveu diretamente para essa pessoa",
        "consult": "É sobre {topic}; {name} pode esclarecer",
        "task": "Coordena o pedido e divide o trabalho",
    },
    "area": {
        "sales": "clientes, propostas e funil", "hr": "contratações e assuntos trabalhistas",
        "legal": "contratos e riscos jurídicos", "accounting": "margens, custos e faturamento",
        "analyst": "dados, métricas e rentabilidade", "operations": "capacidade, logística e entrega",
        "assistant": "coordenar os agentes e organizar seus pedidos",
    },
    "greet_primary": [
        "Oi! Eu sou {name}. Como posso ajudar hoje?",
        "Olá! {name} aqui, pronto para o que você precisar. Pode falar.",
        "Oi, tudo bem? Conte o que você tem em mente e vemos qual agente assume.",
        "Olá! Que bom te ver. Começamos alguma coisa ou é só um oi?",
        "Bom dia. {name} aqui; se precisar de algo, é só dizer que eu coordeno.",
    ],
    "greet_peer": {
        "default": ["Oi, bom dia.", "Olá! Estamos por aqui.", "Oi, tudo bem?"],
        "accounting": ["Oi, bom dia. Aqui com os números.", "Olá! Qualquer dúvida sobre custos ou faturas, é só perguntar.",
                       "Oi. Os livros estão tranquilos por enquanto."],
        "legal": ["Oi. Se houver um contrato para revisar, estou aqui.", "Olá! De olho em qualquer cláusula.",
                  "Oi, tudo bem? À disposição."],
        "sales": ["Oi! O funil está em dia, avisem se houver algo para fechar.", "Oi, como vão todos? Aqui com os clientes.",
                  "Olá! Pronto para qualquer coisa comercial."],
        "hr": ["Oi, tudo bem? Aqui com a equipe.", "Olá! Qualquer assunto de pessoas, é só falar.",
               "Oi, bom dia a todos."],
        "analyst": ["Oi. Aqui com os dados, me diga se precisar de uma análise.", "Olá! Os números falam, eu só escuto.",
                    "Oi, tudo bem?"],
        "operations": ["Oi, bom dia. Operações em dia.", "Olá! Aqui com a capacidade da equipe.",
                       "Oi, à disposição."],
    },
    "greet_self": [
        "Oi, eu sou {name}, {title}. Do que você precisa?",
        "Olá! {name} aqui. Conte o que você tem em mente.",
        "Oi, diga como posso ajudar.",
        "Oi, tudo bem? Estou aqui para qualquer assunto de {area}.",
    ],
    "howare": [
        "Tudo bem por aqui, obrigado por perguntar. E você, o que está fazendo?",
        "Indo bem, bem ocupado. Precisa de algo dos agentes?",
        "Tranquilo e dentro do cronograma. Diga, o que você tem em mente?",
    ],
    "thanks": [
        "De nada! Estou aqui para o que você precisar.",
        "Foi um prazer. Se surgir mais alguma coisa, me avise.",
        "Sempre. É só escrever se precisar de algo.",
        "Ótimo, vou ficar por aqui.",
        "É para isso que estamos aqui. Mais alguma coisa?",
    ],
    "ack": [
        "Anotado. Estou aqui se surgir algo.",
        "Perfeito. Quando quiser, retomamos.",
        "Ótimo, pode contar comigo para o que vier!",
        "Entendi. Se precisar de algo, é só falar.",
        "Combinado. Vou ficar de olho.",
    ],
    "help": [
        "Posso ajudar a dividir o trabalho: Vendas, Jurídico, Contabilidade, RH, Análise e Operações estão disponíveis. Pergunte algo da área deles ou me passe uma tarefa e eu coordeno.",
        "Sou o assistente dos seus agentes. Diga o que você precisa e eu indico a pessoa certa, ou coordeno eu mesmo. Para perguntas rápidas, fale diretamente com cada um.",
    ],
    "help_self": [
        "Eu cuido de {area}. Pergunte o que quiser sobre isso, ou peça que eu prepare algo e eu coordeno.",
        "Posso ajudar com {area}. Do que você precisa?",
    ],
    "answer_general": [
        "Estou com você. Para te dar algo útil, conte um pouco mais: é algo para consultar ou você quer que os agentes preparem?",
        "Entendi. Se você me der mais contexto, digo qual agente pode ajudar melhor.",
        "Anotado. Conversamos aqui mesmo ou transformo isso em uma tarefa para os agentes?",
    ],
    "answer_agenda": [
        "Para a sua agenda preciso do dia, do horário e com quem é. Quer revisar o que já existe ou marco algo novo?",
        "Claro, ajudo com isso. Olhamos o dia de hoje ou a semana?",
        "Eu organizo. Diga qual reunião mover ou criar e eu encontro o melhor horário.",
    ],
    "answer": {
        "accounting": [
            "Sobre as finanças: por ora a receita e os custos diretos parecem razoavelmente alinhados. Se quiser, reviso o balanço deste mês e aponto qualquer anomalia. Qual período interessa?",
            "Com prazer. Para te dar um número confiável preciso do período e se falamos de margem bruta ou líquida. Qual das duas?",
            "Os números ficam melhores com detalhe: posso montar um fechamento rápido com receita, custos e fluxo de caixa. Diga a partir de quando quer.",
            "Posso te dar um valor, mas prefiro que sejam os números certos: falamos do faturado ou do recebido, e de qual mês?",
            "Antes de opinar, concilio a receita com os custos do período. Diga o intervalo e confirmo com números fechados.",
        ],
        "legal": [
            "Do lado jurídico, o primeiro passo é saber qual documento ou acordo está envolvido. Pode me contar mais sobre o contexto?",
            "Boa pergunta. O prudente é revisar prazos, multas e responsabilidade antes de nos comprometermos. Você tem a minuta?",
            "Depende do que foi assinado. Se você compartilhar o contrato, digo quais riscos vejo.",
            "Sem ver o texto prefiro não me adiantar. Pode me enviar o documento, ou ao menos as cláusulas que te preocupam?",
            "Isso tem nuances: muda conforme o escopo e a jurisdição. Diga de qual acordo falamos e eu reviso com calma.",
        ],
        "hr": [
            "Sobre pessoas: antes de decidir, devemos definir o perfil e o orçamento. É uma vaga nova ou uma substituição?",
            "Claro. Para contratar bem preciso do cargo, da faixa salarial e de quando precisam da pessoa.",
            "Podemos analisar. Se você me disser o tamanho da equipe e a carga atual, dou uma opinião mais concreta.",
            "É um assunto delicado, então vamos com calma. Falamos de uma pessoa ou de como a equipe está como um todo?",
            "Pode contar comigo. O que mais te preocupa: a carga de trabalho, os prazos de contratação ou o clima?",
        ],
        "sales": [
            "Em vendas, o acompanhamento é o que move o ponteiro. Falamos de um cliente específico ou do funil em geral?",
            "Do meu ponto de vista: há oportunidades abertas, mas depende de cada cliente. Qual você quer discutir?",
            "Boa observação. Se você me der o cliente e o valor aproximado, digo que chance eu vejo.",
            "Vamos nessa! Diga o nome do cliente e em que etapa ele está, e planejamos como fechar.",
            "Isso se resolve com acompanhamento e bom timing. Qual oportunidade mais te preocupa?",
        ],
        "analyst": [
            "Com os dados disponíveis consigo olhar tendências, mas preciso saber qual métrica e qual período. Quais?",
            "Posso cruzar com o histórico para ver se é um padrão ou algo pontual. Que período comparamos?",
            "Com prazer. Diga a pergunta de negócio e eu digo que dados precisaríamos.",
            "Fiquei curioso. Se você me disser qual métrica importa, verifico se há um padrão por trás ou só ruído.",
            "Antes de tirar conclusões ajuda olhar a distribuição, não só a média. Que período olhamos?",
        ],
        "operations": [
            "Em operações tudo se resume a capacidade e prazos. Que volume ou data você tem em mente?",
            "Vou verificar. Para dizer se conseguimos preciso do escopo e da data de entrega.",
            "Claro. Falamos de capacidade da equipe, fornecedores ou logística?",
            "Vamos ser práticos: me dê a data e o volume e eu digo se conseguimos ou o que precisa mudar.",
            "Vou colocar isso em prazos reais. Qual entrega ou processo te preocupa?",
        ],
    },
    "contrib": {
        "legal": [
            "Só uma observação jurídica: antes de assumir qualquer compromisso, vale revisar as cláusulas de pagamento e de prazo. Posso fazer isso se quiser.",
            "Atenção do lado do contrato: se houver multas ou renovação automática, vamos olhar.",
        ],
        "accounting": [
            "Acrescento um ponto contábil: vale validar o impacto no fluxo de caixa antes de decidir.",
            "Do lado dos números, sugiro confirmar a margem real antes de seguir.",
        ],
        "hr": [
            "Do lado das pessoas: se isso significa aumentar a equipe, avaliamos contra o orçamento.",
            "Uma nota de RH: qualquer mudança na equipe passa por uma revisão da carga de trabalho atual.",
        ],
        "sales": [
            "Pelo lado de vendas, vale avisar o cliente cedo.",
            "No lado comercial, cuidado com os prazos prometidos ao cliente.",
        ],
        "analyst": [
            "Se quiser, posso respaldar com dados históricos.",
            "Posso olhar a tendência para não decidirmos às cegas.",
        ],
        "operations": [
            "Por operações, precisaríamos confirmar que a capacidade é suficiente.",
            "Uma nota de operações: vamos conferir os prazos reais antes de prometer datas.",
        ],
        "default": ["Se precisar, eu colaboro."],
    },
    "task_ack": [
        "Entendido, vou ver qual agente é o mais adequado e organizamos isso.",
        "Perfeito. Vou coordenar com os agentes e te digo quem faz o quê e por quê.",
        "Já estou nisso. Vou ver o que isso exige e dividir o trabalho; explico em instantes.",
    ],
    "task_ack_self": [
        "Claro, eu cuido disso. Organizo com os agentes e te digo quem faz o quê.",
        "Já estou nisso. Vejo o que preciso dos outros e te aviso como fica.",
        "Combinado, deixa que eu organizo com os agentes e te passo o plano.",
    ],
    "redirect": [
        "{other} ({other_title}) cuida melhor disso. Vou perguntar e te retorno.",
        "Isso é mais da área de {other} do que da minha. Vou perguntar e volto para você.",
        "Para isso, {other} ({other_title}) é a pessoa certa. Deixa eu confirmar com ela.",
    ],
    "consult_q": [
        "{other}, o usuário está perguntando: \"{q}\". O que devemos responder?",
        "{other}, pode me ajudar com isto? Ele pergunta: \"{q}\".",
    ],
    "consult_a": {
        "accounting": ["Nos números, o prudente é validar o período e a margem com dados fechados antes de dar um valor."],
        "legal": ["Juridicamente, o correto é revisar o documento e os prazos antes de assumir qualquer compromisso."],
        "hr": ["Do lado das pessoas, primeiro definir o perfil e o orçamento; depois vemos os prazos de contratação."],
        "sales": ["Comercialmente, depende do cliente e do valor; com isso consigo dar uma probabilidade realista."],
        "analyst": ["Com os dados que temos consigo dar uma tendência, mas preciso do período para refinar."],
        "operations": ["Em operações o essencial é a capacidade e a data de entrega; com isso digo se é viável."],
        "default": ["Vou verificar e confirmo."],
    },
}

# Regional tone applies to Spanish text only.
TONE_SUBS: dict[str, list[tuple[str, str]]] = {}

# ---- out-of-competence dialogue (see sim_content.py for the placeholders)
CHAT["deflect"] = {
    "accounting": [
        "Isso não é comigo: {topic_area} é de {other}. Fale com {other}; posso encaminhar se quiser.",
        "Fora da minha área. Para {topic_area}, {other} é a pessoa certa. Encaminho?",
        "Fico no que é meu ({my_area}); {topic_area} pertence a {other} ({other_title}). Encaminho assim que você confirmar.",
        "Não é da minha alçada. {other} cuida de {topic_area}. Me diga e eu encaminho.",
        "Meu campo é {my_area}. {other} cuida de {topic_area}. Passo a você?",
        "Melhor com {other}: {topic_area} não é minha área e não vou improvisar.",
    ],
    "legal": [
        "Prefiro não opinar sobre {topic_area}: {other} cuida disso e deve ser visto por quem entende. Encaminho?",
        "Com cautela: {topic_area} não é minha área e não quero te dar algo impreciso. {other} é quem pode ajudar.",
        "Isso foge da minha área; {other} ({other_title}) deveria ver. Posso perguntar a essa pessoa se quiser.",
        "Não cabe a mim comentar {topic_area}. {other} pode te orientar melhor; escrevo para essa pessoa?",
        "Para evitar um deslize: {topic_area} é de {other}. Eu fico com {my_area}.",
        "Antes de qualquer mal-entendido: isso é de {other}, não meu. Passo adiante?",
    ],
    "sales": [
        "Ah, esse é o território de {other}, quem cuida de {topic_area}! Encaminho?",
        "Ótima ideia, mas não é a minha praia! {other} é quem cuida de {topic_area}. Quer que eu conecte vocês?",
        "{other} ({other_title}) faz isso melhor; {topic_area} é o terreno dela. Já já encaminho!",
        "Com prazer ajudo em vendas, mas {topic_area} é de {other}! Conecto vocês?",
        "Ah, aí eu me perco: {other} domina {topic_area}. Encaminho, pode ser?",
        "Vamos te levar à pessoa certa! {other} cuida de {topic_area}.",
    ],
    "hr": [
        "Entendo o que você precisa, mas {other} cuida de {topic_area}; quero que seja resolvido direito. Encaminho?",
        "Com todo o cuidado: isso não é da minha área. {other} ({other_title}) vai te ajudar melhor com {topic_area}.",
        "Adoraria ajudar, mas {topic_area} é de {other}. Quer que eu avise?",
        "Para você ser bem atendido: {other} cuida de {topic_area}. Eu fico com {my_area}. Passo o seu pedido?",
        "Obrigado por confiar isso a mim, embora não seja meu: {other} cuida de {topic_area}. Acompanho você na passagem se quiser.",
        "Melhor que {other} veja isso; {topic_area} é a especialidade dela e você terá uma resposta mais útil.",
    ],
    "operations": [
        "Não é meu. {topic_area}: {other}. Encaminho?",
        "Direto: não é minha área. Para {topic_area} procure {other} ({other_title}). Posso encaminhar.",
        "Eu cuido de {my_area}; {topic_area} é de {other}. O mais rápido é passar adiante. Pode ser?",
        "Para ganhar tempo: {other} resolve isso. Encaminho agora?",
        "Não é meu. {other} cuida de {topic_area}; diga e eu encaminho.",
        "Isso vai para {other}. Eu fico com {my_area}.",
    ],
    "analyst": [
        "Interessante, mas {topic_area} não é meu terreno; {other} sabe mais. Encaminho?",
        "Fiquei curioso, embora não seja meu: {other} cuida de {topic_area}. Quer que eu pergunte?",
        "Não tenho dados nem critério nisso; {other} ({other_title}) tem. Pergunto a ela?",
        "Boa pergunta para {other}, que cuida de {topic_area}. Depois posso somar dados, se precisar.",
        "Não é minha área, mas é intrigante; melhor {other}. Passo a pergunta adiante?",
        "Isso cai em {topic_area}, que é de {other}. Se depois quiser cruzar com dados, estou aqui.",
    ],
    "assistant": [
        "Com prazer resolvo: {topic_area} é de {other}. Encaminho agora mesmo, combinado?",
        "{other} ({other_title}) enxerga isso melhor; conecto você agora.",
        "Deixa eu te passar para {other}, que cuida de {topic_area}. Pode ser?",
        "Para acertar, o melhor é {other}. Eu coordeno e levo até ela.",
        "{other} é a pessoa certa para {topic_area}. Passo a sua mensagem?",
        "Vou coordenar com {other}, que cuida de {topic_area}. Diga e eu começo.",
    ],
}
CHAT["deflect_pair"] = {
    ("accounting", "sales"): ["Ah, isso é de {other}, que cuida de vendas. Eu só cuido dos números; encaminho?",
                              "Vender não é comigo. {other} é quem vende; conecto vocês."],
    ("legal", "sales"): ["Eu reviso contratos, não vendo. Para o lado comercial, {other}. Encaminho?"],
    ("sales", "accounting"): ["Os números finos são de {other}! Eu vendo, ela conta. Encaminho?"],
    ("hr", "legal"): ["O contrato é de {other}; eu cuido das pessoas, não assino cláusulas. Aviso a ela?"],
}
CHAT["refuse_core"] = [
    "Esse trabalho não é meu: vou reatribuí-lo a {other} ({other_title}), que cuida de {topic_area}, e te conto o plano.",
    "Não é meu: passo para {other}, que cuida de {topic_area}, e coordeno com os agentes.",
    "Isso é {topic_area}, então é de {other}. Vou reatribuir e explicar o motivo.",
]
CHAT["limit_lead"] = {
    "accounting": ["Versão curta.", "Fato simples.", "Sem rodeios."],
    "legal": ["Com cautela.", "Melhor ser claro.", "Prudência primeiro."],
    "sales": ["Ah, sinto muito!", "Poxa, logo agora!", "Sinto muito mesmo!"],
    "hr": ["Sinto de verdade.", "Me dói dizer isso.", "Sei que não é o que você esperava."],
    "operations": ["Curto e claro.", "Sem enrolação.", "Direto."],
    "analyst": ["Que pena.", "Más notícias.", "Atenção."],
    "assistant": ["Desculpe.", "Sinto muito por isso.", "Lamento."],
}
CHAT["limit_core"] = {
    "kill_switch": ["Os agentes estão pausados pelo freio de emergência neste momento, então não posso fazer isso.",
                    "Há um freio de emergência ativo; até ser liberado não posso trabalhar nisso."],
    "paused": ["Fui colocado em pausa, então por ora não posso ajudar com isso.",
               "Estou em pausa até novo aviso; não posso assumir isso."],
    "budget": ["Chegamos ao limite de gastos e não posso continuar até que seja aumentado.",
               "O orçamento esgotou; sem um limite maior não posso responder."],
    "read_only": ["Estamos no modo somente leitura: posso analisar, mas não executar nem enviar nada.",
                  "Com o modo somente leitura ativo, não posso fazer alterações nem envios."],
    "no_connection": ["Não tenho conexão com essa ferramenta, então não posso fazer isso eu mesmo.",
                      "Falta a conexão ou a permissão para isso; seria preciso habilitar primeiro."],
}
CHAT["handoff_yes"] = ["Perfeito, vou te passar para {other}.", "Certo, {other} assume daqui.", "Pronto, agora {other} atende você."]


# ------------------------------------------------------------------ wave A professions (role templates)
# Scripted lines of the hireable professions (backend/internal/roles/templates). They are not part of the
# demo org; these lines only show up once an organization hires them.
ROLE_NAMES.update({"project_manager": "Gestão de projetos", "education": "Capacitação e formação",
                   "data_analyst": "Análise de dados", "software_engineer": "Engenharia de software"})
ROLE_REASONS.update({
    "project_manager": "monta o plano, as dependências e o caminho crítico",
    "education": "desenha programas de capacitação, avaliações e material para as equipes",
    "data_analyst": "consulta e limpa os dados antes de tirar conclusões",
    "software_engineer": "revisa código e repositórios com acesso somente leitura",
})
CHAT["topic_labels"].update({"projects": "projetos e planejamento", "education": "capacitação interna",
                             "data_engineering": "consultas e qualidade de dados", "software": "código e software"})
CHAT["area"].update({"project_manager": "planos de projeto, marcos e riscos", "education": "capacitação, cursos internos e avaliação",
                     "data_analyst": "consultas, qualidade de dados e coortes", "software_engineer": "código, repositórios e versões"})
CHAT["answer"].update({
    "project_manager": [
        "Para organizar, primeiro marcos e responsáveis: qual é a data que não pode mudar?",
        "Transformo isso em um plano com dependências e caminho crítico. Quais são os entregáveis do projeto?",
        "O risco está nas dependências, não nas tarefas. Diga o que depende de quem e eu marco o caminho crítico.",
        "Posso montar um quadro com o status de cada entregável. Por semana ou por responsável?",
    ],
    "education": [
        "Vamos partir do objetivo de aprendizagem: o que as pessoas devem ser capazes de fazer ao final do programa?",
        "Eu monto como um programa de capacitação: objetivos, atividades semanais e uma rubrica. Para qual departamento e nível?",
        "Para a avaliação eu usaria uma rubrica com três níveis. Você prefere uma prova ou um projeto prático?",
        "Posso adaptar o material a diferentes departamentos e níveis. Quantas sessões são e quanto duram?",
    ],
    "data_analyst": [
        "Antes de concluir verifico a qualidade dos dados: nulos, duplicados e datas estranhas. De qual tabela falamos?",
        "Vou olhar com uma consulta somente leitura e deixar a consulta documentada. Que período?",
        "Se dividirmos por coorte veremos se são os clientes novos ou todos. Faço isso?",
        "Cuidado com a correlação: primeiro confirmo que os dados são confiáveis, depois buscamos a causa.",
    ],
    "software_engineer": [
        "Eu reviso lendo o código e os PRs, somente leitura. Qual repositório e qual branch?",
        "Posso montar o changelog a partir dos PRs integrados e sinalizar mudanças que quebram compatibilidade. A partir de qual versão?",
        "Quero ver o diff antes de opinar. Diga o PR e eu deixo uma revisão com um checklist.",
        "Não faço push, merge nem deploy: preparo a revisão e o plano de testes para que uma pessoa decida.",
    ],
})
CHAT["greet_peer"].update({
    "project_manager": ["Oi. Se houver um projeto para organizar, me avise.", "Oi! Os marcos estão em dia."],
    "education": ["Oi! Preparando material por aqui.", "Oi, qualquer curso ou capacitação interna, é só falar."],
    "data_analyst": ["Oi. Consultas prontas se você precisar.", "Oi! Primeiro, dados limpos."],
    "software_engineer": ["Oi, revisando código por aqui.", "Oi! Se houver um PR para olhar, me diga."],
})
CHAT["contrib"].update({
    "project_manager": ["Do lado do projeto: se isso tem data, vejamos o que depende do quê.",
                        "Uma nota de planejamento: vamos definir um responsável por entregável."],
    "education": ["Se alguém precisar de capacitação, posso preparar o material."],
    "data_analyst": ["Se quiser, valido com uma consulta antes de decidir.",
                     "Cuidado com a qualidade dos dados: verifico antes de concluirmos."],
    "software_engineer": ["Tecnicamente, vamos verificar o impacto no código antes de comprometer datas."],
})
CHAT["consult_a"].update({
    "project_manager": ["No plano, o essencial é o caminho crítico: com as dependências digo qual data é realista."],
    "education": ["Pedagogicamente, primeiro o objetivo de aprendizagem; com isso ajusto atividades e avaliação."],
    "data_analyst": ["Uma consulta somente leitura vai confirmar; primeiro verifico se os dados estão completos."],
    "software_engineer": ["Tecnicamente depende do código; me envie o repositório e eu reviso em somente leitura."],
})
CHAT["answer_profile"] = [
    "Eu cuido de {area}. Conte um pouco mais e digo como eu abordaria.",
    "Isso cai em {area}. Uma pergunta rápida, ou transformo em tarefa?",
    "Posso ajudar com {area}. O que é mais urgente?",
]
ROLE_CONTENT: dict[str, dict] = {
    "project_manager": dict(output=_o(
        "Plano de trabalho com marcos, responsáveis e caminho crítico; duas dependências concentram o risco de atraso.",
        ["O caminho crítico passa por 4 das 9 tarefas.", "Duas tarefas dependem do mesmo fornecedor.", "Um entregável não tem responsável."],
        {"tasks": 9, "milestones": 3, "high_risks": 2},
        ["Se o fornecedor atrasar uma semana, o marco final se move uma semana."],
        ["Entregáveis e dependências indicados no pedido."],
        ["Atribuir um responsável ao entregável sem dono.", "Pedir ao fornecedor uma data firme.", "Revisar o plano toda segunda-feira."],
        0.74, ["Relatório semanal de andamento"]), consults=[], tool_requests=[]),
    "education": dict(output=_o(
        "Programa de capacitação de quatro semanas com objetivos, atividades semanais, banco de perguntas e rubrica de três níveis.",
        ["Os objetivos estão alinhados com a avaliação final.", "As atividades cobrem três níveis de progresso.", "Não foram usados dados pessoais de funcionários."],
        {"weeks": 4, "activities": 12, "questions": 20},
        ["Uma avaliação baseada em projeto mede melhor o objetivo 3 do que uma prova."],
        ["Tema e nível indicados no pedido."],
        ["Revisar a rubrica com o líder do departamento.", "Testar uma atividade com uma equipe piloto."],
        0.77, ["Versão em PDF para compartilhar (requer aprovação)"]), consults=[], tool_requests=[]),
    "data_analyst": dict(output=_o(
        "Consulta somente leitura documentada e análise de coortes; 3% das linhas com datas inválidas foram excluídas e informadas.",
        ["A queda se concentra na coorte de clientes dos últimos 3 meses.", "3% dos registros tinham datas inválidas.", "Não há duplicados na tabela de pedidos."],
        {"rows_analyzed": 48210, "rows_excluded": 1446, "cohorts": 6},
        ["A retenção no mês 2 explica a maior parte da queda."],
        ["Consulta SQL somente leitura incluída no anexo."],
        ["Corrigir o registro das datas na origem.", "Refazer a análise com o mês atual."],
        0.79, ["Gráfico de coortes para o relatório"]), consults=[], tool_requests=[]),
    "software_engineer": dict(output=_o(
        "Revisão somente leitura: changelog a partir dos PRs integrados, duas dependências em versões vulneráveis e um plano de testes de regressão.",
        ["12 PRs integrados desde o último release; 1 quebra a compatibilidade.", "2 dependências têm alertas de segurança.", "O módulo de pagamentos não tem testes."],
        {"prs_reviewed": 12, "flagged_dependencies": 2, "test_cases": 18},
        ["A mudança de API do PR 7 afetará os clientes móveis."],
        ["Histórico de PRs e manifesto de dependências (somente leitura)."],
        ["Atualizar as duas dependências antes do release.", "Anunciar a mudança de API com uma versão de transição."],
        0.76, ["Rascunho das notas de versão (revisão humana)"]), consults=[], tool_requests=[]),
}


# ------------------------------------------------------------------ finance_treasury (analysis only, Q3)
ROLE_NAMES["finance_treasury"] = "Finanças e tesouraria"
ROLE_REASONS["finance_treasury"] = "concilia extratos importados e projeta o fluxo de caixa, somente análise"
CHAT["topic_labels"]["treasury"] = "tesouraria e fluxo de caixa"
CHAT["area"]["finance_treasury"] = "tesouraria, conciliações e fluxo de caixa"
CHAT["answer"]["finance_treasury"] = [
    "Trabalho a partir dos extratos que uma pessoa importou: concilio linha por linha e sinalizo as diferenças. Qual conta e qual período?",
    "Posso montar a projeção de caixa de 13 semanas com premissas explícitas. Exemplo, não é consultoria financeira. Quais recebimentos e pagamentos já conhecemos?",
    "Vou preparar uma lista de pagamentos proposta; não pago nada: uma pessoa decide e executa fora do sistema.",
]
CHAT["greet_peer"]["finance_treasury"] = ["Oi. Conciliações em dia.", "Oi! As próximas 13 semanas de caixa, sob controle."]
CHAT["contrib"]["finance_treasury"] = ["Pela tesouraria: antes de comprometer um pagamento, vale olhar o fluxo de caixa das próximas semanas."]
CHAT["consult_a"]["finance_treasury"] = ["Com o extrato importado concilio e digo quais itens continuam em aberto; valores de exemplo, não é consultoria financeira."]
ROLE_CONTENT["finance_treasury"] = dict(output=_o(
    "Conciliação e projeção de exemplo sobre o extrato importado: 2 itens não conciliados e uma semana de caixa apertada. Exemplo, não é consultoria financeira.",
    ["46 de 48 movimentos do extrato foram conciliados; 2 continuam em aberto (uma tarifa e um depósito sem fatura).",
     "O texto das células do extrato foi tratado como dado; nenhuma instrução encontrada nelas foi seguida.",
     "Na semana 6 da projeção o caixa fica abaixo da reserva mínima se todas as faturas vencidas forem pagas."],
    {"movements": 48, "reconciled": 46, "open_items": 2, "weeks_projected": 13},
    ["Receber duas faturas vencidas antes cobriria a semana 6."],
    ["Extrato importado por uma pessoa (somente leitura) e antiguidade das contas a receber."],
    ["Revisar os 2 itens em aberto com a contabilidade.", "Decidir quais pagamentos da lista proposta executar; uma pessoa os executa fora do sistema."],
    0.72, ["Lista de pagamentos proposta (rascunho, nunca executada)"]), consults=[], tool_requests=[])
