package glossary

import "sort"

// More starter glossaries: customer support, marketing, direction and PMO, IT (with the words of each country) and the
// terms of operations planning. Same rules as starters.go: suggestions marked as such, fully editable, and the company's
// own words always win. A new kind of department (treasury, compliance, quality and EHS) adds its packs to
// morePacks and its department name to departmentProfession: nothing else has to change.

// departmentProfession tells which kind of department (internal/roles/professions.go) each starter's Department is for.
var departmentProfession = map[string]string{
	"Finanzas":                         "accounting",
	"Recursos Humanos":                 "hr",
	"Legal":                            "legal",
	"Ventas":                           "sales",
	"Operaciones y logística":          "operations",
	"Compras":                          "procurement",
	"Tecnología (TI)":                  "it_support",
	"Atención al cliente":              "support",
	"Marketing":                        "marketing",
	"Dirección y PMO":                  "direction",
	"Tesorería":                        "treasury",
	"Cumplimiento y Auditoría interna": "compliance_audit",
	"Calidad y EHS":                    "quality_ehs",
}

// StartersFor lists the starter glossaries of a kind of department (empty when it has none), sorted by id.
func StartersFor(profession string) []Pack {
	var out []Pack
	for _, p := range Packs() {
		if departmentProfession[p.Department] == profession {
			out = append(out, p)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ID < out[j].ID })
	return out
}

var morePacks = []Pack{
	{ID: "atencion-mx", Department: "Atención al cliente", Country: "MX", Terms: []Input{
		in("queja", "Manifestación de inconformidad de un cliente con un producto o servicio, que se registra con folio y se responde en un plazo.", []string{"reclamo"}, nil),
		in("PROFECO", "Procuraduría Federal del Consumidor: la autoridad ante la que un cliente puede presentar una queja o pedir conciliación.", nil, nil),
		in("folio", "Número único con el que se identifica un caso o una queja para darle seguimiento.", []string{"número de caso", "ticket"}, nil),
		in("SLA", "Acuerdo de nivel de servicio: tiempo prometido de primera respuesta y de resolución, por prioridad.", []string{"acuerdo de nivel de servicio"}, nil),
		in("primera respuesta", "Primer mensaje útil que recibe el cliente; se mide desde que entra el caso.", nil, nil),
		in("escalamiento", "Paso de un caso a otro nivel o departamento cuando quien lo atiende no puede resolverlo.", []string{"escalación"}, nil),
		in("CSAT", "Satisfacción del cliente con una atención, medida con una encuesta corta tras cerrar el caso.", []string{"satisfacción del cliente"}, nil),
		in("garantía", "Compromiso del proveedor de reparar, reponer o devolver el dinero si el producto falla en el plazo acordado.", nil, nil),
		in("reembolso", "Devolución del dinero al cliente; se aprueba conforme a la política y a quien tiene la autoridad.", []string{"devolución de dinero"}, nil),
	}},
	{ID: "atencion-es", Department: "Atención al cliente", Country: "ES", Terms: []Input{
		in("reclamación", "Manifestación formal de disconformidad de un cliente con un producto o servicio, que se registra y se responde en un plazo.", []string{"queja"}, nil),
		in("hoja de reclamaciones", "Documento con el que un consumidor deja constancia de una reclamación; en algunas comunidades es obligatorio tenerlo a disposición.", nil, nil),
		in("servicio de atención al cliente", "Servicio de la empresa que atiende e identifica las quejas y reclamaciones de sus clientes.", []string{"SAC"}, nil),
		in("desistimiento", "Derecho del consumidor a devolver una compra a distancia sin dar explicaciones dentro de un plazo legal (14 días en la norma general; confirma con tu asesor).", []string{"devolución"}, nil),
		in("garantía legal", "Garantía que la ley exige al vender un bien al consumidor, aparte de la comercial.", nil, []string{"garantía extendida"}),
		in("SLA", "Acuerdo de nivel de servicio: tiempo prometido de primera respuesta y de resolución, por prioridad.", []string{"acuerdo de nivel de servicio"}, nil),
		in("escalado", "Paso de un caso a otro nivel o departamento cuando quien lo atiende no puede resolverlo.", []string{"escalamiento"}, nil),
		in("CSAT", "Satisfacción del cliente con una atención, medida con una encuesta corta tras cerrar el caso.", []string{"satisfacción del cliente"}, nil),
		in("reembolso", "Devolución del dinero al cliente; se aprueba conforme a la política y a quien tiene la autoridad.", []string{"abono"}, nil),
	}},
	{ID: "marketing-mx", Department: "Marketing", Country: "MX", Terms: []Input{
		in("manual de marca", "Documento con la voz, el tono, los colores, las tipografías y lo que la marca nunca dice.", []string{"guía de marca"}, nil),
		in("afirmación publicitaria", "Frase de una pieza que promete un resultado, un precio o una comparación y que debe poder comprobarse.", []string{"claim"}, nil),
		in("publicidad engañosa", "Publicidad que induce a error o confusión por ser falsa, inexacta o poco clara; la vigila la PROFECO.", nil, nil),
		in("aviso de privacidad", "Documento que informa cómo se tratan los datos personales de quien deja sus datos en una campaña.", nil, nil),
		in("Buen Fin", "Temporada anual de promociones de noviembre en México; la vigencia y las ofertas deben ser claras.", nil, nil),
		in("Hot Sale", "Campaña anual de comercio electrónico, entre finales de mayo y principios de junio.", nil, nil),
		in("lead", "Persona que dejó sus datos y puede convertirse en cliente.", []string{"prospecto"}, nil),
		in("CPL", "Costo por lead: lo que se gasta en una campaña dividido entre los leads que dejó.", []string{"costo por lead"}, nil),
		in("calendario editorial", "Plan de qué se publica, dónde, cuándo y quién lo aprueba.", nil, nil),
	}},
	{ID: "marketing-es", Department: "Marketing", Country: "ES", Terms: []Input{
		in("manual de marca", "Documento con la voz, el tono, los colores, las tipografías y lo que la marca nunca dice.", []string{"guía de marca"}, nil),
		in("afirmación publicitaria", "Frase de una pieza que promete un resultado, un precio o una comparación y que debe poder comprobarse.", []string{"claim"}, nil),
		in("publicidad engañosa", "Publicidad que induce a error al consumidor; prohibida por la Ley General de Publicidad y por la normativa de consumo.", nil, nil),
		in("Autocontrol", "Organismo de autorregulación de la publicidad en España, que ofrece revisión previa de piezas (copy advice).", nil, nil),
		in("consentimiento", "Aceptación libre e informada del usuario para recibir comunicaciones comerciales o usar cookies no necesarias (RGPD y LSSI).", []string{"opt-in"}, nil),
		in("rebajas", "Periodos de ventas con descuento; el comercio fija sus fechas y el precio anterior debe poder acreditarse.", nil, []string{"saldos"}),
		in("lead", "Persona que dejó sus datos y puede convertirse en cliente.", []string{"contacto comercial"}, nil),
		in("CPL", "Coste por lead: lo que se gasta en una campaña dividido entre los leads que dejó.", []string{"coste por lead"}, nil),
		in("calendario editorial", "Plan de qué se publica, dónde, cuándo y quién lo aprueba.", nil, nil),
	}},
	{ID: "direccion-mx", Department: "Dirección y PMO", Country: "MX", Terms: []Input{
		in("OKR", "Objetivos y resultados clave: un objetivo ambicioso y los resultados medibles que muestran si se logra.", []string{"objetivos y resultados clave"}, nil),
		in("comité ejecutivo", "Reunión periódica de los directores para revisar resultados y tomar decisiones de la empresa.", []string{"comité de dirección"}, nil),
		in("consejo de administración", "Órgano que vigila la marcha de la empresa y nombra a la dirección general.", nil, nil),
		in("asamblea de accionistas", "Reunión de los dueños de la empresa que aprueba estados financieros, utilidades y nombramientos.", nil, nil),
		in("acta", "Registro escrito de lo que se trató y se decidió en una reunión, con acuerdos, responsables y fechas.", []string{"minuta"}, nil),
		in("acuerdo", "Decisión tomada en una reunión, con un responsable y una fecha para cumplirla.", []string{"compromiso"}, nil),
		in("hito", "Punto de control de un proyecto que muestra que una parte importante está terminada.", []string{"milestone"}, nil),
		in("semáforo", "Estado de un proyecto en tres colores: verde en curso, amarillo en riesgo, rojo bloqueado.", []string{"estatus"}, nil),
		in("registro de riesgos", "Lista de lo que puede salir mal en un proyecto, con probabilidad, impacto, dueño y respuesta.", nil, nil),
	}},
	{ID: "direccion-es", Department: "Dirección y PMO", Country: "ES", Terms: []Input{
		in("OKR", "Objetivos y resultados clave: un objetivo ambicioso y los resultados medibles que muestran si se logra.", []string{"objetivos y resultados clave"}, nil),
		in("comité de dirección", "Reunión periódica de los directivos para revisar resultados y tomar decisiones de la empresa.", []string{"comité ejecutivo"}, nil),
		in("consejo de administración", "Órgano que gestiona y representa a la sociedad y nombra a la dirección general.", nil, nil),
		in("junta general", "Reunión de los socios o accionistas que aprueba las cuentas anuales, el reparto de resultados y los nombramientos.", []string{"asamblea de accionistas"}, nil),
		in("acta", "Registro escrito de lo que se trató y se decidió en una reunión, con acuerdos, responsables y fechas.", nil, nil),
		in("libro de actas", "Libro donde se recogen las actas de los órganos de la sociedad.", nil, nil),
		in("acuerdo", "Decisión tomada en una reunión, con un responsable y una fecha para cumplirla.", []string{"compromiso"}, nil),
		in("hito", "Punto de control de un proyecto que muestra que una parte importante está terminada.", []string{"milestone"}, nil),
		in("semáforo", "Estado de un proyecto en tres colores: verde en curso, ámbar en riesgo, rojo bloqueado.", []string{"estatus"}, nil),
		in("registro de riesgos", "Lista de lo que puede salir mal en un proyecto, con probabilidad, impacto, responsable y respuesta.", nil, nil),
	}},
	{ID: "ti-mx", Department: "Tecnología (TI)", Country: "MX", Terms: []Input{
		in("altas, cambios y bajas", "Proceso de dar, mover y retirar las cuentas y accesos de una persona cuando entra, cambia de puesto o sale (joiner, mover, leaver).", []string{"joiner mover leaver"}, nil),
		in("comité de cambios", "Grupo que revisa y aprueba los cambios de riesgo antes de hacerlos (CAB).", []string{"CAB"}, nil),
		in("ventana de mantenimiento", "Horario acordado para hacer cambios o instalar parches con el menor efecto en el negocio.", nil, nil),
		in("parche", "Actualización de un fabricante que corrige una falla o una vulnerabilidad.", []string{"actualización de seguridad"}, nil),
		in("MFA", "Verificación de identidad con dos o más factores, por ejemplo contraseña y un código en el teléfono.", []string{"doble factor"}, nil),
		in("RTO y RPO", "Tiempo máximo para recuperar un servicio (RTO) y cantidad máxima de datos que se acepta perder (RPO).", nil, nil),
		in("activo de TI", "Equipo, licencia, sistema o servicio de la empresa que tiene un responsable y un ciclo de vida.", []string{"CI"}, nil),
		in("datos personales", "Información de una persona identificable que protege la LFPDPPP; su fuga debe atenderse y comunicarse al titular.", nil, nil),
	}},
	{ID: "ti-es", Department: "Tecnología (TI)", Country: "ES", Terms: []Input{
		in("altas, cambios y bajas", "Proceso de dar, mover y retirar las cuentas y accesos de una persona cuando entra, cambia de puesto o sale (joiner, mover, leaver).", []string{"joiner mover leaver"}, nil),
		in("comité de cambios", "Grupo que revisa y aprueba los cambios de riesgo antes de hacerlos (CAB).", []string{"CAB"}, nil),
		in("ventana de mantenimiento", "Horario acordado para hacer cambios o instalar parches con el menor efecto en el negocio.", nil, nil),
		in("parche", "Actualización de un fabricante que corrige una falla o una vulnerabilidad.", []string{"actualización de seguridad"}, nil),
		in("MFA", "Verificación de identidad con dos o más factores, por ejemplo contraseña y un código en el móvil.", []string{"doble factor"}, nil),
		in("RTO y RPO", "Tiempo máximo para recuperar un servicio (RTO) y cantidad máxima de datos que se acepta perder (RPO).", nil, nil),
		in("brecha de seguridad", "Incidente que afecta a datos personales; el RGPD obliga a notificarlo a la AEPD sin dilación indebida y, si es posible, en 72 horas.", nil, nil),
		in("ENS", "Esquema Nacional de Seguridad: medidas de seguridad que deben cumplir los sistemas del sector público y sus proveedores.", nil, nil),
	}},
}

// moreOperations are the planning words added to the operations packs.
var moreOperations = []Input{
	in("S&OP", "Planeación de ventas y operaciones: reunión mensual que alinea demanda, capacidad e inventario del siguiente periodo.", []string{"sales and operations planning"}, nil),
	in("SKU", "Código de un artículo distinto en el inventario.", []string{"referencia"}, nil),
	in("stock de seguridad", "Inventario extra que se mantiene para cubrir variaciones de demanda o de entrega.", []string{"inventario de seguridad"}, nil),
	in("punto de reorden", "Nivel de existencias en el que se debe pedir de nuevo.", []string{"punto de pedido"}, nil),
	in("clasificación ABC", "Orden de los artículos por valor o rotación: los A son pocos y valiosos y se cuentan con más frecuencia.", []string{"análisis ABC"}, nil),
	in("mantenimiento preventivo", "Revisión programada de un equipo para evitar fallas, sin esperar a que se descomponga.", nil, nil),
}
