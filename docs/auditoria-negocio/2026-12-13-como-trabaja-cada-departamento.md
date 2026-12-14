# Cómo trabaja cada departamento y qué quitar de en medio para que adoptar el producto no cueste nada (2026-12-13)

Alcance: vista **transversal** (lo que es común a todos los departamentos) más una ficha corta por departamento. El detalle profundo por área vive en `docs/auditoria-negocio/departamentos/<area>.md` (otros encargos en curso; aquí no se repite). Compara con el código de `main` y se apoya en `docs/competitive-review-2026-12-no-tecnicos.md` y `docs/auditoria-negocio/2026-12-09-comparativa-lideres-y-logica-por-departamento.md`, sin repetir lo que ya recomiendan.

Convenciones: **[fuente]** = respaldado por una URL de la sección Fuentes. **[general]** = conocimiento de oficio, no contrastado en esta sesión. **[no verificado]** = no encontré respaldo o las fuentes se contradicen. Las cifras de proveedores (Salesforce, Coupa, Spellbook, LegalOn, OpenAI, Microsoft) son comunicación comercial. Los quick wins (entradas y salidas) son **diseño propio**, no casos verificados. La búsqueda web es solo de EE. UU. y la mayoría de lo encontrado son blogs y despachos; los textos oficiales (BOE, DOF, SAT, AEAT) hay que confirmarlos antes de que un agente los cite a un cliente.

---

## 1. Resumen ejecutivo

1. **La fricción no está en el modelo sino en tres cosas: el archivo de siempre, el calendario de siempre y la firma de siempre.** Cada departamento vive de su propio calendario (día 17 fiscal en México, SII a 4 días en España, corte de nómina, cierre en días hábiles, trimestre comercial), de sus propios archivos (Excel, XML de CFDI, Word de contratos, tickets) y de su propia cadena de firmas (preparador, revisor, firmante). Si el producto empieza por un chat en blanco, pide cambiar los tres. Si empieza por «tu archivo, tu fecha, tu firma», no pide nada.
2. **Lo que ya tenemos cubre bien el gobierno y regular el contenido, y poco la entrada del día uno.** Hay 7 paquetes de departamento (Contabilidad, RR. HH., Legal, Operaciones, Compras, Ventas, Atención) con 8 pedidos y 4 tareas sugeridas cada uno (`backend/internal/deptpacks/packs/*.json`), 16 flujos (`backend/internal/catalog/data/workflows/`), 15 plantillas de rol, reglas financieras (`finrules/`), perfiles de ERP (`erpprofiles/`), formularios entre departamentos (`xreq/`), oleadas y pilotos (`rollout/`, `pilots/`). Lo que **no** hay: paquete para **Marketing, TI/Service desk y Dirección/PMO** (Marketing se resuelve con el rol de ventas, `roles/professions.go`; TI y PMO no existen como profesión), formularios guiados en la biblioteca de pedidos (solo `{{huecos}}` de texto), tareas recurrentes que el empleado programe desde el chat (las del paquete son solo texto sugerido, `deptpacks.go:5-12`), calendarios de ciclos y de días hábiles por país, glosario por departamento, importación de «mi plantilla» como punto de partida y datos de ejemplo de RR. HH., Compras, Atención y Legal.
3. **Cuatro obligaciones regulatorias con fecha ya condicionan la adopción y hoy no tienen producto:** (a) España, art. 64.4.d) del Estatuto de los Trabajadores: el comité de empresa tiene derecho a conocer parámetros y reglas de los algoritmos y sistemas de IA que afectan al empleo, y hay sentencia por no informar; (b) Ley 10/2025 de atención a la clientela en España, con adaptación hasta finales de **diciembre de 2026** (95 % de llamadas en menos de 3 minutos, reclamaciones en 15 días hábiles, derecho a hablar con una persona); (c) AI Act: empleo es alto riesgo y el Ómnibus lo aplaza al 2 de diciembre de 2027, pero el RGPD art. 22 y la AEPD ya exigen intervención humana real; (d) México: nueva LFPDPPP (marzo de 2025, nueva autoridad) y reformas antilavado de 2025. Ver sección 2.9.
4. **Los despliegues que funcionan se parecen:** empiezan por el flujo del propio departamento, con una red de campeones y formación por rol, y miden horas ahorradas y uso real, no licencias. BBVA pasó de 3.300 a 11.000 licencias y luego a un plan para 120.000; sus empleados crearon más de 20.000 GPT y solo unos 4.000 se usan con frecuencia: sin descubrimiento y retiro, la biblioteca se llena de ruido [fuente, vendedor]. BCG: con más de 5 horas de formación, el 79 % es usuario regular frente al 67 % [fuente]. Microsoft: cultura, apoyo del jefe y talento pesan más del doble que la actitud individual [fuente]. Deloitte: solo el 11 % de las empresas líderes da acceso casi universal y menos del 60 % de quienes lo tienen lo usa a diario [fuente].
5. **Apuestas recomendadas, en orden:** (i) **«Empieza con tu archivo»**: importar la plantilla/hoja del departamento como plantilla de trabajo (Excel de cierre, matriz de autoridad, tabla de proveedores, calendario de nómina); (ii) **formularios guiados y sugerencias por departamento en el chat**, ligados al calendario; (iii) **calendario de ciclos por país y departamento** con tareas recurrentes que el propio empleado activa con un clic; (iv) **cadena de aprobación por defecto que copia cómo se firma hoy** (preparador → revisor → firmante); (v) **paquetes de Marketing, TI y Dirección/PMO** que hoy no existen; (vi) **kit de representación de trabajadores** (informe del art. 64.4.d y consulta previa) y **plazos de la Ley 10/2025** como preajuste de Atención; (vii) **onboarding de la primera semana por departamento con datos de ejemplo** y métricas de éxito del departamento precargadas.
6. **Qué NO hacer:** no prometer verificación fiscal real (SAT/AEAT) mientras no haya conector; no vender «reemplaza al analista»; no medir a personas por nombre sin pacto con la representación (ya señalado en `adopcion-y-despliegue.md` #6); no clonar el cierre contable «completo» sin ajustes y firma (ya señalado el 2026-12-09).

---

## 2. Lo que es común a todos los departamentos

### 2.1 Onboarding: «la primera semana» por departamento, no por producto

- **Cómo trabaja la gente:** el empleado no explora; busca la tarea que tiene pendiente esta semana. La evidencia de despliegues (BBVA, Cemex, Bimbo) apunta a empezar por un caso de uso del propio equipo con interfaz familiar: el agente LUCA de Cemex imita la interfaz de Microsoft 365 Copilot y eso bajó la barrera [fuente, vendedor].
- **Qué tenemos:** el paquete del departamento (`deptpacks`) crea agentes, carpetas, 8 pedidos de ejemplo y 4 tareas sugeridas. La academia (`academy/`) certifica. Hay `demodata/` con juegos de datos ficticios que cuadran (balanza, bancos, intercompañías) para proyectos grandes.
- **Hueco:** el primer contacto del empleado no le dice «tu semana 1 en Contabilidad son estas 5 cosas, con este archivo de ejemplo, y esto es lo que recibirás». Los datos de ejemplo cubren finanzas, no RR. HH., Compras, Atención ni Legal.
- **Propuesta:** guion de la primera semana por departamento (5 quick wins de las fichas de la sección 3), cada uno con **archivo de ejemplo, resultado esperado y botón «hacerlo con mis datos»**; el empleado ve una ficha «qué entra / qué sale / quién lo revisa».

### 2.2 Importar «mis plantillas y hojas»

- **Cómo trabaja la gente:** Excel es el sistema real de Finanzas, Compras, FP&A y Operaciones; el cierre mexicano se reparte entre CONTPAQi/Aspel y hojas; los contratos viven en Word; las cotizaciones en Excel/Word/PDF. Un estudio de SAPinsider encontró que la comunicación del cierre es muy manual y descansa en pasar archivos de Excel entre departamentos [fuente]. El 31 % de finanzas que «avanzó debidamente» (Workday con FT) sugiere que el obstáculo no es la tecnología [fuente, vendedor].
- **Qué tenemos:** edición de docx/xlsx en su sitio (`officedoc/`), importación de extractos (`artifacts/statement_import.go`), «importar desde un enlace» (`linkimports/`), buzón de datos por correo (`inboxes/`), guardar un departamento como plantilla para otra empresa (`officetemplates/`).
- **Hueco:** `officedoc/edit.go:123` rechaza `.pptx`; no hay un camino «sube tu plantilla de cierre/cotización/acta y el agente la rellena respetando columnas y formato»; `officetemplates` empaqueta **agentes y flujos**, no las **hojas y documentos modelo** del departamento.
- **Propuesta:** «Mi plantilla» como objeto del departamento: sube un .xlsx/.docx, el agente la lee (columnas, hojas, fórmulas), la guarda como modelo y todo entregable posterior sale **con ese formato**. Para hojas con fórmulas, el cálculo se hace en código (como ya hace `invoicepnl/`), no por el modelo.

### 2.3 Calendarios y ciclos

- **Cómo trabaja la gente (con fechas):**
  - México: declaraciones mensuales y DIOT hasta el día 17 del mes siguiente; si es inhábil pasa al siguiente hábil [fuente, blogs]. Contabilidad electrónica en el segundo mes posterior [fuente, blog]. Complemento de pago: las fuentes recientes dicen día 5 del mes siguiente, algunos blogs aún dicen día 10 [no verificado]. Aguinaldo antes del 20 de diciembre (art. 87 LFT) [fuente]; avisos de IMSS en 5 días hábiles [fuente]. CFDI de nómina 4.0, sin timbrado no es deducible [fuente, blog].
  - España: SII, 4 días naturales (8 si lo expide el destinatario o un tercero) [fuente, AEAT]; modelos trimestrales 111/115/303 hasta el día 20 del mes siguiente al trimestre [fuente, blog]; modelo 303 de quienes están en el SII, 10 o 30 días [no verificado]; cotización por RED con cierre a las 23:59 del penúltimo día natural [fuente]; registro horario obligatorio [fuente].
  - Cierre contable: el 53 % de las empresas cierra en 6 días hábiles; los mejores, 3 a 4 [fuente, ISG/SAPinsider]. La nomenclatura «WD-1..WD+10» no apareció en ninguna fuente [no verificado].
  - Operaciones: S&OP mensual con revisión de demanda, oferta, reunión previa y ejecutiva [fuente]. TI: Patch Tuesday el segundo martes del mes [fuente]. Comercial: revisión semanal de pipeline, forecast mensual, QBR [general].
- **Qué tenemos:** `triggers/schedule.go` (programa flujos por organización), 4 tareas sugeridas por paquete como **texto** que el líder escoge a mano, `rituals/` (reunión diaria de los agentes), `absences/` (suplencias). Ningún calendario de países, de días hábiles ni festivos (búsqueda en `backend/internal`: sin resultados fuera de `rewards/catalog.json`).
- **Propuesta:** (a) paquete de **calendarios de ciclo** por país y departamento (México, España y después Colombia, Chile, Argentina, Perú, Brasil), como datos versionados con **fuente y fecha de revisión visibles** y aviso «confirma con tu fiscalista»; (b) **días hábiles y festivos por país** para que «día hábil 3» o «5 días hábiles» se calculen; (c) las tareas sugeridas se activan **con un clic por el propio líder o empleado** (hoy solo texto), con fecha relativa al ciclo («2 días hábiles antes del 17»).

### 2.4 Cadenas de aprobación que copian cómo se firma hoy

- **Cómo trabaja la gente:** cada departamento ya tiene su cadena: Finanzas, preparador → revisor → contralor/CFO; Compras, requisición → comprador → aprobador por monto y centro de costo (SAP: el aprobador sale del centro de costo, ver `aprobaciones-y-control.md` #1); Legal, abogado → jefe de contratos → firma con poder; RR. HH., recluta → gerente contratante → compensación → dirección; Ventas, vendedor → gerente → deal desk (descuento y margen). TI usa el CAB para cambios no estándar [general].
- **Qué tenemos:** doble aprobación, plazos y escalamiento (`approvalsla/`), suplencias (`absences/`), aprobador por oficina y reglas por árbol (`deptdefaults/`, `offices/approvers.go`), segregación de funciones (`policy/sod.go`). Las brechas de autoridad (matriz de autoridad, aprobador que sigue al presupuesto) ya están en `aprobaciones-y-control.md` #1 y #2.
- **Hueco:** el líder que activa su paquete empieza con la regla genérica de la empresa y tiene que **modelar** su cadena desde cero.
- **Propuesta:** un **perfil de cadena por tipo de trabajo** («cierre mensual: preparador ≠ revisor ≠ contralor», «orden de compra por monto y centro de costo», «contrato: abogado + jefe + poder», «descuento: gerente + deal desk», «oferta de empleo: gerente + compensación + dirección»), que el líder acepta, edita o importa desde su matriz de autoridad (Excel).

### 2.5 Glosario por departamento

- **Cómo trabaja la gente:** el jargon es la identidad y la defensa del oficio: CFDI, PUE/PPD, REP, DIOT, IDSE, SII, DeCA, carta porte, OTIF, DSO, BANT/MEDDICC, SLA, CSAT, FCR, NDA/MSA/DPA, CAB. Un agente que dice «factura» donde el equipo dice «CFDI de ingreso PPD» parece ajeno y se descarta.
- **Qué tenemos:** `houserules/` (reglas de la casa) y conceptos de ayuda en la interfaz (`ConceptHelp`, `ConceptLegend`); no encontré glosario por departamento ni por país en backend ni en `frontend/src/content` (revisión de nombres, no de contenido).
- **Propuesta:** glosario por departamento y país, versionado, que (a) se inyecta al agente como «así hablamos aquí», (b) el líder amplía con sus siglas internas y (c) se muestra como pista al pasar el cursor sobre un término en la respuesta. Va junto con los textos del chat: **sin jerga técnica de la plataforma** (ya regla del dueño) y **con jerga del oficio**.

### 2.6 Sistemas de registro y conectores

- **Qué dice la evidencia:** en México dominan CONTPAQi, Aspel, Alegra y SAP Business One entre las empresas medianas (contenido de proveedor); en corporativos grandes SAP, Oracle, Dynamics y NetSuite [no verificado en cuota]. Banorte ofrece conciliación con CONTPAQi Bancos [fuente]. Para Compras: Ariba (SAP lanzó en marzo de 2026 una versión con agentes), Coupa, Jaggaer [fuente, vendedor]. RR. HH.: Workday, SuccessFactors y ATS locales [no verificado]. Ventas: Salesforce, HubSpot, Dynamics, Zoho. Atención: Zendesk, Freshdesk, Service Cloud, ServiceNow, Genesys, Five9. TI: ServiceNow, Jira Service Management, Freshservice, Entra [fuente, proveedor].
- **Qué tenemos:** `erpprofiles/profiles.go` (SAP S/4HANA, NetSuite, Dynamics 365, Odoo, solo como perfil sobre el MCP propio de la empresa), MCP propio, API propia, base de datos, SharePoint/OneDrive/Google Drive con permisos por persona, buzón de datos y disparadores. Nada para CONTPAQi/Aspel/Sage, Workday/SuccessFactors, Salesforce/HubSpot/Dynamics Sales, Zendesk/ServiceNow, Jira, DocuSign.
- **Propuesta:** extender `erpprofiles` a «perfiles de sistema» por categoría (contabilidad, RR. HH., CRM, tickets, firma): lista de herramientas esperadas, cuáles escriben y cuáles son sensibles para segregación de funciones; y la ruta de «sin conector todavía»: **exportar a Excel/CSV y subir o reenviar por correo** a un buzón del departamento, que es como hoy trabaja casi todo el mundo.

### 2.7 Gestión del cambio, campeones y miedo a la IA

- **Evidencia:** MIT NANDA (95 % sin impacto medible en resultados, cifra de prensa; leer el PDF antes de citar) atribuye el fracaso a una «brecha de aprendizaje»: los sistemas genéricos no aprenden del flujo [fuente]. McKinsey 2026: 40 % de las grandes empresas escala agentes, impacto en EBIT apenas movido [fuente]. BCG 2026: uso regular de primera línea 74 %, solo 36 % siente que su formación es suficiente [fuente]. Gartner: más del 40 % de los proyectos de IA agéntica se cancelará antes de fin de 2027 [fuente]. En atención al cliente, hay notas de prensa sobre pérdida de empleos en call centers de México, pero no encontré encuesta directa sobre el miedo al reemplazo [no verificado]. Shadow AI: entre 30 % y 71 % usa IA no autorizada según la encuesta [fuente]; solo el 20 % de las organizaciones sabe qué herramientas usan sus empleados [fuente, titular].
- **Qué reduce la fricción** (guías de Microsoft y casos de proveedor, no estudios independientes): campeones con formación formal; oleadas empezando por las áreas más receptivas; gobierno de datos antes del despliegue (los permisos heredados); guía por rol y biblioteca de escenarios; dirección que lo usa primero.
- **Qué tenemos:** `academy/` (formación y certificado), `rollout/` (oleadas con lista de preparación), `pilots/` (criterios escritos antes), biblioteca de pedidos con conteo de usos (`requestlib/`).
- **Hueco:** no existe el **rol de campeón** con su tablero (qué se usa en su departamento, qué se ha propuesto, qué se retira), ni **kit de comunicación** para el líder (qué le decimos a nuestra gente, qué NO hace la IA, a quién preguntar). La lección de los 20.000 GPT de BBVA con solo 4.000 en uso es que hace falta **retirar** y **descubrir**, no solo publicar.
- **Propuesta:** campeón como etiqueta de persona por departamento (sin pasar a administrador) con tablero propio; kit del líder «tres mensajes para tu equipo» por departamento; retiro automático sugerido de pedidos sin uso en 90 días; semana 1 en **modo sugerencia** (todo sale como borrador a revisar, nada se envía fuera), alineado con la escalera de confianza que ya existe (`trust/`).

### 2.8 Métricas de éxito por departamento

- **Evidencia:** las fuentes miden adopción y resultado en general (uso diario sobre acceso, horas de formación, horas ahorradas por semana, 2,8 en BBVA según el banco; porcentaje del EBIT). **No encontré una fuente que liste qué miden los corporativos por departamento** [no verificado]. Los indicadores de abajo son los estándar del oficio [general], a validar con un cliente.
- **Qué tenemos:** `outcomes/`, `pilots/data.go` (criterios medidos con datos de la plataforma: casos, qué no necesitó persona, tiempo, errores), horas estimadas con tarifa de la empresa (`roi_settings`).
- **Propuesta:** criterios de éxito **precargados por departamento** en el piloto y en «Mi departamento»: Finanzas, días de cierre y partidas conciliadas sin intervención; Cobranza, DSO y promesas de pago cumplidas; Compras, ciclo requisición→OC y compras fuera de contrato; RR. HH., tiempo de cobertura de vacante y consultas resueltas sin persona; Ventas, notas al CRM por semana y tiempo de preparación de propuesta; Atención, primera respuesta, resolución en primer contacto y cumplimiento del plazo regulatorio; Legal, días de revisión de NDA y contratos sin fecha de vencimiento; Operaciones, excepciones resueltas antes de la reunión de la mañana; Marketing, ciclo de aprobación; TI, deflexión y tiempo de resolución; Dirección, compromisos vencidos. Ya existe la regla de no medir a personas por nombre sin pacto.

### 2.9 Representación de los trabajadores y reglas laborales (México, España, LatAm)

| País | Qué dice | Efecto en producto | Fuente |
|---|---|---|---|
| España | Art. 64.4.d) ET (Ley 12/2021): el comité de empresa tiene derecho a ser informado de parámetros, reglas e instrucciones de algoritmos y sistemas de IA que afectan a condiciones de trabajo, acceso y mantenimiento del empleo, incluida la elaboración de perfiles. Hay sentencia que reconoce vulneración de la libertad sindical por no informar (no verifiqué tribunal y fecha). Una guía lee además obligación de consultar (art. 64.5) | Informe exportable «qué agentes toman o preparan decisiones sobre personas, con qué reglas y datos» y checklist de consulta previa antes de activar RR. HH. | BOE 2021; Cuatrecasas; Iustel |
| España | V AENC (2023) recomienda dar a los comités información comprensible sobre IA en procesos de RR. HH.; no pude confirmar acuerdos concretos en Telefónica, BBVA o Santander | Lo mismo; texto en lenguaje llano | BOE 2023 |
| UE | AI Act: la selección y gestión de personas es alto riesgo (anexo III). El Ómnibus fija el 2-dic-2027 [según varios despachos, texto final con fuentes contradictorias en fechas de transparencia: confirmar en el DOUE]. RGPD art. 22: la revisión humana debe ser real; la AEPD ha intervenido en un sistema de selección | Categoría «decisión sobre personas» con decisión humana motivada (ya en construcción) | Gibson Dunn; Cuatrecasas; AEPD |
| España | Ley 10/2025 de atención a la clientela: adaptación hasta fines de dic-2026; 95 % de llamadas en menos de 3 minutos; reclamaciones en 15 días hábiles (cobros indebidos 5); prohíbe atender solo con IA: derecho a hablar con una persona | Preajuste de plazos y de «pasar a persona» en Atención | La Moncloa; Comunidad de Madrid |
| España | Canal de denuncias (Ley 2/2023): acuse en 7 días, respuesta en 3 meses | Flujo de denuncias en Legal/Cumplimiento con plazos | AEPD |
| España | Registro horario obligatorio; el decreto digital sigue sin publicarse [fuentes contradictorias] | Lectura de registros de jornada solo con aviso | Wolters Kluwer |
| México | Nueva LFPDPPP (DOF 20-mar-2025), nueva autoridad (Secretaría Anticorrupción y Buen Gobierno) y reforma de 14-nov-2025; aviso de privacidad y consentimiento | Enmascarar identificadores (CURP, RFC, salud) por defecto salvo que la tarea los necesite (ya recomendado) | EY; Garrigues; Cámara de Diputados |
| México | NOM-035-STPS-2018: factores de riesgo psicosocial; obligaciones por tamaño del centro de trabajo | El agente de RR. HH. no debe usarse para evaluar a personas con la encuesta NOM-035 sin tratamiento propio | DOF; STPS |
| México | LFPIORPI reformada (17-jul-2025): más actividades vulnerables, conservación de 10 años; avisos hasta el día 17 [no verificado en texto vigente] | Registro de avisos periódicos en Legal | KPMG; IDC |
| México | Propuestas (no vigentes) de indemnización por sustitución de funciones por IA (art. 50 LFT) y tope de 40 % de reemplazo; decreto vigente solo para artistas intérpretes (14-may-2026) | Mensajería de «el agente apoya, no sustituye» y vigilancia legislativa | Xataka; Garrigues |
| México | Sindicatos y contratos colectivos de trabajo sobre IA | [no verificado]: no encontré cláusulas ni consultas | |
| LatAm (CO, CL, AR, PE, BR) | No investigado: leyes de datos y laborales por país | Dejar el paquete de calendarios y reglas como «por país» desde el diseño | |

---

## 3. Fichas por departamento (cortas)

Formato: ritmo · documentos y sistemas · fricción de IA · 5 quick wins (entra → sale) · qué tenemos · cambios. Los quick wins son diseño propio.

### 3.1 Finanzas y Contabilidad (AP, AR/cobranza, cierre, tesorería, FP&A)

- **Ritmo:** diario: bancos, pagos, facturas recibidas; semanal: corrida de pagos y antigüedad de cuentas por cobrar; mensual: cierre (3 a 6 días hábiles el 53 % lo hace en 6 [fuente]), día 17 México, SII a 4 días España; trimestral: modelos españoles 111/115/303 y forecast; anual: cierre y presupuesto (octubre a diciembre) [general]. Conciliación terminada antes del 15 para llegar al 17 con cálculo revisado [fuente, blog].
- **Documentos y sistemas:** CFDI 4.0 XML (ingreso, nómina 1.2, complemento de pago), contabilidad electrónica y DIOT, SII, Facturae; CONTPAQi, Aspel, SAP, Oracle, Dynamics, NetSuite; Excel. Verifactu: fechas contradictorias (2027 en fuentes antiguas, octubre de 2028 en una de octubre de 2026) [no verificado]. Factura electrónica B2B (Orden HAC/1028/2026): 12 o 24 meses desde el inicio del cómputo [fuente, CMS].
- **Fricción:** confianza en los números, controles y segregación; auditoría interna que pregunta «¿qué tiene permitido aprobar este sistema?» y nadie sabe [fuente, Payhawk, proveedor]. Excel y SOX: sin casos reales encontrados [no verificado]. Principio útil: el agente prepara, una persona con autoridad aprueba y queda rastro.
- **Quick wins:** (1) CFDI recibido (XML o PDF + OC) → ficha con campos clave y discrepancias; (2) factura vs OC vs recepción → lista de excepciones; (3) calendario del cierre (checklist anterior + calendario fiscal) → plan con responsable y fecha; (4) presupuesto vs real → una página con las 10 variaciones mayores para el analista; (5) estado de cuenta + auxiliar → partidas no conciliadas con pareos sugeridos.
- **Qué tenemos:** **parcial.** Paquete `deptpacks/packs/accounting.json` (conciliación, cierre, revisión de gastos, cuentas por cobrar, pagos, variaciones, borrador de factura, lista de impuestos; tareas de cierre, antigüedad, pagos, real vs presupuesto); flujos `month_close`, `collections`, `expense_audit`, `budget_planning`, `supplier_bank_change`; `finrules/` (validación fiscal MX, sanciones, cobranza), `invoicepnl/`, `artifacts/statement_import.go`, `procurement/` (facturas y presupuesto). **No hay** lectura de XML de CFDI (búsqueda de «cfdi» solo en reglas y alta de cliente), ni validación de NIF/CIF españoles (`finrules/fiscal.go` solo `ValidateMX`), ni objeto «conciliación» (ya señalado el 12-13), ni calendario fiscal.
- **Cambios:** lector de CFDI XML y Facturae a tabla; validación de NIF/CIF/VIES; calendario fiscal MX/ES; plantilla de cierre propia importable; perfil de cadena preparador/revisor/contralor; objeto conciliación.

### 3.2 Compras y Procurement

- **Ritmo:** ciclo requisición → RFQ → OC → recepción → factura; diario aprobaciones; semanal OC vencidas; mensual evaluación de proveedores y cierre de recepciones; anual contratos marco [general; **no encontré fuentes de ritmos** salvo descripción de ciclos por proveedores].
- **Documentos y sistemas:** requisición, RFQ, OC, nota de recepción, factura; Ariba, Coupa, Jaggaer, SAP MM, Oracle [fuente parcial].
- **Fricción:** datos y procesos; encuesta de Coupa de octubre de 2026 (606 ejecutivos): el 72 % dejaría que los agentes manejaran transacciones pero menos del 1 % lo hace [fuente, proveedor]. Sugerencia útil: empezar por compras fuera de contrato y cotejo de facturas.
- **Quick wins:** (1) 3+ PDF de cotización → tabla comparable; (2) requisición → borrador de RFQ con criterios; (3) OC del mes + contratos marco → desvíos fuera de contrato; (4) reporte de OC abiertas → lista priorizada con borrador de recordatorio; (5) documentos del proveedor → ficha con vigencias y faltantes.
- **Qué tenemos:** **parcial-alto.** `deptpacks/packs/procurement.json`, flujos `supplier_selection`, `supplier_bank_change`, rol `procurement`, `erpprofiles` para SAP/Dynamics/NetSuite. Falta: comparación de cotizaciones como tabla estándar (solo texto de pedido), cruce de 3 vías como artefacto, matriz de autoridad por centro de costo (`aprobaciones-y-control.md` #2).
- **Cambios:** plantilla «comparativo de cotizaciones» importable; aprobador que sigue al centro de costo; validación de proveedor al alta con lista de sanciones (hay `finrules/screening.go`, falta conectar lista real).

### 3.3 Recursos Humanos (reclutamiento, onboarding, nómina, relaciones laborales, formación)

- **Ritmo:** México: aguinaldo antes del 20 de diciembre; PTU entre mayo y junio (30 de mayo si es a 60 días de la declaración, cuenta propia [no verificado]); IMSS altas y bajas en 5 días hábiles; CFDI de nómina con el periodo pactado; vacaciones LFT 12 días el primer año tras la reforma de 2023 [fuentes]. España: cotización por RED; registro horario; convenio colectivo [no verificado]. Anual: evaluación de desempeño y clima [general].
- **Documentos y sistemas:** CFDI de nómina, avisos IDSE, partes de alta y baja, contratos, políticas; Workday, SuccessFactors, ATS locales [no verificado].
- **Fricción:** alto riesgo regulatorio (AI Act empleo, RGPD art. 22, art. 64.4.d ET); miedo de la gente a ser evaluada; datos personales (CURP, salud). Resolución: IA que **prepara**, persona que **decide**, y transparencia a la representación. Sin casos reales verificados.
- **Quick wins:** (1) perfil → borrador de oferta (sin cribado automático); (2) CV + requisitos → ficha comparable, decide una persona; (3) políticas + tabla LFT → respuestas con cita a la política; (4) fechas de corte → calendario de nómina y obligaciones; (5) inventario de sistemas de IA → borrador del informe del art. 64.4.d (España).
- **Qué tenemos:** **parcial-alto.** `deptpacks/packs/hr.json`, flujos `hiring_process`, `employee_onboarding`, `finrules/hiring.go` (salario anterior, rango salarial, lenguaje neutro), `desk/` (ventanilla para dudas de política), `academy/`. En construcción: categoría «decisión sobre personas».
- **Cambios:** kit de representación de trabajadores; calendario de nómina; datos de ejemplo de RR. HH. (CV ficticios sin datos reales); enmascarado de identificadores.

### 3.4 Ventas y Comercial

- **Ritmo:** diario captura en CRM; semanal revisión de pipeline; mensual forecast; trimestral QBR y cierre; anual cuotas [general; **la búsqueda no devolvió fuente de estos ritmos**]. Calificación: BANT temprano, MEDDICC en negocios complejos [fuente, Salesforce].
- **Documentos y sistemas:** cotización Excel/Word/PDF, RFP; Salesforce, HubSpot, Dynamics, Zoho, SAP [no verificado en cuota]. Traspasos: alta de cliente y crédito a Finanzas, contrato a Legal [general].
- **Fricción:** el vendedor dedica 40 % de su tiempo a vender y unas 2 horas semanales a carga de datos (Salesforce a 4.050 profesionales) [fuente, proveedor]; captura en el CRM y desconfianza sin estudio específico [no verificado].
- **Quick wins:** (1) cuenta + CRM → ficha de una página para la llamada; (2) notas → correo de seguimiento para aprobar; (3) transcripción → campos propuestos para el CRM con aprobación; (4) requerimientos + lista de precios → cotización en la plantilla aprobada; (5) oportunidades sin actividad → lista de riesgos con pregunta sugerida.
- **Qué tenemos:** **parcial.** `deptpacks/packs/sales.json` (8 pedidos, 4 tareas), flujos `proposal`, `new_client`, `collections`; CRM de prueba solo en pruebas (`tools/calendar_crm.go`). Sin conector de Salesforce/HubSpot; sin regla de descuento en la matriz (ya señalado el 12-09); sin PowerPoint (ya señalado).
- **Cambios:** subir la lista de precios y la cotización de la empresa como plantilla; regla de descuento/margen; conector CRM por exportación a Excel/buzón mientras no haya MCP.

### 3.5 Atención al cliente y Servicio

- **Ritmo:** tablero de colas y SLA a diario; calidad semanal; CSAT/NPS/FCR/TMO mensual [general]. **Regulación:** España, Ley 10/2025 (adaptación hasta fines de dic-2026): 95 % de llamadas en menos de 3 minutos, 15 días hábiles para reclamaciones, 5 días para cobros indebidos, prohibido atender solo con IA, auditoría anual de calidad [fuente]. México: UNE de Condusef, respuesta en 30 días hábiles (art. 50 Bis), aclaraciones de cargos no reconocidos en 45 días naturales [fuente secundaria]; plazos de PROFECO/Concilianet inconsistentes [no verificado].
- **Documentos y sistemas:** macros, artículos, notas de caso, actas de queja; Zendesk, Freshdesk, Service Cloud, ServiceNow CSM, Genesys, Five9 [no verificado en cuota].
- **Fricción:** miedo al reemplazo, tono, alucinaciones: sin fuente directa [no verificado]. Genesys y Zendesk reportan confianza alta en copilotos en LatAm (95 % de agentes según el buscador, no lo vi en el informe original) [fuente indirecta].
- **Quick wins:** (1) ticket + base de conocimiento → borrador de respuesta con cita; (2) hilo → resumen de tres líneas para nivel 2; (3) correo o chat → categoría, prioridad y cola; (4) fecha de reclamación → aviso de plazo; (5) casos cerrados → borrador de artículo.
- **Qué tenemos:** **parcial.** `deptpacks/packs/support.json`, flujo `customer_complaint`, `inboxes/email.go` (correo reenviado), `desk/`. Voz apagada por decisión. Sin conector a sistemas de tickets, sin plazos regulatorios como preajuste.
- **Cambios:** preajuste de SLA por país (España, México); «pasar a una persona» siempre visible; conector de tickets por exportación.

### 3.6 Legal y Cumplimiento

- **Ritmo:** diario contratos entrantes y consultas; semanal vencimientos; trimestral reporte de cumplimiento; anual políticas [general]. Fechas: canal de denuncias Ley 2/2023 (acuse 7 días, respuesta 3 meses) [fuente]; avisos antilavado México hasta el día 17 [no verificado en texto vigente]; NOM-151 para constancias de conservación [fuente].
- **Documentos y sistemas:** NDA/MSA/DPA en Word con control de cambios, repositorio de contratos, firma (DocuSign, Adobe Sign, Ironclad, Icertis) [no verificado en cuota].
- **Fricción:** el 78 % de los abogados internos acepta delegar la primera revisión solo bajo supervisión (LegalOn, 452 profesionales) [fuente, proveedor]; Spellbook: 40 % más de contratos con 37 % menos de tiempo por revisión [fuente, proveedor]; Wolters Kluwer: cada sugerencia debe remitir a su fuente (plantilla, contrato previo o regla) [fuente]. Privilegio y responsabilidad profesional: sin fuente [no verificado].
- **Quick wins:** (1) NDA recibido → semáforo y cambios propuestos contra el playbook; (2) contrato firmado → tabla de vigencia, renovación y penalizaciones; (3) repositorio → avisos a 90 y 30 días; (4) pregunta interna → respuesta con cita a la política; (5) operaciones del mes → lista para el aviso antilavado.
- **Qué tenemos:** **parcial-alto.** `deptpacks/packs/legal.json` (NDA, contratos, DPA, cumplimiento, plazos), flujo `contract_review`, `legalhold/`, `compliance/`, `docretention/`. No hay redline en Word ni playbook de cláusulas (ya recomendado en el 12-13).
- **Cambios:** redline con control de cambios; biblioteca de cláusulas con postura aceptable; calendario de vencimientos como tarea recurrente.

### 3.7 Operaciones, Logística y Cadena de suministro

- **Ritmo:** diario reunión de la mañana y tablero [general]; semanal reabastecimiento; mensual S&OP con revisión de demanda, oferta, reunión previa y ejecutiva [fuente]. Documentos con fecha: carta porte (complemento CFDI) versión 3.1 única válida desde el 17-jul-2024 [fuente]; DeCA electrónico obligatorio en transporte interior de mercancías por carretera en España desde el 5-oct-2026 [fuente]; eCMR distinto del DeCA; obligación eFTI en julio de 2027 [fuente, prensa].
- **Sistemas:** SAP, Oracle SCM, WMS/TMS, Excel [no verificado].
- **Fricción:** Gartner: integración tecnológica y talento son los obstáculos; solo el 23 % tiene estrategia formal de IA en cadena de suministro; calidad de datos y fragmentación frenan [fuente]. Confianza en pronósticos y dependencia de Excel: sin datos [no verificado].
- **Quick wins:** (1) entregas y pedidos en riesgo → lista de cinco puntos para la reunión de la mañana; (2) orden de embarque → borrador de carta porte o DeCA para revisión humana; (3) existencias y ventas → SKU por revisar según ABC; (4) pronóstico y plan → borrador del paquete S&OP; (5) Excel de proveedores/SKU → duplicados y campos vacíos.
- **Qué tenemos:** **parcial.** `deptpacks/packs/operations.json`, rol `operations`, `project_manager`, flujos `event_planning`, `quarterly_review`. Sin carta porte, DeCA ni S&OP.
- **Cambios:** plantilla S&OP; tarea de excepciones diarias activable; limpieza de datos maestros como pedido guiado.

### 3.8 Marketing y Comunicación (sin paquete propio)

- **Ritmo:** planeación anual octubre-diciembre, calendario editorial mensual/semanal, reportes semanales y mensuales, aprobación de marca y legal [general, sin fuente].
- **Fricción con fuente:** derechos de autor (obras solo de IA no protegibles en EE. UU.; en la UE solo personas físicas) [fuente]; AI Act art. 50: transparencia y marcado de contenido sintético; los apartados 50(1), 50(3) y 50(4) desde el 2-ago-2026 y el 50(2) hasta el 2-dic-2026 para sistemas ya en el mercado; un comentario español da otras fechas [fuente; confirmar en el DOUE]. Cuello de botella de aprobación legal [general].
- **Quick wins:** (1) plan de campañas → calendario editorial por canal; (2) pieza + manual de marca → desvíos; (3) exportación de métricas → resumen de una página; (4) menciones de la semana → resumen y tono; (5) texto generado → pieza con aviso de IA cuando aplique y registro de quién aprobó.
- **Qué tenemos:** **no.** La profesión `marketing` usa roles de ventas y analista (`roles/professions.go`, comentario «No marketing template yet»); flujos `marketing_campaign`, `event_planning`; sin paquete en `deptpacks/packs/`.
- **Cambios:** paquete de Marketing con aprobación de marca y legal como pasos explícitos; marca interna como «reglas de la casa».

### 3.9 TI y Service desk (sin profesión propia)

- **Ritmo:** incidentes por prioridad con matriz impacto × urgencia (los tiempos de SLA no los fija ITIL y varían por proveedor) [fuente]; Patch Tuesday el segundo martes, pruebas en grupo piloto y ventanas fuera de horario [fuente]; altas, cambios y bajas con flujos de ciclo de vida (Entra) y revisiones de acceso recurrentes [fuente]; CAB para cambios no estándar [general].
- **Fricción:** shadow AI entre 30 % y 71 % [fuente]; los directivos abusan más de IA en la sombra [fuente, titular].
- **Quick wins:** (1) ticket → categoría, prioridad y grupo; (2) hilo largo → resumen al escalar; (3) ticket resuelto → borrador de artículo; (4) notas del ingeniero → runbook; (5) mes → reporte de SLA.
- **Qué tenemos:** **no** como departamento (`sharedsvc/` menciona TI como servicio compartido; rol `software_engineer`, no soporte de TI); sin flujo de alta/baja de usuarios.
- **Cambios:** profesión «TI» con flujo joiner-mover-leaver (RR. HH. → TI → Finanzas) y revisión trimestral de accesos; y TI como administradora de la plataforma (ya en funciones de dirección).

### 3.10 Dirección y PMO

- **Ritmo:** comité ejecutivo semanal/mensual, QBR, planeación y presupuesto en octubre-diciembre, OKR [general, sin fuente]. PMI: madurez real de IA en gestión de proyectos ~1 %; el informe de estatus automatizado y la predicción de retrasos son los mejores puntos de entrada (CIO, opinión) [fuente].
- **Quick wins:** (1) documento largo → resumen ejecutivo; (2) transcripción → acta con acciones, responsables y fechas; (3) compromisos → lista de vencidos por responsable; (4) varios proyectos → informe de estatus consolidado con semáforo; (5) pedido de dirección → paquete para el consejo en PowerPoint (hoy no, sin PPTX).
- **Qué tenemos:** **parcial.** Profesión `direction` con roles analista y gestor de proyectos, flujo `quarterly_review`, `daily_briefing`, `rituals/`, vista «Empresa». Sin paquete de pedidos ni PowerPoint.
- **Cambios:** paquete de Dirección/PMO; PowerPoint; seguimiento de compromisos desde actas.

---

## 4. Tabla priorizada de cambios de producto

Impacto y esfuerzo: A/M/B (alto, medio, bajo). Archivos «probables», no verificados contra una propuesta técnica. P = prioridad: 1 hacer ya, 2 siguiente ola, 3 después.

| # | Cambio | Departamentos | Impacto | Esfuerzo | Archivos probables | P |
|---|---|---|---|---|---|---|
| 1 | **Formularios guiados en la biblioteca de pedidos** (campos tipados, listas, adjuntar archivo), reutilizando `xreq.Field` | Todos | A | M | `backend/internal/requestlib/requestlib.go`, `backend/internal/xreq/xreq.go`, `backend/internal/api/request_library.go`, chat del empleado en `frontend/src/components/chat/` | 1 |
| 2 | **Sugerencias en el chat por departamento, rol y momento del ciclo** («estamos a día 12: ¿preparo el precálculo del 17?») | Todos | A | B | `deptpacks/packs/*.json`, `frontend/src/components/chat/ChatThread.tsx`, `deptpacks/deptpacks.go` | 1 |
| 3 | **Tareas recurrentes activables con un clic** desde el paquete y desde el chat (hoy solo texto sugerido) | Todos | A | M | `deptpacks/deptpacks.go`, `triggers/schedule.go`, `api/` (nuevo endpoint), «Mi departamento» | 1 |
| 4 | **«Mi plantilla»: importar la hoja o documento modelo del departamento** y que todo entregable salga con ese formato (cálculo en código) | Finanzas, Compras, RR. HH., Ventas, Operaciones | A | M | `officedoc/xlsx.go`, `officedoc/docx.go`, `artifacts/templates.go`, `officetemplates/` | 1 |
| 5 | **Calendario de ciclos por país y departamento** (MX, ES; luego CO, CL, AR, PE, BR) con fuente y fecha de revisión visibles | Finanzas, RR. HH., Legal, Dirección, Operaciones | A | M | paquete nuevo `backend/internal/cycles/`, `deptpacks/packs/`, `triggers/schedule.go` | 1 |
| 6 | **Días hábiles y festivos por país** para plazos relativos («3 días hábiles antes del 17») y plazos de reclamación | Finanzas, RR. HH., Legal, Atención | M | B | paquete nuevo junto al de ciclos, `approvalsla/approvalsla.go` | 1 |
| 7 | **Perfiles de cadena de aprobación por tipo de trabajo** (cierre, OC por monto y centro de costo, contrato, descuento, oferta de empleo) | Finanzas, Compras, Legal, Ventas, RR. HH. | A | M | `deptdefaults/service.go`, `policy/governance.go`, `offices/approvers.go`, `catalog/data/workflows/*.json` | 1 |
| 8 | **Importar la matriz de autoridad desde Excel** | Dirección, Finanzas, Compras | A | M | `policy/governance.go`, `policy/config.go`, Ajustes → Aprobaciones | 2 |
| 9 | **Onboarding de la primera semana por departamento** (5 quick wins con archivo de ejemplo y resultado esperado) | Todos | A | M | `deptpacks/`, `frontend/src/app/` (onboarding), `demodata/sets.go` | 1 |
| 10 | **Datos de ejemplo y sandbox por departamento** (RR. HH., Compras, Atención, Legal, Operaciones, Ventas) con datos ficticios que cuadran | Todos salvo Finanzas | A | M | `demodata/sets.go`, `demodata/industry.go` | 1 |
| 11 | **Paquete de Marketing** (pedidos, tareas, rol propio, aprobación de marca y legal como paso explícito, aviso de IA del art. 50) | Marketing | A | M | `deptpacks/packs/marketing.json` (nuevo), `roles/professions.go`, `roles/templates/marketing.json` (nuevo), `catalog/data/workflows/marketing_campaign.json` | 1 |
| 12 | **Paquete y profesión de TI/Service desk** (triage, altas/bajas, revisión de accesos, runbooks, reporte de SLA) | TI | A | M | `deptpacks/packs/it.json` (nuevo), `roles/professions.go`, `roles/templates/it_support.json` (nuevo), flujo `joiner_mover_leaver` nuevo | 1 |
| 13 | **Paquete de Dirección/PMO** (resumen ejecutivo, actas con acciones, compromisos vencidos, estatus consolidado) | Dirección, PMO | M | B | `deptpacks/packs/direction.json` (nuevo), `roles/templates/project_manager.json` | 2 |
| 14 | **Glosario por departamento y país** (inyectado al agente, ampliable por el líder, pista al pasar el cursor) | Todos | M | M | `houserules/houserules.go`, `deptpacks/` (campo `glossary`), `frontend/src/components/concepts/` | 2 |
| 15 | **Lector de CFDI XML (4.0, nómina, complemento de pago) y Facturae a tabla** con revisión humana | Finanzas, Compras, RR. HH. | A | M | `artifacts/statement_import.go` (o nuevo `artifacts/cfdi_import.go`), `finrules/fiscal.go` | 1 |
| 16 | **Validación de NIF/CIF/NIE (y VIES) en el alta de cliente y proveedor** (España), a la par de `ValidateMX` | Finanzas, Compras, Ventas | M | B | `finrules/fiscal.go`, `application/fin_onboarding.go`, `api/fincontrols.go` | 2 |
| 17 | **Perfiles de sistema por categoría** (contabilidad: CONTPAQi, Aspel, Sage; RR. HH.: Workday, SuccessFactors; CRM; tickets; firma) y ruta «sin conector»: exportar a Excel y reenviar | Todos | A | A | `erpprofiles/profiles.go`, `connections/mcp_source.go`, `inboxes/email.go` | 2 |
| 18 | **Buzón de correo por departamento con clasificación** (facturas, CV, reclamaciones, NDA) | Finanzas, RR. HH., Atención, Legal | A | M | `inboxes/email.go`, `inboxes/email_parse.go`, `triggers/service.go` | 2 |
| 19 | **Kit de representación de trabajadores**: informe del art. 64.4.d (qué agentes preparan o toman decisiones sobre personas, reglas y datos) y checklist de consulta previa | RR. HH., Dirección, Legal | A | M | `compliance/`, `rollout/gate.go`, `audit/bundle.go`, ficha de agente en `intake/intake.go` | 1 |
| 20 | **Categoría «decisión sobre personas»** con decisión humana motivada y cola de revisión (ya en construcción) | RR. HH. | A | M | `intake/intake.go`, `policy/`, `application/approvals.go` | 1 |
| 21 | **Preajuste de plazos de Atención** (Ley 10/2025, UNE de Condusef) y «pasar a una persona» siempre visible | Atención | A | B | `deptpacks/packs/support.json`, `approvalsla/approvalsla.go`, `desk/service.go` | 1 |
| 22 | **Rol de campeón** con tablero (uso, propuestas, retiro de pedidos sin uso en 90 días) y kit de comunicación del líder | Todos | M | M | `requestlib/requestlib.go`, `membership/`, `academy/`, «Mi departamento» | 2 |
| 23 | **Criterios de éxito por departamento precargados** en pilotos y en «Mi departamento» (días de cierre, DSO, ciclo de OC, cobertura de vacante, primera respuesta, deflexión…) | Todos | A | M | `pilots/data.go`, `pilots/types.go`, `outcomes/`, frontend «Mi departamento» | 1 |
| 24 | **Semana 1 en modo sugerencia** (todo sale como borrador; nada sale fuera) con aviso «qué no toqué» | Todos | M | B | `trust/`, `application/rehearsal.go`, `rollout/gate.go` | 2 |
| 25 | **Solicitudes entre departamentos precargadas** (alta de cliente: Ventas → Finanzas → Legal; alta de proveedor: Compras → Finanzas; alta de empleado: RR. HH. → TI → Finanzas; contrato: cualquiera → Legal) | Todos | A | M | `xreq/xreq.go`, `sharedsvc/sharedsvc.go`, `catalog/data/workflows/new_client.json`, `employee_onboarding.json` | 1 |
| 26 | **Entregable con fuentes visibles** (archivo, hoja, celda, página) y «revisado por» en cada entregable financiero y legal | Finanzas, Legal, RR. HH. | A | M | `evidence/`, `drive/chunksearch.go`, `artifacts/service.go` (ya listado el 12-13) | 1 |
| 27 | **Redline con control de cambios y playbook de cláusulas** | Legal, Compras, Ventas | A | M | `officedoc/edit_docx.go`, nueva biblioteca de cláusulas (ya listado el 12-13) | 2 |
| 28 | **Crear y editar PowerPoint con la plantilla de la empresa** | Dirección, Ventas, Marketing, PMO | A | M | `officedoc/edit.go:123`, `artifacts/export.go` (ya listado el 12-13) | 2 |
| 29 | **Presencia en Outlook y Teams** (reenviar un correo al agente, aprobar desde el mensaje) | Todos | A | A | `notify/messages.go`, `inboxes/email.go`, `slackapp/` (ya listado el 12-13) | 2 |
| 30 | **Objeto «conciliación» y checklist de cierre con estados y excepciones** | Finanzas, Compras | A | M | `artifacts/types.go`, `catalog/data/workflows/month_close.json` (ya listado el 12-13) | 2 |
| 31 | **«Guardar esto como pedido»** desde una conversación que salió bien (el empleado lo propone a su líder) | Todos | M | B | `requestlib/requestlib.go`, chat del empleado | 2 |
| 32 | **Plantillas de S&OP, carta porte/DeCA y limpieza de datos maestros** como pedidos guiados | Operaciones | M | M | `deptpacks/packs/operations.json`, `catalog/data/workflows/` | 3 |
| 33 | **Flujo de canal de denuncias y avisos periódicos** (Ley 2/2023, LFPIORPI) con plazos | Legal | M | M | `catalog/data/workflows/` (nuevo), `compliance/` | 3 |

---

## 5. Lo que no pude verificar

- Ritmos de Compras, Ventas, Atención, Legal, Operaciones, Marketing y Dirección: **casi todos son conocimiento de oficio sin fuente**; las fichas lo marcan.
- Fecha vigente de Verifactu (2027 frente a octubre de 2028), plazo del complemento de pago (día 5 o día 10), plazo del modelo 303 para quienes están en el SII (10 o 30 días), fecha de BOE de la Orden HAC/1028/2026 (2 o 5 de octubre).
- Fechas exactas del art. 50 del AI Act y publicación del Ómnibus en el DOUE (fuentes contradictorias: un despacho da 2-dic-2027 para el anexo III y otro lo ata a la publicación; el Reglamento (UE) 2026/1744 lo cita un solo agente de investigación).
- Plazos de PROFECO/Concilianet, art. 50 Bis de la Ley de Protección y Defensa al Usuario de Servicios Financieros, umbrales en pesos de la LFPIORPI, si la constancia NOM-151 es requisito de validez.
- Sindicatos y contratos colectivos de trabajo sobre IA en México y España; leyes por país en LatAm (CO, CL, AR, PE, BR); RGPD y eIDAS en detalle.
- Qué miden los corporativos por departamento (no hay fuente; las métricas propuestas son de oficio).
- Casos reales de despliegue en Iberdrola, Mapfre y Walmart de México; la mayoría de los casos hallados (BBVA, Santander, Bimbo, Cemex) son comunicación de OpenAI o Microsoft.
- El estado exacto de lo que «tenemos»: revisé el código por nombres de paquete y de archivo, no probé los flujos; la columna «archivos probables» de la tabla no viene de un diseño técnico.

## 6. Fuentes

Adopción y cambio
- MIT NANDA, resumen de prensa: https://www.computing.co.uk/news/2025/ai/mit-report-95pc-corporate-generative-ai-pilots-fail y https://www.theregister.com/2025/08/18/generative_ai_zero_return_95_percent
- McKinsey, estado de la IA: https://www.mckinsey.com/mgi/our-research/the-state-of-ai-2025 y https://www.mckinsey.com/en/our-insights/the-state-of-ai
- BCG: https://www.bcg.com/publications/2025/ai-at-work-momentum-builds-but-gaps-remain y https://www.bcg.com/press/3june2026-ai-reshaping-jobs-faster-than-companies-reshaping-work
- Gartner (proyectos agénticos): https://www.gartner.com/en/newsroom/press-releases/2025-06-25-gartner-predicts-over-40-percent-of-agentic-ai-projects-will-be-canceled-by-end-of-2027
- Deloitte 2026: https://www.deloitte.com/global/en/what-we-do/capabilities/ai/research/state-of-ai-in-enterprise.html
- Microsoft Work Trend Index 2026: https://microsoft.com/en-us/worklab/work-trend-index/agents-human-agency-and-the-opportunity-for-every-organization
- Campeones y despliegue (Microsoft): https://learn.microsoft.com/hu-hu/training/modules/phase-two-onboard/3-build-your-champions-early-adopters-programs y https://microsoft.com/insidetrack/blog/driving-copilot-for-microsoft-365-adoption-with-our-copilot-champs-community
- BBVA: https://openai.com/es-ES/index/bbva-collaboration-expansion/ y https://www.bbva.com/es/innovacion/bbva-amplia-el-acuerdo-con-openai-a-11-000-licencias-de-chatgpt-para-sus-empleados/
- Santander: https://www.santander.com/es/stories/santander-acelera-su-estrategia-data-ai-first-tras-firmar-un-acuerdo-con-openai
- Grupo Bimbo: https://news.microsoft.com/es-es/2024/01/15/creando-soluciones-internas-a-nivel-global-grupo-bimbo-adopta-ia-para-empoderar-a-su-fuerza-laboral/
- Cemex: https://news.microsoft.com/source/latam/features/ia/cemex-luca-bot-ai-agent/
- Telefónica: https://www.telefonica.com/es/sala-comunicacion/blog/el-plan-de-cultura-de-ia-responsable-de-telefonica/
- Shadow AI: https://www.deloitte.com/uk/en/issues/generative-ai/genai-workforce-survey-shadow-ai.html y https://expansion.mx/tecnologia/2026/06/22/solo-20-organizaciones-sabe-herramientas-ia-utiliza

Representación de trabajadores y regulación
- Art. 64.4.d ET (BOE 2021): https://boe.gob.es/boe/dias/2021/09/29/pdfs/BOE-A-2021-15767.pdf
- Cuatrecasas, información algorítmica ante los tribunales: https://www.cuatrecasas.com/es/spain/laboral/art/obligacion-informacion-algoritmica-llega-tribunales
- V AENC (BOE 2023): https://boe.es/boe/dias/2023/05/31/pdfs/BOE-A-2023-12870.pdf
- AI Act, Ómnibus: https://www.cuatrecasas.com/es/spain/propiedad-intelectual/art/consejo-ue-aprueba-omnibus-digital-ia y https://www.gibsondunn.com/eu-ai-act-omnibus-agreement-postponed-high-risk-deadlines-and-other-key-changes/ y https://www.europarl.europa.eu/news/en/press-room/20260611IPR45207/ai-act-ep-approves-simplification-measures-and-nudifier-app-ban
- AI Act art. 50: https://digital-strategy.ec.europa.eu/en/policies/code-practice-ai-generated-content y https://www.ropesgray.com/en/insights/viewpoints/2026/08/102nfqm/you-talkin-to-me-operationalising-the-eu-ai-acts-transparency-obligations
- AEPD, intervención humana: https://www.aepd.es/prensa-y-comunicacion/blog/evaluacion-de-la-intervencion-humana-en-las-decisiones-automatizadas
- Canal de denuncias: https://www.aepd.es/documento/procedimiento-gestion-de-informaciones.pdf
- Ley 10/2025: https://www.lamoncloa.gob.es/serviciosdeprensa/notasprensa/derechos-sociales-consumo-agenda-2030/Paginas/2025/ley-servicios-atencion-al-cliente.aspx y https://www.comunidad.madrid/consumo/entra-vigor-nueva-ley-atencion-cliente y https://boe.es/buscar/pdf/2025/BOE-A-2025-26698-consolidado.pdf
- México, LFPDPPP: https://www.ey.com/es_mx/technical/tax/boletines-fiscales/nueva-ley-federal-proteccion-datos-personal-posesion-particulares y https://www.garrigues.com/es_ES/noticia/mexico-nueva-ley-federal-proteccion-datos-personales-posesion-particulares-introduce
- NOM-035: https://dof.gob.mx/nota_detalle.php%3Fcodigo%3D5541828%26fecha%3D23/10/2018 y https://www.gob.mx/cms/uploads/attachment/file/807419/NOM035_guia.pdf
- LFPIORPI: https://kpmg.com/mx/es/home/tendencias/2025/07/flash-decreto-que-reforma-y-adiciona-disposiciones-a-la-lfpiorpi.html
- Iniciativas de IA y LFT: https://www.xataka.com.mx/empresas-y-economia/morena-quiere-que-despedir-a-trabajador-para-reemplazarlo-ia-salga-caro-propone-cinco-meses-salario y https://www.garrigues.com/es_ES/noticia/mexico-eleva-estandar-proteccion-frente-ia-sector-artistico-endurece-obligaciones
- NOM-151: https://platiica.economia.gob.mx/normalizacion/nom-151-scfi-2016/

Finanzas, cierre y calendarios
- Calendario fiscal México 2026: https://siemprealdia.co/mexico/wp-content/uploads/sites/4/2026/01/Calendario-fiscal-2026-Mexico.pdf y https://www.mercadopago.com.mx/blog/cuando-se-presenta-la-diot
- Cierre mensual (blogs): https://www.satfacil.com.mx/blog/cierre-mensual-contable-guia-completa y https://praxiumconsultores.com/blog/calendario-mensual-de-una-pyme-que-se-presenta-cada-mes
- Complemento de pago: https://siemprealdia.co/mexico/fiscal/complemento-de-pago-cfdi/ y https://www.sat.gob.mx/minisitio/Factura/documentos/Guia_llenadoCFDI_DPA.pdf
- CFDI de nómina: https://siemprealdia.co/mexico/fiscal/cfdi-de-nomina/
- Plazos España: https://sede.agenciatributaria.gob.es/Sede/ayuda/calendario-contribuyente/calendario-contribuyente-2026/plazos-presentacion-autoliquidaciones-domiciliacion-bancaria.html y https://sede.agenciatributaria.gob.es/Sede/iva/sistemas-informaticos-facturacion-verifactu/preguntas-frecuentes/sistemas-verifactu.html y https://sede.agenciatributaria.gob.es/static_files/Sede/Procedimiento_ayuda/G417/FicherosSuministros/V_1_1/FaqGral/FAQs_SII_23_04_2026.pdf
- Factura electrónica B2B y Verifactu: https://cms.law/en/esp/publication/factura-electronica-b2b-arranca-la-cuenta-atras-y-veri-factu-se-aplaza-a-2028
- Benchmarks de cierre: https://research.isg-one.com/research-perspective/office_of_finance/best_practices_for_a_more_effective_close y https://sapinsider.org/research-reports/financial-close-transformation-2023-benchmark-report-2/ y https://www.cfo.com/news/metric-of-the-month-cycle-time-for-monthly-close/659297/
- Finanzas y adopción: https://blog.workday.com/es-mx/how-finance-leaders-become-value-creators.html y https://kpmg.com/ni/es/tendencias/2026/05/kpmg-global-ai-in-finance-report.html y https://payhawk.com/es/ebooks/informe-cfo-preparacion-por-que-los-lideres-en-ia-siguen-bloqueados-en-finanzas
- Conciliación Banorte-CONTPAQi: https://www.banorte.com/Pyme/Socios-comerciales/Contpaqi.html

RR. HH.
- Vacaciones 2023: https://www.ey.com/es_mx/insights/law/reforma-vacaciones-dignas-entrada-en-vigor
- IMSS avisos: https://www.imss.gob.mx/tramites/imss02009
- Cotización RED: https://www.seg-social.es/descarga/es/196167
- Registro horario: https://www.wolterskluwer.com/es-es/expert-insights/puntos-clave-del-registro-horario

Compras
- Coupa: https://www.coupa.com/blog/procure-to-pay-automation/ y https://www.coupa.com/newsroom/72-of-procurement-leaders-would-let-ai-agents-handle-transactions-yet-fewer-than-1-do/ y https://www.coupa.com/sap-ariba-hub/

Ventas, Atención, Legal, Operaciones
- Salesforce, estado de ventas: https://www.salesforce.com/news/stories/state-of-sales-report-announcement-2026/ y https://www.salesforce.com/blog/sales/bant-vs-meddic/
- Genesys, CX en LatAm: https://www.genesys.com/es-mx/blog/post/2026-state-of-customer-experience-report-latin-americas-accelerated-path-to-agentic-cx
- Condusef y UNE: https://www.citigroup.com/rcs/citigpa/storage/public/Mexico/UNE_banco_2025.pdf
- Legal con IA: https://www.wolterskluwer.com/es-es/expert-insights/ai-assisted-contract-drafting
- Carta porte 3.1: https://sovos.com/es/cambios-regulatorios/iva/mexico-el-sat-publico-la-version-3-1-de-la-carta-porte/
- DeCA: https://www.fenadismer.es/wp-content/uploads/Pildora-formativa.-todo-sobre-el-Documento-Electronico-de-Control.pdf
- eFTI y eCMR: https://trans.info/es/ecmr-en-2026-transportistas-deben-actuar-antes-de-que-termine-la-era-del-papel-434870
- S&OP: https://thelogisticsworld.com/logistica-y-distribucion/guia-para-evaluar-y-mejorar-tus-procesos-de-sop-parte-1
- Gartner cadena de suministro: https://www.gartner.com/en/newsroom/press-releases/2026-04-29-gartner-survey-finds-technology-integration-and-talent-perceived-as-key-roadblocks-to-scaling-ai-in-supply-chain y https://www.gartner.com/en/newsroom/2025-06-11-gartner-survey-shows-just-23-percent-of-supply-chain-organizations-have-a-formal-ai-strategy

Marketing, TI, PMO
- Derechos de autor y marketing: https://www.ui1.es/blog-ui1/ia-generativa-y-derechos-de-autor-un-analisis-para-el-profesional-del-marketing
- ITIL prioridad: https://blog.invgate.com/itil-priority-matrix
- Entra ID Governance: https://learn.microsoft.com/entra/id-governance/identity-governance-overview
- Patch Tuesday: https://www.splashtop.com/es/blog/patch-tuesday
- PMI y CIO: https://www.pmi.org/about/press-media/press-releases/genai-adoption-research y https://www.cio.com/article/4100116/from-oversight-to-intelligence-ais-impact-on-project-management-and-business-transformation.html
