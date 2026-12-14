package demodata

import (
	"fmt"
	"sort"
	"strings"

	"aiworkforce/backend/internal/officedoc"
)

// The practice sets of the departments (audit 2026-12-13 #10): what a department can try everything on before using its own
// files («modo práctica»). Every set is FICTIONAL and DETERMINISTIC like the rest of the package, written in Spanish, and each
// file belongs to one of the five quick wins of the department's first week (File.Input = "1".."5", "" = the readme), so the
// product can hand the right file to the right step. The numbers reconcile (the tests re-read the files): the planted
// differences are exactly the ones the readme announces, so a person can check what the agent found.
//
// Nothing here is a legal or fiscal rule: where a rule depends on the country the file says «confirma con tu asesor».

// PracticeBanner is the first line of every text, document and PDF of a practice set.
const PracticeBanner = "DATOS DE EJEMPLO FICTICIOS: no corresponden a ninguna empresa, persona ni operación real."

// PracticePrefix starts the name of every file of a practice set, so it is never taken for a real one.
const PracticePrefix = "ejemplo_"

// practiceNow is the «today» of every practice set (the dates inside the files are relative to it).
const practiceNow = "2026-12-15"

var deptGenerators = map[string]func(p Params) []File{
	"accounting":       genAccountingPractice,
	"procurement":      genProcurementPractice,
	"hr":               genHRPractice,
	"sales":            genSalesPractice,
	"support":          genSupportPractice,
	"legal":            genLegalPractice,
	"operations":       genOperationsPractice,
	"marketing":        genMarketingPractice,
	"it_support":       genITPractice,
	"direction":        genDirectionPractice,
	"treasury":         genTreasuryPractice,
	"compliance_audit": genComplianceAuditPractice,
	"quality_ehs":      genQualityEHSPractice,
}

// DepartmentProfessions lists the professions that have a practice set, sorted.
func DepartmentProfessions() []string {
	out := make([]string, 0, len(deptGenerators))
	for k := range deptGenerators {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

// HasDepartment reports whether a profession has a practice set.
func HasDepartment(profession string) bool { _, ok := deptGenerators[profession]; return ok }

// locSet is what changes with the language of a practice set: the banner, the file prefix, the readme and the generators.
type locSet struct {
	banner, prefix, readmeName string
	readme                     func(files []File) string
	gens                       map[string]func(p Params) []File
}

// locSetOf: Spanish is the base (departments.go); English and Portuguese live in departments_en.go and departments_pt.go.
func locSetOf(loc string) locSet {
	switch loc {
	case "en":
		return locSet{practiceBannerEN, practicePrefixEN, "README.md", practiceReadmeEN, deptGeneratorsEN}
	case "pt":
		return locSet{practiceBannerPT, practicePrefixPT, "LEIAME.md", practiceReadmePT, deptGeneratorsPT}
	}
	return locSet{PracticeBanner, PracticePrefix, "LEEME.md", nil, deptGenerators}
}

// PracticePrefixOf is the prefix of the file names of a practice set in a language.
func PracticePrefixOf(loc string) string { return locSetOf(loc).prefix }

// GenerateDepartment builds the practice set of a profession in the language of p.Locale (es, en or pt; es by default):
// the readme and the files of its five quick wins.
func GenerateDepartment(profession string, p Params) (Set, error) {
	ls := locSetOf(p.Locale)
	g, ok := ls.gens[profession]
	if !ok {
		return Set{}, fmt.Errorf("no practice set for the department %q", profession)
	}
	files := g(p)
	for i := range files {
		if !strings.HasPrefix(files[i].Name, ls.prefix) {
			files[i].Name = ls.prefix + files[i].Name
		}
	}
	readme := ""
	if ls.readme != nil {
		readme = ls.readme(files)
	} else {
		readme = practiceReadme(profession, files)
	}
	files = append(files, md("", ls.prefix+ls.readmeName, readme))
	for i := range files {
		if len(files[i].Data) == 0 {
			return Set{}, fmt.Errorf("practice set %q produced an empty file %q", profession, files[i].Name)
		}
	}
	return Set{Files: files}, nil
}

// SampleNames are the names of the files of every language's practice set of a profession (what the server looks for in a
// request to know that it is practice work).
func SampleNames(profession string) []string {
	var out []string
	for _, loc := range []string{"es", "en", "pt"} {
		if s, err := GenerateDepartment(profession, Params{Locale: loc}); err == nil {
			for _, f := range s.Files {
				out = append(out, f.Name)
			}
		}
	}
	return out
}

func practiceReadme(profession string, files []File) string {
	var b strings.Builder
	b.WriteString("# Datos de ejemplo para practicar\n\n" + PracticeBanner + "\n\n")
	b.WriteString("Esta carpeta es el «modo práctica» de tu departamento: sirve para probar cada pedido de la primera semana sin tocar tus archivos reales. ")
	b.WriteString("Nada de aquí entra en los informes ni en las métricas de tu departamento, y se borra de una vez con «Quitar los datos de ejemplo».\n\n")
	b.WriteString("«Hoy» en estos datos es el " + practiceNow + ".\n\n## Qué hay\n")
	for _, f := range files {
		if f.Input != "" {
			b.WriteString("- Paso " + f.Input + ": `" + PracticePrefix + strings.TrimPrefix(f.Name, PracticePrefix) + "`\n")
		}
	}
	return b.String()
}

// ---- helpers ----

func rowsCSV(input, name string, rows [][]string) File {
	var c csvb
	for _, r := range rows {
		c.row(r...)
	}
	return file(input, name, c.bytes())
}

func r(f ...string) []string { return f }

func mdDoc(input, name, title string, lines ...string) File {
	return md(input, name, "# "+title+"\n\n"+PracticeBanner+"\n\n"+strings.Join(lines, "\n")+"\n")
}

// officeFile builds a real xlsx, docx or pdf (by the extension) from the structured model of internal/officedoc.
func officeFile(input, name string, d officedoc.Doc) File {
	data, err := officedoc.Build(officedoc.FormatOfName(name), d)
	if err != nil {
		panic("demodata: " + name + ": " + err.Error()) // fixed data: a bad document is a build bug
	}
	return file(input, name, data)
}

func banner() officedoc.Block { return officedoc.Block{Type: "paragraph", Text: PracticeBanner} }

func textCols(h ...string) []officedoc.Column {
	out := make([]officedoc.Column, len(h))
	for i, x := range h {
		out[i] = officedoc.Column{Header: x}
	}
	return out
}

func anyRow(f ...any) []any { return f }

var months = []string{"enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"}

// ---- Contabilidad ----

// AccountingPlanted are the differences planted in the accounting set (the tests check them against the files).
const (
	AccountingInvoicesOffPO    = 3 // invoices whose amount differs from their purchase order
	AccountingInvoiceWithoutPO = 1 // an invoice with no purchase order
	AccountingShortReceipts    = 2 // invoices for more units than were received
	AccountingBankOnly         = 4 // in the bank statement, not in the ledger
	AccountingLedgerOnly       = 3 // in the ledger, not in the bank statement
)

func genAccountingPractice(p Params) []File {
	r0 := newRNG(p, "dept-accounting")
	suppliers := []string{"Tornillos del Norte", "Papelera Central", "Servicios Logísticos Andes", "Limpieza Total", "Tecnología y Redes", "Mobiliario Ceiba", "Energía Verde", "Seguridad Integral"}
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
	oc := [][]string{r("oc", "proveedor", "unidades", "precio_unitario", "importe_oc")}
	rec := [][]string{r("oc", "unidades_recibidas", "fecha_recepcion")}
	inv := [][]string{r("folio_factura", "proveedor", "oc", "fecha", "subtotal", "iva_16", "total")}
	for i, x := range pos {
		oc = append(oc, r(x.id, x.sup, fmt.Sprint(x.units), fmtC(cents(x.price)), fmtC(x.poAmountCents)))
		rec = append(rec, r(x.id, fmt.Sprint(x.recv), fmt.Sprintf("2026-11-%02d", 3+i)))
		iva := frac(x.invAmount, 0.16)
		ocRef := x.id
		inv = append(inv, r(fmt.Sprintf("F-%05d", 8100+i), x.sup, ocRef, fmt.Sprintf("2026-11-%02d", 5+i), fmtC(x.invAmount), fmtC(iva), fmtC(x.invAmount+iva)))
	}
	inv = append(inv, r("F-08113", "Consultores Asociados Delta", "", "2026-11-28", "12500.00", "2000.00", "14500.00")) // no purchase order
	// bank rec: statement and ledger share most lines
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
		common = append(common, mv{fmt.Sprintf("2026-11-%02d", 2+i*2), fmt.Sprintf("REF%04d", 4100+i), []string{"Cobro cliente", "Pago proveedor", "Comisión bancaria", "Transferencia"}[i%4], a})
	}
	bankOnly := []mv{{"2026-11-27", "REF9001", "Comisión por manejo de cuenta", -4_500}, {"2026-11-28", "REF9002", "Interés a favor", 1_820}, {"2026-11-29", "REF9003", "Cargo domiciliado sin registrar", -38_900}, {"2026-11-30", "REF9004", "Depósito sin identificar", 250_000}}
	ledgerOnly := []mv{{"2026-11-26", "CHQ0071", "Cheque 71 en tránsito", -120_000}, {"2026-11-27", "CHQ0072", "Cheque 72 en tránsito", -64_000}, {"2026-11-30", "DEP0310", "Depósito en tránsito", 310_000}}
	opening := cents(18_500_000)
	bank := [][]string{r("fecha", "referencia", "concepto", "importe", "saldo")}
	ledger := [][]string{r("fecha", "referencia", "concepto", "importe")}
	bal := opening
	for _, m := range append(append([]mv{}, common...), bankOnly...) {
		bal += m.amt
		bank = append(bank, r(m.date, m.ref, m.concept, fmtC(m.amt), fmtC(bal)))
	}
	for _, m := range append(append([]mv{}, common...), ledgerOnly...) {
		ledger = append(ledger, r(m.date, m.ref, m.concept, fmtC(m.amt)))
	}
	// budget vs actual: the 10 biggest variances are the first ten lines by construction
	accounts := []string{"Sueldos y salarios", "Renta de oficinas", "Servicios de TI", "Publicidad", "Viáticos", "Mantenimiento", "Honorarios profesionales", "Seguros", "Papelería", "Capacitación", "Telefonía", "Energía", "Fletes", "Software", "Limpieza"}
	bud := officedoc.Sheet{Name: "Presupuesto vs real", Columns: []officedoc.Column{{Header: "cuenta"}, {Header: "presupuesto", Type: officedoc.TypeCurrency}, {Header: "real", Type: officedoc.TypeCurrency}, {Header: "variacion", Type: officedoc.TypeCurrency}}}
	budCSV := [][]string{r("cuenta", "presupuesto", "real", "variacion")}
	for i, a := range accounts {
		b := between(r0, 4_000_000, 60_000_000)
		real := b + cents(float64(b)*(float64(i%5)-2)*0.045) + cents(r0.Intn(150_000))
		bud.Rows = append(bud.Rows, anyRow(a, float64(b)/100, float64(real)/100, float64(real-b)/100))
		budCSV = append(budCSV, r(a, fmtC(b), fmtC(real), fmtC(real-b)))
	}
	return []File{
		rowsCSV("1", "facturas_recibidas.csv", inv),
		rowsCSV("2", "ordenes_de_compra.csv", oc),
		rowsCSV("2", "recepciones.csv", rec),
		mdDoc("3", "checklist_cierre_anterior.md", "Checklist del cierre de octubre (ejemplo)",
			"- [x] Conciliar bancos (responsable: Marta Vélez, día 2)", "- [x] Registrar provisiones de nómina y servicios (Raúl Ortega, día 2)",
			"- [x] Cerrar cuentas por pagar y recibir facturas pendientes (Ana Salgado, día 3)", "- [x] Depreciación y amortización (Raúl Ortega, día 3)",
			"- [ ] Conciliación intercompañía (Marta Vélez, día 4): quedó pendiente en octubre", "- [x] Revisión de variaciones contra presupuesto (Controller, día 4)",
			"- [x] Impuestos del mes: preparar el cálculo para revisión (Ana Salgado, día 5)", "- [x] Aprobación final del cierre (Controller, día 6)", "",
			"Calendario fiscal del mes (de ejemplo, **confirma con tu asesor** las fechas de tu país): declaración mensual de impuestos el día 17; cierre contable objetivo: 6 días hábiles."),
		officeFile("4", "presupuesto_vs_real.xlsx", officedoc.Doc{Title: "Presupuesto vs real, noviembre (ejemplo)", Sheets: []officedoc.Sheet{bud}}),
		rowsCSV("4", "presupuesto_vs_real.csv", budCSV),
		rowsCSV("5", "estado_de_cuenta_banco.csv", bank),
		rowsCSV("5", "auxiliar_bancos.csv", ledger),
	}
}

// ---- Compras ----

// ProcurementPlanted: purchases outside the framework contracts.
const ProcurementOffContract = 2

func genProcurementPractice(p Params) []File {
	r0 := newRNG(p, "dept-procurement")
	type quote struct {
		sup      string
		lead     int
		pay      string
		warranty string
		unit     []int
	}
	items := []string{"Silla ergonómica modelo E2", "Escritorio ajustable 140 cm", "Archivero metálico de 4 cajones"}
	qty := []int{40, 25, 12}
	quotes := []quote{
		{"Mobiliario Ceiba", 15, "30 días", "24 meses", []int{2450, 4890, 1980}},
		{"Oficinas del Valle", 22, "45 días", "12 meses", []int{2290, 5120, 1850}},
		{"Muebles Corporativos Andina", 10, "contado", "36 meses", []int{2780, 4650, 2140}},
	}
	var out []File
	for i, q := range quotes {
		var total int
		var lines []string
		for k, it := range items {
			sub := qty[k] * q.unit[k]
			total += sub
			lines = append(lines, fmt.Sprintf("%s: %d unidades a %d cada una, subtotal %d", it, qty[k], q.unit[k], sub))
		}
		d := officedoc.Doc{Title: "Cotización " + fmt.Sprintf("COT-%d", 7100+i) + " - " + q.sup, Blocks: []officedoc.Block{
			banner(),
			{Type: "paragraph", Text: "Proveedor: " + q.sup + ". Fecha: 2026-12-02. Vigencia de la oferta: 30 días."},
			{Type: "bullets", Items: lines},
			{Type: "paragraph", Text: fmt.Sprintf("Total sin impuestos: %d. Plazo de entrega: %d días. Condiciones de pago: %s. Garantía: %s.", total, q.lead, q.pay, q.warranty)},
		}}
		out = append(out, officeFile("1", fmt.Sprintf("cotizacion_%c_%s.pdf", 'a'+i, slug(q.sup)), d))
	}
	out = append(out,
		mdDoc("2", "requisicion.md", "Requisición REQ-0457 (ejemplo)",
			"- Solicitante: Julia Rendón, Operaciones (centro de costo 3100)", "- Necesidad: 40 sillas ergonómicas, 25 escritorios ajustables y 12 archiveros para la nueva planta, necesarios en 5 semanas.",
			"- Presupuesto aprobado: 270 000 sin impuestos.", "- Criterios que pide el área: garantía mínima de 24 meses, entrega en sitio, instalación incluida.", "- Proveedores sugeridos: los de la carpeta de proveedores aprobados."),
	)
	contracts := [][]string{r("proveedor", "categoria", "precio_unitario_pactado", "vigencia_hasta")}
	orders := [][]string{r("oc", "proveedor", "categoria", "precio_unitario", "unidades", "contrato_marco")}
	cats := []struct {
		sup, cat string
		price    int
	}{{"Papelera Central", "papel carta caja 10 resmas", 890}, {"Limpieza Total", "garrafa de desinfectante 20 l", 640}, {"Tecnología y Redes", "cable de red cat6 305 m", 2100}, {"Seguridad Integral", "chaleco reflectante", 185}}
	for _, c := range cats {
		contracts = append(contracts, r(c.sup, c.cat, fmt.Sprint(c.price), "2027-06-30"))
	}
	for i := 0; i < 10; i++ {
		c := cats[i%len(cats)]
		price, frame := c.price, "sí"
		sup := c.sup
		if i == 3 { // outside the contract: other supplier, no framework
			sup, frame = "Distribuidora Rápida", "no"
			price = c.price + 140
		}
		if i == 7 { // the supplier of the contract at a price above the agreed one
			price, frame = c.price+95, "sí"
		}
		orders = append(orders, r(fmt.Sprintf("OC-%04d", 3300+i), sup, c.cat, fmt.Sprint(price), fmt.Sprint(5+r0.Intn(40)), frame))
	}
	out = append(out, rowsCSV("3", "ordenes_del_mes.csv", orders), rowsCSV("3", "contratos_marco.csv", contracts))
	open := [][]string{r("oc", "proveedor", "fecha_prometida", "importe", "estado", "responsable")}
	for i := 0; i < 9; i++ {
		d := 2 + i*3
		open = append(open, r(fmt.Sprintf("OC-%04d", 3100+i*7), []string{"Mobiliario Ceiba", "Papelera Central", "Energía Verde", "Servicios Logísticos Andes"}[i%4], fmt.Sprintf("2026-12-%02d", d), fmtC(between(r0, 500_000, 9_000_000)), []string{"abierta", "parcial", "abierta"}[i%3], []string{"Julia Rendón", "Pedro Alarcón"}[i%2]))
	}
	out = append(out, rowsCSV("4", "oc_abiertas.csv", open))
	out = append(out, mdDoc("5", "documentos_del_proveedor.md", "Expediente de Servicios Logísticos Andes (ejemplo)",
		"- Constancia de situación fiscal: presentada, vigente.", "- Opinión de cumplimiento de obligaciones fiscales: fecha 2026-08-14 (suele pedirse con antigüedad máxima de 3 meses: confirma con tu asesor).",
		"- Póliza de seguro de responsabilidad civil: vence 2027-02-28.", "- Certificación de calidad: vence 2026-12-31.", "- Acuerdo de confidencialidad: firmado 2025-05-10, vigencia 3 años.",
		"- Carátula bancaria: **falta**.", "- Referencias comerciales: 2 de 3 presentadas.", "- Alta en el catálogo de proveedores: pendiente de los documentos que faltan."))
	return out
}

// ---- Recursos Humanos ----

func genHRPractice(p Params) []File {
	cv := func(name, years, edu, exp, skills string) string {
		return "- Nombre: " + name + "\n- Experiencia: " + years + " años\n- Formación: " + edu + "\n- Trayectoria: " + exp + "\n- Herramientas: " + skills
	}
	sys := [][]string{r("sistema", "para_que_se_usa", "afecta_a_personas", "decide_o_apoya", "proveedor", "supervision_humana")}
	for _, s := range [][]string{
		r("Filtro de currículums", "Ordena candidaturas por coincidencia con el puesto", "sí, candidatos", "apoya", "Proveedor ficticio Talentia", "Una persona de selección decide cada paso"),
		r("Asistente de políticas internas", "Responde dudas de vacaciones y beneficios", "sí, empleados", "apoya", "Plataforma de agentes", "Cita la política; RR. HH. revisa casos dudosos"),
		r("Analítica de rotación", "Predice bajas por área", "sí, empleados", "apoya", "Proveedor ficticio Datum", "Solo informes agregados"),
		r("Chat de soporte de nómina", "Contesta consultas de recibos", "sí, empleados", "apoya", "Plataforma de agentes", "Nómina revisa cada corrección"),
	} {
		sys = append(sys, s)
	}
	cut := [][]string{r("concepto", "periodicidad", "fecha_de_corte", "fecha_de_pago", "responsable"),
		r("Nómina quincenal", "quincenal", "2026-12-12", "2026-12-15", "Nómina"), r("Nómina quincenal", "quincenal", "2026-12-27", "2026-12-30", "Nómina"),
		r("Aguinaldo o gratificación de fin de año (según tu país)", "anual", "2026-12-10", "2026-12-18", "Nómina"), r("Altas y bajas ante la seguridad social", "por evento", "5 días hábiles desde el evento (confirma con tu asesor)", "", "Administración de personal"),
		r("Cierre de incidencias del mes", "mensual", "2026-12-24", "", "Administración de personal"), r("Cuota de seguridad social del mes", "mensual", "2027-01-17", "2027-01-17", "Nómina"),
	}
	return []File{
		mdDoc("1", "perfil_del_puesto.md", "Perfil: Analista de cuentas por pagar (ejemplo)",
			"- Área: Finanzas › Cuentas por pagar. Reporta a: Responsable de CxP.", "- Misión: registrar y conciliar facturas de proveedores nacionales y preparar la corrida de pagos.",
			"- Requisitos: 2 años de experiencia en cuentas por pagar; manejo avanzado de hojas de cálculo; experiencia con conciliaciones.", "- Deseable: experiencia en sistemas contables; inglés intermedio.",
			"- Modalidad: híbrida, 3 días en oficina. Rango salarial aprobado: 14 000 a 18 000 mensuales brutos.", "- Importante: la oferta debe usar lenguaje neutro y mostrar el rango salarial; no preguntes por el salario anterior (confirma con tu asesor la regla de tu país)."),
		mdDoc("2", "requisitos_del_puesto.md", "Requisitos para comparar candidaturas (ejemplo)",
			"1. Experiencia en cuentas por pagar (mínimo 2 años).", "2. Conciliaciones bancarias o de proveedores.", "3. Hojas de cálculo avanzadas.", "4. Disponibilidad para el cierre mensual.", "", "Regla: la ficha comparable resume cada candidatura frente a estos requisitos; **decide una persona de selección**, nunca el agente. No se usan datos como edad, estado civil o foto."),
		mdDoc("2", "cv_candidata_a.md", "Candidata A (ficticia)", cv("Lucía Fernández Prado", "4", "Licenciatura en Contaduría", "Cuentas por pagar en una distribuidora mediana; conciliaciones de proveedores", "hojas de cálculo avanzadas, sistema contable, conciliaciones")),
		mdDoc("2", "cv_candidato_b.md", "Candidato B (ficticio)", cv("Andrés Molina Rivas", "1", "Técnico en Administración", "Auxiliar administrativo; captura de facturas", "hojas de cálculo intermedias")),
		mdDoc("2", "cv_candidata_c.md", "Candidata C (ficticia)", cv("Camila Soto Navarro", "7", "Licenciatura en Administración y maestría en finanzas", "Responsable de tesorería y CxP en una manufacturera; cierres mensuales", "hojas de cálculo avanzadas, ERP, conciliaciones, cierre")),
		mdDoc("3", "politicas_rrhh.md", "Políticas internas de RR. HH. (ejemplo)",
			"## Política de vacaciones (POL-RH-03)", "Las vacaciones se solicitan con 15 días de anticipación a la jefatura. Se pueden dividir en periodos de mínimo 3 días. El saldo se consulta en el portal del empleado. Los días mínimos por ley dependen del país: **confirma con tu asesor**.",
			"", "## Política de trabajo híbrido (POL-RH-07)", "Tres días en oficina y dos remotos por semana, acordados con la jefatura. Las excepciones por salud se tramitan con RR. HH.",
			"", "## Política de gastos de viaje (POL-FI-02)", "Los viajes se aprueban antes de comprar. Hospedaje hasta 1 800 por noche en ciudades de nivel A y 1 300 en el resto."),
		rowsCSV("3", "preguntas_de_empleados.csv", [][]string{r("pregunta"), r("¿Con cuántos días de anticipación debo pedir mis vacaciones?"), r("¿Puedo dividir mis vacaciones en varios periodos?"), r("¿Cuántos días puedo trabajar desde casa?"), r("¿Cuánto me reembolsan de hospedaje en un viaje a una ciudad pequeña?")}),
		rowsCSV("4", "fechas_de_corte.csv", cut),
		rowsCSV("5", "inventario_sistemas_ia.csv", sys),
		mdDoc("5", "nota_representacion.md", "Nota para el informe a la representación de las personas trabajadoras (ejemplo)",
			"En España, la obligación de informar a la representación legal sobre los algoritmos o sistemas de IA que afectan a decisiones laborales (art. 64.4.d del Estatuto de los Trabajadores) es un ejemplo de regla que **depende del país y del convenio: confirma con tu asesor** antes de usar el borrador."),
	}
}

// ---- Ventas ----

func genSalesPractice(p Params) []File {
	prices := [][]string{r("producto", "descripcion", "precio_lista", "descuento_maximo_sin_aprobacion_pct")}
	for _, x := range []struct {
		n, d string
		pr   int
	}{{"Licencia Plataforma Pro", "licencia anual por 25 usuarios", 48000}, {"Módulo de Analítica", "complemento anual", 18500}, {"Implementación estándar", "40 horas de consultoría", 22000}, {"Soporte Premium", "soporte 24x7 anual", 9500}} {
		prices = append(prices, r(x.n, x.d, fmt.Sprint(x.pr), "10"))
	}
	opps := [][]string{r("oportunidad", "cuenta", "etapa", "monto", "cierre_estimado", "ultima_actividad", "dias_sin_actividad")}
	for i, o := range []struct {
		n, c, e string
		m, days int
	}{{"Renovación 2027", "Grupo Hotelero Brisa", "negociación", 96000, 3}, {"Ampliación de licencias", "Constructora Lomas", "propuesta", 54000, 21}, {"Piloto de analítica", "Clínicas Vértice", "calificación", 18500, 34}, {"Implementación fase 2", "Textiles Pampa", "propuesta", 71000, 12}, {"Nuevo contrato marco", "Logística Delta", "negociación", 128000, 27}, {"Soporte Premium", "Alimentos Cima", "calificación", 9500, 45}} {
		last := 15 - o.days
		date := fmt.Sprintf("2026-12-%02d", 15)
		if last <= 0 {
			date = fmt.Sprintf("2026-11-%02d", 30+last)
		} else {
			date = fmt.Sprintf("2026-12-%02d", last)
		}
		opps = append(opps, r(fmt.Sprintf("OPP-%03d", 210+i), o.c, o.e, fmt.Sprint(o.m), fmt.Sprintf("2027-%02d-15", 1+i%3), date, fmt.Sprint(o.days)))
	}
	return []File{
		mdDoc("1", "cuenta_grupo_hotelero_brisa.md", "Cuenta: Grupo Hotelero Brisa (ejemplo)",
			"- Sector: hotelería, 14 hoteles en 3 países. Cliente desde 2023.", "- Contrato actual: Licencia Plataforma Pro, vence 2027-02-28. Facturación anual: 96 000.",
			"- Contactos: Sofía Landa (directora de operaciones, decide), Iván Prieto (TI, técnico).", "- Última reunión (2026-12-10): piden ampliar a 40 usuarios y preguntan por el módulo de analítica; les preocupa el plazo de implementación.",
			"- Tickets abiertos: 1 de severidad media (integración de reportes).", "- Riesgo: un competidor les presentó una oferta en noviembre."),
		mdDoc("2", "notas_de_reunion.md", "Notas de la reunión con Constructora Lomas (ejemplo)",
			"Asistentes: Marco Aguirre (compras), Daniela Rojas (obra), nuestro ejecutivo y el preventa.", "- Les interesa ampliar de 25 a 60 usuarios antes de marzo.", "- Piden descuento por volumen; hay que revisarlo con la dirección comercial.", "- Compromisos nuestros: enviar la propuesta el viernes y una demostración del módulo de analítica el martes siguiente.", "- Compromisos suyos: confirmar presupuesto y compartir el calendario de obra."),
		mdDoc("3", "transcripcion_llamada.md", "Transcripción de la llamada con Clínicas Vértice (ejemplo)",
			"Ejecutivo: Gracias por recibirnos de nuevo. Entiendo que el piloto de analítica les interesa.", "Cliente: Sí, pero primero tenemos que ver con el área jurídica el tema de datos de pacientes. El presupuesto lo decide el comité en enero.",
			"Ejecutivo: ¿Qué necesitan para que el comité lo vea?", "Cliente: Una propuesta con alcance de 3 meses y un caso parecido de otra clínica. Somos unas 600 personas.", "Ejecutivo: Les envío ambos esta semana y agendamos una llamada con jurídico para la primera quincena de enero.",
			"", "Campos del CRM a proponer: etapa, próximo paso con fecha, decisor, presupuesto estimado, riesgos."),
		rowsCSV("4", "lista_de_precios.csv", prices),
		mdDoc("4", "requerimientos_del_cliente.md", "Requerimientos de Constructora Lomas (ejemplo)",
			"- 60 usuarios de la Plataforma Pro (hoy tienen 25).", "- Módulo de Analítica incluido.", "- Implementación estándar (40 horas).", "- Soporte Premium.", "- Descuento solicitado: 18 %. **Regla de ejemplo:** hasta 10 % lo aprueba el ejecutivo; arriba de ese porcentaje lo aprueba la dirección comercial."),
		rowsCSV("5", "oportunidades.csv", opps),
	}
}

// ---- Atención al cliente ----

// SupportPlanted: the complaints close to their deadline in the practice set.
func genSupportPractice(p Params) []File {
	tickets := [][]string{r("caso", "cliente", "asunto", "mensaje")}
	for i, t := range []struct{ c, a, m string }{
		{"Mariana Ibarra", "No puedo descargar mi factura", "Entro a mi cuenta y el botón de descargar la factura de noviembre no hace nada. La necesito para mañana."},
		{"Tienda La Esquina", "Cobro duplicado", "Me cobraron dos veces el plan mensual el día 3. Necesito la devolución de uno."},
		{"Rodolfo Pineda", "Cambiar el correo de mi cuenta", "Cambié de empresa y quiero cambiar el correo con el que accedo. ¿Cómo lo hago?"},
		{"Farmacias del Sur", "La app se cierra al abrir reportes", "Desde la actualización de ayer, la aplicación se cierra cada vez que abro el módulo de reportes. Somos 12 usuarios afectados."},
		{"Elena Quiroga", "Quiero dar de baja el servicio", "Quiero cancelar mi suscripción al terminar el mes. No me contestaron el chat."},
		{"Ferretería Central", "Pregunta sobre el plan anual", "¿El plan anual incluye soporte telefónico? ¿Hay descuento por pago adelantado?"},
	} {
		tickets = append(tickets, r(fmt.Sprintf("CAS-%04d", 5200+i), t.c, t.a, t.m))
	}
	complaints := [][]string{r("reclamacion", "cliente", "canal", "fecha_recepcion", "plazo_interno_dias_habiles", "estado")}
	for i, c := range []struct {
		cl, ch, d string
		plazo     int
	}{{"Mariana Ibarra", "correo", "2026-12-01", 15}, {"Tienda La Esquina", "formulario web", "2026-12-04", 15}, {"Farmacias del Sur", "teléfono", "2026-12-09", 10}, {"Elena Quiroga", "chat", "2026-12-11", 15}, {"Ferretería Central", "correo", "2026-11-20", 15}} {
		complaints = append(complaints, r(fmt.Sprintf("REC-%03d", 80+i), c.cl, c.ch, c.d, fmt.Sprint(c.plazo), "abierta"))
	}
	closed := [][]string{r("caso", "tema", "pregunta_del_cliente", "solucion_aplicada", "veces_en_el_mes")}
	for i, c := range []struct {
		t, q, s string
		n       int
	}{{"Facturas", "¿Cómo descargo mi factura en PDF y XML?", "Menú Facturación > Historial > icono de descarga; si no aparece, regenerar desde soporte.", 14}, {"Acceso", "No recibo el correo para restablecer la contraseña", "Revisar la carpeta de no deseados y verificar que el correo esté escrito igual que en el alta; reenviar desde el panel.", 9}, {"Pagos", "Me cobraron dos veces", "Verificar en el procesador; si es duplicado se devuelve el segundo cobro en 5 a 10 días hábiles.", 6}} {
		closed = append(closed, r(fmt.Sprintf("CAS-%04d", 5000+i), c.t, c.q, c.s, fmt.Sprint(c.n)))
	}
	return []File{
		rowsCSV("1", "tickets.csv", tickets),
		mdDoc("1", "base_de_conocimiento.md", "Base de conocimiento (ejemplo)",
			"## KB-101 Descargar facturas", "Facturación > Historial > icono de descarga. Si el botón no responde, limpiar la caché del navegador y volver a intentar; si persiste, escalar a Facturación.",
			"", "## KB-102 Cobros duplicados", "Un cobro duplicado se devuelve en 5 a 10 días hábiles tras verificar en el procesador de pagos. No se promete la devolución sin que Facturación confirme el duplicado.",
			"", "## KB-103 Cambio de correo de la cuenta", "El cambio lo hace el administrador de la cuenta en Ajustes > Usuarios. Si es el único administrador, se valida identidad con el área de seguridad.",
			"", "## KB-104 Baja del servicio", "La baja se solicita desde Ajustes > Suscripción o por escrito; se aplica al cierre del periodo pagado. Nunca se cancela sin confirmar con la persona titular."),
		mdDoc("2", "hilo_largo.md", "Hilo del caso CAS-5100 (ejemplo)",
			"**Lun 09:10, cliente:** Desde el viernes no puedo emitir facturas, sale error al timbrar.", "**Lun 09:40, soporte:** Entendido, lo reviso.", "**Lun 11:00, soporte:** Veo que el certificado de su cuenta venció. Debe renovarlo en su portal fiscal y subirlo.",
			"**Lun 15:20, cliente:** Ya lo renové pero sigue igual.", "**Mar 09:05, soporte:** Subió el archivo de llave equivocado. Le envío instrucciones.", "**Mar 12:30, cliente:** Ya lo subí bien, pero ahora dice que el RFC no coincide.",
			"**Mar 16:00, soporte:** Verifico con Facturación.", "**Mié 10:15, Facturación:** El RFC de la cuenta tenía un dígito mal capturado desde el alta; lo corregimos.", "**Mié 10:40, cliente:** Funciona, gracias. Perdí dos días de facturación."),
		rowsCSV("3", "correos_entrantes.csv", [][]string{r("correo", "de", "texto"),
			r("C-1", "pedro@ejemplo.test", "Urgente: no puedo entrar al sistema y tengo cierre hoy."), r("C-2", "ana@ejemplo.test", "Quisiera conocer los precios del plan para 50 usuarios."),
			r("C-3", "luis@ejemplo.test", "Voy a presentar una queja formal: llevo tres semanas esperando mi reembolso."), r("C-4", "sara@ejemplo.test", "Sugerencia: sería útil exportar los reportes a PDF."), r("C-5", "tomas@ejemplo.test", "Me llegó un cargo que no reconozco por 2 400.")}),
		rowsCSV("4", "reclamaciones.csv", complaints),
		mdDoc("4", "plazos_de_ejemplo.md", "Plazos internos de ejemplo",
			"Estos plazos son solo un ejemplo para practicar. Los plazos legales de reclamaciones **dependen de cada país y del tipo de producto: confirma con tu asesor** y configúralos en tu departamento antes de usarlos.", "", "- Acuse de recibo: 2 días hábiles.", "- Respuesta de fondo (ejemplo): 15 días hábiles, 10 si la reclamación es por un cobro."),
		rowsCSV("5", "casos_cerrados.csv", closed),
	}
}

// ---- Legal ----

func genLegalPractice(p Params) []File {
	repo := [][]string{r("contrato", "contraparte", "tipo", "inicio", "vence", "renovacion_automatica", "aviso_previo_dias", "penalizacion_por_terminacion_anticipada")}
	for i, c := range []struct {
		n, cp, t, ini, v, ren string
		av                    int
		pen                   string
	}{
		{"Servicios de limpieza", "Limpieza Total", "servicios", "2024-02-01", "2027-01-31", "sí", 60, "2 meses de servicio"},
		{"Licencia de software de nómina", "Nominas Digitales", "licencia", "2023-12-15", "2026-12-14", "sí", 90, "ninguna"},
		{"Arrendamiento de oficinas", "Inmuebles del Parque", "arrendamiento", "2022-03-01", "2027-02-28", "no", 120, "6 meses de renta"},
		{"Acuerdo de confidencialidad con Delta", "Logística Delta", "NDA", "2025-05-10", "2028-05-09", "no", 0, "ninguna"},
		{"Mantenimiento de equipos", "Tecnología y Redes", "servicios", "2025-03-01", "2027-03-01", "sí", 45, "1 mes de servicio"},
		{"Transporte de mercancía", "Servicios Logísticos Andes", "servicios", "2025-04-01", "2027-03-14", "sí", 30, "ninguna"},
	} {
		_ = i
		repo = append(repo, r(c.n, c.cp, c.t, c.ini, c.v, c.ren, fmt.Sprint(c.av), c.pen))
	}
	ops := [][]string{r("fecha", "cliente", "operacion", "monto", "medio_de_pago")}
	for i := 0; i < 8; i++ {
		m := 85_000 + i*47_300
		ops = append(ops, r(fmt.Sprintf("2026-11-%02d", 2+i*3), []string{"Constructora Lomas", "Inversiones Faro", "Particular (venta de equipo)", "Grupo Hotelero Brisa"}[i%4], []string{"venta de equipo", "servicio", "venta de equipo", "servicio"}[i%4], fmt.Sprint(m), []string{"transferencia", "efectivo", "transferencia", "cheque"}[i%4]))
	}
	return []File{
		officeFile("1", "nda_recibido.docx", officedoc.Doc{Title: "Acuerdo de confidencialidad entre Industrias Ceiba y Nortec Soluciones (ejemplo)", Blocks: []officedoc.Block{
			banner(),
			{Type: "heading", Level: 2, Text: "1. Definición de información confidencial"},
			{Type: "paragraph", Text: "Se considera información confidencial toda la que una parte revele a la otra, por cualquier medio, incluyendo la que no esté marcada como confidencial."},
			{Type: "heading", Level: 2, Text: "2. Vigencia y supervivencia"},
			{Type: "paragraph", Text: "El acuerdo dura cinco años y las obligaciones de confidencialidad sobreviven de forma indefinida a su terminación."},
			{Type: "heading", Level: 2, Text: "3. Obligaciones de la parte receptora"},
			{Type: "paragraph", Text: "La parte receptora usará la información solo para evaluar la relación comercial y podrá compartirla con sus empleados, asesores y subcontratistas sin necesidad de aviso."},
			{Type: "heading", Level: 2, Text: "4. Ley aplicable y jurisdicción"},
			{Type: "paragraph", Text: "El acuerdo se rige por las leyes de un país distinto al de Industrias Ceiba y las disputas se resolverán en los tribunales de la contraparte."},
			{Type: "heading", Level: 2, Text: "5. Indemnización"},
			{Type: "paragraph", Text: "La parte receptora indemnizará sin límite por cualquier daño directo o indirecto derivado del incumplimiento."},
		}}),
		mdDoc("1", "playbook_nda.md", "Playbook de NDA (ejemplo)",
			"| Cláusula | Postura aceptable | Semáforo |", "|---|---|---|", "| Definición | Solo información marcada o razonablemente confidencial | rojo si abarca todo sin límite |", "| Vigencia | Hasta 3 años; supervivencia hasta 5 años | amarillo si supera 3 años de vigencia |",
			"| Subcontratistas | Solo con aviso y obligaciones equivalentes | rojo si no hay aviso |", "| Ley y jurisdicción | Nuestra ley o una neutral | rojo si es la de la contraparte sin acuerdo de Legal |", "| Indemnización | Limitada a daños directos y con tope | rojo si es ilimitada |",
			"", "Este playbook es un ejemplo; las posturas reales las define tu equipo legal y las reglas de cada país **requieren confirmar con tu asesor**."),
		mdDoc("2", "contrato_firmado_servicios.md", "Contrato de servicios de mantenimiento (ejemplo)",
			"Entre Industrias Ceiba y Tecnología y Redes.", "- Cláusula 3: vigencia de 24 meses desde el 1 de marzo de 2025, con renovación automática por periodos de 12 meses salvo aviso con 45 días de anticipación.", "- Cláusula 7: pena por terminación anticipada de un mes de servicio.",
			"- Cláusula 9: nivel de servicio: respuesta en 4 horas hábiles; si se incumple dos veces en un mes, descuento del 5 % de la mensualidad.", "- Cláusula 11: ley aplicable la de Industrias Ceiba."),
		rowsCSV("3", "repositorio_de_contratos.csv", repo),
		mdDoc("4", "politicas_internas.md", "Políticas internas (ejemplo)",
			"## Política de regalos y atenciones (POL-CU-02)", "Se pueden aceptar atenciones de cortesía de hasta 100 por ocasión y deben registrarse en el registro de regalos. Nunca en efectivo.", "",
			"## Política de conflicto de interés (POL-CU-05)", "Toda persona debe declarar por escrito cualquier relación con proveedores o clientes. Las declaraciones se revisan cada año."),
		mdDoc("4", "pregunta_interna.md", "Pregunta interna recibida (ejemplo)", "Un proveedor nos invitó a un partido de fútbol con boletos de 180 cada uno. ¿Podemos aceptarlo? Estamos en proceso de renovar su contrato."),
		rowsCSV("5", "operaciones_del_mes.csv", ops),
		mdDoc("5", "nota_aviso_operaciones.md", "Nota sobre el aviso de operaciones (ejemplo)",
			"Los avisos de operaciones que superan cierto monto (por ejemplo, de prevención de lavado de dinero) tienen **umbrales, formatos y fechas que dependen del país y del tipo de actividad: confirma con tu asesor**. En este ejemplo el agente solo agrupa las operaciones del mes y marca las que habría que revisar."),
	}
}

// ---- Operaciones ----

func genOperationsPractice(p Params) []File {
	r0 := newRNG(p, "dept-operations")
	deliveries := [][]string{r("pedido", "cliente", "fecha_compromiso", "estado", "motivo_de_riesgo", "valor")}
	for i, d := range []struct{ c, e, m string }{
		{"Alimentos Cima", "en tránsito", ""}, {"Textiles Pampa", "retrasado", "camión averiado, reprogramado para mañana"}, {"Farmacias del Sur", "pendiente de surtir", "faltan 40 unidades del SKU-1105"},
		{"Constructora Lomas", "en tránsito", ""}, {"Grupo Hotelero Brisa", "retenido", "documentación de aduana incompleta"}, {"Logística Delta", "pendiente de surtir", "proveedor con 5 días de retraso"}, {"Clínicas Vértice", "entregado", ""},
	} {
		deliveries = append(deliveries, r(fmt.Sprintf("PED-%05d", 9100+i), d.c, fmt.Sprintf("2026-12-%02d", 14+i%4), d.e, d.m, fmt.Sprint(20_000+r0.Intn(180_000))))
	}
	stock := [][]string{r("sku", "descripcion", "existencia", "ventas_ultimos_90_dias", "costo_unitario")}
	for i := 0; i < 20; i++ {
		sales := int(float64(5000)/float64(i+1)) + r0.Intn(40)
		stock = append(stock, r(fmt.Sprintf("SKU-%04d", 1100+i), fmt.Sprintf("Artículo de ejemplo %02d", i+1), fmt.Sprint(20+r0.Intn(600)), fmt.Sprint(sales), fmt.Sprintf("%d.%02d", 5+r0.Intn(180), r0.Intn(100))))
	}
	fc := [][]string{r("sku", "demanda_pronosticada_mes", "pedidos_confirmados", "inventario_inicial", "produccion_o_compra_planeada")}
	for i := 0; i < 6; i++ {
		fc = append(fc, r(fmt.Sprintf("SKU-%04d", 1100+i), fmt.Sprint(800-i*90), fmt.Sprint(500-i*70), fmt.Sprint(300+r0.Intn(200)), fmt.Sprint(400+r0.Intn(300))))
	}
	master := [][]string{r("proveedor", "sku_proveedor", "descripcion", "unidad", "correo_contacto")}
	master = append(master,
		r("Tornillos del Norte", "TN-100", "Tornillo hexagonal 1/2 pulg", "pieza", "ventas@tornillos.ejemplo.test"),
		r("Tornillos del Norte S.A.", "TN-100", "Tornillo hexagonal 1/2 pulg", "pieza", ""),
		r("Papelera Central", "PC-210", "Papel carta caja 10 resmas", "caja", "pedidos@papelera.ejemplo.test"),
		r("Papelera Central", "PC-211", "", "caja", "pedidos@papelera.ejemplo.test"),
		r("Energía Verde", "EV-001", "Paquete de baterías 12 V", "paquete", ""),
		r("Energia Verde", "EV-001", "Paquete de baterías 12V", "paquete", "contacto@energiaverde.ejemplo.test"),
		r("Limpieza Total", "LT-040", "Desinfectante 20 l", "", "ventas@limpieza.ejemplo.test"))
	return []File{
		rowsCSV("1", "entregas_y_pedidos.csv", deliveries),
		mdDoc("2", "orden_de_embarque.md", "Orden de embarque OE-2210 (ejemplo)",
			"- Origen: Planta Querétaro. Destino: Centro de distribución Monterrey. Fecha de salida: 2026-12-16.", "- Transportista: Servicios Logísticos Andes (camión de 10 t).", "- Mercancía: 640 cajas de papel carta (12 t), 25 tarimas.", "- Valor declarado: 410 000.",
			"", "El documento de transporte que exige cada país (por ejemplo, carta porte o documento de control electrónico) y sus campos **dependen de la ruta y de la normativa vigente: confirma con tu asesor**. El agente solo prepara el borrador; lo revisa una persona."),
		rowsCSV("3", "existencias_y_ventas.csv", stock),
		rowsCSV("4", "pronostico_y_plan.csv", fc),
		rowsCSV("5", "maestro_de_proveedores_y_sku.csv", master),
	}
}

// ---- Marketing ----

func genMarketingPractice(p Params) []File {
	metrics := [][]string{r("campana", "canal", "inversion", "impresiones", "clics", "conversiones")}
	for i, m := range []struct {
		c, ch   string
		i, n, k int
		v       int
	}{{"Lanzamiento Aurora", "búsqueda pagada", 42000, 610000, 18300, 410}, {"Lanzamiento Aurora", "redes sociales", 28000, 1250000, 22400, 190}, {"Lanzamiento Aurora", "correo", 3500, 84000, 6100, 330}, {"Fin de año", "búsqueda pagada", 36000, 480000, 11200, 260}, {"Fin de año", "redes sociales", 24000, 980000, 9800, 110}, {"Fin de año", "correo", 3000, 79000, 4300, 240}} {
		_ = i
		metrics = append(metrics, r(m.c, m.ch, fmt.Sprint(m.i), fmt.Sprint(m.n), fmt.Sprint(m.k), fmt.Sprint(m.v)))
	}
	mentions := [][]string{r("fecha", "fuente", "texto")}
	for i, t := range []string{"Me encantó la atención en Industrias Ceiba, resolvieron mi duda en minutos.", "Llevo una semana esperando respuesta de Industrias Ceiba, muy decepcionante.", "Vi el nuevo anuncio de Aurora, ¿es cierto que ahorra 40 % de energía?", "Buen producto pero el envío tardó el doble de lo prometido.", "Industrias Ceiba patrocina el torneo local, qué bien por la comunidad.", "El soporte me pidió datos tres veces, pésimo."} {
		mentions = append(mentions, r(fmt.Sprintf("2026-12-%02d", 8+i), []string{"red social", "foro", "red social", "reseña", "prensa local", "reseña"}[i], t))
	}
	return []File{
		mdDoc("1", "plan_de_campanas.md", "Plan de campañas del primer trimestre (ejemplo)",
			"1. **Lanzamiento Aurora** (enero a marzo): correo, redes sociales, búsqueda pagada y nota de prensa. Meta: 1 200 demostraciones solicitadas.", "2. **Aniversario de clientes** (febrero): boletín y redes. Meta: 300 renovaciones anticipadas.",
			"3. **Contenido educativo** (todo el trimestre): una entrada de blog por semana y un video mensual.", "- Canales: correo, redes sociales, blog y prensa. Responsable: Valeria Ortiz. Revisión de Legal para toda pieza con cifras o comparativas."),
		mdDoc("2", "manual_de_marca.md", "Manual de marca (ejemplo)",
			"- Tono: cercano, claro y sin tecnicismos; tuteo; frases cortas.", "- Términos permitidos: «solución», «equipo», «clientes». Términos prohibidos: «el mejor», «garantizado», «revolucionario», «número uno».", "- El logotipo no se estira ni se usa sobre fondos con poco contraste.",
			"- No se hacen comparaciones con otras marcas por su nombre.", "- Toda cifra necesita una fuente aprobada en la carpeta de afirmaciones."),
		mdDoc("2", "pieza_para_revisar.md", "Pieza: anuncio de redes sociales (ejemplo)",
			"**Aurora, el sistema revolucionario que garantiza ahorrar 40 % de energía en tu hogar.**", "Es mejor que cualquier otra marca del mercado y ya lo usan miles de familias. ¡Compra hoy y recibe resultados garantizados desde el primer mes!"),
		rowsCSV("3", "metricas_de_campanas.csv", metrics),
		rowsCSV("4", "menciones_de_la_semana.csv", mentions),
		mdDoc("5", "texto_generado_con_ia.md", "Texto de la entrada de blog (borrador generado con IA, ejemplo)",
			"## Cinco hábitos para reducir el consumo de energía en casa", "Apagar los equipos en espera, aprovechar la luz natural, revisar el aislamiento de ventanas, usar programadores de temperatura y comparar el consumo mes a mes ayudan a reducir la factura sin cambiar tus rutinas.",
			"", "Notas internas: borrador redactado con ayuda de IA; revisado por Valeria Ortiz el 2026-12-14; destinado al blog público en un país de la Unión Europea (el aviso de contenido generado con IA y sus fechas **dependen del país: confirma con tu asesor**)."),
	}
}

// ---- TI y mesa de ayuda ----

// ITPlantedSLA: tickets that breach their SLA in the practice set.
func genITPractice(p Params) []File {
	r0 := newRNG(p, "dept-it")
	tickets := [][]string{r("ticket", "solicitante", "resumen")}
	for i, t := range []struct{ s, r string }{
		{"Rafael Núñez", "No puedo conectarme a la VPN desde casa desde ayer."}, {"Beatriz Cano", "Necesito acceso de solo lectura a la carpeta de Finanzas por el cierre."},
		{"Equipo de Ventas", "La impresora del piso 3 no imprime y hay 8 personas esperando."}, {"Hugo Paredes", "Recibí un correo pidiendo mi clave del banco, parece falso."},
		{"Marina Solís", "Mi laptop se apaga sola cuando está en la docking."}, {"Dirección", "El sistema de reportes está caído para toda la empresa."}, {"Ismael Torres", "¿Pueden instalar el programa de diseño en mi equipo?"},
	} {
		tickets = append(tickets, r(fmt.Sprintf("TKT-%05d", 31000+i), t.s, t.r))
	}
	month := [][]string{r("ticket", "categoria", "prioridad", "abierto", "primera_respuesta_min", "resuelto_horas", "sla_resolucion_horas", "reabierto")}
	sla := map[string]int{"P1": 4, "P2": 8, "P3": 24, "P4": 72}
	for i := 0; i < 30; i++ {
		pr := []string{"P3", "P3", "P2", "P4", "P3", "P1"}[i%6]
		res := 1 + r0.Intn(int(float64(sla[pr])*1.3)+1)
		month = append(month, r(fmt.Sprintf("TKT-%05d", 30500+i), []string{"acceso", "equipo", "red", "software", "cuenta"}[i%5], pr, fmt.Sprintf("2026-11-%02d", 1+i%28), fmt.Sprint(5+r0.Intn(90)), fmt.Sprint(res), fmt.Sprint(sla[pr]), []string{"no", "no", "no", "sí"}[i%4]))
	}
	return []File{
		rowsCSV("1", "tickets.csv", tickets),
		mdDoc("2", "hilo_largo_ticket.md", "Ticket TKT-30871: correo lento (ejemplo)",
			"**Día 1, 08:30, usuario:** El correo tarda mucho en abrir desde el lunes.", "**Día 1, 10:00, soporte:** Reinicié el cliente y limpié la caché; probar de nuevo.", "**Día 1, 16:20, usuario:** Sigue igual.",
			"**Día 2, 09:00, soporte:** Veo que el buzón tiene 48 GB; es el límite recomendado.", "**Día 2, 11:30, soporte:** Archivé correos antiguos en el archivo en línea. Pido probar.", "**Día 2, 14:00, usuario:** Mejoró pero a veces se congela.",
			"**Día 3, 10:10, red:** Hay pérdida de paquetes en el switch del piso 2; programamos el cambio de puerto.", "**Día 3, 17:40, red:** Puerto cambiado; usuario confirma que ya funciona."),
		mdDoc("3", "ticket_resuelto.md", "Ticket TKT-30622 resuelto: VPN no conecta (ejemplo)",
			"- Síntoma: el cliente VPN muestra «tiempo de espera agotado».", "- Causa: el usuario tenía el equipo con la hora desfasada y el certificado se rechazaba.", "- Solución: sincronizar la hora automática y reconectar.", "- Tiempo de resolución: 25 minutos. Se repite 3 veces al mes."),
		mdDoc("4", "notas_del_ingeniero.md", "Notas del ingeniero: renovar el certificado del portal (ejemplo)",
			"entrar al servidor de certificados, generar la solicitud con el nombre del portal, mandarla a la entidad emisora (tarda como 1 hora), instalar el certificado nuevo en el balanceador, ojo: no reiniciar en horario laboral, probar abriendo el portal desde fuera, si falla volver a poner el certificado anterior que queda guardado en la carpeta de respaldos, avisar a mesa de ayuda."),
		rowsCSV("5", "tickets_del_mes.csv", month),
	}
}

// ---- Dirección y PMO ----

func genDirectionPractice(p Params) []File {
	proj := [][]string{r("proyecto", "responsable", "avance_pct", "avance_esperado_pct", "presupuesto_gastado_pct", "proximo_hito", "fecha_hito", "riesgo")}
	for _, x := range [][]string{
		r("Nueva planta Querétaro", "Julia Rendón", "62", "70", "68", "Instalación de maquinaria", "2027-01-20", "Retraso en la entrega de maquinaria"),
		r("Migración de ERP", "Rodrigo Salinas", "40", "40", "38", "Prueba integral", "2027-02-10", "Datos maestros sin depurar"),
		r("Programa de cumplimiento", "Elena Castro", "85", "80", "70", "Auditoría interna", "2027-01-15", ""),
		r("Lanzamiento Aurora", "Valeria Ortiz", "55", "75", "80", "Campaña de lanzamiento", "2027-01-31", "Gasto por encima del avance"),
	} {
		proj = append(proj, x)
	}
	okr := [][]string{r("objetivo", "resultado_clave", "meta", "actual", "unidad")}
	for _, x := range [][]string{
		r("Crecer con clientes actuales", "Retención anual de clientes", "92", "90", "%"), r("Crecer con clientes actuales", "Ingresos por ampliaciones", "4500000", "3900000", "pesos"),
		r("Operar con eficiencia", "Días de cierre contable", "6", "7", "días"), r("Operar con eficiencia", "Entregas a tiempo", "95", "93", "%"), r("Atraer talento", "Tiempo medio de contratación", "35", "41", "días"),
	} {
		okr = append(okr, x)
	}
	commitments := [][]string{r("acta", "compromiso", "responsable", "fecha_compromiso", "estado")}
	for _, x := range [][]string{
		r("Comité 2026-10-28", "Entregar el plan de contingencia de la planta", "Julia Rendón", "2026-11-15", "pendiente"),
		r("Comité 2026-10-28", "Presentar el presupuesto del ERP", "Rodrigo Salinas", "2026-11-10", "cumplido"),
		r("Comité 2026-11-18", "Definir el responsable de datos maestros", "Marta Vélez", "2026-12-01", "pendiente"),
		r("Comité 2026-11-18", "Revisar la política de descuentos", "Dirección comercial", "2026-12-10", "pendiente"),
		r("Comité 2026-12-02", "Enviar el plan de comunicación del lanzamiento", "Valeria Ortiz", "2026-12-20", "pendiente"),
	} {
		commitments = append(commitments, x)
	}
	return []File{
		mdDoc("1", "documento_largo.md", "Informe de estrategia de expansión 2027 (ejemplo)",
			"## 1. Resumen del mercado", "Según el estudio de mercado interno (anexo A, p. 4), el segmento de clientes medianos creció 12 % en 2026 y representa 38 % de los ingresos.", "",
			"## 2. Capacidad", "El anexo B (p. 9) estima que la planta actual llegará al 94 % de uso en el segundo trimestre de 2027. La nueva planta de Querétaro (avance 62 %) agrega 40 % de capacidad.", "",
			"## 3. Riesgos", "El retraso de maquinaria podría mover la apertura de la planta al tercer trimestre (anexo C, p. 2). No hay estimación del costo del retraso en el informe.", "",
			"## 4. Decisión que se pide", "Aprobar la inversión adicional de 12 millones para acelerar la llegada de la maquinaria y confirmar la apertura en el segundo trimestre."),
		mdDoc("2", "transcripcion_comite.md", "Transcripción del comité ejecutivo del 2 de diciembre (ejemplo)",
			"Asistentes: Elena (dirección general), Rodrigo (TI), Valeria (marketing), Julia (operaciones), Marta (finanzas).", "",
			"Elena: Empecemos con el ERP. Rodrigo, ¿cómo vamos?", "Rodrigo: En línea, pero necesitamos que alguien se haga responsable de los datos maestros.", "Elena: Marta, ¿puedes asumirlo? Quedamos en eso, Marta se encarga y lo confirma la próxima semana.",
			"Julia: La maquinaria de Querétaro se retrasa. Si no aprobamos el adelanto a más tardar el 20, abrimos en el tercer trimestre.", "Elena: Marta, prepara el impacto del adelanto. Y Julia, mándame el plan de contingencia.",
			"Valeria: Para el lanzamiento necesito el plan de comunicación aprobado; yo lo envío antes de Navidad.", "Elena: De acuerdo. Cerramos el 20 como fecha límite para todo."),
		rowsCSV("3", "compromisos_de_actas.csv", commitments),
		rowsCSV("4", "estado_de_proyectos.csv", proj),
		rowsCSV("5", "okr_del_trimestre.csv", okr),
		mdDoc("5", "pedido_de_direccion.md", "Pedido de la dirección (ejemplo)",
			"Prepara el paquete para el consejo del 20 de enero: orden del día, resumen de cada punto con su decisión, estado de los OKR y de los cuatro proyectos y la inversión adicional de la planta. Entregable en documento (la presentación final la arma una persona)."),
	}
}
