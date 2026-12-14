package glossary

import (
	"context"
	"fmt"
	"sort"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

// Starter glossaries: a small set of the words each department really uses, per country, so a leader does not start
// from a blank page. They are suggestions, marked as such (source "starter") and fully editable: a leader changes,
// deletes or replaces any of them, and the company's own words always win over these.

// Pack is one starter glossary.
type Pack struct {
	ID         string  `json:"id"`
	Department string  `json:"department"`
	Country    string  `json:"country"`
	Name       string  `json:"name"`
	Terms      []Input `json:"-"`
	Count      int     `json:"count"`
}

func in(term, def string, aliases, forbidden []string) Input {
	return Input{Term: term, Definition: def, Aliases: aliases, Forbidden: forbidden}
}

var packs = []Pack{
	{ID: "finanzas-mx", Department: "Finanzas", Country: "MX", Terms: []Input{
		in("póliza", "Registro contable de una operación (de diario, de ingresos o de egresos) con sus cargos y abonos.", []string{"asiento"}, []string{"asiento contable"}),
		in("CFDI", "Comprobante Fiscal Digital por Internet: la factura electrónica timbrada ante el SAT.", []string{"factura electrónica"}, nil),
		in("complemento de pago", "CFDI que se emite cuando una factura PPD se paga; sin él el pago no cuenta para el IVA acreditable.", []string{"REP", "recibo electrónico de pago"}, nil),
		in("PUE", "Pago en una sola exhibición: la factura se paga al emitirla o en el mismo mes.", nil, nil),
		in("PPD", "Pago en parcialidades o diferido: exige un complemento de pago por cada pago recibido.", nil, nil),
		in("DIOT", "Declaración informativa de operaciones con terceros que se presenta cada mes al SAT.", nil, nil),
		in("conciliación bancaria", "Comparación del estado de cuenta del banco contra el mayor contable para explicar cada diferencia.", []string{"cuadre de bancos"}, nil),
		in("línea de captura", "Referencia que genera la autoridad para pagar una contribución en el banco.", nil, nil),
	}},
	{ID: "finanzas-es", Department: "Finanzas", Country: "ES", Terms: []Input{
		in("asiento contable", "Registro de una operación en el libro diario con su debe y su haber.", []string{"asiento"}, []string{"póliza"}),
		in("factura electrónica", "Factura en formato electrónico (Facturae o similar); la de sector público se presenta en FACe.", nil, nil),
		in("IVA soportado", "IVA que paga la empresa en sus compras y que puede deducir del IVA repercutido.", nil, []string{"IVA acreditable"}),
		in("IVA repercutido", "IVA que la empresa cobra a sus clientes y debe ingresar a Hacienda.", nil, nil),
		in("modelo 303", "Autoliquidación trimestral (o mensual) del IVA ante la Agencia Tributaria.", []string{"declaración de IVA"}, nil),
		in("SII", "Suministro Inmediato de Información: envío casi en tiempo real de los registros de IVA a la AEAT.", nil, nil),
		in("remesa", "Conjunto de recibos o pagos que se envía al banco en un solo fichero (SEPA).", nil, nil),
		in("conciliación bancaria", "Comparación del extracto del banco con la cuenta 572 para explicar cada diferencia.", nil, nil),
	}},
	{ID: "rrhh-mx", Department: "Recursos Humanos", Country: "MX", Terms: []Input{
		in("finiquito", "Pago de lo devengado al terminar la relación de trabajo: sueldo pendiente, vacaciones, prima vacacional y aguinaldo proporcional.", nil, nil),
		in("liquidación", "Finiquito más la indemnización (tres meses, veinte días por año, prima de antigüedad) cuando el despido es injustificado.", []string{"indemnización"}, nil),
		in("aguinaldo", "Pago anual obligatorio de al menos quince días de salario, antes del 20 de diciembre.", []string{"bono navideño"}, nil),
		in("PTU", "Participación de los trabajadores en las utilidades de la empresa, que se reparte una vez al año.", []string{"reparto de utilidades"}, nil),
		in("SDI", "Salario diario integrado: base de cotización al IMSS que incluye las prestaciones.", []string{"salario integrado"}, nil),
		in("prima vacacional", "Pago adicional de al menos 25% sobre el salario de los días de vacaciones.", nil, nil),
		in("alta ante el IMSS", "Aviso de inicio de relación de trabajo al Instituto Mexicano del Seguro Social, dentro de los cinco días hábiles.", []string{"afiliación"}, nil),
		in("recibo de nómina", "CFDI de nómina que se entrega al trabajador en cada pago.", []string{"talón de pago"}, nil),
	}},
	{ID: "rrhh-es", Department: "Recursos Humanos", Country: "ES", Terms: []Input{
		in("finiquito", "Liquidación de las cantidades adeudadas al terminar el contrato: salario pendiente, vacaciones no disfrutadas y parte proporcional de las pagas extra.", nil, nil),
		in("indemnización", "Cantidad por extinción del contrato (por ejemplo 20 días por año en un despido objetivo), distinta del finiquito.", nil, nil),
		in("paga extra", "Pago extraordinario (verano y Navidad) que forma parte del salario anual.", []string{"paga doble"}, []string{"aguinaldo"}),
		in("alta en la Seguridad Social", "Comunicación del inicio del contrato a la TGSS, antes de que empiece a trabajar.", nil, nil),
		in("baja médica", "Incapacidad temporal por enfermedad o accidente, con parte de baja.", []string{"IT"}, nil),
		in("convenio colectivo", "Acuerdo que fija las condiciones de trabajo de un sector o de una empresa.", nil, nil),
		in("periodo de prueba", "Tiempo inicial del contrato en que cualquiera de las partes puede terminarlo sin indemnización.", nil, nil),
		in("nómina", "Recibo de salarios con devengos, retención de IRPF y cotización a la Seguridad Social.", nil, nil),
	}},
	{ID: "legal-mx", Department: "Legal", Country: "MX", Terms: []Input{
		in("convenio de confidencialidad", "Contrato por el que las partes se obligan a no divulgar información reservada (NDA).", []string{"NDA", "acuerdo de confidencialidad"}, nil),
		in("cláusula penal", "Pacto de una sanción económica por incumplimiento, fijada de antemano (artículo 1840 del Código Civil Federal).", []string{"pena convencional"}, nil),
		in("poder notarial", "Documento ante notario por el que una persona autoriza a otra a actuar en su nombre.", nil, nil),
		in("aviso de privacidad", "Documento que informa al titular cómo se tratan sus datos personales (LFPDPPP).", nil, nil),
		in("representante legal", "Persona con facultades para obligar a la empresa, acreditadas en el acta constitutiva o en un poder.", nil, nil),
		in("contrato de prestación de servicios", "Contrato civil por el que una parte presta un servicio a cambio de honorarios, sin relación laboral.", []string{"contrato de servicios"}, nil),
		in("amparo", "Juicio constitucional para proteger a una persona de actos de autoridad que violan sus derechos.", nil, nil),
		in("apostilla", "Certificación que da validez internacional a un documento público conforme al Convenio de La Haya.", nil, nil),
	}},
	{ID: "legal-es", Department: "Legal", Country: "ES", Terms: []Input{
		in("acuerdo de confidencialidad", "Contrato por el que las partes se obligan a no divulgar información reservada (NDA).", []string{"NDA", "convenio de confidencialidad"}, nil),
		in("cláusula penal", "Pacto de una pena por incumplimiento, que el juez puede moderar (artículo 1152 del Código Civil).", nil, nil),
		in("escritura pública", "Documento otorgado ante notario que da fe del acto y de su fecha.", nil, nil),
		in("encargado del tratamiento", "Quien trata datos personales por cuenta del responsable; exige un contrato conforme al RGPD.", nil, nil),
		in("RGPD", "Reglamento general de protección de datos de la Unión Europea, junto con la LOPDGDD.", []string{"GDPR"}, nil),
		in("poder notarial", "Escritura por la que una persona apodera a otra para actuar en su nombre.", nil, nil),
		in("fuero", "Juzgados y tribunales a los que las partes se someten para resolver sus conflictos.", []string{"jurisdicción"}, nil),
		in("requerimiento", "Comunicación formal que exige a la otra parte cumplir una obligación en un plazo.", []string{"burofax"}, nil),
	}},
	{ID: "ventas-mx", Department: "Ventas", Country: "MX", Terms: []Input{
		in("cotización", "Oferta económica con precio, condiciones y vigencia que se envía a un cliente.", []string{"propuesta económica"}, nil),
		in("orden de compra", "Documento con el que el cliente confirma que compra: cantidades, precios y fecha de entrega.", []string{"OC"}, nil),
		in("remisión", "Documento que acompaña la entrega de mercancía y que el cliente firma de recibido.", []string{"nota de remisión"}, nil),
		in("oportunidad", "Venta posible con un cliente concreto, con monto, etapa y fecha estimada de cierre.", []string{"deal"}, nil),
		in("pipeline", "Conjunto de oportunidades abiertas ordenadas por etapa.", []string{"embudo"}, nil),
		in("cierre", "Momento en que el cliente acepta y la oportunidad pasa a ganada.", nil, nil),
		in("vigencia", "Días durante los cuales se respeta el precio de una cotización.", nil, nil),
	}},
	{ID: "ventas-es", Department: "Ventas", Country: "ES", Terms: []Input{
		in("presupuesto", "Oferta económica con precio, condiciones y validez que se envía a un cliente (no es el presupuesto anual de la empresa).", []string{"oferta", "cotización"}, nil),
		in("pedido", "Documento con el que el cliente confirma su compra: cantidades, precios y fecha de entrega.", []string{"orden de compra"}, nil),
		in("albarán", "Documento que acompaña la entrega de mercancía y que el cliente firma de recibido.", []string{"nota de entrega"}, []string{"remisión"}),
		in("oportunidad", "Venta posible con un cliente concreto, con importe, fase y fecha estimada de cierre.", nil, nil),
		in("embudo de ventas", "Conjunto de oportunidades abiertas ordenadas por fase.", []string{"pipeline"}, nil),
		in("validez de la oferta", "Días durante los cuales se mantiene el precio de un presupuesto.", nil, nil),
	}},
	{ID: "operaciones-mx", Department: "Operaciones y logística", Country: "MX", Terms: []Input{
		in("carta porte", "CFDI con complemento Carta Porte que ampara el traslado de mercancías por territorio nacional.", []string{"complemento carta porte"}, nil),
		in("remisión", "Documento que acompaña la entrega de mercancía y que el cliente firma de recibido.", []string{"nota de remisión"}, nil),
		in("pedimento", "Documento aduanal que declara la importación o exportación de mercancías.", nil, nil),
		in("merma", "Pérdida de producto por manejo, caducidad o proceso, que se registra y se justifica.", nil, nil),
		in("OTIF", "On Time In Full: porcentaje de pedidos entregados a tiempo y completos.", nil, nil),
		in("inventario cíclico", "Conteo de una parte del almacén cada día, de modo que todo se cuenta varias veces al año.", []string{"conteo cíclico"}, nil),
		in("embarque", "Salida de mercancía hacia un cliente o un destino, con su documentación.", nil, nil),
	}},
	{ID: "operaciones-es", Department: "Operaciones y logística", Country: "ES", Terms: []Input{
		in("albarán", "Documento que acompaña la entrega de mercancía y que el cliente firma de recibido.", []string{"nota de entrega"}, []string{"remisión"}),
		in("CMR", "Carta de porte internacional por carretera: contrato de transporte entre países.", []string{"carta de porte"}, nil),
		in("DUA", "Documento único administrativo: la declaración de aduanas para importar o exportar.", []string{"declaración de aduanas"}, nil),
		in("merma", "Pérdida de producto por manipulación, caducidad o proceso, que se registra y se justifica.", nil, nil),
		in("OTIF", "On Time In Full: porcentaje de pedidos entregados a tiempo y completos.", nil, nil),
		in("inventario rotativo", "Conteo de una parte del almacén cada día, de modo que todo se cuenta varias veces al año.", []string{"inventario cíclico"}, nil),
		in("portes", "Coste del transporte de la mercancía, pagado o debido.", []string{"flete"}, nil),
	}},
	{ID: "compras-mx", Department: "Compras", Country: "MX", Terms: []Input{
		in("requisición", "Solicitud interna para comprar algo, con descripción, cantidad y centro de costo.", []string{"solicitud de compra"}, nil),
		in("orden de compra", "Documento con el que la empresa pide al proveedor: cantidades, precios y fecha de entrega.", []string{"OC"}, nil),
		in("cotización de proveedor", "Oferta de precio y condiciones que un proveedor da por escrito.", nil, nil),
		in("entrada de almacén", "Registro de la mercancía que llegó y se recibió contra la orden de compra.", []string{"recepción"}, nil),
		in("conciliación a tres vías", "Comparación de la orden de compra, la entrada de almacén y la factura antes de pagar.", []string{"three-way match"}, nil),
		in("contrato marco", "Acuerdo con un proveedor con precios y condiciones para varias compras futuras.", nil, nil),
	}},
	{ID: "compras-es", Department: "Compras", Country: "ES", Terms: []Input{
		in("solicitud de compra", "Petición interna para comprar algo, con descripción, cantidad y centro de coste.", []string{"requisición"}, nil),
		in("pedido a proveedor", "Documento con el que la empresa pide al proveedor: cantidades, precios y fecha de entrega.", []string{"orden de compra"}, nil),
		in("oferta de proveedor", "Propuesta de precio y condiciones que un proveedor da por escrito.", []string{"presupuesto de proveedor"}, nil),
		in("albarán de entrada", "Registro de la mercancía recibida contra el pedido.", []string{"recepción"}, []string{"entrada de almacén"}),
		in("conciliación a tres vías", "Comparación del pedido, el albarán y la factura antes de pagar.", []string{"three-way match"}, nil),
		in("acuerdo marco", "Contrato con un proveedor con precios y condiciones para varias compras futuras.", nil, nil),
	}},
	{ID: "tesoreria-mx", Department: "Tesorería", Country: "MX", Terms: []Input{
		in("posición de caja", "Saldo disponible de todas las cuentas bancarias de la empresa al cierre del día.", []string{"posición de tesorería"}, nil),
		in("pronóstico de caja a 13 semanas", "Proyección semanal de entradas y salidas de efectivo para las próximas trece semanas, con sus supuestos escritos.", []string{"flujo de caja a 13 semanas"}, nil),
		in("SPEI", "Sistema de Pagos Electrónicos Interbancarios: transferencias entre bancos en México.", nil, nil),
		in("CLABE", "Clave Bancaria Estandarizada de 18 dígitos que identifica una cuenta para transferencias.", []string{"cuenta CLABE"}, nil),
		in("firma mancomunada", "Pago que exige la firma o aprobación de dos o más personas con poder; los límites los fija el poder vigente (confirma con tu asesor).", nil, nil),
		in("lote de pagos", "Conjunto de pagos que se prepara, se aprueba y se libera junto en una corrida.", []string{"corrida de pagos"}, nil),
		in("cuenta cambiada", "Cambio de la cuenta bancaria de un proveedor; se verifica por llamada al número del registro antes de pagar.", nil, nil),
		in("exposición cambiaria", "Importe en moneda extranjera por pagar o cobrar que cambia de valor con el tipo de cambio.", nil, nil),
	}},
	{ID: "tesoreria-es", Department: "Tesorería", Country: "ES", Terms: []Input{
		in("posición de tesorería", "Saldo disponible de todas las cuentas bancarias de la empresa al cierre del día.", []string{"posición de caja"}, nil),
		in("previsión de tesorería a 13 semanas", "Proyección semanal de cobros y pagos para las próximas trece semanas, con sus hipótesis escritas.", []string{"flujo de caja a 13 semanas"}, nil),
		in("SEPA", "Zona única de pagos en euros: transferencias y adeudos con el mismo formato en toda Europa.", nil, nil),
		in("IBAN", "Número internacional de cuenta bancaria que identifica la cuenta del beneficiario.", nil, nil),
		in("firma mancomunada", "Pago que exige la firma de dos o más apoderados; los límites los fija el poder vigente (confirma con tu asesor).", []string{"firma conjunta"}, nil),
		in("remesa de pagos", "Conjunto de pagos que se prepara, se aprueba y se libera junto en un fichero al banco.", []string{"lote de pagos"}, nil),
		in("cuenta cambiada", "Cambio del IBAN de un proveedor; se verifica por llamada al teléfono del registro antes de pagar.", nil, nil),
	}},
	{ID: "cumplimiento-mx", Department: "Cumplimiento y Auditoría interna", Country: "MX", Terms: []Input{
		in("riesgo inherente", "Riesgo antes de considerar los controles: probabilidad por impacto.", nil, nil),
		in("riesgo residual", "Riesgo que queda después de aplicar los controles existentes.", nil, nil),
		in("control clave", "Control cuya falla dejaría pasar un error importante; se prueba con muestra y evidencia.", nil, nil),
		in("deficiencia de control", "Resultado de una prueba en que el control no operó como se diseñó.", []string{"excepción de la prueba"}, nil),
		in("hallazgo", "Diferencia entre lo que se encontró (condición) y lo que debía ser (criterio), con causa y efecto.", nil, nil),
		in("plan de acción", "Acción correctiva de un hallazgo, con responsable y fecha de compromiso.", []string{"acción correctiva"}, nil),
		in("segregación de funciones", "Quien prepara una operación no la aprueba ni la libera.", []string{"SoD"}, nil),
		in("atestación", "Confirmación escrita de cada persona de que leyó y cumple una política.", nil, nil),
	}},
	{ID: "cumplimiento-es", Department: "Cumplimiento y Auditoría interna", Country: "ES", Terms: []Input{
		in("riesgo inherente", "Riesgo antes de considerar los controles: probabilidad por impacto.", nil, nil),
		in("riesgo residual", "Riesgo que queda después de aplicar los controles existentes.", nil, nil),
		in("control clave", "Control cuya falla dejaría pasar un error importante; se prueba con muestra y evidencia.", nil, nil),
		in("deficiencia de control", "Resultado de una prueba en que el control no funcionó como se diseñó.", nil, nil),
		in("hallazgo", "Diferencia entre lo encontrado (condición) y lo exigible (criterio), con causa y efecto.", nil, nil),
		in("plan de acción", "Medida correctora de un hallazgo, con responsable y fecha.", []string{"acción correctiva"}, nil),
		in("canal de denuncias", "Canal interno para comunicar irregularidades; sus requisitos legales: confirma con tu asesor.", nil, nil),
		in("atestación", "Confirmación escrita de cada persona de que leyó y cumple una política.", nil, nil),
	}},
	{ID: "calidad-mx", Department: "Calidad y EHS", Country: "MX", Terms: []Input{
		in("no conformidad", "Incumplimiento de un requisito (del cliente, de un procedimiento o de una norma) que se registra y se corrige.", []string{"NC"}, nil),
		in("CAPA", "Acción correctiva y preventiva: causa raíz, acciones con responsable y fecha, y verificación de eficacia.", []string{"acción correctiva y preventiva"}, nil),
		in("causa raíz", "Origen de un problema que, si se corrige, evita que se repita.", nil, nil),
		in("cuasi accidente", "Suceso que pudo causar daño y no lo causó; se reporta igual que un accidente.", []string{"casi accidente"}, nil),
		in("procedimiento vigente", "Versión aprobada y dentro de su fecha de revisión; un procedimiento vencido no se cita.", nil, nil),
		in("EPP", "Equipo de protección personal: casco, guantes, lentes y similares.", nil, nil),
		in("NOM-035-STPS", "Norma mexicana sobre factores de riesgo psicosocial en el trabajo (revisa con tu asesor el texto vigente y los plazos).", nil, nil),
		in("auditoría interna", "Revisión planeada de un proceso por una persona independiente del proceso (ISO 9001 / 45001: revisa con tu asesor).", nil, nil),
	}},
	{ID: "calidad-es", Department: "Calidad y EHS", Country: "ES", Terms: []Input{
		in("no conformidad", "Incumplimiento de un requisito (del cliente, de un procedimiento o de una norma) que se registra y se corrige.", []string{"NC"}, nil),
		in("CAPA", "Acción correctiva y preventiva: causa raíz, acciones con responsable y fecha, y verificación de eficacia.", nil, nil),
		in("causa raíz", "Origen de un problema que, si se corrige, evita que se repita.", nil, nil),
		in("incidente sin daño", "Suceso que pudo causar daño y no lo causó; se reporta igual que un accidente.", []string{"casi accidente"}, nil),
		in("procedimiento vigente", "Versión aprobada y dentro de su fecha de revisión; un procedimiento vencido no se cita.", nil, nil),
		in("EPI", "Equipo de protección individual: casco, guantes, gafas y similares.", nil, []string{"EPP"}),
		in("evaluación de riesgos laborales", "Análisis de los peligros de cada puesto y de las medidas preventivas (Ley 31/1995: revisa con tu asesor el texto vigente).", nil, nil),
		in("auditoría interna", "Revisión planeada de un proceso por una persona independiente del proceso (ISO 9001 / 45001: revisa con tu asesor).", nil, nil),
	}},
	{ID: "ti-todos", Department: "Tecnología (TI)", Country: "", Terms: []Input{
		in("incidente", "Interrupción o degradación de un servicio que hay que restaurar lo antes posible.", nil, nil),
		in("solicitud de servicio", "Petición de algo previsto en el catálogo de TI (un acceso, un equipo), no una falla.", []string{"requerimiento"}, nil),
		in("cambio", "Modificación planeada de un sistema que pasa por revisión y aprobación.", []string{"RFC"}, nil),
		in("SLA", "Acuerdo de nivel de servicio: tiempos de respuesta y de resolución prometidos.", nil, nil),
		in("acceso privilegiado", "Cuenta con permisos de administración; se pide con aprobación y se revisa con frecuencia.", nil, nil),
		in("ticket", "Registro de un incidente, solicitud o cambio con su responsable y su estado.", []string{"folio"}, nil),
	}},
}

func init() {
	packs = append(packs, morePacks...)
	for i := range packs {
		if packs[i].Department == "Operaciones y logística" {
			packs[i].Terms = append(packs[i].Terms, moreOperations...)
		}
	}
	for i := range packs {
		packs[i].Name = fmt.Sprintf("%s (%s)", packs[i].Department, countryName(packs[i].Country))
		packs[i].Count = len(packs[i].Terms)
	}
}

func countryName(c string) string {
	switch c {
	case "MX":
		return "México"
	case "ES":
		return "España"
	}
	return "todos los países"
}

// Packs lists the starter glossaries.
func Packs() []Pack {
	out := make([]Pack, len(packs))
	copy(out, packs)
	sort.Slice(out, func(i, j int) bool { return out[i].ID < out[j].ID })
	return out
}

// LoadStarter adds a starter pack to a layer (what is already there is kept) and makes its country one of the layer's
// countries so the terms apply.
func (s *Service) LoadStarter(ctx context.Context, org string, v offices.Viewer, scope, ref, packID string) (added, skipped int, err error) {
	if err := s.writer(ctx, org, v, scope, ref); err != nil {
		return 0, 0, err
	}
	var p *Pack
	for i := range packs {
		if packs[i].ID == packID {
			p = &packs[i]
		}
	}
	if p == nil {
		return 0, 0, fmt.Errorf("%w: ese glosario inicial no existe", domain.ErrNotFound)
	}
	ins := make([]Input, len(p.Terms))
	for i, t := range p.Terms {
		t.Country = p.Country
		ins[i] = t
	}
	added, skipped, err = s.addMany(ctx, org, v, scope, ref, SourceStarter, p.ID, ins)
	if err != nil {
		return added, skipped, err
	}
	if p.Country != "" {
		cs, _ := s.Store.Countries(ctx, org, scope, ref)
		if !contains(cs, p.Country) {
			err = s.Store.SetCountries(ctx, org, scope, ref, append(cs, p.Country))
		}
	}
	return added, skipped, err
}
