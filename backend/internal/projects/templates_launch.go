package projects

// C19: launch templates of Marketing and the direction offices: a campaign, a go-to-market product launch and an
// event. Each ends with a human gate before anything goes out: the plans only prepare, nobody publishes from here.
// Agents are the roles of the catalog (analyst, sales, legal, assistant, operations, accounting).

const (
	idCampaignLaunch = "tpl-campaign-launch"
	idGTMLaunch      = "tpl-gtm-launch"
	idEventLaunch    = "tpl-event-launch"
)

type launchStep struct {
	key, id, es, en, agent, cx string
	deps                       []string
}

func launchNodes(prefix string, steps []launchStep) []TemplateNode {
	out := make([]TemplateNode, 0, len(steps))
	for _, s := range steps {
		out = append(out, tnode(s.key, "proj."+prefix+"."+s.id, s.agent, s.cx, s.deps...))
	}
	return out
}

func launchTexts(prefix string, es, en map[string]string, steps []launchStep) {
	for _, s := range steps {
		es["proj."+prefix+"."+s.id], en["proj."+prefix+"."+s.id] = s.es, s.en
	}
}

var (
	campaignSteps = []launchStep{
		{"c1", "c1", "Definir objetivo, público y mensaje central", "Define the goal, audience and core message", "analyst", "M", nil},
		{"c2", "c2", "Armar la matriz de mensajes y las afirmaciones que necesitan soporte", "Build the message matrix and the claims that need support", "assistant", "M", []string{"c1"}},
		{"c3", "c3", "Presupuesto por canal", "Budget by channel", "accounting", "M", []string{"c1"}},
		{"c4", "c4", "Redactar las piezas por canal en la voz de la marca", "Draft the pieces by channel in the brand voice", "assistant", "L", []string{"c2"}},
		{"c5", "c5", "Calendario editorial de la campaña con fechas y responsables", "Editorial calendar of the campaign with dates and owners", "operations", "M", []string{"c3", "c4"}},
		{"l1", "l1", "Revisión de afirmaciones y revisión legal", "Claims review and legal review", "legal", "M", []string{"c4"}},
		{"g1", "g1", "Aprobación de la campaña por la dirección de marca", "Campaign approval by the brand lead", "", "", []string{"c5", "l1"}},
		{"m1", "m1", "Plan de medición y reporte de resultados", "Measurement plan and results report", "analyst", "M", []string{"g1"}},
	}
	gtmSteps = []launchStep{
		{"p1", "p1", "Posicionamiento, público y propuesta de valor", "Positioning, audience and value proposition", "analyst", "M", nil},
		{"p2", "p2", "Precios y condiciones comerciales", "Pricing and commercial terms", "sales", "M", []string{"p1"}},
		{"p3", "p3", "Materiales de venta y preguntas frecuentes", "Sales material and FAQ", "assistant", "L", []string{"p1"}},
		{"p4", "p4", "Revisión legal de afirmaciones y términos", "Legal review of claims and terms", "legal", "M", []string{"p2", "p3"}},
		{"p5", "p5", "Plan de comunicación interna y capacitación de ventas", "Internal communication and sales training plan", "operations", "M", []string{"p3"}},
		{"g1", "g1", "Aprobación de salida al mercado por la dirección", "Go-to-market approval by the leadership", "", "", []string{"p4", "p5"}},
		{"p6", "p6", "Plan de lanzamiento y comunicado", "Launch plan and press release", "assistant", "M", []string{"g1"}},
	}
	eventSteps = []launchStep{
		{"e1", "e1", "Objetivo, aforo, fecha y presupuesto del evento", "Event goal, capacity, date and budget", "operations", "M", nil},
		{"e2", "e2", "Lugar y proveedores: cotizar y comparar", "Venue and suppliers: quote and compare", "operations", "M", []string{"e1"}},
		{"e3", "e3", "Revisión de contratos de proveedores y patrocinios", "Review of supplier and sponsorship contracts", "legal", "M", []string{"e2"}},
		{"e4", "e4", "Lista de invitados, consentimiento de datos y comunicación", "Guest list, data consent and communication", "assistant", "M", []string{"e1"}},
		{"e5", "e5", "Cronograma hacia atrás con responsables", "Backward schedule with owners", "operations", "M", []string{"e2"}},
		{"g1", "g1", "Aprobación del presupuesto y los contratos", "Approval of the budget and contracts", "", "", []string{"e3", "e5"}},
		{"e6", "e6", "Informe posterior al evento y lecciones aprendidas", "Post-event report and lessons learned", "analyst", "M", []string{"g1", "e4"}},
	}
)

func launchTemplate(id, key, prefix string, steps []launchStep, action string) Template {
	nodes := launchNodes(prefix, steps)
	for i := range nodes {
		if nodes[i].Key == "g1" {
			nodes[i].Kind = KindGate
			nodes[i].Agent, nodes[i].Complexity = "", ""
			nodes[i].Secs = 8
			nodes[i].Approval = &TemplateApproval{Action: action, Risk: "medium"}
		}
	}
	return Template{ID: id, Key: key, Version: 1, Builtin: true, NameKey: "proj." + prefix + ".name", DescriptionKey: "proj." + prefix + ".desc", Params: []TemplateParam{},
		Objectives: []TemplateObjective{{Key: "o1", TitleKey: "proj." + prefix + ".o1", Workflows: []TemplateWorkflow{{Key: "w1", TitleKey: "proj." + prefix + ".w1", Nodes: nodes}}}}}
}

func launchTemplates() []Template {
	return []Template{
		launchTemplate(idCampaignLaunch, "campaign_launch", "cl", campaignSteps, "approve_plan"),
		launchTemplate(idGTMLaunch, "product_launch_gtm", "gt", gtmSteps, "approve_plan"),
		launchTemplate(idEventLaunch, "event_launch", "ev", eventSteps, "approve_budget"),
	}
}

func init() {
	es, en := i18n["es"], i18n["en"]
	for _, d := range []struct {
		p, nameEs, nameEn, descEs, descEn string
		steps                             []launchStep
	}{
		{"cl", "Lanzamiento de campaña", "Campaign launch", "De la idea a la campaña aprobada: mensajes con soporte, piezas, calendario, revisión legal y medición. No publica nada.", "From idea to approved campaign: supported messages, pieces, calendar, legal review and measurement. It publishes nothing.", campaignSteps},
		{"gt", "Lanzamiento de producto (salida al mercado)", "Product launch (go-to-market)", "Posicionamiento, precios, materiales, revisión legal y aprobación de la dirección antes de salir al mercado.", "Positioning, pricing, materials, legal review and leadership approval before going to market.", gtmSteps},
		{"ev", "Lanzamiento de evento", "Event launch", "Cronograma hacia atrás, proveedores, contratos y presupuesto con aprobación antes de comprometer nada.", "Backward schedule, suppliers, contracts and budget with approval before committing anything.", eventSteps},
	} {
		es["proj."+d.p+".name"], en["proj."+d.p+".name"] = d.nameEs, d.nameEn
		es["proj."+d.p+".desc"], en["proj."+d.p+".desc"] = d.descEs, d.descEn
		es["proj."+d.p+".o1"], en["proj."+d.p+".o1"] = d.nameEs+": {goal}", d.nameEn+": {goal}"
		es["proj."+d.p+".w1"], en["proj."+d.p+".w1"] = "Plan", "Plan"
		launchTexts(d.p, es, en, d.steps)
	}
}
