# Ventas y Comercial · Atención al cliente y Servicio — cómo trabajan hoy y qué cambiar para fricción cero (2026-12-13)

Alcance: dos departamentos de un corporativo grande (con subdepartamentos: p. ej. Ventas › Cuentas clave › Gobierno;
Servicio › Call center › Posventa). Investigación hecha el 2026-12-13, México y LatAm primero. Contrastada con el código
de `main`. No se cambió código. Ver también `2026-12-09-comparativa-lideres-y-logica-por-departamento.md` (ya cubre la
matriz de descuentos y el alta de cliente) y `docs/competitive-review-2026-12-no-tecnicos.md`.

**Marcas de evidencia.** **[V]** leído en una fuente oficial o de primera mano. **[T]** de un proveedor, consultora o
medio (cifra de vendedor: tomarla como orientación). **[NV]** conocimiento general mío o dato que no pude confirmar:
verificar con un cliente piloto o con Legal antes de usarlo. Las búsquedas devolvieron resúmenes; cuando una cifra o un
plazo legal no apareció en el texto oficial, está en la sección «Lo que no pude verificar».

---

## 0. Resumen (lo que importa)

1. **El cliente no quiere «un agente nuevo»: quiere que su cotización salga con su formato, su lista de precios y su
   aprobador de siempre.** Hoy el agente de ventas redacta propuestas desde cero (`quote-builder`, `plantilla-propuesta.md`
   en markdown). El formato real de un corporativo es un `.xlsx` o `.docx` con logotipo, folio, IVA, vigencia y términos
   legales. Es la mayor fricción de ventas y la tenemos a medias (edición de docx/xlsx en su sitio; sin PowerPoint; sin
   «plantilla con campos»).
2. **El CRM manda y no lo vamos a reemplazar.** El vendedor ya pierde horas en captura (Salesforce: 40 % del tiempo vendiendo
   **[V]**). Si el agente pide «además, captura aquí», fracasa. Lo que se acepta: el agente **propone** cambios al CRM y la
   persona dueña del registro los aprueba en un clic. Hoy: el CRM simulado solo sirve a pruebas
   (`backend/internal/tools/calendar_crm.go`), lectura vía API propia (`connections/customapi`, solo GET) y nada de escritura.
3. **En servicio, el objeto central es el caso (ticket) con reloj de SLA.** Nosotros tenemos «ventanilla» interna
   (`desk/`, empleado → departamento) y canales de entrada (`channels/`: api, correo, widget), pero **no existe el caso del
   cliente** con estado, prioridad, dueño, canal y temporizadores. Sin eso no hay SLA, ni NPS por caso, ni reaperturas.
4. **Dos obligaciones externas que un corporativo mexicano no negocia:** queja ante PROFECO (Concilianet: audiencia,
   informe del proveedor) y licitaciones públicas en Compras MX (que sustituyó a CompraNet). No tenemos nada de ninguna.
5. **Confianza.** Gartner (ago. 2026): 87 % de los clientes dicen que, si la empresa usa IA generativa, debe haber acceso a
   un humano **[V]**; solo 27 % volvería a probar un chatbot tras una mala experiencia **[V]**. El caso Air Canada (2024)
   fijó que la empresa responde por lo que dice su chatbot **[V]**. Por eso «nunca enviar sin aprobar» y «hablar con una
   persona» son funciones del producto, no avisos.

---

## 1. Qué tenemos hoy (inventario verificado en el código)

| Pieza | Estado | Dónde | Comentario para ventas/servicio |
|---|---|---|---|
| Rol «Gerente de Ventas» (herramientas fs, crm, email, proposal_builder; autonomía por reglas) | Sí | `backend/internal/roles/templates/sales.json` | `crm` y `proposal_builder` son herramientas simuladas en producción. Conexión recomendada: API propia, lectura |
| Rol «Atención al cliente» (clasifica, propone respuesta, resume para escalar; nunca promete reembolsos; aprobación por cada envío) | Sí | `roles/templates/support.json` | Archivos de arranque: `casos-del-dia.csv`, `criterios-de-prioridad.md` |
| Paquetes de pedidos listos (8 de ventas, 7 de servicio) | Sí | `deptpacks/packs/sales.json`, `support.json` | Cotización con lista de precios, calificar contactos, oportunidades en riesgo, ganadas/perdidas; clasificar correos, queja, reembolso, artículos, encuestas |
| Flujos: propuesta (7 pasos, aprobación de precio por persona distinta de quien pidió), nuevo cliente (sanciones, fiscal, crédito, contrato), cobranza, queja de cliente (6 pasos) | Sí | `catalog/data/workflows/{proposal,new_client,collections,customer_complaint}.json` | Son pasos que el modelo redacta; no leen CRM ni ERP |
| Matriz de descuento y margen en autoridad (tramos 10/20/30 % → líder/responsable del presupuesto/dirección; margen mínimo 10 %; margen negativo a dirección; reaprobar si cambia el precio) | Sí | `policy/pricing.go`, `policy/pricing_facts.go`, `docs/auditoria-negocio/aprobaciones-y-control.md:218` | Lee % de campos y de texto libre. Solo mira descuento y margen, no plazo, región, tipo de cliente ni producto |
| Plazos de aprobación en horas hábiles con subida de nivel y recordatorios | Sí | `approvalsla/`, `application/sla.go` | Sirve a aprobaciones internas, no a plazos al cliente |
| Habilidades (skills) en español | Sí | `skills/builtin/es/`: `quote-builder`, `b2b-proposal`, `lead-qualification`, `follow-up-sequence`, `objection-handling`, `account-plan`, `churn-risk-review`, `win-loss-analysis`, `support-reply`, `complaint-handling`, `refund-request-review`, `escalation-summary`, `faq-builder`, `knowledge-base-article`, `customer-satisfaction-survey`, `nps-feedback-analysis`, `pricing-margin-analysis`, `rfq-request` | Texto de método, no integración. No hay skill de pronóstico, renovaciones, comisiones ni licitaciones |
| Edición en su sitio de Word y Excel (reemplazar texto, encabezados, párrafos; celdas, filas) | Parcial | `officedoc/edit.go:11-17`, `edit_docx.go`, `edit_xlsx.go` | Se puede llenar un docx/xlsx existente. **Sin `.pptx`** (`edit.go` lo rechaza; ver `competitive-review-2026-12-no-tecnicos.md` fila 4) |
| Importar clientes por CSV con detección de duplicados (correo, RFC/ID fiscal, nombre) | Sí | `customers/import.go` | Es lista de clientes, no pipeline ni oportunidades |
| Ventanilla de departamento: responde solo desde documentos publicados, cita, escala a persona | Sí | `desk/desk.go` | Es **interna** (empleado pregunta). Es el molde correcto para la base de conocimiento de servicio |
| Canales de entrada por departamento (api, correo, widget) con responsable patrocinador | Sí | `channels/channels.go` | Sin WhatsApp (solo aparece como palabra de clasificación en `finrules/collections.go:25`) |
| Buzones de datos (correo reenviado, CSV/JSON/archivos, token de un solo destino, contenido «no confiable») | Sí | `inboxes/` (`email.go`, `trigger.go`) | Útil para recibir exportaciones del CRM o el reporte de tickets |
| Disparadores por eventos firmados (webhook, ERP) | Sí | `triggers/` | Base para «cambió la etapa de la oportunidad» |
| Conexiones reales: Gmail, calendario Google/Microsoft, Drive, SharePoint/OneDrive con permisos por persona, API propia (solo lectura), base de datos, MCP propio | Sí | `connections/`, `extdocs/` | **Sin** Salesforce, HubSpot, Dynamics, Zoho, Pipedrive, Zendesk, Freshdesk, ServiceNow, Genesys ni WhatsApp |
| Perfiles de ERP por MCP con acciones críticas y funciones incompatibles | Sí (ERP) | `erpprofiles/profiles.go` | **No hay perfil de CRM** equivalente |
| «Cómo trabajamos»: tono, idioma, firma, datos que no se comparten, a quién escalar, glosario; capa de empresa + capa de departamento; versiones | Sí | `houserules/houserules.go` (máx. 4 000 caracteres por capa) | Una sola voz por oficina; sin ejemplos ni voz por canal |
| Plantilla de departamento exportable (nombres, instrucciones, tono, habilidades, plantillas de trabajo, horarios, metas) | Sí | `officetemplates/` | Es plantilla de **oficina**, no plantilla de **documento del cliente** |
| Medición de resultado (ciclo, sin intervención, excepciones, retrabajo) contra línea base del líder | Sí | `outcomes/outcomes.go` | Mide trabajo del agente, no métricas del negocio (SLA cumplido, CSAT, conversión) |
| Prueba de empleado y modo sombra | Sí | `employeetest/` | Útil para adopción (ver §6) |
| Portal de cliente (solo lectura, un proyecto, marca de la firma) | Sí | `portal/portal.go` | Diseñado para servicios profesionales; no es portal de casos |
| Voz (llamadas) | Apagada por decisión | decisión 2026-11-24 | Atención por teléfono queda fuera; sí se puede apoyar al call center sin voz (§3.8) |

---

## 2. VENTAS Y COMERCIAL

### 2.1 Prospección y calificación

- **Ritmo.** Diario: bloques de llamadas y correos; semanal: reunión de pipeline con el gerente; mensual: cuota de
  reuniones agendadas. Reparto típico SDR/BDR → ejecutivo de cuenta (AE). **[NV]**
- **Documentos.** Lista de cuentas objetivo (Excel/CSV: razón social, RFC, giro, tamaño, ciudad, contacto, cargo, correo,
  teléfono, fuente, estatus), guion de llamada, secuencia de correos, criterios de calificación (BANT/MEDDICC; los pone la
  empresa).
- **Sistemas.** CRM (Salesforce, HubSpot, Dynamics 365, Zoho, Pipedrive), enriquecimiento (Apollo, ZoomInfo, Lusha), correo
  y calendario, LinkedIn.
- **Aprobaciones.** Poca: el correo en frío no pide aprobación, pero en un corporativo regulado lo revisa Legal/Marca.
  Atención a la ley de datos: la nueva LFPDPPP (DOF 2025-03-20; supervisa la Secretaría Anticorrupción y Buen Gobierno)
  **[T]** exige aviso de privacidad y base legal para tratar contactos.
- **Fricciones.** Duplicados y datos viejos; el agente que «inventa» cargos o correos; envío masivo con la voz equivocada.
  En Salesforce, 55 % ya usa IA para prospección y 54 % de los vendedores ha usado agentes **[V]**: la adopción no es el
  problema; lo es la calidad del dato.
- **Quick win semana 1.** *Entrada:* CSV de 200 contactos del trimestre + criterios de calificación de la empresa. *Salida:*
  tabla ordenada con motivo y siguiente paso, duplicados marcados, borradores de correo (ninguno enviado). *Existe:* el pedido
  «Calificar los contactos nuevos» (`deptpacks/packs/sales.json`) y `lead-qualification`. *Falta:* leer el CRM para no
  calificar de nuevo lo ya calificado.

### 2.2 CRM e higiene de datos

- **Ritmo.** Cada viernes (o antes de la revisión de pipeline): actualizar fechas de cierre, etapa y siguiente paso. Fin de
  mes y de trimestre: limpieza masiva «de último minuto».
- **Campos típicos de una oportunidad.** Cuenta, nombre, monto, moneda, etapa, probabilidad, fecha de cierre, categoría de
  pronóstico (commit/best case/pipeline), siguiente paso y su fecha, motivo de pérdida, competidor, fuente, productos,
  decisor, contacto técnico.
- **Cifras.** Reps venden 40 % del tiempo; los Gen Z pierden unas 2 h a la semana en captura manual; 74 % de los
  profesionales prioriza limpieza de datos y 79 % de los de alto desempeño frente a 54 % de los rezagados; 51 % de los
  líderes con IA dice que sistemas desconectados frenan sus iniciativas (encuesta a 4 050 personas, 22 países, ago.–sep. 2025)
  **[V]**.
- **Cómo lo resuelven los demás.** HubSpot: los agentes personalizados **solo leen por defecto** y hay que activar la
  escritura; una nota de Rework afirma que el administrador puede exigir revisión antes de que el agente escriba un registro
  **[T, no confirmado en documentación oficial]**. Recomendación de profesionales: escalonar por reversibilidad (bajo riesgo
  se aplica solo, medio lo revisa el vendedor, alto el administrador) y sellar cada escritura con origen y hora **[T]**.
- **Fricciones.** Doble captura (agente + CRM); el agente escribe «lo que cree» en un campo; sobreescribe lo que puso el
  vendedor; nadie sabe qué cambió.
- **Quick win semana 1.** *Entrada:* exportación semanal del CRM (CSV a un buzón de datos) + definición de «oportunidad
  sana» de la empresa. *Salida:* hoja «cambios propuestos» (oportunidad, campo, valor actual, valor propuesto, evidencia,
  dueño) que cada vendedor acepta o rechaza; nada se escribe sin su visto bueno. *Existe:* `inboxes/` para recibir el CSV,
  `triggers/`, `opportunities en riesgo` (pack). *Falta:* escribir de vuelta al CRM y el formato de «cambios propuestos»
  aprobables por lote.

### 2.3 Cotizaciones y propuestas

- **Ritmo.** Bajo demanda; pico en cierre de mes/trimestre; plazo esperado del cliente de 24–72 h para cotización estándar y
  semanas para propuesta compleja **[NV]**.
- **Campos típicos de una cotización en México (Excel/Word/PDF).** Folio, fecha, vigencia (15, 30 o hasta 120 días según el
  formato), datos del emisor (razón social, RFC, domicilio), datos del cliente (razón social, RFC, contacto), descripción,
  clave interna/SKU, cantidad, unidad, precio unitario, descuento, importe, subtotal, **IVA 16 % desglosado**, total, moneda
  y tipo de cambio, condiciones de pago (p. ej. 50 % anticipo y resto contra entrega), tiempo de entrega (p. ej. 10 días
  hábiles tras el anticipo), garantía, penalizaciones por demora, forma y método de pago (para que coincida con el CFDI
  posterior), exclusiones, firma/aceptación **[V: Facturama, Yo-facturo, formatos de la UNAM]**.
- **Propuesta (B2B grande).** Resumen ejecutivo, entendimiento del problema, alcance y exclusiones, solución, entregables,
  calendario, equipo, precio y modelo de cobro, supuestos, términos legales, referencias, anexos técnicos y de
  cumplimiento. La mayoría parte de **una propuesta anterior ganada**, no de una hoja en blanco **[NV]**.
- **Sistemas.** CPQ (Salesforce CPQ, SAP CPQ/SD, DealHub, PandaDoc), Excel con macros, PowerPoint para propuestas
  comerciales, ERP para precios y existencias (SAP, Oracle, CONTPAQi, Aspel).
- **Aprobaciones.** Precio, descuento, margen y términos no estándar (§2.4); cotizaciones de monto alto, a gobierno o en
  moneda extranjera pasan por Finanzas y Legal.
- **Handoffs.** Legal (términos), Finanzas (crédito, condiciones de pago, facturación), Operaciones/Entrega (capacidad y
  plazo). Es lo que modela `proposal.json`.
- **Fricciones.** (a) Formato propio de la empresa que el agente no respeta. (b) Precios desactualizados: el agente
  «recuerda» una lista vieja. (c) Texto legal reescrito por el modelo. (d) Descuento prometido en el correo antes de la
  aprobación. (e) Rehacer el trabajo en PowerPoint.
- **Cómo se quita.** Llenar su plantilla, no reemplazarla; precio **solo** de la lista vigente importada, con vigencia y
  versión; cláusulas legales tomadas de una biblioteca aprobada («no inventar»); aprobación antes de redactar (ya está en
  `proposal.json`: paso `deal_approval`).
- **Quick win semana 1.** *Entrada:* la cotización real de la última venta ganada (`.xlsx` o `.docx`), la lista de precios
  vigente (`.xlsx`) y la solicitud del cliente (correo). *Salida:* la **misma plantilla** llena, con partidas, IVA y vigencia,
  una hoja de «supuestos y dudas» y la marca de qué descuento necesita aprobar y a quién. *Existe:* edición de
  docx/xlsx y `quote-builder`. *Falta:* marcar campos de la plantilla, importar lista de precios con vigencia y piso.

### 2.4 Deal desk, descuentos y márgenes

- **Ritmo.** Cola diaria; picos el último mes del trimestre; objetivo de respuesta de horas, no de días.
- **Matriz típica (ilustrativa, no norma).** 0–15 % gerente; 16–25 % deal desk (SLA de 4 h); 26–35 % VP de Ventas + Finanzas
  (SLA de 24 h) **[T: Umbrex]**; otra escalera 15 % gerente / 25 % VP / 40 % CFO **[T]**; ejemplo de Perficient: sobre 15 %
  va al gerente de ventas **[T]**. Las reglas combinan descuento, tamaño de la operación, plazo del contrato, región y
  margen mínimo **[T]**. Recomendación: revisión mensual del deal desk y consejo trimestral de precios que refresque pisos y
  umbrales **[T]**.
- **Nuestros tramos por defecto (10/20/30 %, margen mínimo 10 %) son más estrictos que esos ejemplos.** Están bien como
  punto de partida, pero cada corporativo traerá los suyos: la clave es que los pueda cargar sin pedirnos nada.
- **Documentos.** Hoja de solicitud de descuento (cliente, oportunidad, precio de lista, descuento solicitado, margen,
  competidor, justificación, aprobador), política de precios, lista con precio piso, matriz de autoridad (RR. HH./Finanzas).
- **Sistemas.** Salesforce CPQ/Advanced Approvals, DealHub, correos de aprobación, Excel.
- **Fricciones.** Aprobar por correo y que el cliente ya tenga el número; descuentos acumulados (volumen + pago anticipado
  + meses gratis) que juntos pasan el umbral; el que pide es amigo de quien aprueba (segregación: ya cubierta por
  `policy/sod.go`).
- **Tenemos.** Descuento y margen en la matriz + reaprobación por huella (`policy/pricing.go`). El paso `pricing` de
  `proposal.json` ya pide «sumar todos los descuentos, meses gratis y condiciones especiales».
- **Falta.** Dimensiones adicionales (monto, plazo, región, línea de producto, tipo de cliente), precio piso por producto,
  y que la solicitud de aprobación cargue el paquete completo (lista vs. oferta, margen, competidor, justificación) en una
  sola tarjeta.

### 2.5 Pronóstico (forecast)

- **Ritmo.** Revisión de pipeline semanal con el gerente (selecciona por riesgo: mayor monto, cierre en el periodo,
  commit/best case, sin siguiente paso); llamada de pronóstico con dirección cada semana o dos; **último mes del trimestre:
  revisión de commit semanal**, con «pull-forwards» para cubrir deslizamientos **[T: Rework, Clari]**. Definir una vez qué es
  pipeline/commit/upside/best case y que RevOps lo haga cumplir **[T: Clari]**. Pesos de ejemplo: ~90 % commit, ~70 %
  forecast **[T: Balderton, varían por empresa]**.
- **Documentos.** Hoja de pronóstico por vendedor y por región (compromiso, best case, cierre por semana, cambios vs. la
  semana pasada), informe de cobertura de pipeline (pipeline/cuota), lista de «deals en riesgo».
- **Sistemas.** Clari, Gong, Salesforce Forecasting, Excel.
- **Fricciones.** Cada vendedor lo mide distinto; el pronóstico nace de la intuición, no de la evidencia; la reunión descubre
  datos viejos en vivo (señal de que la cadencia llega tarde **[T]**).
- **Quick win semana 1.** *Entrada:* export del pipeline (CSV) el lunes y el pronóstico de la semana pasada. *Salida:* hoja
  «qué cambió», lista de 10 oportunidades a inspeccionar con la razón (sin siguiente paso, fecha vencida, salto de monto) y
  una pregunta por oportunidad. *Existe:* pack «Oportunidades en riesgo». *Falta:* skill de pronóstico con categorías de la
  empresa, comparación semana contra semana y salida en su Excel.

### 2.6 Cuentas clave (KAM) y planes de cuenta

- **Ritmo.** Revisión trimestral de negocio (QBR) con el cliente; plan de cuenta anual; revisión interna mensual de cuentas
  estratégicas.
- **Documentos.** Plan de cuenta (organigrama de decisores, mapa de poder, historia de compras, espacio libre («whitespace»),
  riesgos, plan de acción), presentación de QBR (PowerPoint), lista de contratos y vencimientos.
- **Sistemas.** CRM + ERP (facturación y cobranza de esa cuenta) + tickets (servicio) + correo.
- **Handoffs.** Servicio (casos abiertos de la cuenta), Finanzas (saldo vencido, crédito), Legal (contrato).
- **Fricciones.** Para armar el QBR hay que juntar cuatro sistemas a mano; el cliente grande exige aislamiento: un agente
  que mezcla datos de dos clientes es inaceptable.
- **Tenemos.** Distrito de clientes con clones por cliente y aislamiento verificado en servidor (`customers/`, memoria y
  carpetas por cliente). Skill `account-plan`. **Sin PowerPoint** para el QBR.
- **Quick win.** *Entrada:* exportes de CRM (oportunidades y contactos), cobranza (saldo) y casos abiertos de una cuenta.
  *Salida:* hoja de una página «estado de la cuenta» + borrador de plan de acción.

### 2.7 Renovaciones

- **Ritmo.** Calendario de **T-120/90/60/30 días**: arranque entre 90 y 120 días antes del fin del contrato (más de 100 000
  USD de ARR, desde 120+); a T-120 una reunión entre ejecutivo de cuenta, CSM y Finanzas fija postura comercial (alza
  objetivo, guardarraíles de descuento, opciones multianuales, ampliaciones) y genera un **plan de renovación**; llamada con
  el campeón y el comprador económico hacia T-100 **[T: Rework, Umbrex, Zylo; prácticas, no norma]**.
- **Documentos.** Lista de vencimientos por mes, plan de renovación, carta de renovación/alza, contrato o adenda.
- **Aprobaciones.** Alza por encima de un porcentaje y descuento de renovación: mismas tramas que §2.4. No encontré una matriz
  pública de aprobación de alzas **[NV]**.
- **Fricciones.** Se descubre el vencimiento tarde; la alza la propone ventas y Finanzas la ve cuando ya se prometió.
- **Quick win.** *Entrada:* lista de contratos con fecha de fin, monto y responsable. *Salida:* calendario de acciones
  T-120/90/60/30 por cuenta, y borrador de correo de arranque. Las acciones se envían al responsable, no al cliente.

### 2.8 Comisiones

- **Ritmo.** Cierre de comisiones mensual o trimestral después del cierre contable; disputas en una ventana de días.
- **Documentos.** Carta del plan de compensación (cuota, objetivo de comisión (OTC), tramos de logro, aceleradores, reglas de
  acreditación, devolución («clawback») si el cliente cancela dentro de una ventana), hoja de cálculo de comisiones,
  solicitudes de ajuste.
- **Reglas comunes.** Comisión = logro × OTC con tramos (por ejemplo 0 % bajo 50 %, 50 % de OTC de 50 a 74 %, 75 % de 75 a 99 %)
  **[T: ejemplo de una base de conocimiento]**; devolución por el monto exacto o crédito de cuota negativo **[T: Salesforce,
  CaptivateIQ]**; la mayoría de las disputas nacen de definiciones poco claras y conviene un flujo de disputa con plazo y
  rastro de auditoría **[T: WorldatWork, Everstage, QuotaPath]**.
- **Aprobaciones.** Finanzas valida el cálculo; RR. HH./Dirección aprueba el pago; ventas no aprueba su propia comisión.
- **Fricción.** Es el dato más sensible del equipo y el que más discusión genera. **Es una decisión sobre personas** (afecta
  pago): debe entrar en la categoría «decisión sobre personas» ya en construcción, con decisión humana registrada.
- **Quick win.** *Entrada:* carta del plan en PDF/Word + ventas cerradas del periodo (CSV). *Salida:* **borrador** de cálculo
  con la fórmula visible por vendedor y lista de casos dudosos; nunca se paga ni se envía al vendedor sin Finanzas.

### 2.9 Licitaciones públicas (Compras MX / CompraNet)

- **Contexto verificado.** La nueva Ley de Adquisiciones, Arrendamientos y Servicios del Sector Público se publicó el
  2025-04-16 y sustituyó a la del 2000; su reglamento, según una nota, el 2025-12-18 (otra fuente da como última reforma
  2026-03-27: **verificar**) **[T: Pérez Llorca, Galicia, KPMG, Garrigues]**. **Compras MX** sustituye a CompraNet; se lanzó
  el 2025-04-18 y las convocatorias de 2026 (IMSS, SAT, Colegio de Postgraduados) se publican y se abren allí
  (`comprasmx.buengobierno.gob.mx`) **[T/V parcial]**. La plataforma centraliza programas anuales, registro de proveedores,
  licitaciones, actas, resoluciones y firma electrónica de contratos **[T]**. Quién la administra: **fuentes en conflicto**
  (Función Pública, Secretaría Anticorrupción y Buen Gobierno, SHCP): verificar.
- **Procedimientos.** Licitación pública, invitación a cuando menos tres personas, adjudicación directa; existe la
  «adjudicación directa con estrategia de negociación» como excepción **[T]**; hay inconformidad contra actos de la
  licitación **[T]**.
- **Ritmo.** Gobernado por el calendario de cada convocatoria: publicación → junta de aclaraciones → presentación y apertura
  de proposiciones → fallo → firma de contrato. Cada fecha es fatal.
- **Documentos típicos.** Bases de la convocatoria, anexos (propuesta técnica, propuesta económica, declaraciones de no
  inhabilitación e integridad, acreditación legal), **opinión de cumplimiento positiva del SAT (art. 32-D CFF)**, que en la
  práctica se pide con antigüedad no mayor a 30 días **[T]**, garantía de seriedad o de cumplimiento (si la bases la piden),
  registro en el RUPC con **e.firma vigente** (procedimiento de la época CompraNet) **[T]**. **No confirmé** la lista oficial
  de documentos de Compras MX ni el contenido de la declaración de integridad: la fuente es cada convocatoria.
- **Sistemas.** Compras MX, correo, Excel de matriz de cumplimiento, Word/PDF firmados con e.firma.
- **Aprobaciones.** Dirección comercial aprueba participar y el precio; Legal revisa anexos y declaraciones; Finanzas la
  garantía y el flujo; **quien firma con e.firma es una persona, nunca el agente**.
- **Fricciones.** Perder la licitación por un requisito formal (anexo faltante, fecha); versiones de anexos; precios
  desactualizados; ninguna herramienta lee las bases por el equipo.
- **Quick win semana 1.** *Entrada:* PDF de las bases de una licitación abierta + catálogo de documentos permanentes de la
  empresa (acta, poderes, opinión 32-D vigente, estados financieros). *Salida:* (1) **calendario de fechas fatales**, (2)
  **matriz requisito → evidencia disponible/faltante** con página de las bases que lo pide, (3) borrador de preguntas para la
  junta de aclaraciones. El agente no sube ni firma nada.
- **No tenemos nada de esto** (sin skill, flujo ni calendario).

---

## 3. ATENCIÓN AL CLIENTE / SERVICIO

### 3.1 Tickets multicanal

- **Ritmo.** Turnos con cobertura de horario (24/7 o hábil); olas diarias (lunes, fin de mes, «Buen Fin» noviembre); la cola
  se revisa continuamente.
- **Campos típicos de un caso.** Número, canal de origen (correo, teléfono, chat, WhatsApp, redes, formulario), cliente y
  cuenta, contacto, producto/servicio, categoría y subcategoría, prioridad (urgente/alta/normal/baja; en Zendesk las cuatro
  se usan en SLA **[V]**), estado (nuevo, abierto, pendiente, en espera, resuelto, cerrado), dueño/equipo, SLA y su reloj,
  causa raíz, relacionados (problema/incidente), satisfacción, etiquetas, notas internas **[V: Zendesk; NV: lista completa]**.
- **Sistemas.** Zendesk, Freshdesk, ServiceNow CSM, Salesforce Service Cloud, Dynamics 365 Customer Service, Zoho Desk,
  Intercom; telefonía Genesys/Five9/Avaya; WhatsApp Business Platform.
- **Tendencia 2026.** Zendesk CX Trends 2027 (2026-11-17): 74 % de líderes espera que los agentes de IA superen a las
  personas en interacciones de servicio en dos años; 78 % señala la coordinación de varios agentes en un mismo caso como su
  mayor reto operativo **[T: reporte del proveedor leído vía Futurum]**. ServiceNow: agentes que clasifican, resumen y
  escalan casos; C Spire reporta triage de 54 a 30 minutos **[T: vendedor]**.
- **Fricciones.** El agente no ve el historial real del caso; responde distinto en cada canal; reasigna sin explicar;
  la IA «resuelve» y el cliente reabre.
- **Quick win semana 1 (modo sugerencia).** *Entrada:* exportación diaria de casos nuevos (CSV desde Zendesk/Freshdesk al
  buzón de datos) o reenvío de correos al canal del departamento. *Salida:* por caso: categoría, prioridad según los
  criterios de la empresa, respuesta propuesta con cita de la base de conocimiento, si debe escalar y a quién. Nada se envía.
  *Existe:* pack «Clasificar los correos reenviados» y `criterios-de-prioridad.md`. *Falta:* el caso como objeto.

### 3.2 SLA y turnos

- **Cómo funciona en Zendesk (referencia de mercado).** Métricas: primera respuesta, siguiente respuesta, actualización
  periódica, tiempo de espera del solicitante, tiempo de trabajo del agente, tiempo total de resolución (6 o 7 según la
  documentación) **[V]**. Objetivo por métrica **y por prioridad**, en horas hábiles o calendario, con calendario de
  horario y festivos; **limitación conocida**: el temporizador mostrado no considera días no laborables y editar el calendario
  no actualiza los objetivos ya medidos hasta que el caso se actualiza **[V]**. Ejemplo de objetivo 2-4-8-16 h por prioridad
  es sugerencia de un tercero, no de Zendesk **[T]**.
- **Contact center.** Nivel de servicio 80/20 (80 % de llamadas contestadas en 20 s); ocupación = tiempo de manejo ÷ tiempo
  disponible; merma («shrinkage») típica 25–40 % (promedio 30–35 %); un TMO (AHT) bajo con baja resolución en el primer
  contacto es mala señal **[T: Genesys, NICE, Aspect, Talkdesk, Peopleware]**.
- **Quién aprueba qué.** El líder de servicio define SLA por cliente/contrato (cuentas clave con SLA contractual); Legal
  valida SLA contractuales.
- **Fricciones.** Calendarios con festivos mexicanos y regionales mal cargados; SLA que se «pausa» en espera del cliente sin
  criterio; el agente no ve cuánto tiempo queda.
- **Quick win.** *Entrada:* política de SLA vigente (tabla prioridad × horas) y calendario laboral con festivos. *Salida:*
  lista diaria «casos por vencer en 2 h / 4 h» y mensaje al responsable. Requiere el caso con fecha de creación.
- **Tenemos.** Solo plazos de aprobación interna en horas hábiles (`approvalsla/approvalsla.go`). El paquete `slo/` es de
  fiabilidad de la plataforma (Prometheus), no de clientes. **No hay SLA de cliente ni calendarios con festivos.**

### 3.3 Base de conocimiento y macros

- **Qué usan.** Artículos del centro de ayuda, **macros** (respuestas con variables y acciones), plantillas de correo,
  guiones de call center, matrices de «qué responder si…».
- **Migración.** Al cambiar de sistema las macros y desencadenadores muchas veces **no se migran automáticamente**: en
  Freshdesk hay que reconstruirlas o depender de una herramienta de terceros; los artículos y tickets sí migran **[T]**
  (fuentes contradictorias entre sí: verificar en la cuenta propia). Moraleja para nosotros: **importar su base y sus macros
  como están, sin pedir reescritura.**
- **Fricciones.** Artículos desactualizados; el agente responde con una versión vieja; la base mezcla lo público con lo
  interno (confidencial).
- **Cómo se quita.** Cada artículo con dueño y fecha de revisión; «solo respondo de lo publicado; si no está, paso el caso a
  una persona» (es exactamente cómo funciona `desk/`); una cola de «lo que no supe contestar» que se convierte en artículos.
- **Quick win.** *Entrada:* export de los 200 tickets resueltos más frecuentes + las 30 macros más usadas. *Salida:* 20
  artículos candidatos (pregunta, respuesta, condiciones, fuente: ticket/macro), marcados para revisión del líder y
  publicados solo tras su visto bueno. *Existe:* `knowledge-base-article`, `faq-builder`, pack «Artículos de ayuda con los
  casos resueltos», ventanilla. *Falta:* importar el formato de macros.

### 3.4 Escalamiento

- **Estructura típica.** N1 (primer contacto) → N2 (especialista) → N3 (ingeniería/producto) y laterales: Finanzas
  (reembolsos, notas de crédito), Legal (quejas formales, requerimientos), Operaciones (entregas, garantías), Ventas (cuenta
  clave). Caso de escalamiento de cuenta («account escalation») con SLA propio: en ServiceNow existen SLA de escalamiento por
  tipo/severidad con objetivos como «des-escalar en 4 h / 8 h» **[T: documentación de la versión Xanadu, 2024]**.
- **Documento.** Hoja de traspaso: qué pasó, qué se intentó, qué se pide, urgencia, datos del cliente necesarios, evidencia.
  Es el pedido «Resumen para escalar un caso» (`deptpacks/packs/support.json`), pero en texto libre.
- **Fricciones.** Se escala sin evidencia y el otro departamento devuelve; el cliente repite la historia.
- **Quick win.** *Entrada:* caso con su historial. *Salida:* hoja de traspaso en el **formulario fijo de la empresa** para
  Finanzas/Legal/Operaciones. *Falta:* formularios de traspaso por destino (campos obligatorios).

### 3.5 Quejas y PROFECO (consumo)

- **Procedimiento (México).** Queja en línea en Concilianet (solo proveedores con convenio) o en oficina de PROFECO; sin
  abogado ni costo; se pide identificación y correo; respuesta inicial en 5 a 10 días hábiles; audiencia de conciliación
  virtual con consumidor, proveedor y conciliador; PROFECO media y **no puede obligar** a pagar **[T: notas de prensa
  Infobae, El Imparcial, DeDinero; no es texto de ley]**. La queja puede presentarse dentro de un año de la compra o de
  cuando el servicio se hizo exigible **[T]**. Según resúmenes del texto: la audiencia se fija al menos 4 días después de
  notificar (art. 111) y si el proveedor no asiste ni rinde informe se le impone medida de apremio y se cita a segunda
  audiencia en un plazo no mayor de 10 días (art. 112) **[T: compendios de terceros; verificar con el DOF]**.
- **Reformas recientes.** El 2025-12-12 se publicó una reforma que agregó las fracciones VIII y IX al art. 76 Bis (según
  el extracto, cancelación y cargos recurrentes en membresías) **[T: Gaceta/Diputados; contenido exacto por verificar]**.
  La NMX-COE-001-SCFI-2018 (comercio electrónico) es de adopción voluntaria y cubre aclaraciones, cancelaciones, quejas y
  devoluciones; el Distintivo Digital PROFECO se vincula a ella **[T]**. **No confirmé** el plazo de 5 días hábiles para
  revocar en compras a distancia ni el de 60 días para garantías: Legal debe validarlos **[NV]**.
- **Quién aprueba.** Legal (todo lo que llegue de PROFECO); Servicio propone acuerdo; Finanzas aprueba compensaciones.
- **Fricciones.** Se pierde una audiencia por una notificación en spam (lo advierten las guías **[T]**); el agente ofrece
  una compensación sin aprobar; la respuesta no es consistente con lo que dice la política publicada.
- **Quick win.** *Entrada:* queja/notificación de PROFECO (PDF o correo) + expediente del cliente. *Salida:* ficha con
  fechas fatales (audiencia, informe), **borrador del informe del proveedor** citando política y evidencia, propuesta de
  acuerdo para aprobación de Legal/Finanzas. *Existe:* `customer_complaint.json` y `complaint-handling` (genéricos).
  *Falta:* flujo específico con calendario y plazos.
- **Cobranza y llamadas.** El REPEP de PROFECO frena llamadas **publicitarias**, no las de cobranza; PROFECO señala que la
  empresa es responsable si su despacho de cobranza incumple (números ocultos, llamar a terceros, horarios) y recomienda
  registrar fecha, hora, número y contenido de cada contacto **[T]**. Aplica a `collections.json` y al call center.

### 3.6 Devoluciones y compensaciones

- **Ritmo.** Picos tras campañas (Buen Fin, Navidad) y fallas de entrega.
- **Documento.** Solicitud de devolución/garantía (caso, compra, motivo, evidencia, monto, método de reembolso, política
  aplicada), nota de crédito, guía de devolución, **matriz de autoridad de reembolsos**: hasta X el agente de primera línea,
  hasta Y el supervisor, sobre Y Finanzas **[NV, patrón común]**.
- **Derecho del consumidor.** El art. 92 de la LFPC permite negarse a una segunda reparación por el mismo defecto y exigir
  cambio o devolución; el art. 93 permite exigir la garantía a quien elija el consumidor (vendedor, importador o fabricante)
  **[T: Tramite Cadigital, El Imparcial]**; el art. 56 regula la revocación y deja los costos de flete y seguro al consumidor
  **[T]**.
- **Tenemos.** `refund-request-review` (recomienda, no aprueba); la persona de servicio tiene prohibido prometer
  reembolsos. **No** hay matriz de reembolsos ni «aprobación del excedente» para compensaciones (la matriz solo lee
  descuento y margen, y pago/reembolso como palabras para segregar funciones: `policy/sod.go:107`).
- **Quick win.** *Entrada:* política de devoluciones (PDF) + 20 solicitudes reales del mes pasado. *Salida:* por solicitud:
  elegible/no elegible/dudosa, monto calculado paso a paso, evidencia faltante, recomendación y a quién va. Es la prueba de
  precisión antes de dar autonomía.

### 3.7 Encuestas NPS/CSAT

- **Ritmo.** CSAT después de cada caso cerrado; NPS trimestral o por relación; análisis mensual de comentarios.
- **Fricciones.** Se mide pero nadie cierra el ciclo («cliente detractor sin llamada»); el agente de IA cambia los
  resultados y no se separa su efecto.
- **Tenemos.** Análisis de encuestas ya contestadas (`nps-feedback-analysis`, pack «Análisis de encuestas de satisfacción»).
  No enviamos ni registramos encuestas. **Quick win:** *entrada:* export de respuestas del mes; *salida:* temas, detractores
  con caso y dueño sugerido, y 3 acciones para el líder.

### 3.8 Call center

- **Ritmo.** Turnos de 6–8 h, pronóstico de volumen por intervalo, corte de calidad semanal, coaching individual.
- **Documentos.** Guiones, árboles de decisión, hoja de calidad (QA scorecard), reporte de mermas y adherencia.
- **Sistemas.** Genesys, Five9, Avaya, Talkdesk, Zoom Contact Center; grabaciones y transcripciones.
- **Postura.** Voz queda apagada. Sí cabe apoyar sin voz: resumen de la llamada subida como transcripción, borrador de
  nota de cierre, calificación de calidad contra el scorecard de la empresa (propuesta, la persona decide), actualización de
  guiones. **Regla de personas:** una calificación de calidad que afecta la evaluación de un agente humano es una
  **decisión sobre personas** (revisión humana registrada).
- **Quick win.** *Entrada:* 20 transcripciones + hoja de QA de la empresa. *Salida:* puntuación propuesta por criterio con
  cita de la frase, para que el supervisor la acepte o corrija.

---

## 4. Dónde se atora la adopción y cómo lo quitaron los que sí lo lograron

| Fricción | Evidencia | Qué funciona | Qué hacer nosotros |
|---|---|---|---|
| **Doble captura en el CRM** | Vendedores: 40 % del tiempo vendiendo; captura manual como reto nº 1 en CRM **[V/T]** | Que el agente prepare la actualización y la persona la apruebe; capturar de transcripciones y correos; sello de origen en cada cambio **[T]** | Perfiles de CRM con escritura propuesta y aprobación (§5, C3, C4) |
| **Formato de la cotización/propuesta** | Cada corporativo tiene el suyo | Llenar su plantilla; clausulado de biblioteca | Plantillas de documento (C1), lista de precios (C2) |
| **Voz de marca** | Textos genéricos de IA | Guía de voz derivada de correos buenos reales, por canal | Voz por departamento y canal (C8) |
| **Miedo a enviar información equivocada** | Air Canada: la empresa responde por lo que dice su bot **[V]**; 27 % no vuelve tras mala experiencia **[V]** | Aprobación en cada envío al inicio, subir autonomía con evidencia (`trust/`), citas a la base, «no sé» permitido | Ya tenemos aprobación y confianza por evidencia; agregar bloqueo de compromisos monetarios sin aprobar (C10) |
| **«Me van a reemplazar»** | Gartner: 85 % de líderes de servicio amplían responsabilidades de los humanos; 21 % redujo plantilla por IA (nov. 2026) **[V]**; 31 % planea o ya hizo recortes por IA hasta 1T27 **[V, titular]** | Presentarlo como «copiloto del equipo», con ahorro reinvertido (más tiempo en casos complejos y en cuentas clave); Klarna dio marcha atrás parcial en 2025 y reconoció que el costo fue un criterio «demasiado predominante» **[T]** | Métricas de calidad y SLA, no solo de costo; lenguaje de «tu asistente» al empleado |
| **Cliente exige una persona** | 87 % exige acceso humano **[V]**; clientes usan GenAI de terceros 3 veces más que el bot de la empresa **[V]** | Salida a persona siempre visible y con contexto | Regla de plataforma en widget y WhatsApp (C18) |
| **Datos desconectados** | 51 % de líderes con IA lo ve como freno **[V]** | Empezar con exportes (CSV) y subir a conector | Buzón de datos hoy, conector después |
| **Privacidad** | LFPDPPP 2025; PROFECO | Aviso de privacidad y minimización | Enmascarado de RFC/CURP por defecto (ya propuesto en la auditoría 2026-12-09) |

---

## 5. Quick wins de la semana 1 (entradas y salidas exactas)

| # | Área | Entrada (lo que la persona sube) | Salida (lo que obtiene) | Quién aprueba | Métrica de éxito | Lo que existe |
|---|---|---|---|---|---|---|
| Q1 | Ventas · cotización | Última cotización ganada (`.xlsx`/`.docx`) + lista de precios vigente + correo del cliente | La misma plantilla llena, supuestos y dudas, descuento que requiere aprobación | Líder de ventas / matriz | Minutos de la solicitud a la cotización; % sin retrabajo | Edición docx/xlsx, `quote-builder`, matriz |
| Q2 | Ventas · higiene CRM | CSV semanal del pipeline | Hoja de cambios propuestos por vendedor | Cada vendedor | % de campos obligatorios completos; oportunidades sin siguiente paso | Buzón de datos, pack de riesgo |
| Q3 | Ventas · pronóstico | CSV del pipeline + pronóstico anterior | «Qué cambió», 10 deals a inspeccionar con pregunta | Gerente de ventas | Desviación pronóstico vs. cierre | Parcial |
| Q4 | Ventas · licitación | PDF de bases + documentos permanentes | Calendario fatal + matriz requisito → evidencia | Dirección comercial + Legal | Requisitos faltantes detectados antes del cierre | Nada |
| Q5 | Ventas · renovaciones | Lista de contratos con fin | Calendario T-120/90/60/30 y borrador de arranque | Dueño de la cuenta | Renovaciones con plan a T-90 | Nada |
| Q6 | Servicio · tickets | Casos nuevos del día (CSV/correos) | Categoría, prioridad, respuesta propuesta con cita, escala a | Agente humano de la cola | Tiempo de primera respuesta; % aceptado sin cambios | Pack de clasificación |
| Q7 | Servicio · base | 200 tickets resueltos + 30 macros | 20 artículos candidatos con fuente | Líder de servicio | % de casos contestados desde la base | Skills de artículos, ventanilla |
| Q8 | Servicio · reembolsos | Política + 20 solicitudes pasadas | Veredicto, cálculo, evidencia faltante, ruta | Responsable de aprobación | Coincidencia con la decisión humana histórica | `refund-request-review` |
| Q9 | Servicio · PROFECO | Notificación + expediente | Fechas fatales, borrador del informe, propuesta de acuerdo | Legal + Finanzas | 0 audiencias o informes perdidos | Flujo de queja genérico |
| Q10 | Servicio · encuestas | Respuestas del mes | Temas, detractores con dueño, 3 acciones | Líder de servicio | Detractores contactados en 48 h | `nps-feedback-analysis` |

Principio común: **el agente trabaja en modo sugerencia durante las primeras semanas** (todo queda como borrador o
propuesta) y se mide la coincidencia con la decisión humana antes de subir la autonomía. Ya existe la prueba por empleado y
el modo sombra (`employeetest/`).

---

## 6. Cambios propuestos (detalle)

Notación: **P0** antes del primer piloto; **P1** primer trimestre; **P2** después. Esfuerzo: B bajo, M medio, A alto.

**C1. Plantillas de documento de la empresa «tal cual».** La persona sube su `.xlsx`/`.docx`/`.pptx` de cotización, propuesta,
informe o respuesta a licitación; marca los campos (`{{cliente}}`, celdas con nombre); el agente llena y conserva formato,
logotipo, estilos y cláusulas fijas. Incluir PowerPoint (hoy `officedoc/edit.go` lo rechaza). Se versiona en la carpeta del
departamento, con dueño y fecha de revisión. *Base:* `officedoc/edit_docx.go`, `edit_xlsx.go`; `officetemplates/` es para
oficinas, no para documentos. P0 · M.

**C2. Importar la lista de precios.** `.xlsx`/`.csv` con SKU, descripción, unidad, precio, moneda, piso, vigencia desde/hasta,
IVA, tramos por volumen. El cotizador **solo** usa precios de la lista vigente, cita la fila y la versión, y se detiene si el
precio no existe o venció; calcula descuento total y margen para que la matriz de autoridad los lea. P0 · M. *Base:*
`policy/pricing_facts.go` ya lee precio de lista, descuento y margen.

**C3. Perfil de CRM (Salesforce, HubSpot, Dynamics 365, Zoho, Pipedrive) por MCP/API**, como `erpprofiles/`: lectura de
cuentas, contactos, oportunidades y actividades; escritura **solo como «cambio propuesto»** que el dueño del registro
aprueba (campos permitidos por perfil; escalonado por reversibilidad; cada escritura sellada con origen, hora y versión
anterior). Los permisos de la persona se respetan (la persona ve lo que su usuario del CRM ve). P0 · A. Mismo patrón que
HubSpot (escritura apagada por defecto) **[V]**.

**C4. Revisión semanal de pipeline y limpieza.** Flujo programado (`triggers/`) sobre el CRM o su export: sin siguiente paso,
fecha vencida, monto fuera de rango, duplicados, campos obligatorios vacíos; lista de cambios aprobables por lote. Salida en
su hoja. P0 · M.

**C5. El caso del cliente como objeto.** Registro con número, canal, cliente, categoría, prioridad, estado, dueño, SLA y
reloj, adjuntos, historial, relacionados y satisfacción; entrada por los canales existentes (`channels/`), por buzón de
correo y por importación de CSV de Zendesk/Freshdesk/ServiceNow; vista de cola para el equipo dentro de «Te necesitan» y no
una herramienta nueva que reemplace su sistema (la empresa puede seguir en Zendesk: el agente lee y propone). P0 · A.

**C6. Políticas y calendarios de SLA del cliente.** Metas por métrica y prioridad (primera respuesta, siguiente respuesta,
resolución), horario por país/sucursal, festivos de México por estado, reglas de pausa explícitas, avisos «vence en 2 h»,
cuentas con SLA contractual. Reutilizar el motor de horas hábiles de `approvalsla/`. Evitar la limitación conocida de
Zendesk: recalcular al editar el calendario **[V]**. P0 · M.

**C7. Base de conocimiento desde tickets y macros.** Importar macros (CSV/JSON) y tickets resueltos; proponer artículos con
cita de origen; publicar a la ventanilla/KB solo con aprobación; cola de «no pude contestar» → nuevo artículo; fecha de
revisión por artículo. Extiende `desk/` a respuestas al cliente. P0 · M.

**C8. Voz de marca por departamento y canal, con glosario.** «Cómo trabajamos» hoy es un texto de 4 000 caracteres por capa
(`houserules/houserules.go`). Añadir: ejemplos (pegar 10 correos buenos y 5 malos y extraer la guía, con revisión), voz por
canal (correo formal, WhatsApp breve, respuesta a PROFECO), tratamiento tú/usted, frases prohibidas, textos legales
obligatorios, glosario con términos (SKU, «cuenta clave», «nota de crédito») y versiones. P1 · B–M.

**C9. Matriz de descuentos ampliada y paquete de solicitud.** Dimensiones: monto, plazo, región, línea, tipo de cliente y
margen mínimo por producto; piso de precio; plazo de respuesta del deal desk en horas hábiles con subida de nivel (ya existe
el motor); la tarjeta de aprobación lleva lista vs. oferta, margen, competidor, justificación y acumulado de descuentos. P1 · M.

**C10. Matriz de devoluciones y compensaciones + bloqueo de compromisos.** Tramos por monto, motivo y antigüedad del cliente;
aprobadores por nivel; tope por agente y por día; si el borrador contiene un reembolso, compensación, plazo o excepción sin
aprobación, **no sale** (misma lógica que descuento: extracción de importes del texto). Segregación: quien aprueba no es quien
atendió. P0 · M.

**C11. Formularios de traspaso a Finanzas, Legal y Operaciones.** Formularios con campos obligatorios y adjuntos (nota de
crédito, reembolso, alta de cliente, contrato no estándar, escalamiento técnico), con estado y tiempo de respuesta visibles
al que escala. Reduce el rebote. P1 · M. (Coincide con «formularios guiados» de `competitive-review-2026-12-no-tecnicos.md`;
no verifiqué si ya hay código).

**C12. Flujo de queja ante PROFECO/consumo.** Alta de la notificación, calendario de audiencia e informe, plantilla de informe,
evidencia, propuesta de acuerdo con aprobación de Legal y Finanzas, registro de cada contacto con el cliente. Los plazos
legales los valida Legal de la empresa (no se codifican como verdad). P1 · M.

**C13. Flujo de licitaciones públicas (Compras MX).** Cargar las bases; calendario de fechas fatales; matriz requisito →
evidencia (opinión 32-D, e.firma vigente, anexos, garantías, declaraciones); biblioteca de documentos permanentes con
vencimiento; preguntas para aclaraciones; respuesta técnica en la plantilla de la empresa. El agente **no sube ni firma**. P1 · M–A.

**C14. Pronóstico y cierre de trimestre.** Categorías de pronóstico definidas por la empresa, comparación semana contra
semana, riesgos por oportunidad, cobertura de pipeline, salida en su Excel; modo «último mes» con revisión semanal de commit.
P1 · M.

**C15. Renovaciones.** Calendario T-120/90/60/30 desde contratos o CRM, plan de renovación (ventas + CS + finanzas) con
guardarraíles de alza y descuento, aprobación de alza por la matriz. P1 · M.

**C16. Comisiones.** Cálculo **borrador** desde el plan y el cierre; reglas de acreditación y devolución; flujo de disputas con
plazo; Finanzas y RR. HH. aprueban; categoría «decisión sobre personas». P2 · M–A.

**C17. Canal WhatsApp Business.** Entrada y respuesta con plantillas aprobadas, ventana de 24 h de servicio y costo por
mensaje (Meta cobra por mensaje, incluidos los de servicio desde 2026-10-01 **[T/V: página de Meta, redacción de terceros
difiere]**); la política de proveedores de IA (ToS del 2026-01-15) restringe los asistentes de propósito general, no los
bots de atención de una empresa **[NV: confirmar con el texto de Meta]**. P1 · A.

**C18. «Hablar con una persona» siempre, con traspaso con contexto.** Regla de plataforma en widget, correo y WhatsApp: el
cliente puede pedir una persona en cualquier momento, el caso pasa con resumen y sin repetir. Gartner: 87 % lo exige **[V]**.
P0 · B.

**C19. Encuestas CSAT/NPS cerradas en ciclo.** Envío tras cierre del caso, registro de respuestas, vista de detractores con
dueño y plazo. P2 · M.

**C20. Métricas de éxito por departamento.** Línea base que escribe el líder («hoy cotizamos en 3 días») y vista con
métricas propias de cada área sobre `outcomes/`: Ventas — tiempo de cotización, % de cotizaciones sin retrabajo,
oportunidades con siguiente paso, cambios aceptados sin edición; Servicio — primera respuesta, cumplimiento de SLA, % resuelto
sin escalar, reaperturas, CSAT. Con pocos casos no se muestran porcentajes (regla que ya cumple `outcomes/`). P1 · B.

Complementos (sin número aparte): modo sombra por departamento al inicio (`employeetest/`), soporte al call center sin voz
(resúmenes y puntuación de QA como propuesta; es decisión sobre personas), exportar el trabajo a PowerPoint para QBR (cubre
C1), conector de transcripciones de reuniones al CRM.

---

## 7. Tabla priorizada (impacto · esfuerzo)

| # | Cambio | Área | Prioridad | Impacto | Esfuerzo | Archivos base hoy |
|---|---|---|---|---|---|---|
| C1 | Plantillas de documento de la empresa (Word/Excel/PowerPoint) | Ventas, ambos | P0 | Muy alto | M | `officedoc/edit*.go` |
| C2 | Importar lista de precios con vigencia y piso | Ventas | P0 | Muy alto | M | `policy/pricing_facts.go` |
| C3 | Perfil de CRM: lectura + escritura propuesta con aprobación | Ventas | P0 | Muy alto | A | `erpprofiles/`, `connections/mcp_source.go` |
| C5 | El caso del cliente (estado, prioridad, SLA, canal) | Servicio | P0 | Muy alto | A | `channels/`, `desk/` |
| C6 | Políticas y calendarios de SLA (festivos MX) | Servicio | P0 | Alto | M | `approvalsla/` |
| C7 | Base de conocimiento desde tickets y macros | Servicio | P0 | Alto | M | `desk/`, `docindex/` |
| C10 | Matriz de devoluciones/compensaciones + bloqueo de promesas | Servicio | P0 | Alto | M | `policy/pricing.go`, `policy/sod.go` |
| C18 | «Hablar con una persona» siempre, con contexto | Servicio | P0 | Alto | B | `channels/`, `desk/` |
| C4 | Revisión semanal de pipeline e higiene | Ventas | P0 | Alto | M | `triggers/`, `inboxes/` |
| C8 | Voz de marca por departamento/canal + glosario | Ambos | P1 | Alto | B–M | `houserules/` |
| C9 | Matriz de descuentos ampliada + paquete de solicitud | Ventas | P1 | Alto | M | `policy/pricing.go` |
| C11 | Formularios de traspaso a Finanzas/Legal/Operaciones | Ambos | P1 | Alto | M | `application/approvals.go` |
| C12 | Flujo de queja PROFECO | Servicio | P1 | Alto (riesgo legal) | M | `catalog/data/workflows/customer_complaint.json` |
| C13 | Licitaciones públicas (Compras MX) | Ventas | P1 | Medio-alto | M–A | nada |
| C14 | Pronóstico y cierre de trimestre | Ventas | P1 | Alto | M | pack «Oportunidades en riesgo» |
| C15 | Renovaciones T-120/90/60/30 | Ventas | P1 | Medio-alto | M | `triggers/schedule.go` |
| C17 | Canal WhatsApp Business | Servicio | P1 | Alto en LatAm | A | `channels/` |
| C20 | Métricas de éxito por departamento sobre `outcomes/` | Ambos | P1 | Alto | B | `outcomes/` |
| C16 | Comisiones (borrador, con Finanzas) | Ventas | P2 | Medio | M–A | nada |
| C19 | Encuestas CSAT/NPS en ciclo cerrado | Servicio | P2 | Medio | M | skills de encuesta |

---

## 8. Lo que no pude verificar

- Texto oficial de la LFPC: plazo del informe del proveedor, art. 99, art. 111-112 (solo resúmenes de terceros), plazo de 5
  días hábiles para revocar compras a distancia, plazos de garantía; el sitio de la Cámara de Diputados no respondió.
- Quién administra hoy Compras MX (tres fuentes distintas) y la fecha exacta del reglamento de la ley de adquisiciones.
- Lista oficial de documentos de la licitación en Compras MX y contenido de la «declaración de integridad».
- Que HubSpot permita exigir revisión antes de escribir un registro (solo en una nota secundaria); la documentación oficial
  confirma que los agentes solo leen por defecto.
- Cómo Salesforce Agentforce aprueba escrituras de campos (no hallé documentación oficial).
- Si los plazos de SLA de ServiceNow de la versión Xanadu siguen vigentes en 2026.
- Cifras de Zendesk CX Trends 2027 (leídas vía Futurum); la comparación de macros entre Zendesk y Freshdesk (fuentes
  contradictorias).
- Política de Meta para bots de atención de empresas (la página de proveedores de IA habla de asistentes de propósito general).
- Volumen y precios de WhatsApp por país (solo cifras de terceros).
- Cadencias, umbrales y matrices de renovación, comisiones y deal desk: son ejemplos de proveedores y consultoras, no normas.
- Si ya existe código de «formularios guiados» (aparece como P1 en `competitive-review-2026-12-no-tecnicos.md`).
- Estudios mexicanos propios (AIMX/AMVO) sobre preferencia de canal de atención: no encontré el dato.

## 9. Fuentes

**Ventas**
- Salesforce, *State of Sales 2026*: https://www.salesforce.com/news/stories/state-of-sales-report-announcement-2026/ y PDF https://www.salesforce.com/en-us/wp-content/uploads/sites/4/documents/reports/sales/salesforce-state-of-sales-report-2026.pdf
- Salesforce, datos del CRM con agentes: https://www.salesforce.com/news/stories/how-ai-agents-improve-crm-data-accuracy/
- Umbrex, umbrales de aprobación: https://umbrex.com/resources/frameworks/pricing-frameworks/approval-threshold-frameworks/ ; SLA de aprobaciones: https://umbrex.com/resources/deal-desk-playbook/approvals-slas-and-decision-quality-faster-without-getting-sloppy/
- DealHub, aprobación de descuentos: https://dealhub.io/glossary/discount-approval/ ; límites: https://dealhub.io/glossary/discount-limits/
- Perficient/Medium, aprobaciones en Salesforce CPQ: https://medium.com/tech-career-nuggets/introducing-approvals-in-salesforce-cpq-29d82cfd458d
- Rework, cadencia de revisión de pipeline: https://resources.rework.com/libraries/pipeline-management/pipeline-reviews ; inspección: https://resources.rework.com/libraries/revenue-operations/pipeline-inspection-cadence
- Clari, cadencia de ingresos: https://pages.clari.com/rs/866-BBG-005/images/Clari-Revenue-Cadence-Playbook.pdf ; llamada de pronóstico: https://www.clari.com/blog/what-makes-a-good-forecast-call/
- Revenue.io, revisión de pipeline: https://www.revenue.io/blog/how-to-run-a-data-driven-pipeline-review
- Renovaciones: https://resources.rework.com/libraries/post-sale-management/renewal-timeline-process , https://umbrex.com/resources/customer-retention-playbook/renewal-management/ , https://zylo.com/blog/guide-saas-renewal
- Comisiones: https://www.salesforce.com/blog/clawback-clause/ , https://captivateiq.com/blog/sales-commission-clawbacks , https://worldatwork.org/publications/workspan-daily/accounting-for-errors-in-your-new-fiscal-year-sales-compensation-plan , https://www.everstage.com/blog/sales-comp-26-who-gets-credit-highlights , https://www.quotapath.com/blog/commission-mismanagement/
- HubSpot, revisión de salida de agentes: https://knowledge.hubspot.com/ai/review-agent-output ; gobierno RevOps: https://resources.rework.com/news/sales-tech/hubspot-breeze-revops-governance
- Microsoft, Dynamics 365 Sales, oleada 1 de 2026: https://learn.microsoft.com/en-us/dynamics365/release-plan/2026wave1/sales/dynamics365-sales/planned-features
- Formatos de cotización en México: https://yo-facturo.com/blog/formato-de-cotizacion-mexico-modelo-con-iva/ , https://facturama.mx/blog/que-significa/cotizaciones-prefacturas-cotizacion/ , https://www.iim.unam.mx/transparencia/documentos/BVIII-TramitesRequisitos/Cotizacion2.pdf
- Adopción de notetakers (vendedor): https://granola.ai/blog/adoption-roadmap-sales-team-ai-notetakers

**Licitaciones**
- Compras MX: https://www.publimetro.com.mx/noticias/2025/04/20/gobierno-lanza-compras-mx-nueva-plataforma-para-transparentar-adquisiciones-publicas/ , https://www.proyectosmexico.gob.mx/139305-2/ , portal https://comprasmx.buengobierno.gob.mx/
- Nueva ley y reglamento: https://www.perezllorca.com/wp-content/uploads/2025/04/Nota-Juridica-Aprobacion-de-Nuevas-Reformas-Legislativas-en-Materia-de-Contrataciones-Publicas.pdf , https://kpmg.com/mx/es/tendencias/2025/04/flash-nuevo-marco-legal-para-procesos-de-contratacion-publica-y-licitaciones.html , https://www.garrigues.com/es_ES/noticia/mexico-nuevo-reglamento-ley-adquisiciones-arrendamientos-servicios-sector-publico-impulsa , https://imco.org.mx/wp-content/uploads/2025/03/Cambios-en-compras-publicas-federales_IMCO-1.pdf
- Registro en el RUPC: https://www.gob.mx/cms/uploads/attachment/file/802554/Registro_en_el_RUPC_de_Proveedores.pdf
- Opinión de cumplimiento 32-D: https://www.tramitaseguro.com/tramites-fiscales-sat/opinion-cumplimiento-mexico/ , https://idconline.mx/fiscal-contable/2026/01/22/opinion-del-cumplimiento-negativa-del-sat-por-que-la-recibiste-y-que-hacer-si-no-estas-de-acuerdo
- Ejemplos de convocatorias 2026: https://www.sat.gob.mx/minisitio/AdministracionSAT/documentos/AM-06-E00-006E00002-N-1-2026.pdf

**Servicio**
- Gartner, 87 % exige acceso a una persona (2026-08-04): https://www.gartner.com/en/newsroom/press-releases/2026-08-04-gartner-survey-finds-87-percent-of-customers-say-companies-using-genai-for-customer-service-must-provide-access-to-a-human-agent0
- Gartner, 27 % volvería a un chatbot (2026-09-02): https://www.gartner.com/en/newsroom/press-releases/2026-09-02-gartner-finds-only-27-percent-of-customers-would-try-a-chatbot-again-after-a-negative-experience
- Gartner, terceros 3 veces más (2026-07-08): https://www.gartner.com/en/newsroom/press-releases/2026-07-08-gartner-survey-finds-customers-are-three-times-more-likely-to-use-third-party-genai-than-company-provided-chatbots-for-customer-service
- Gartner, 85 % amplía responsabilidades humanas (2026-04-28): https://www.gartner.com/en/newsroom/press-releases/2026-04-28-gartner-survey-finds-eighty-five-percent-of-service-and-support-leaders-are-expanding-human-agent-responsibilities-despite-expectations-of-mass-ai-layoffs ; 21 % redujo plantilla (2026-11-05): https://www.gartner.com/en/newsroom/press-releases/2026-11-05-gartner-survey-finds-21-percent-of-service-and-support-leaders-have-reduced-human-agent-headcount-because-of-ai ; 31 % recortes (2026-04-23): https://www.gartner.com/en/newsroom/press-releases/2026-04-23-gartner-survey-finds-31-percent-of-service-and-support-leaders-have-implemented-or-are-planning-ai-driven-frontline-layoffs-through-1q27
- Zendesk CX Trends: https://futurumgroup.com/insights/zendesk-cx-trends-2027-ready-to-manage-an-ai-workforce/ , https://cxtrends.zendesk.com/uploads/pdfs/gb/CXTrends2026_Global_GB.pdf
- Zendesk, políticas de SLA: https://support.zendesk.com/hc/en-us/articles/5600997516058-About-SLA-policies-and-how-they-work , https://support.zendesk.com/hc/en-us/articles/4408829459866-Defining-SLA-policies
- Migración de macros y base: https://support.freshdesk.com/support/solutions/articles/224766-zendesk-to-freshdesk-migration , https://help-desk-migration.com/zendesk-to-freshdesk-migration
- ServiceNow CSM: https://www.servicenow.com/docs/r/xanadu/customer-service-management/administer-case-account-escalation.html , https://www.servicenow.com/docs/r/customer-service-management/now-assist-for-csm/accelerate-complaint-case-handling.html
- Call center (merma, ocupación, nivel de servicio): https://www.genesys.com/definitions/contact-center-shrinkage , https://www.nice.com/glossary/shrinkage , https://blog.peopleware.com/wfm-fundamentals/occupancy-in-contact-centers , https://www.talkdesk.com/blog/how-to-enhance-service-level-in-the-call-center/
- Air Canada (Moffatt): https://www.americanbar.org/groups/business_law/resources/business-law-today/2024-february/bc-tribunal-confirms-companies-remain-liable-information-provided-ai-chatbot/
- Klarna: https://www.entrepreneur.com/business-news/klarna-ceo-reverses-course-by-hiring-more-humans-not-ai/ , https://www.customerexperiencedive.com/news/klarna-reinvests-human-talent-customer-service-AI/747586/
- WhatsApp Business Platform, precios: https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing ; proveedores de IA: https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing/ai-providers
- Canal en México (empresas, no consumidores): https://expansion.mx/mercadotecnia/2026/04/07/siete-de-cada-10-campanas-por-mensajeria-pasan-por-whatsapp

**Consumo y datos personales (México)**
- LFPC (texto consolidado, no pude abrirlo): https://www.diputados.gob.mx/LeyesBiblio/ref/lfpc.htm
- Artículos 111 y 112 (compendios): https://sdv.com.mx/compendio/ley-federal-de-proteccion-al-consumidor/articulo-111/ , https://sdv.com.mx/compendio/ley-federal-de-proteccion-al-consumidor/articulo-112/
- Concilianet y procedimiento: https://www.elimparcial.com/mexico/2026/09/18/como-presentar-una-queja-ante-profeco-requisitos-plazos-y-que-puedes-reclamar/ , https://idconline.mx/juridico/2016/04/01/concilianet-una-opcin-ms-de-la-profeco , https://www.infobae.com/mexico/2025/07/26/como-presentar-una-queja-ante-profeco-todos-los-detalles/
- Garantías y art. 92-93: https://www.tramitecadigital.com/defensa-del-consumidor-profeco/derechos-y-denuncias/ley-consumidor-garantias/ ; art. 56: https://sdv.com.mx/compendio/ley-federal-de-proteccion-al-consumidor/articulo-56/
- Reforma de art. 76 Bis (2025-12-12): https://www.gtlaw.com/en/insights/2025/12/reformas-a-la-ley-federal-de-proteccion-al-consumidor
- NMX de comercio electrónico: https://dplnews.com/?p=9944
- REPEP y cobranza: https://politica.expansion.mx/mexico/2021/11/29/evita-llamadas-publicidad-repep-profeco , https://expansion.mx/finanzas-personales/2025/08/15/lo-que-no-pueden-hacer-los-despachos-de-cobranza-por-deuda
- LFPDPPP 2025: https://www.diputados.gob.mx/LeyesBiblio/ref/lfpdppp.htm , https://kpmg.com/mx/es/tendencias/2025/04/flash-nueva-ley-federal-de-proteccion-de-datos-personales-en-posesion-de-los-particulares.html
