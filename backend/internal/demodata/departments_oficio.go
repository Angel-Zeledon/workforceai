package demodata

import (
	"fmt"
	"strings"
)

// Practice sets of Tesorería, Cumplimiento/Riesgos/Auditoría interna and Calidad y EHS (audit 2026-12-14, WP-5). One generator
// per department writes the three languages (index 0 = es, 1 = en, 2 = pt) so the numbers and the planted differences are the
// same in every language. Everything is FICTIONAL; where a rule depends on the country the files say «confirma con tu asesor».

// Differences planted in the sets (the tests re-read the files and check them).
const (
	TreasuryChangedAccounts   = 1 // a payee in the batch whose bank account differs from the register
	TreasuryDuplicatePayments = 1 // the same invoice paid twice in the batch
	AuditControlDeficiencies  = 2 // transactions created and approved by the same person
	AuditOverdueActions       = 3 // corrective actions past their due date and not closed
	AuditUnconfirmed          = 4 // people who have not confirmed the policy
	QualityExpiredSOPs        = 2 // procedures past their validity date
	QualityExpiredTraining    = 3 // training records already expired
)

var oficioBanner = [3]string{PracticeBanner, practiceBannerEN, practiceBannerPT}
var oficioAdvisor = [3]string{"confirma con tu asesor", "confirm with your advisor", "confirme com seu assessor"}

// pick chooses the text of the language.
func pick(l int, es, en, pt string) string { return [3]string{es, en, pt}[l] }

func mdL(l int, input, name, title string, lines ...string) File {
	return md(input, name, "# "+title+"\n\n"+oficioBanner[l]+"\n\n"+strings.Join(lines, "\n")+"\n")
}

func itoa(n int64) string { return fmt.Sprint(n) }

// ---- Tesorería ----

func genTreasuryPractice(Params) []File   { return genTreasury(0) }
func genTreasuryPracticeEN(Params) []File { return genTreasury(1) }
func genTreasuryPracticePT(Params) []File { return genTreasury(2) }

func genTreasury(l int) []File {
	// 1. bank statement: the running balance starts from the opening balance and every row is re-computed here.
	st := [][]string{r(pick(l, "fecha", "date", "data"), pick(l, "hora", "time", "hora"), pick(l, "concepto", "description", "descrição"), pick(l, "cargo", "debit", "débito"), pick(l, "abono", "credit", "crédito"), pick(l, "saldo", "balance", "saldo"))}
	bal := int64(5_000_000)
	st = append(st, r("2026-12-01", "00:00", pick(l, "Saldo inicial", "Opening balance", "Saldo inicial"), "", "", itoa(bal)))
	for _, x := range []struct {
		d, h     string
		c        [3]string
		out, in_ int64
	}{
		{"2026-12-01", "09:12", [3]string{"Cobro cliente Aurora Textil", "Customer receipt Aurora Textil", "Recebimento cliente Aurora Textil"}, 0, 820_000},
		{"2026-12-02", "10:03", [3]string{"Pago nómina quincena", "Payroll payment", "Pagamento da folha"}, 1_250_000, 0},
		{"2026-12-03", "11:40", [3]string{"Pago proveedor Insumos del Norte", "Supplier payment Insumos del Norte", "Pagamento fornecedor Insumos del Norte"}, 310_000, 0},
		{"2026-12-03", "11:41", [3]string{"Pago proveedor Insumos del Norte", "Supplier payment Insumos del Norte", "Pagamento fornecedor Insumos del Norte"}, 310_000, 0},
		{"2026-12-05", "23:48", [3]string{"Transferencia a cuenta nueva 0457", "Transfer to new account 0457", "Transferência para conta nova 0457"}, 500_000, 0},
		{"2026-12-08", "09:30", [3]string{"Cobro cliente Grupo Meridiano", "Customer receipt Grupo Meridiano", "Recebimento cliente Grupo Meridiano"}, 0, 1_430_000},
		{"2026-12-09", "15:20", [3]string{"Pago renta de oficinas", "Office rent", "Aluguel dos escritórios"}, 185_000, 0},
		{"2026-12-12", "10:05", [3]string{"Comisiones bancarias", "Bank fees", "Tarifas bancárias"}, 4_200, 0},
	} {
		bal += x.in_ - x.out
		o, i := "", ""
		if x.out != 0 {
			o = itoa(x.out)
		}
		if x.in_ != 0 {
			i = itoa(x.in_)
		}
		st = append(st, r(x.d, x.h, x.c[l], o, i, itoa(bal)))
	}
	// 2. payables and receivables due in the next weeks
	ap := [][]string{r(pick(l, "factura", "invoice", "fatura"), pick(l, "proveedor", "supplier", "fornecedor"), pick(l, "vencimiento", "due", "vencimento"), pick(l, "importe", "amount", "valor"))}
	for _, x := range [][]string{
		r("FP-1101", "Insumos del Norte", "2026-12-17", "310000"), r("FP-1102", "Logística Andina", "2026-12-21", "145000"), r("FP-1103", "Servicios Ceiba", "2026-12-28", "96000"),
		r("FP-1104", "Energía Verde", "2027-01-05", "212000"), r("FP-1105", "Papelera Central", "2027-01-12", "58000"),
	} {
		ap = append(ap, x)
	}
	ar := [][]string{r(pick(l, "factura", "invoice", "fatura"), pick(l, "cliente", "customer", "cliente"), pick(l, "vencimiento", "due", "vencimento"), pick(l, "importe", "amount", "valor"))}
	for _, x := range [][]string{
		r("FC-2201", "Aurora Textil", "2026-12-19", "640000"), r("FC-2202", "Grupo Meridiano", "2026-12-30", "905000"), r("FC-2203", "Comercial Sierra", "2027-01-08", "380000"), r("FC-2204", "Aurora Textil", "2027-01-20", "720000"),
	} {
		ar = append(ar, x)
	}
	// 3. overdue invoices and the register of payees with their bank account
	reg := [][]string{r(pick(l, "beneficiario", "payee", "beneficiário"), pick(l, "cuenta", "account", "conta"), pick(l, "verificado_el", "verified_on", "verificado_em"))}
	for _, x := range [][]string{r("Insumos del Norte", "0123456789", "2026-03-10"), r("Logística Andina", "0234567890", "2026-05-22"), r("Servicios Ceiba", "0345678901", "2026-02-02"), r("Energía Verde", "0456789012", "2026-07-15")} {
		reg = append(reg, x)
	}
	over := [][]string{r(pick(l, "factura", "invoice", "fatura"), pick(l, "beneficiario", "payee", "beneficiário"), pick(l, "vencida_desde", "overdue_since", "vencida_desde"), pick(l, "importe", "amount", "valor"))}
	for _, x := range [][]string{r("FP-1101", "Insumos del Norte", "2026-12-10", "310000"), r("FP-1102", "Logística Andina", "2026-12-12", "145000"), r("FP-1103", "Servicios Ceiba", "2026-12-13", "96000"), r("FP-1104", "Energía Verde", "2026-12-14", "212000")} {
		over = append(over, x)
	}
	// 4. the batch: one payee's account differs from the register and one invoice appears twice
	batch := [][]string{r(pick(l, "lote", "batch", "lote"), pick(l, "factura", "invoice", "fatura"), pick(l, "beneficiario", "payee", "beneficiário"), pick(l, "cuenta", "account", "conta"), pick(l, "importe", "amount", "valor"), pick(l, "preparado_por", "prepared_by", "preparado_por"))}
	for _, x := range [][]string{
		r("L-1215", "FP-1101", "Insumos del Norte", "0123456789", "310000", "Marta Vélez"),
		r("L-1215", "FP-1102", "Logística Andina", "0234567890", "145000", "Marta Vélez"),
		r("L-1215", "FP-1103", "Servicios Ceiba", "0999000111", "96000", "Marta Vélez"),
		r("L-1215", "FP-1104", "Energía Verde", "0456789012", "212000", "Marta Vélez"),
		r("L-1215", "FP-1104", "Energía Verde", "0456789012", "212000", "Marta Vélez"),
	} {
		batch = append(batch, x)
	}
	// 5. foreign-currency exposure: local = amount × rate, exact to the unit
	fx := [][]string{r(pick(l, "moneda", "currency", "moeda"), pick(l, "tipo", "type", "tipo"), pick(l, "importe_moneda", "amount_fc", "valor_moeda"), pick(l, "tipo_de_cambio", "rate", "taxa"), pick(l, "importe_local", "amount_local", "valor_local"), pick(l, "vencimiento", "due", "vencimento"))}
	for _, x := range []struct {
		cur, kind string
		amt, rate int64
		due       string
	}{
		{"USD", pick(l, "por pagar", "payable", "a pagar"), 40_000, 18, "2026-12-22"}, {"USD", pick(l, "por cobrar", "receivable", "a receber"), 25_000, 18, "2027-01-10"},
		{"EUR", pick(l, "por pagar", "payable", "a pagar"), 12_000, 20, "2027-01-15"}, {"EUR", pick(l, "por cobrar", "receivable", "a receber"), 30_000, 20, "2026-12-30"},
	} {
		fx = append(fx, r(x.cur, x.kind, itoa(x.amt), itoa(x.rate), itoa(x.amt*x.rate), x.due))
	}
	return []File{
		rowsCSV("1", pick(l, "extracto_banco.csv", "bank_statement.csv", "extrato_banco.csv"), st),
		rowsCSV("2", pick(l, "cuentas_por_pagar.csv", "payables.csv", "contas_a_pagar.csv"), ap),
		rowsCSV("2", pick(l, "cuentas_por_cobrar.csv", "receivables.csv", "contas_a_receber.csv"), ar),
		rowsCSV("3", pick(l, "facturas_vencidas.csv", "overdue_invoices.csv", "faturas_vencidas.csv"), over),
		rowsCSV("3", pick(l, "registro_beneficiarios.csv", "payee_register.csv", "cadastro_beneficiarios.csv"), reg),
		rowsCSV("4", pick(l, "lote_de_pagos.csv", "payment_batch.csv", "lote_de_pagamentos.csv"), batch),
		mdL(l, "4", pick(l, "nota_verificacion.md", "verification_note.md", "nota_verificacao.md"), pick(l, "Nota de verificación de cuentas (ejemplo)", "Account verification note (sample)", "Nota de verificação de contas (exemplo)"),
			pick(l, "- La cuenta de Servicios Ceiba del lote no coincide con la del registro: se verifica por llamada al número del registro antes de pagar.", "- The Servicios Ceiba account in the batch does not match the register: it is verified by a call to the register's number before paying.", "- A conta da Servicios Ceiba no lote não coincide com a do cadastro: é verificada por ligação ao número do cadastro antes de pagar."),
			pick(l, "- La preparadora, el aprobador y quien libera deben ser tres personas distintas; el límite de cada firmante lo fija el poder vigente (", "- The preparer, the approver and the releaser must be three different people; each signatory's limit is set by the power in force (", "- A preparadora, o aprovador e quem libera devem ser três pessoas diferentes; o limite de cada assinante é fixado pelo poder vigente (")+oficioAdvisor[l]+")."),
		rowsCSV("5", pick(l, "exposicion_divisas.csv", "fx_exposure.csv", "exposicao_cambial.csv"), fx),
	}
}

// ---- Cumplimiento, riesgos y auditoría interna ----

func genComplianceAuditPractice(Params) []File   { return genComplianceAudit(0) }
func genComplianceAuditPracticeEN(Params) []File { return genComplianceAudit(1) }
func genComplianceAuditPracticePT(Params) []File { return genComplianceAudit(2) }

func genComplianceAudit(l int) []File {
	// register with inherent and residual: score = likelihood × impact (1-5), re-computed here
	rk := [][]string{r("id", pick(l, "riesgo", "risk", "risco"), pick(l, "dueño", "owner", "dono"), pick(l, "probabilidad", "likelihood", "probabilidade"), pick(l, "impacto", "impact", "impacto"), pick(l, "inherente", "inherent", "inerente"), pick(l, "probabilidad_residual", "residual_likelihood", "probabilidade_residual"), pick(l, "residual", "residual", "residual"), pick(l, "ultima_revision", "last_review", "ultima_revisao"))}
	for _, x := range []struct {
		id     string
		t      [3]string
		o      string
		p, i   int
		rp     int
		review string
	}{
		{"R-01", [3]string{"Pago a un proveedor con cuenta bancaria falsa", "Payment to a supplier with a fake bank account", "Pagamento a um fornecedor com conta bancária falsa"}, "Tesorería", 4, 5, 2, "2026-10-01"},
		{"R-02", [3]string{"Acceso excesivo a sistemas financieros", "Excessive access to financial systems", "Acesso excessivo a sistemas financeiros"}, "TI", 3, 4, 2, "2026-03-15"},
		{"R-03", [3]string{"Proveedor crítico sin contrato vigente", "Critical supplier without a valid contract", "Fornecedor crítico sem contrato vigente"}, "Compras", 3, 3, 3, "2026-09-20"},
		{"R-04", [3]string{"Incumplimiento de plazos regulatorios", "Missed regulatory deadlines", "Descumprimento de prazos regulatórios"}, "", 2, 5, 2, "2026-11-05"},
	} {
		rk = append(rk, r(x.id, x.t[l], x.o, fmt.Sprint(x.p), fmt.Sprint(x.i), fmt.Sprint(x.p*x.i), fmt.Sprint(x.rp), fmt.Sprint(x.rp*x.i), x.review))
	}
	// population of payments: two were created and approved by the same person (control deficiency)
	pop := [][]string{r(pick(l, "pago", "payment", "pagamento"), pick(l, "fecha", "date", "data"), pick(l, "importe", "amount", "valor"), pick(l, "creado_por", "created_by", "criado_por"), pick(l, "aprobado_por", "approved_by", "aprovado_por"))}
	people := []string{"Marta Vélez", "Julio Ramos", "Elena Castro", "Diego Paredes"}
	for i := 0; i < 20; i++ {
		cr, ap := people[i%4], people[(i+1)%4]
		if i == 6 || i == 13 {
			ap = cr
		}
		pop = append(pop, r(fmt.Sprintf("PG-%04d", 4100+i), fmt.Sprintf("2026-11-%02d", 1+i), itoa(int64(25_000+i*7_300)), cr, ap))
	}
	acts := [][]string{r("id", pick(l, "accion", "action", "ação"), pick(l, "responsable", "owner", "responsável"), pick(l, "fecha_compromiso", "due_date", "data_compromisso"), pick(l, "estado", "status", "status"))}
	st := [3][3]string{{"abierta", "cerrada", "en curso"}, {"open", "closed", "in progress"}, {"aberta", "fechada", "em curso"}}[l]
	for _, x := range [][]string{
		r("A-01", pick(l, "Actualizar el registro de beneficiarios", "Update the payee register", "Atualizar o cadastro de beneficiários"), "Marta Vélez", "2026-11-30", st[0]),
		r("A-02", pick(l, "Revisar accesos de usuarios con perfil financiero", "Review access of users with a finance profile", "Revisar acessos de usuários com perfil financeiro"), "Rodrigo Salinas", "2026-12-05", st[2]),
		r("A-03", pick(l, "Formalizar el contrato del proveedor crítico", "Formalise the critical supplier contract", "Formalizar o contrato do fornecedor crítico"), "", "2026-12-10", st[0]),
		r("A-04", pick(l, "Capacitar al equipo en prevención de fraude", "Train the team on fraud prevention", "Treinar a equipe em prevenção de fraude"), "Elena Castro", "2026-12-28", st[0]),
		r("A-05", pick(l, "Documentar la conciliación mensual", "Document the monthly reconciliation", "Documentar a conciliação mensal"), "Julio Ramos", "2026-10-31", st[1]),
	} {
		acts = append(acts, x)
	}
	att := [][]string{r(pick(l, "persona", "person", "pessoa"), pick(l, "departamento", "department", "departamento"), pick(l, "enviado", "sent", "enviado"), pick(l, "confirmado", "confirmed", "confirmado"))}
	yes, no := pick(l, "sí", "yes", "sim"), "no"
	if l == 2 {
		no = pick(l, "", "", "não")
	}
	for i, n := range []string{"Marta Vélez", "Julio Ramos", "Elena Castro", "Diego Paredes", "Ana Lugo", "Pablo Soto", "Rosa Beltrán", "Iván Mora"} {
		c := yes
		if i%2 == 1 && i < 8 {
			c = no
		}
		att = append(att, r(n, []string{"Finanzas", "Compras", "Legal", "TI"}[i%4], "2026-12-01", c))
	}
	return []File{
		mdL(l, "1", pick(l, "notas_reunion_riesgos.md", "risk_meeting_notes.md", "notas_reuniao_riscos.md"), pick(l, "Notas de la reunión de riesgos de Finanzas (ejemplo)", "Notes of the Finance risk meeting (sample)", "Notas da reunião de riscos de Finanças (exemplo)"),
			pick(l, "- Preocupa que un proveedor cambie su cuenta bancaria por correo y se pague sin verificar. Dueño: Tesorería.", "- There is concern that a supplier changes its bank account by email and is paid without verification. Owner: Treasury.", "- Preocupa que um fornecedor mude sua conta bancária por e-mail e seja pago sem verificação. Dono: Tesouraria."),
			pick(l, "- Hay usuarios de Finanzas con acceso a pagar y a aprobar. Dueño: TI.", "- There are Finance users with access to both pay and approve. Owner: IT.", "- Há usuários de Finanças com acesso para pagar e aprovar. Dono: TI."),
			pick(l, "- El contrato del proveedor de nómina venció en octubre. Dueño: Compras.", "- The payroll provider's contract expired in October. Owner: Procurement.", "- O contrato do fornecedor da folha venceu em outubro. Dono: Compras."),
			pick(l, "- Falta una persona que lleve el calendario de obligaciones regulatorias; ", "- Nobody keeps the regulatory obligations calendar; ", "- Falta uma pessoa que cuide do calendário de obrigações regulatórias; ")+oficioAdvisor[l]+"."),
		rowsCSV("1", pick(l, "registro_riesgos_actual.csv", "current_risk_register.csv", "registro_riscos_atual.csv"), rk),
		rowsCSV("2", pick(l, "poblacion_pagos.csv", "payments_population.csv", "populacao_pagamentos.csv"), pop),
		mdL(l, "3", pick(l, "hilo_auditoria.md", "audit_thread.md", "conversa_auditoria.md"), pick(l, "Hilo de la auditoría de pagos (ejemplo)", "Payments audit thread (sample)", "Conversa da auditoria de pagamentos (exemplo)"),
			pick(l, "**Auditor:** En la muestra, dos pagos fueron creados y aprobados por la misma persona (PG-4106 y PG-4113).", "**Auditor:** In the sample, two payments were created and approved by the same person (PG-4106 and PG-4113).", "**Auditor:** Na amostra, dois pagamentos foram criados e aprovados pela mesma pessoa (PG-4106 e PG-4113)."),
			pick(l, "**Finanzas:** Fue en cierre de mes, faltaba la otra persona; no hubo mala intención.", "**Finance:** It was month-end and the other person was away; there was no bad intent.", "**Finanças:** Foi no fechamento do mês e a outra pessoa estava ausente; não houve má intenção."),
			pick(l, "**Auditor:** El criterio es la política de pagos: crear y aprobar son personas distintas. Pido la evidencia de la excepción autorizada.", "**Auditor:** The criterion is the payments policy: creating and approving are different people. I request the evidence of the authorised exception.", "**Auditor:** O critério é a política de pagamentos: criar e aprovar são pessoas diferentes. Peço a evidência da exceção autorizada."),
			pick(l, "**Finanzas:** No hay autorización escrita; la anexo si la encuentro.", "**Finance:** There is no written authorisation; I will attach it if I find it.", "**Finanças:** Não há autorização escrita; anexo se a encontrar.")),
		rowsCSV("4", pick(l, "acciones_correctivas.csv", "corrective_actions.csv", "acoes_corretivas.csv"), acts),
		rowsCSV("5", pick(l, "atestacion_politica.csv", "policy_attestation.csv", "atestacao_politica.csv"), att),
		mdL(l, "5", pick(l, "politica_a_atestar.md", "policy_to_attest.md", "politica_a_atestar.md"), pick(l, "Política de conflicto de interés (ejemplo)", "Conflict of interest policy (sample)", "Política de conflito de interesses (exemplo)"),
			pick(l, "Cada persona declara por escrito si tiene un interés que choque con su puesto. El texto legal definitivo: ", "Each person declares in writing any interest that conflicts with their position. The final legal text: ", "Cada pessoa declara por escrito se tem um interesse que colida com seu cargo. O texto legal definitivo: ")+oficioAdvisor[l]+"."),
	}
}

// ---- Calidad y Seguridad e Higiene ----

func genQualityEHSPractice(Params) []File   { return genQualityEHS(0) }
func genQualityEHSPracticeEN(Params) []File { return genQualityEHS(1) }
func genQualityEHSPracticePT(Params) []File { return genQualityEHS(2) }

func genQualityEHS(l int) []File {
	nc := [][]string{r(pick(l, "ficha", "sheet", "ficha"), pick(l, "fecha", "date", "data"), pick(l, "area", "area", "área"), pick(l, "descripcion", "description", "descrição"), pick(l, "estado", "status", "status"), pick(l, "fecha_compromiso", "due_date", "data_compromisso"))}
	op, cl := pick(l, "abierta", "open", "aberta"), pick(l, "cerrada", "closed", "fechada")
	for _, x := range []struct {
		id, d, area string
		t           [3]string
		st, due     string
	}{
		{"NC-101", "2026-10-12", "Producción", [3]string{"Lote con etiqueta ilegible", "Batch with an illegible label", "Lote com etiqueta ilegível"}, cl, "2026-11-12"},
		{"NC-102", "2026-11-03", "Almacén", [3]string{"Producto almacenado sin identificar", "Product stored unidentified", "Produto armazenado sem identificação"}, op, "2026-11-30"},
		{"NC-103", "2026-11-18", "Producción", [3]string{"Medida fuera de tolerancia en 4 piezas", "Dimension out of tolerance on 4 parts", "Medida fora da tolerância em 4 peças"}, op, "2026-12-20"},
		{"NC-104", "2026-12-01", "Mantenimiento", [3]string{"Calibración vencida de un calibrador", "Expired calibration of a gauge", "Calibração vencida de um calibrador"}, op, "2026-12-10"},
	} {
		nc = append(nc, r(x.id, x.d, x.area, x.t[l], x.st, x.due))
	}
	sop := [][]string{r(pick(l, "codigo", "code", "código"), pick(l, "titulo", "title", "título"), pick(l, "dueño", "owner", "dono"), "version", pick(l, "vigente_hasta", "valid_until", "vigente_até"))}
	for _, x := range []struct {
		c string
		t [3]string
		o string
		v string
		u string
	}{
		{"PR-001", [3]string{"Control de documentos", "Document control", "Controle de documentos"}, "Calidad", "4", "2027-06-30"},
		{"PR-014", [3]string{"Bloqueo y etiquetado de máquinas", "Lockout and tagout of machines", "Bloqueio e etiquetagem de máquinas"}, "Seguridad", "2", "2026-09-30"},
		{"PR-022", [3]string{"Manejo de sustancias químicas", "Handling of chemical substances", "Manuseio de substâncias químicas"}, "Seguridad", "3", "2026-11-15"},
		{"PR-030", [3]string{"Inspección de recepción", "Receiving inspection", "Inspeção de recebimento"}, "", "1", "2027-03-31"},
		{"PR-041", [3]string{"Calibración de instrumentos", "Calibration of instruments", "Calibração de instrumentos"}, "Mantenimiento", "5", "2027-01-31"},
	} {
		sop = append(sop, r(x.c, x.t[l], x.o, x.v, x.u))
	}
	tr := [][]string{r(pick(l, "persona", "person", "pessoa"), pick(l, "puesto", "position", "cargo"), pick(l, "curso", "course", "curso"), pick(l, "vence", "expires", "vence"))}
	course := [3][3]string{{"Primeros auxilios", "Uso de extintores", "Manejo de montacargas"}, {"First aid", "Fire extinguisher use", "Forklift operation"}, {"Primeiros socorros", "Uso de extintores", "Operação de empilhadeira"}}[l]
	for _, x := range [][]string{
		r("Luis Ortega", "Operador", course[2], "2027-02-10"), r("Carla Reyes", "Operadora", course[0], "2026-11-30"), r("Hugo Pineda", "Operador", course[1], "2026-12-01"),
		r("Nora Salas", "Supervisora", course[0], "2027-05-20"), r("Iván Duarte", "Montacarguista", course[2], "2026-10-15"), r("Sara Lima", "Almacenista", course[1], "2027-01-08"),
	} {
		tr = append(tr, x)
	}
	ins := [][]string{r(pick(l, "punto", "point", "ponto"), pick(l, "criterio", "criterion", "critério"), pick(l, "resultado", "result", "resultado"), pick(l, "observacion", "remark", "observação"))}
	ok, bad := pick(l, "cumple", "pass", "conforme"), pick(l, "no cumple", "fail", "não conforme")
	for _, x := range []struct {
		t    [3]string
		c    [3]string
		res  string
		note [3]string
	}{
		{[3]string{"Extintores", "Fire extinguishers", "Extintores"}, [3]string{"Con carga y señalizados", "Charged and signposted", "Com carga e sinalizados"}, ok, [3]string{"", "", ""}},
		{[3]string{"Salidas de emergencia", "Emergency exits", "Saídas de emergência"}, [3]string{"Libres de obstáculos", "Free of obstacles", "Livres de obstáculos"}, bad, [3]string{"Cajas apiladas frente a la salida B", "Boxes stacked in front of exit B", "Caixas empilhadas em frente à saída B"}},
		{[3]string{"Equipo de protección", "Protective equipment", "Equipamento de proteção"}, [3]string{"Se usa en el área marcada", "Worn in the marked area", "Usado na área marcada"}, ok, [3]string{"", "", ""}},
		{[3]string{"Piso de la nave", "Shop floor", "Piso do galpão"}, [3]string{"Sin derrames", "No spills", "Sem derramamentos"}, bad, [3]string{"Derrame de aceite junto a la prensa 2", "Oil spill next to press 2", "Derramamento de óleo junto à prensa 2"}},
	} {
		ins = append(ins, r(x.t[l], x.c[l], x.res, x.note[l]))
	}
	return []File{
		rowsCSV("1", pick(l, "no_conformidades.csv", "non_conformities.csv", "nao_conformidades.csv"), nc),
		mdL(l, "2", pick(l, "relato_incidente.md", "incident_account.md", "relato_incidente.md"), pick(l, "Relato de un cuasi accidente (ejemplo)", "Account of a near miss (sample)", "Relato de um quase acidente (exemplo)"),
			pick(l, "El 10 de diciembre a las 16:40, en la bodega 2, una caja cayó de la estantería a un metro de un operador. No hubo lesiones.", "On 10 December at 16:40, in warehouse 2, a box fell from the shelf one metre from an operator. Nobody was hurt.", "Em 10 de dezembro às 16:40, no depósito 2, uma caixa caiu da prateleira a um metro de um operador. Ninguém se feriu."),
			pick(l, "La estantería llevaba una semana sobrecargada y el letrero de carga máxima estaba tapado. Se acordonó la zona. Acción inmediata: descargar el nivel superior.", "The shelf had been overloaded for a week and the maximum load sign was covered. The area was cordoned off. Immediate action: unload the top level.", "A prateleira estava sobrecarregada havia uma semana e a placa de carga máxima estava coberta. A área foi isolada. Ação imediata: descarregar o nível superior."),
			pick(l, "Las obligaciones de reporte a la autoridad laboral dependen del país: ", "Reporting obligations to the labour authority depend on the country: ", "As obrigações de comunicação à autoridade trabalhista dependem do país: ")+oficioAdvisor[l]+"."),
		rowsCSV("3", pick(l, "procedimientos.csv", "procedures.csv", "procedimentos.csv"), sop),
		rowsCSV("4", pick(l, "matriz_capacitacion.csv", "training_matrix.csv", "matriz_treinamento.csv"), tr),
		rowsCSV("5", pick(l, "lista_inspeccion.csv", "inspection_checklist.csv", "lista_inspecao.csv"), ins),
	}
}
