# Operaciones / Logística / Cadena de suministro y TI / Service Desk: cero fricción (2026-12-13)

Alcance: dos áreas de un corporativo grande con departamentos y subdepartamentos (Operaciones › Almacén › Turno noche; TI › Mesa de ayuda › Accesos). Compara cómo trabajan hoy esas áreas con lo que está en `main` y propone cambios concretos. No se tocó código.

## Convenciones de verificación

- **[web]**: lo vi en un resultado de búsqueda de esta sesión (no abrí la página entera; la búsqueda es solo EE. UU. y devuelve resúmenes).
- **[repo]**: lo leí en el código o los datos de este repositorio (ruta citada).
- **[general]**: conocimiento de oficio que no pude confirmar con una fuente en esta sesión. Tómese como hipótesis a validar con 2-3 clientes de cada área.
- **[no verificado]**: dicho expresamente.
- Nuestro estado: **sí / parcial / no**. «No» significa que busqué (grep de nombres de archivo y términos) y no apareció.

Límites honestos: no probé ningún producto de la competencia ni ningún ERP/ITSM; no hablé con usuarios. Todas las cifras de adopción vienen de estudios de proveedores. Las fechas regulatorias de México deben confirmarse con el SAT/DOF antes de ponerlas en un texto de venta.

---

## 0. Resumen ejecutivo

1. **Operaciones vive fuera del escritorio y del ERP.** El trabajo real pasa en el piso: andén, almacén, línea, flota. Su canal es el teléfono y WhatsApp: una encuesta mexicana reporta 76 % de trabajadores de primera línea que usan WhatsApp para coordinarse y 8 de cada 10 que no instalarían una app de la empresa en su teléfono personal [web, estudio de dos proveedores, metodología sin verificar]. Un chat web con la oficina 3D no llega a esa gente. Esa es la fricción n.º 1.
2. **TI ya vive en un sistema de tickets** (ServiceNow, Jira Service Management, Freshservice). Esas plataformas ya traen sus propios agentes de IA (triaje, resolución, cambios, reinicio de dispositivos con Intune/Jamf, agentes sin código en Teams) [web]. No ganamos compitiendo en el ticket; ganamos siendo la **capa que gobierna esos agentes y los de otras plataformas** y el lugar donde el empleado no técnico pide cosas sin saber qué es un «ticket».
3. **Lo que tenemos es fuerte en gobierno y débil en el piso.** Sí: aprobaciones, auditoría, directorio SCIM, revisión periódica de accesos, ventanilla de departamento, disparadores por carpeta/webhook/ERP, perfiles ERP (SAP S/4HANA, NetSuite, Dynamics, Odoo) con separación de funciones. No: nada específico de logística mexicana (carta porte, pedimento), ningún perfil SAP PM/MM-WM, ningún perfil de ITSM, sin dictado por voz, sin captura de foto con un toque, sin modo offline de datos, sin importador de SOP/listas de verificación, sin calendario S&OP. **No hay departamento ni plantilla de TI** (solo la habilidad `it-access-request-review`).
4. **Lo más valioso que se puede entregar en una semana** con lo que ya existe: (a) voz y foto en el chat móvil, (b) ventanilla de TI y de almacén/seguridad con los SOP publicados, (c) flujo «alta/baja de accesos» ligado al directorio con aprobación, (d) paquete de operaciones con S&OP mensual y conteo cíclico, (e) revisión de carta porte/pedimento **como lista de verificación contra el expediente**, nunca emitiéndolos.
5. **Riesgo central de estas áreas: actuar con datos equivocados.** Un conteo mal leído, un pedimento con una fracción errónea o una baja de accesos a la persona equivocada cuestan dinero o multa. El diseño debe mostrar la fuente y pedir confirmación humana en todo lo que escribe en un sistema, y marcar «sin dato» en vez de inventar (la habilidad `inventory-reorder-plan` ya lo hace [repo]).

---

## 1. Qué tenemos hoy, relevante para estas dos áreas [repo]

| Pieza | Ruta | Para qué sirve aquí |
|---|---|---|
| Plantilla de rol «Operaciones» (herramientas `fs`, `planner`, `inventory`; conexión recomendada `database`) | `backend/internal/roles/templates/operations.json` | Un solo agente genérico, sin SOP, sin calendario |
| Paquete de pedidos de Operaciones (procedimiento, reabastecimiento, registro de riesgos, aviso de retraso...) | `backend/internal/deptpacks/packs/operations.json` | Pedidos guiados con `{{huecos}}` de texto |
| Habilidades integradas: `sop-writer`, `inventory-reorder-plan`, `shipping-delay-notice`, `supplier-evaluation`, `vendor-comparison`, `rfq-request`, `purchase-order-draft`, `risk-register`, `business-continuity-plan`, `change-request`, `it-access-request-review`, `security-incident-checklist`, `incident-postmortem`, `knowledge-base-article`, `onboarding-checklist`, `compliance-checklist`, `project-plan` | `backend/internal/skills/builtin/es/*` | Redactan o calculan; ninguna escribe en sistemas |
| Flujos con dependencias: selección de proveedor, cambio de cuenta bancaria del proveedor (con llamada de verificación), alta de empleado | `backend/internal/catalog/data/workflows/{supplier_selection,supplier_bank_change,employee_onboarding}.json` | Los tres tocan estas áreas; `employee_onboarding` no tiene la parte técnica (cuenta, equipo, accesos) |
| Perfiles ERP: SAP S/4HANA, Oracle NetSuite, Microsoft Dynamics 365, Odoo; herramientas de lectura/escritura, «críticas» con separación de funciones y eventos | `backend/internal/erpprofiles/profiles.go` | Solo compras/finanzas (socio de negocio, pedido, factura, pago). **Sin material, almacén, producción ni mantenimiento** |
| Disparadores: webhook firmado, evento de conector, archivo nuevo en carpeta, horario; protección contra bucles; presupuesto por departamento | `backend/internal/triggers/` | Base para «llegó el reporte de existencias» o «el ERP liberó un pedido» |
| Ventanilla («Ventanilla»): cualquiera pregunta a un departamento; responde el agente solo desde documentos publicados y cita; si no está, pasa a una persona | `backend/internal/desk/desk.go` | Es la mesa de ayuda interna **ya hecha** para RR. HH.; sirve igual para TI, seguridad e higiene y calidad |
| Canales de entrada: API, correo por departamento, widget embebible | `backend/internal/channels/channels.go` | Correo → ticket de TI; widget en la intranet. **WhatsApp y Teams no están** (CLAUDE.md excluye Slack y similares) |
| SCIM (altas/bajas/rol/departamento/jefe desde el directorio de la empresa) | `backend/internal/scim/service.go`, `backend/internal/directory/` | Es el eje de «altas y bajas de accesos» |
| Revisión periódica de accesos con certificación por el líder del departamento | `backend/internal/accessreview/accessreview.go` | Cubre el control de TI de revisión de accesos (SOX/ISO 27001) |
| Aprobación externa: el sistema de la empresa (ERP, ServiceNow...) decide una aprobación | `backend/internal/extapproval/extapproval.go` | Puente para que el CAB o el ticket decidan |
| Controles: parada inmediata, horario de operación por zona horaria, congelado automático por anomalía | `backend/internal/controls/` | Útil para «ventana de cambio» y turnos |
| SLO por agente y departamento | `backend/internal/slo/slo.go` | Métrica de servicio de agentes, no de la mesa de ayuda |
| Conexiones: base de datos, API propia, MCP propio, Drive, SharePoint, Gmail, Slack, GitHub, calendarios, LinkedIn | `backend/internal/connections/providers/*.json` | **Sin ServiceNow, Jira, Freshservice, Entra, Intune** (solo existe el MCP propio) |
| PWA con service worker (solo carcasa y notificaciones; nunca guarda datos de negocio) | `frontend/src/components/PwaRegister.tsx`, `frontend/public/sw.js`, `manifest.webmanifest` (`start_url: /approvals`) | Base para móvil; **no hay offline de datos ni cola de envío** |
| Adjuntar archivos y carpetas al chat (sin `accept` ni `capture`) | `frontend/src/components/chat/ChatThread.tsx:394-395` | En el móvil el selector ofrece la cámara, pero no hay botón «foto» ni voz |
| Visión para imágenes | `agent-runtime/app/vision.py`, `backend/internal/imagenorm/`, `backend/internal/drive/vision.go` | El modelo ya puede leer una foto de un documento |
| Tipos de entregable: hoja, documento, tabla, tablero, gráfica, PDF, formulario, bandeja, agenda | `backend/internal/artifacts/types.go` | `form` y `board` sirven para listas de verificación y tickets |

Referencia previa: el documento `2026-12-09-comparativa-lideres-y-logica-por-departamento.md` ya registra que no hay conectores nativos de ERP, que los flujos son plantillas de pasos que el modelo redacta, que las herramientas ficticias solo se usan en pruebas, y que ServiceNow tiene «AI Control Tower» y Entra Agent ID. Este documento **no repite** esas brechas; las usa.

---

# PARTE A. OPERACIONES / LOGÍSTICA / CADENA DE SUMINISTRO

## A.1 Planeación de la demanda y S&OP

**Ritmo.** Ciclo mensual de cinco pasos con horizonte de 3 a 24 meses: gestión del portafolio, demanda, suministro/operaciones, reunión previa de reconciliación y reunión ejecutiva donde se aprueba el plan y se comunica a la empresa [web: Actio]. Otra nomenclatura (APICS/ASCM y Oliver Wight): recolección de datos, plan de demanda, plan de suministro, pre-S&OP, S&OP ejecutivo, con insumos, responsables y resultados por paso [web: Ofima, material comercial]. Pronóstico semanal o mensual por SKU; «congelamiento» del plan los próximos días/semanas [general].

**Documentos.** Hoja de pronóstico estadístico por SKU/cliente/mes; ajustes de ventas y mercadotecnia (promociones, lanzamientos); plan de producción/compra; lista de supuestos; tablero de KPI (exactitud del pronóstico, WMAPE/sesgo, cumplimiento del plan, nivel de servicio, días de inventario); acta con decisiones. Columnas típicas de la hoja: SKU, descripción, familia, canal/cliente, historial 24-36 meses, pronóstico estadístico, ajuste comercial, consenso, capacidad, inventario inicial, inventario objetivo, plan de producción/compra, brecha [general; no encontré una plantilla pública con columnas definidas: **no verificado**].

**Sistemas.** SAP IBP o APO, Oracle Demand/Supply Planning, Blue Yonder, o solo Excel. SAP anuncia asistentes y agentes Joule de cadena de suministro con disponibilidad gradual durante 2026 y «más de 60 agentes» [web: SAP News]; Manhattan y Blue Yonder: **no verificado** (la búsqueda no devolvió nada).

**Quién aprueba.** Director de operaciones/cadena propone; ventas y finanzas validan; la dirección general aprueba en la reunión ejecutiva [general]. Cambios de presupuesto o inventario objetivo van a finanzas.

**Fricciones con IA.** (1) El dato vive en tres Excel y el ERP; el agente que «proyecta» sin ver el historial correcto inventa. (2) Sesgo comercial: un «ajuste» sin dueño. (3) Nadie confía en un pronóstico sin ver el método.

**Quick wins semana 1.**
- Entrada: Excel de ventas de los últimos 24 meses por SKU y mes + calendario de promociones. Salida: hoja con pronóstico base, banda de error, sesgo por familia, y lista de SKU «sin datos suficientes». Verificable con el cálculo visible (`artifacts/calc.go`, `sandbox/`).
- Entrada: las hojas de demanda y suministro del mes. Salida: **borrador del paquete pre-S&OP** (supuestos, brechas de capacidad, decisiones a tomar), con acta posterior.

**Tenemos.** Parcial: `inventory-reorder-plan` (punto de reorden) y pedido «Plan de reabastecimiento» [repo]; **no** hay pronóstico, ciclo S&OP ni calendario.

## A.2 Inventarios y almacén (recibo, ubicación, surtido, conteo)

**Ritmo.** Recibo y andenes en turnos; surtido por olas o continuo; **conteo cíclico** diario/semanal por clase ABC (referencias de proveedores: A semanal o quincenal, B mensual, C trimestral o semestral; Tractian propone otra escala, así que no hay estándar único) y toma física anual [web: Cleverence, Tractian; sesgo comercial]. Exactitud = coincidencias dentro de tolerancia / total contado, segmentada por ABC y por zona [web].

**Documentos.** Orden de compra, aviso de embarque (ASN), remisión, acta de recibo con discrepancias, lista de empaque (packing list), hoja de conteo (ubicación, SKU, lote, serie, cantidad sistema, cantidad contada, diferencia, causa), ajuste de inventario con autorización, reporte de merma.

**Sistemas.** SAP MM/WM o EWM, Oracle WMS, Manhattan, Blue Yonder, WMS y TMS locales o hechos en casa [general]. Terminales de radiofrecuencia (RF) y escáneres.

**Quién aprueba.** Supervisor de almacén autoriza el ajuste menor; gerente de operaciones y finanzas autorizan sobre un umbral; auditoría interna observa la toma física [general].

**Fricciones con IA.** (1) El almacenista no tiene computadora y el sistema ya le pide RF. (2) **Doble captura**: el hallazgo se anota en papel o WhatsApp y alguien lo teclea en el ERP. (3) Datos maestros malos: «sin datos maestros confiables, el conteo cíclico colapsa» [web]. (4) Riesgo de ajustar existencias con una lectura equivocada.

**Quick wins.**
- Entrada: foto de la hoja de conteo en papel (o de la etiqueta) tomada con el teléfono. Salida: tabla estructurada con diferencias y causa probable; **nada se escribe en el ERP**: una persona confirma y exporta.
- Entrada: Excel de existencias + consumo 90 días. Salida: priorización ABC y calendario de conteo de la semana por zona.
- Entrada: foto de la remisión del proveedor + pedido. Salida: acta de recibo con discrepancias y aviso al comprador.

**Tenemos.** Parcial: `inventory-reorder-plan` y la herramienta `inventory` [repo]; extracción de estado de cuenta (`artifacts/statement_import.go`) no sirve de plantilla directa. **No**: conteo cíclico, acta de recibo, lectura de foto con estructura de tabla, perfil de ERP de material/almacén.

## A.3 Transporte y embarques (incluida la carta porte CFDI en México)

**Ritmo.** Embarques diarios; ventanas de cita en andén; seguimiento de ruta; cierre de entrega con prueba (POD); conciliación mensual de fletes [general].

**Documentos.** Guía/orden de embarque, lista de empaque, factura, **CFDI con complemento Carta Porte** (la versión 3.1 es la única vigente desde el 17 de julio de 2024, con más de 180 campos; `FraccionArancelaria` pasó a opcional; sin periodo de convivencia con 3.0) [web: Sovos, BBVA, Siempre al Día]. Un artículo menciona un nuevo periodo de transición anunciado un 24 de diciembre, sin año: **no verificado**; confirmar en el micrositio de Carta Porte del SAT. No siempre aplica el complemento (p. ej. traslados dentro de zona local, según las preguntas frecuentes del SAT) [web].

**Sistemas.** TMS (SAP TM, Oracle OTM, locales), emisores de CFDI/PAC, GPS de flota, portales de transportistas. SAP ofrece un asistente de logística con despacho de transporte (en despliegue durante 2026) [web].

**Quién aprueba.** Tráfico asigna transportista y tarifa; compras/finanzas validan el flete extra; fiscal responde por el CFDI [general].

**Fricciones con IA.** (1) La carta porte exige datos exactos (claves del catálogo del SAT, peso, fracción, domicilios): un error produce multa o mercancía detenida. (2) El operador de la unidad solo tiene el celular. (3) Datos duplicados entre TMS, facturador y WhatsApp del transportista.

**Quick wins.**
- Entrada: factura + lista de empaque + datos de la unidad y del operador. Salida: **lista de verificación de la carta porte** (qué campo falta o no cuadra: peso, claves SAT, domicilio, placas) y borrador de captura para que lo timbre el facturador de la empresa. No emitimos ni timbramos (decisión ya registrada en la comparativa del 12-09).
- Entrada: reporte semanal de entregas tardías. Salida: aviso de retraso por cliente con nueva fecha (la habilidad `shipping-delay-notice` ya existe).

**Tenemos.** Parcial: `shipping-delay-notice` [repo]. **No**: verificación de carta porte, catálogo SAT, conexión a TMS.

## A.4 Aduanas y pedimentos (comercio exterior)

**Ritmo.** Por operación; el agente aduanal o la agencia numeran y presentan el pedimento; documentos electrónicos (COVE y otros e-documents) se declaran en el bloque de identificadores del pedimento con la clave del apéndice 8 del Anexo 22 [web: SAT, Anexo 22 RGCE 2026, con modificaciones hasta septiembre de 2026].
Marco 2026: reforma a la Ley Aduanera publicada el 19 de noviembre de 2025 y vigente principalmente desde el 1 de enero de 2026, con más de 100 artículos modificados, **mayor responsabilidad solidaria del agente aduanal** y más control documental [web: PwC, EY, KPMG, Bloomberg Línea]; reforma del Reglamento publicada el 23 de febrero de 2026 (contenido sin revisar: **no verificado**).

**Documentos.** Factura comercial, lista de empaque, conocimiento de embarque/guía, certificado de origen, cartas de instrucciones al agente aduanal, pedimento, COVE, acuses, expediente de comercio exterior [general].

**Sistemas.** VUCEM, sistemas del agente aduanal, módulos GTS de SAP, hojas de Excel de clasificación arancelaria [general].

**Quién aprueba.** Comercio exterior/cumplimiento prepara; el agente aduanal firma y presenta; finanzas autoriza el pago de contribuciones [general].

**Fricciones con IA.** Con la mayor corresponsabilidad del agente, **el importador entrega expedientes más exigentes**: un agente de IA que arma el expediente y marca incongruencias (descripción vs. fracción, valor vs. factura) reduce el rechazo. El riesgo es que sugiera una fracción arancelaria como si fuera definitiva.

**Quick wins.**
- Entrada: factura + lista de empaque + guía. Salida: **checklist de expediente** con incongruencias (cantidades, valores, divisas, descripción) y carta de instrucciones al agente aduanal para revisión humana; la clasificación arancelaria se presenta como «sugerida, la confirma el agente aduanal».

**Tenemos.** **No**. Hay habilidades de cumplimiento genéricas (`compliance-checklist`) [repo].

## A.5 Producción y mantenimiento

**Ritmo.** Plan de producción semanal/diario; cambio de turno con **entrega de turno** (qué pasó, qué quedó pendiente); mantenimiento preventivo por calendario o por medidor; paros y averías atendidos por aviso/orden. En SAP PM, el preventivo recorre: hoja de ruta/lista de tareas, plan de mantenimiento, programación, llamada, orden, ejecución, confirmación, cierre técnico (TECO) y liquidación; una orden puede nacer con o sin aviso; la fecha del cierre técnico recalcula la siguiente fecha del plan [web: SAP Help y SAP Learning]. Flujo de aprobación técnico-planificador y cálculo de OEE desde órdenes: **no verificado**. SAP anuncia agentes para iniciar, filtrar y simular solicitudes de mantenimiento y un agente de planificador de mantenimiento [web].

**Documentos.** Plan de producción, orden de producción, reporte de paro, aviso/orden de mantenimiento, checklist de inspección de equipo, bitácora de turno, registro de refacciones, indicadores (OEE, MTBF, MTTR) [general].

**Sistemas.** SAP PP/PM, MES, SCADA, CMMS (Tractian, Fiix, etc.) [general].

**Quién aprueba.** Jefe de mantenimiento aprueba órdenes; seguridad e higiene autoriza trabajos de riesgo (permisos de trabajo); finanzas, el gasto de refacciones sobre umbral [general].

**Fricciones con IA.** (1) Técnico con guantes y sin escritorio: no teclea. (2) Aviso mal redactado («falla en bomba») que no se puede ordenar. (3) SOP de ejecución en PDF que nadie lee en el momento de la tarea. (4) Riesgo de seguridad: una instrucción equivocada de bloqueo/etiquetado.

**Quick wins.**
- Entrada: nota de voz o foto del equipo y frase libre («la bomba 3 vibra y gotea»). Salida: **borrador de aviso de mantenimiento** (equipo, ubicación técnica si se conoce, síntoma, prioridad sugerida, pregunta de verificación) que la persona confirma; el envío al ERP queda para la fase del perfil SAP PM.
- Entrada: bitácora de turno hablada o escrita. Salida: acta de entrega de turno con pendientes y alertas.

**Tenemos.** **No** (solo `project-plan`, `risk-register`, `incident-postmortem` genéricos) [repo].

## A.6 Calidad e ISO 9001

**Ritmo.** Auditorías internas anuales, revisión por la dirección, acciones correctivas (NC/CAPA) con plazos, control de documentos con versión y vigencia, calibración de equipos [general]. **ISO 9001:2026**: varias fuentes indican publicación el 16 de septiembre de 2026 y transición hasta el 15 de septiembre de 2029, con certificados 2015 válidos mientras tanto [web: TÜV SÜD, LRQA; DNV preveía otoño de 2026; confirmar en ISO/IAF].

**Documentos.** Manual/procedimientos, instrucciones de trabajo, registros, no conformidades, plan de auditoría, informe de auditoría, matriz de riesgos, indicadores de calidad [general].

**Sistemas.** Un gestor documental o carpeta compartida; QMS (Qualio, MasterControl) o Excel [general].

**Fricciones con IA.** El agente **debe usar solo la versión vigente** del procedimiento; citar uno obsoleto es un hallazgo de auditoría. Hoy no marcamos documento «vigente» (brecha 24 de la revisión no técnica) [repo: `docs/competitive-review-2026-12-no-tecnicos.md`].

**Quick wins.**
- Entrada: reporte de no conformidad en texto libre o foto. Salida: ficha NC/CAPA (descripción, causa raíz propuesta con 5 por qués, acción, responsable, fecha).
- Entrada: procedimientos en carpeta. Salida: **lista de brechas** contra los requisitos de la norma (borrador para el auditor interno).

**Tenemos.** Parcial: `sop-writer`, `audit-evidence-list`, `internal-control-test`, rol `internal_auditor` [repo]. **No**: vigencia de documentos, ficha CAPA.

## A.7 Seguridad e higiene

**Ritmo.** Inducción, inspecciones, recorridos, capacitaciones, simulacros, actas de comisión mixta mensuales/bimestrales, investigación de accidentes [general].
Marco México: NOM-030-STPS-2009 (servicios preventivos de seguridad y salud, vigente) y NOM-019-STPS-2011 (comisiones de seguridad e higiene, obligatorias, con representantes de trabajadores y del patrón) [web: DOF, gob.mx]. El detalle de obligaciones del patrón no lo leí: **no verificado**.

**Documentos.** Acta de comisión, checklist de inspección, reporte de incidente/cuasi accidente, permiso de trabajo, matriz de EPP, hoja de datos de seguridad, constancias de capacitación.

**Fricciones con IA.** Es el área donde el error cuesta más: **el agente no debe decidir ni autorizar nada de seguridad**; solo ordena, recuerda y redacta. Los trabajadores temen la vigilancia (WEF) [web].

**Quick wins.**
- Entrada: foto o voz del cuasi accidente. Salida: reporte con campos de la empresa y aviso al responsable; sin juicio de culpa.
- Entrada: acta anterior. Salida: acta de la nueva comisión con acuerdos pendientes y vencimientos.

**Tenemos.** **No** (solo `security-incident-checklist`, que es de TI, y `compliance-checklist`) [repo].

## A.8 Proveedores logísticos y de materiales

**Ritmo.** Evaluación periódica (trimestral o semestral), licitaciones/RFQ por temporada, conciliación de fletes mensual, acuerdos de nivel de servicio [general].

**Documentos.** RFQ, comparativo de cotizaciones, scorecard (entrega a tiempo, calidad, costo), contrato, tarifario, carta de desempeño.

**Quién aprueba.** Compras/operaciones recomiendan; legal y finanzas validan; el cambio de datos bancarios exige llamada de verificación (ya cubierto) [repo].

**Tenemos.** Sí/parcial: `supplier_selection`, `supplier_bank_change`, `supplier-evaluation`, `vendor-comparison`, `rfq-request`, `purchase-order-draft` [repo]. Falta el scorecard alimentado desde datos reales de entrega.

## A.9 Trabajo por turnos y de primera línea (transversal)

- **Dispositivo y canal.** 60 % usa su teléfono personal para trabajar y 8 de cada 10 no instalarían una app de la empresa [web: encuesta Ozaru y Púrpura AI, vinculada a proveedores]. WhatsApp es el canal informal; el 63 % de una encuesta de 850 empleados dice haber compartido datos sensibles en grupos [web: MejorTrato.com.mx vía Forbes]. Consecuencia de diseño: entrar por **enlace/PWA sin instalación**, sin cuenta nueva (acceso por el directorio) y, a medio plazo, un canal de mensajería aprobado por la empresa (**decisión de producto pendiente**: CLAUDE.md excluye Slack y similares; WhatsApp no está mencionado, hay que decidirlo).
- **Relevancia, no resistencia.** En una encuesta de proveedor, solo el 32 % de la primera línea usa IA regular u ocasionalmente frente al 62 % de los de escritorio; la barrera principal es la relevancia [web: Workvivo, sesgo comercial]. Lo que sirve: que el primer uso resuelva una tarea concreta del turno en menos de un minuto.
- **Voz y foto** como entradas principales; texto como excepción [web: afirmación de proveedor, sin evidencia independiente].
- **Conectividad baja.** Almacenes y plantas tienen zonas sin señal [general]. Hoy el service worker nunca guarda datos de negocio por diseño [repo: `frontend/public/sw.js`]: una cola de envío sin conexión exige una decisión de seguridad explícita (qué se guarda cifrado en el dispositivo y por cuánto tiempo).
- **Cómo lo resolvieron despliegues exitosos.** Walmart anuncia convertir documentos de proceso complejos en instrucciones paso a paso dentro de su asistente conversacional (más de 900 000 usuarios semanales); es capacidad anunciada, no resultado medido [web]. No encontré casos verificables de Toyota ni DHL: **no verificado**.

---

# PARTE B. TI / SERVICE DESK

## B.1 Mesa de ayuda

**Ritmo.** Atención continua con niveles N1/N2/N3, SLA por prioridad, guardia (on-call) fuera de horario, reporte semanal/mensual de tickets [general].

**Documentos.** Ticket (solicitante, categoría, servicio/CI, prioridad = impacto × urgencia, descripción, solución, cierre), artículos de la base de conocimiento, catálogo de servicios, guiones de N1 [general].

**Sistemas.** ServiceNow ITSM (agentes de triaje y categorización, investigación y resolución de incidentes, planificación de cambios, informe posterior al incidente, administración de grupos de Microsoft 365; reinicio y arreglos en equipos vía Intune y Jamf) [web: documentación de ServiceNow, versión mezclada]; Jira Service Management con Rovo (agentes de autoservicio desde la base de conocimiento y tickets pasados, asistente de triaje) [web: Atlassian]; Freshservice con Freddy AI Agent Studio (mayo de 2026; agentes sin código, desplegables en Teams, Slack o portales; promoción hasta el 31 de diciembre de 2026; reducción de incidentes de 73 % en un cliente, cifra del proveedor) [web: Freshworks].

**Quién aprueba.** Jefe de la mesa para prioridades; dueño del servicio para solicitudes; aprobación de gerente para accesos/equipo [general].

**Fricciones con IA.** (1) El empleado no sabe qué categoría elegir: pide «no me funciona el correo». (2) Doble sistema: la IA vive en el portal pero el ticket está en el ITSM. (3) La IA que cierra mal un ticket. (4) Evidencia dura sobre desvío (deflection) en empleados: **no encontré**; los porcentajes 75-90 % de restablecimiento de contraseña vienen de una página sin fuente primaria [web: StealthAgents, no confiable]. Gartner: 75 % de los líderes de aplicaciones de TI pilotea o corre algún agente; solo 15 % considera agentes totalmente autónomos [web: SD Times citando a Gartner]; la regla de oro del cliente es poder llegar a una persona (87 % lo exige en servicio al cliente) [web: Gartner, ojo: clientes externos].

**Quick wins.**
- Entrada: texto o captura de pantalla del error. Salida: pasos de autoayuda de la **Ventanilla de TI** con cita al artículo; si no resuelve, **ticket ya redactado** (resumen, categoría, prioridad sugerida, capturas) listo para el ITSM.
- Entrada: exportación semanal de tickets del ITSM (CSV). Salida: temas repetidos, artículos de conocimiento propuestos (`knowledge-base-article`), tickets sin dueño.

**Tenemos.** Parcial: Ventanilla [repo `desk/`], correo por departamento (`channels/`), `knowledge-base-article`, `escalation-summary`. **No**: ningún conector/perfil de ServiceNow, Jira o Freshservice; no hay rol/departamento de TI.

## B.2 Altas, cambios y bajas de accesos (joiner / mover / leaver)

**Ritmo.** Ligado a RR. HH.: alta del empleado (día -5 a día 0), cambio de puesto/departamento, baja (mismo día o antes). Entra Lifecycle Workflows permite programar tareas antes, durante y después del evento; las tareas de baja incluyen deshabilitar la cuenta, quitar grupos y revocar tokens de sesión; requiere licencia Entra ID Governance o Entra Suite [web: Microsoft Learn]. Entra Agent ID y su relación con estos flujos: **no verificado** en esta sesión.

**Documentos.** Solicitud de acceso con justificación, matriz de roles por puesto, aprobación del jefe y del dueño del sistema, acta de baja, certificación periódica de accesos.

**Quién aprueba.** Jefe directo + dueño de la aplicación; para accesos críticos, seguridad de la información; la baja la dispara RR. HH. [general].

**Fricciones.** (1) Un alta es una cadena de 6-10 solicitudes a distintos equipos. (2) Las bajas se retrasan: queda acceso vivo. (3) El jefe aprueba a ciegas «porque sí». (4) Un acceso temporal sin fecha de retiro.

**Quick wins.**
- **Flujo «Alta de empleado, parte de TI»**: entrada = datos de RR. HH. (nombre, puesto, departamento, jefe, fecha); salida = lista de accesos por **plantilla de puesto**, cada uno con aprobador y vencimiento, tarjetas de aprobación al jefe, y resumen para TI. El directorio SCIM ya crea la persona [repo].
- **Flujo «Baja»**: entrada = baja marcada por RR. HH. en el directorio; salida = lista de accesos a retirar (incluidos los de agentes y conectores de esa persona), aprobación de TI y evidencia.
- Habilidad existente `it-access-request-review` aplicada como paso de revisión (mínimo privilegio, conflicto de funciones, vencimiento) [repo].

**Tenemos.** Parcial/sí: SCIM (alta y baja, rol, departamento, jefe) [repo `scim/`], revisión periódica `accessreview/`, `it-access-request-review`, separación de funciones en ERP. **No**: flujo de alta/baja de accesos como flujo de trabajo; plantillas de accesos por puesto; ejecución en Entra/AD (no escribimos en el directorio de la empresa).

## B.3 Gestión de activos y licencias

**Ritmo.** Alta de equipo con la contratación; inventario trimestral; renovación de licencias mensual/anual; recuperación de equipo en la baja [general].

**Documentos.** Inventario de activos (serie, modelo, responsable, ubicación, estado, garantía), acta de entrega/resguardo, matriz de licencias (producto, cantidad comprada, asignada, vencimiento, costo), reporte de licencias sin uso.

**Sistemas.** Intune/Jamf, ServiceNow ITAM/CMDB, Freshservice ITAM (con Device42 integrado) [web], hojas de Excel.

**Fricciones.** Dato de inventario desactualizado; licencias pagadas sin usar; resguardo firmado en papel.

**Quick wins.**
- Entrada: exportación de Intune + matriz de licencias (CSV). Salida: licencias sin uso, equipos sin responsable, vencimientos de los próximos 90 días, **sin tocar nada**.
- Entrada: foto del activo o de la etiqueta. Salida: ficha de activo para el inventario.

**Tenemos.** **No** (`fixed-asset-register` es contable) [repo].

## B.4 Cambios (ITIL 4 «change enablement») y CAB

**Ritmo.** Cambios estándar (preaprobados, de bajo riesgo, automatizables), normales (evaluación de riesgo, aprobación técnica, autorización por el CAB u otra autoridad, ejecución fuera de ventanas de congelamiento) y de emergencia (aprobación expedita o posterior) [web: ServiceNow, Atlassian]. En ITIL 4 la «autoridad de cambio» puede ser una persona, un comité o una regla automática según el riesgo [web, fuentes de proveedores; texto oficial de PeopleCert/AXELOS: **no verificado**]. Reunión de CAB semanal [general].

**Documentos.** Solicitud de cambio (RFC): descripción, motivo, sistemas afectados, plan de implementación, **plan de reversa**, pruebas, riesgo, ventana, comunicación, aprobaciones, resultado.

**Fricciones.** El CAB recibe RFC incompletas; las «reversas» son una línea vacía; el cambio ocurre en la ventana equivocada.

**Quick wins.**
- Entrada: borrador de RFC en texto libre. Salida: RFC completa con **lista de lo que falta** (reversa, pruebas, ventana, sistemas afectados) y agenda del CAB con riesgos ordenados.
- Habilidad existente `change-request` con su plantilla [repo].

**Tenemos.** Parcial: `change-request`, `extapproval/` (que el ticket/CAB decida la aprobación), horario de operación en `controls/hours.go`. **No**: calendario de ventanas de cambio y congelamiento; conexión al ITSM.

## B.5 Incidentes, problemas y guardia

**Ritmo.** Incidente mayor: sala de crisis, comunicados cada 30-60 min, revisión posterior (post-mortem) en 5 días hábiles; guardia rotativa [general].

**Documentos.** Línea de tiempo, impacto, causa raíz, acciones, comunicado a negocio.

**Tenemos.** Parcial: `incident-postmortem`, `escalation-summary`, parada inmediata y congelado por anomalía en `controls/` [repo]. **No**: comunicado de incidente mayor programado ni integración con PagerDuty/ITSM.

## B.6 Seguridad de la información

**Ritmo.** Revisión de accesos trimestral/semestral, gestión de vulnerabilidades mensual, simulacros de incidente, auditorías ISO 27001/SOC 2 [general].

**Tenemos.** Parcial/sí: `accessreview/` (certificación por el líder, con evidencia exportable), `security-incident-checklist`, `data-processing-agreement-review`, `privacy-policy-check`, auditoría con cadena de hashes (`audit/`) [repo]. Brecha reconocida: certificación SOC 2 (proceso, no código) [repo: comparativa 12-09].

## B.7 Onboarding técnico

**Ritmo.** Día 1: equipo, cuenta, correo, VPN, MFA, herramientas del puesto; semana 1: accesos de aplicaciones; 30 días: revisión [general]. Freshservice lo ofrece como «Journeys» y Atlassian con un agente Rovo en acceso anticipado [web].

**Tenemos.** Parcial: flujo `employee_onboarding` (sin pasos de TI) y `onboarding-checklist` [repo]. Falta la **rama de TI** ligada al directorio.

---

## C. Dónde se atoran las dos áreas con la IA y cómo quitarlo

| Fricción | Qué pasa | Cómo se quita sin pedir nada nuevo a la persona |
|---|---|---|
| Frontline sin PC | Almacenista, técnico u operador solo tiene el celular | Entrada por voz y foto en el chat móvil; enlace sin instalación; cuenta vía directorio |
| Doble captura en el ERP | Se anota en papel/WhatsApp y luego se teclea | La IA lee la foto y deja la tabla lista; la persona confirma; exportación o disparo a ERP solo con aprobación |
| Cumplimiento de SOP | El procedimiento está en PDF, nadie lo consulta en el momento | La Ventanilla del área responde «cómo hago X» citando el SOP vigente; importar listas de verificación como pasos tarjeta a tarjeta |
| Actuar con datos equivocados | Un conteo mal leído o una fracción errónea | «Sin dato» en vez de inventar; mostrar archivo/página/celda; confirmación humana en toda escritura; marcar vigencia del documento |
| Ticket confuso | No sabe qué categoría elegir | El empleado describe en lenguaje natural; la IA arma el ticket y lo envía al ITSM de la empresa |
| Aprobador a ciegas | El jefe aprueba un acceso sin contexto | La tarjeta muestra mínimo privilegio, conflicto de funciones y vencimiento |
| Miedo a la vigilancia (frontline) | Piensa que la IA lo mide | Mostrar al trabajador qué se guarda y quién lo ve; sin métricas individuales en la vista de empleado (ya es regla de producto) |

---

## D. Cambios propuestos (implementables)

Cada uno cita lo que ya existe sobre lo que se apoya. Esfuerzo: B = días, M = 1-3 semanas, A = más.

1. **Modo móvil de primera línea (voz + foto + una mano).** Botones «Foto» (`capture="environment"`) y «Voz» (dictado del navegador, texto editable antes de enviar) en `ChatThread.tsx`; pantalla de inicio móvil con 4 accesos por departamento (p. ej. «Reportar un hallazgo», «Contar», «Pedir ayuda a TI»). Apoya en `vision.py`/`imagenorm`. Transcripción de audio en servidor queda como fase 2 (decisión de datos).
2. **Cola de envío con tolerancia a falta de señal.** Guardar localmente solo el borrador (texto/foto del usuario) cifrado, con caducidad corta, y enviarlo al volver la red; nunca datos de negocio devueltos. Requiere ampliar `sw.js` y una decisión de seguridad documentada.
3. **Importador de SOP y listas de verificación.** Subir un PDF/Word/Excel de procedimiento; salida = artefacto `form` o `board` con pasos, responsables y controles, versionado y con dueño. Se publica a la Ventanilla del área. Apoya en `sop-writer`, `artifacts/types.go`, `desk/`.
4. **Vigencia de documentos** (dueño, fecha de revisión, vigente/obsoleto) y que el agente solo cite lo vigente; aviso al dueño cuando vence. Apoya en `docretention/` y `desk/` (publicados).
5. **Ventanilla de TI** como plantilla: departamento TI con su paquete (reinicio de contraseña, VPN, impresoras, solicitud de equipo), documentos publicados y escalamiento a persona con SLA. Apoya en `desk/` y `deptpacks/packs/support.json` como modelo.
6. **Departamento «Tecnología / TI» y rol de agente de Mesa de ayuda** (plantilla `roles/templates/it.json`, paquete `deptpacks/packs/it.json`, 3 idiomas). Hoy no existe.
7. **Flujos «Alta de accesos (TI)» y «Baja de accesos»** ligados al directorio: disparados por el evento SCIM/RR. HH.; plantilla de accesos por puesto; tarjeta de aprobación con mínimo privilegio, conflicto de funciones y vencimiento; evidencia exportable; la ejecución en el sistema la hace TI o el ITSM (no escribimos en Entra/AD en la primera fase). Apoya en `scim/`, `accessreview/`, `extapproval/`, workflows JSON.
8. **Perfil ITSM (ServiceNow, Jira Service Management, Freshservice)** como los de `erpprofiles/profiles.go`: herramientas de lectura/creación de ticket y de cambio, campos canónicos, eventos (`incident.created`, `change.approved`), y **traspaso de ticket**: la IA arma el ticket completo y el ITSM sigue siendo el sistema de registro. Vía el MCP propio de la empresa o API propia (no hay conector nativo).
9. **Perfil SAP MM/WM/PP/PM** (material, existencias, ubicación, aviso y orden de mantenimiento, reservas) como segundo perfil de SAP; herramientas críticas de escritura con tarjeta de aprobación. Los nombres de las herramientas del servidor MCP de cada cliente varían, por eso se reutiliza el clasificador por alias y palabras de `erpprofiles/classify.go`.
10. **Calendario S&OP y calendario operativo del departamento**: eventos recurrentes (pronóstico, pre-S&OP, ejecutivo), tareas con dueño y fecha, y recordatorios; borradores automáticos con disparador horario. Apoya en `triggers/schedule.go` y artefacto `agenda`.
11. **Paquete «Operaciones» ampliado** (más allá de 5 pedidos genéricos): pronóstico base, acta de recibo con discrepancias, hoja de conteo cíclico y calendario ABC, entrega de turno, aviso de mantenimiento, ficha CAPA, reporte de cuasi accidente, scorecard de proveedor logístico. Cada pedido con formulario guiado (campos tipados y archivo), no `{{hueco}}` de texto.
12. **Verificación de carta porte y expediente de comercio exterior** como lista de verificación contra el expediente (factura, lista de empaque, guía), con el catálogo de claves del SAT como dato versionado y avisos de «confirmar con el agente aduanal / el facturador». No emite ni timbra.
13. **Aviso de mantenimiento desde voz/foto** (borrador estructurado) y, en fase 2, creación del aviso en SAP PM con aprobación.
14. **Lectura de tabla desde foto** (hoja de conteo, remisión, etiqueta) con resultado editable y marcado de celdas de baja confianza; exportación a Excel/CSV.
15. **Conciliación de existencias y detección de anomalías en conteo** (diferencias fuera de tolerancia, patrón por zona, por turno) con aviso al supervisor; nunca ajusta inventario.
16. **Calendario de ventanas de cambio y congelamiento**, y agenda de CAB: bloqueo de cambios de agentes en congelamiento; la RFC se valida (reversa, pruebas, ventana). Apoya en `controls/hours.go` y `change-request`.
17. **Inventario de activos y licencias desde CSV** (Intune/ITAM) con reporte de licencias sin uso y vencimientos.
18. **Glosario por departamento** (SKU, ASN, WMS, TMS, OEE, TECO, CAB, RFC, CI, CAPA, NC, EPP, COVE, pedimento...) cargable por la empresa y usado por el agente, además de visible al usuario como tarjeta «¿qué significa?». Tiene que ser editable por el líder del departamento.
19. **Métricas de éxito por área** (ver E) en el tablero del líder, sin métricas individuales en la vista del empleado.
20. **Decisión de canal de mensajería** (Teams y/o WhatsApp Business para frontline): por ahora solo avisos y tarjetas de aprobación en Teams (`notify/messages.go`); una decisión del dueño sobre WhatsApp está pendiente porque CLAUDE.md excluye «Slack, Gmail y similares».

## E. Métricas de éxito propuestas (por área; baseline medido en la semana 0)

Operaciones: tiempo de captura de un conteo o recibo (min por hoja), diferencias detectadas antes del ajuste, exactitud de inventario por ABC, % de avisos de mantenimiento aceptados sin reescribir, entregas con aviso de retraso antes de la fecha, expedientes aduanales devueltos por incongruencia, uso semanal por turno (nocturno y diurno) y % de usuarios de primera línea activos a las 4 semanas.
TI: % de solicitudes resueltas por la Ventanilla sin escalar y % escaladas con razón aceptada, tiempo hasta que un empleado nuevo tiene todos sus accesos, % de bajas con accesos retirados el mismo día, RFC devueltas por incompletas, licencias sin uso detectadas (valor), y calificación del empleado con el pulgar de utilidad existente (`feedback/`).
Regla: medir tiempo ahorrado con la tarifa que fija la empresa (`roi_settings`), igual que ya hacemos [repo: competitive-review no técnicos].

---

## F. Tabla priorizada (impacto × esfuerzo; P1 = hacer ya)

| # | Cambio | Área | Impacto | Esfuerzo | Prioridad | Qué existe hoy |
|---|---|---|---|---|---|---|
| 1 | Modo móvil: voz + foto + accesos de un toque | Ops + TI | Muy alto | B-M | P1 | Adjuntar archivos, visión, PWA |
| 2 | Lectura de tabla desde foto (conteo, remisión, etiqueta) con confirmación | Ops | Alto | M | P1 | Visión sí; salida estructurada no |
| 3 | Ventanilla de TI + departamento y rol de TI con paquete | TI | Alto | B-M | P1 | Ventanilla sí; TI no existe |
| 4 | Flujos alta/baja de accesos ligados al directorio, con aprobación y evidencia | TI | Muy alto | M | P1 | SCIM, accessreview, habilidad |
| 5 | Importador de SOP/listas de verificación a pasos (form/board) | Ops + TI | Alto | M | P1 | `sop-writer`, tipos `form`/`board` |
| 6 | Vigencia de documentos (solo citar vigente) | Ops (calidad) + TI | Alto | B-M | P1 | Retención sí; vigencia no |
| 7 | Paquete Operaciones ampliado con formularios guiados | Ops | Alto | M | P1 | 5 pedidos con `{{huecos}}` |
| 8 | Perfil ITSM (ServiceNow/Jira/Freshservice) + traspaso de ticket | TI | Muy alto | M-A | P1/P2 | MCP propio; ningún perfil |
| 9 | Calendario S&OP y calendario operativo recurrente | Ops | Medio-alto | B-M | P1 | Disparador horario, `agenda` |
| 10 | Aviso de mantenimiento desde voz/foto (borrador) | Ops | Alto | B | P1 | Nada específico |
| 11 | Perfil SAP MM/WM/PP/PM (material, existencias, avisos/órdenes) | Ops | Muy alto | M-A | P2 | Perfil SAP solo de compras/finanzas |
| 12 | Verificación de carta porte y expediente de comercio exterior (checklist) | Ops | Alto (MX) | M | P1/P2 | Nada |
| 13 | Calendario de ventanas de cambio + agenda de CAB + validación de RFC | TI | Medio-alto | M | P2 | `change-request`, `controls/hours.go` |
| 14 | Cola de envío sin conexión (borradores cifrados) | Ops | Alto | M-A | P2 | Service worker sin datos |
| 15 | Glosario por departamento editable | Ops + TI | Medio | B | P1 | Nada |
| 16 | Métricas de éxito por área en el tablero del líder | Ops + TI | Medio-alto | M | P2 | ROI y pulgar de utilidad |
| 17 | Conciliación y anomalías de conteo | Ops | Medio-alto | M | P2 | Nada |
| 18 | Inventario de activos y licencias desde CSV | TI | Medio | B-M | P3 | Nada |
| 19 | Plantillas de acceso por puesto (matriz rol → accesos) | TI | Alto | M | P2 | Matriz no existe |
| 20 | Decisión de canal para primera línea (Teams / WhatsApp Business) | Ops | Muy alto | A + decisión del dueño | P2 | Teams solo avisos |

## G. Lo no verificado (resumen)

- Plantilla de Excel de S&OP con columnas definidas; las columnas de la sección A.1 son de oficio.
- Manhattan y Blue Yonder: la búsqueda no devolvió información.
- Entra Agent ID y su relación con altas/bajas; texto oficial de ITIL 4; texto de la reforma de Reglamento de la Ley Aduanera (23-feb-2026); obligaciones concretas del patrón en NOM-030 y NOM-019; nuevo periodo de transición de Carta Porte mencionado sin año.
- Flujo de aprobación técnico-planificador y cálculo de OEE en SAP PM.
- Cifras de adopción de primera línea y de desvío de tickets: todas de proveedores o sin fuente primaria.
- Casos de Toyota o DHL: no encontrados.
- Fechas de ISO 9001:2026: varias fuentes de certificadoras, falta confirmación de ISO/IAF.
- Todo lo marcado [general] (ritmos, documentos y aprobaciones de oficio) es hipótesis a validar con clientes.

## H. Fuentes

- Carta Porte 3.1: [BBVA](https://www.bbva.com/es/mx/empresas/carta-porte-3-1-que-es-quien-debe-emitirla-y-como-cumplir-con-sus-requisitos/), [Sovos](https://sovos.com/mx/cambios-regulatorios/iva/mexico-el-sat-publico-la-version-3-1-de-la-carta-porte/), [Siempre al Día](https://siemprealdia.co/mexico/fiscal/conoce-cuales-son-ajustes-realizados-al-complemento-carta-porte/), [SAT, preguntas frecuentes (aéreo)](https://www.sat.gob.mx/minisitio/CartaPorte/documentos/PreguntasFrecuentes_Aereo.pdf), [Logistics World](https://thelogisticsworld.com/transporte/como-esta-modificando-la-carta-porte-el-trabajo-de-logisticos-y-transportistas)
- Aduanas: [Anexo 22 RGCE 2026 (SAT)](https://www.sat.gob.mx/minisitio/NormatividadRMFyRGCE/documentos2026/rgce/anexos/Anexo22delasRGCEpara2026.pdf), [PwC, RGCE 2026](https://www.pwc.com/mx/es/impuestos/novedades-fiscales/reglas-generales-de-comercio-exterior-para-2026.html), [PwC, reforma Ley Aduanera](https://www.pwc.com/mx/es/impuestos/novedades-fiscales/decreto-reforma-diversas-disposiciones-ley-aduanera.html), [EY](https://www.ey.com/es_mx/technical/tax/boletines-fiscales/reformas-ley-aduanera-para-2026), [KPMG](https://kpmg.com/mx/es/tendencias/2025/11/flash-reformas-a-la-ley-aduanera.html), [Bloomberg Línea](https://www.bloomberglinea.com/latinoamerica/mexico/diputados-aprueban-reforma-a-ley-aduanera-con-mas-carga-y-control-para-agentes-aduanales/), [Reglamento (Diputados)](https://www.diputados.gob.mx/LeyesBiblio/regley/Reg_LAdua_ref01_23feb26.doc)
- S&OP: [Actio](https://actiosoftware.com/es/los-5-pasos-del-sop), [Ofima](https://www.ofima.com/?p=30486), [Oracle](https://www.oracle.com/es/scm/supply-chain-planning/sales-operations-planning/s-and-op/), [SAP](https://www.sap.com/brazil/resources/sop-sales-and-operations-planning)
- SAP y cadena de suministro 2026: [SAP News, cadena más autónoma](https://news.sap.com/2026/05/more-autonomous-supply-chain), [SAP Connect, asistentes y agentes Joule](https://news.sap.com/?p=247817), [resumen de IA Q3 2026](https://news.sap.com/2026/10/ai-release-highlights-q3-2026/), [SAP Learning, mantenimiento preventivo](https://learning.sap.com/courses/exploring-business-processes-in-sap-s-4hana-asset-management-es/descripcion-del-mantenimiento-preventivo), [SAP Help, planes de mantenimiento](https://help.sap.com/saphelp_46c/helpdata/es/3c/abb1c5413911d1893d0000e8323c4f/content.htm)
- Conteo cíclico: [Tractian](https://tractian.com/es/glosario/cycle-count), [Cleverence](https://www.cleverence.com/articles/business-blogs-es/how-to-cycle-count-distribution-step-step-methods-tools-best-4729/) (ambas con sesgo comercial)
- ISO 9001:2026: [TÜV SÜD](https://www.tuvsud.com/es-es/servicios/auditoria-certificacion-sistemas-gestion/iso-9001-gestion-sistema-calidad/iso-9001-revision), [LRQA](https://www.lrqa.com/es-es/ultimas-noticias/revision-actualizacion-iso-9001-fecha-publicacion-confirmada/), [DNV](https://www.dnv.com/ar/news/2026/nueva-edicion-iso-9001/)
- Seguridad e higiene: [NOM-030-STPS-2009](https://www.gob.mx/cms/uploads/attachment/file/138735/NOM-030-STPS-2009.pdf), [NOM-019-STPS-2011](https://www.gob.mx/cms/uploads/attachment/file/680129/NOM-019-STPS-2011.pdf), [guía informativa NOM-030](https://www.gob.mx/cms/uploads/attachment/file/807414/GUIA_INFORMATIVA_NOM-030_vf.pdf)
- Primera línea: [Workvivo, brecha de IA](https://www.workvivo.com/blog/announcing-workvivo-hq-and-the-frontline-ai-gap-report), [Foro Económico Mundial](https://www.weforum.org/stories/2025/10/ai-frontline-workforce), [Xataka México, WhatsApp en el trabajo](https://www.xataka.com.mx/empresas-y-economia/whatsapp-oficina-millones-mexicanos-mayoria-trabajadores-usa-para-coordinar-su-trabajo), [Publimetro](https://www.publimetro.com.mx/noticias/2026/07/08/trabajadores-mexicanos-ya-usan-whatsapp-para-laborar-pero-muchas-empresas-aun-no-lo-formalizan/), [Walmart](https://corporate.walmart.com/news/2025/06/24/walmart-unveils-new-ai-powered-tools-to-empower-1-5-million-associates/)
- ITSM: [ServiceNow, IA agéntica en Now Assist for ITSM](https://www.servicenow.com/docs/r/zurich/release-notes/now-assist-for-itsm-rn.html), [ServiceNow, tipos de cambio](https://www.servicenow.com/docs/r/it-service-management/change-management/change-types.html), [Atlassian, IA en JSM](https://www.atlassian.com/software/jira/service-management/features/itsm/ai), [Atlassian, recapitulación Team 25](https://community.atlassian.com/forums/discussion/3013875/team-25-recap-new-ai-capabilities-in-jira-service-management), [Atlassian, gestión de cambios](https://www.atlassian.com/itsm/change-management), [Freshworks, lanzamiento mayo 2026](https://www.freshworks.com/theworks/company-news/may-2026-launch), [Freshservice, AI Agent Studio](https://support.freshservice.com/support/solutions/articles/50000012643-introduction-to-ai-agent-studio-in-freshservice), [Microsoft Learn, plantillas de Lifecycle Workflows](https://learn.microsoft.com/en-us/entra/id-governance/lifecycle-workflow-templates), [SD Times](https://sdtimes.com/agentic-ai/ai-agents-are-taking-over-the-service-desk-the-humans-arent-leaving/), [Gartner, 2026-08-04](https://www.gartner.com/en/newsroom/press-releases/2026-08-04-gartner-survey-finds-87-percent-of-customers-say-companies-using-genai-for-customer-service-must-provide-access-to-a-human-agent0)
