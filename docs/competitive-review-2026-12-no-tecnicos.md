# Revisión competitiva 2026-12 (13 dic): lo que hace que un empleado NO técnico adopte y confíe, y lo que el corporativo exige para comprar

Fecha: 2026-12-13. Complementa (no repite) `competitive-review-2026-12-corporativo.md`, `auditoria-negocio/2026-12-09-comparativa-lideres-y-logica-por-departamento.md` y `plans/2026-12-09-siguiente-sesion-olas.md`. No se recomienda nada de lo que esos documentos o la lista del encargo ya dan por construido o en construcción.

Convenciones de verificación:
- [oficial-leída] página del proveedor abierta con WebFetch en esta sesión.
- [oficial-resumen] página del proveedor citada en un resultado de búsqueda, no abierta entera.
- [terceros] prensa, blogs, analistas, foros.
- [no verificado] no pude confirmarlo; se dice cuál es el hueco.
- Nuestro estado: **sí** / **parcial** / **no**, con ruta de archivo; «no» significa que busqué (grep) y no apareció.

Límites honestos: la búsqueda solo devuelve resúmenes y es de EE. UU.; las fechas de 2026 salen de notas de versión y blogs de los proveedores y varias están en «vista previa». No probé ningún producto. Las notas de versión de OpenAI las leí solo en sus primeros 100 000 caracteres (hay 205 000). No se encontró ningún estudio serio que aísle qué hace que un empleado no técnico use IA a diario; lo que hay son informes de proveedores y prensa (ver área 4).

---

## 1. Resumen ejecutivo (10 líneas)

1. Los tres grandes ya **no compiten por el chat sino por estar dentro de la herramienta donde trabaja la persona**: Copilot dentro de Word/Excel/PowerPoint, ChatGPT con complementos de Excel, PowerPoint y Word (Word llegó el 2026-09-17) y `@ChatGPT` en Teams y Slack (2026-09-29), Claude con complementos de Excel, Word, PowerPoint y Outlook, Gemini dentro de Docs/Sheets/Gmail. Nosotros no estamos en ninguna de esas superficies: es la brecha de adopción más grande.
2. **Entregables reales de Office**: todos generan o editan .docx/.xlsx/.pptx (Claude y ChatGPT Work también PDF). Nosotros editamos docx y xlsx en su sitio (`officedoc/`), exportamos docx/xlsx, **pero no creamos ni editamos PowerPoint** y no hacemos cambios con control de cambios (redlines) en Word.
3. **Tareas programadas y compartidas** son ya estándar para el usuario de oficina (ChatGPT Work: tareas programadas, compartidas por equipo y por webhook; Copilot: indicaciones recurrentes; Notion: agentes por horario). Tenemos el motor (`triggers/`), pero lo configura un administrador, no el empleado desde el chat.
4. **Confianza visible**: el estándar de oficio es aprobar cada acción con vista previa (Copilot Cowork), poder pausar/cancelar, ver fuentes bajo la respuesta (ChatGPT, desde 2026-06-25, también para memoria) y citas en artefactos (Glean, 2026-07). Nosotros tenemos mejor gobierno que ellos, pero **no mostramos al empleado la fuente exacta (archivo, página, celda)**; «Fuentes por entregable» figura como NO empezado en el plan del 09-12.
5. **Adopción**: Microsoft ofrece comparativas (entre cohortes internas y contra empresas similares) y panel de agentes; Glean, horas ahorradas y tendencia de opiniones. Tenemos horas estimadas con la tarifa que fija la empresa (`roi_settings`, honesto), pulgar de utilidad y capacitación certificada; faltan comparativas entre departamentos, avisos de uso y el rol de «campeón» con sus propias cifras.
6. **Biblioteca de pedidos**: Microsoft publica prompts a toda la empresa (GA 2026-06) con «me gusta». Tenemos publicar/proponer/archivar y conteo de usos (`requestlib/`); el salto real para no técnicos es **formulario guiado** (campos tipados, listas, adjuntar archivo) en vez de `{{huecos}}` de texto.
7. **Flujos por departamento «bien hechos»** (cierre, conciliación, contratos, RR. HH.): lo que distingue a los que se usan es que el agente entrega un artefacto con **excepciones, estado y revisión**, no un borrador. Microsoft ya tiene un agente de conciliación que arranca desde Excel y enruta lo no resuelto; Anthropic y Ironclad, revisión de contratos con playbook y cambios nativos.
8. **Compras**: todos los proveedores serios publican SOC 2 Tipo II e ISO 27001 (ChatGPT Enterprise; Writer también 27701 y 42001; Anthropic, ISO 42001) y regiones de residencia (ChatGPT: 10 regiones para datos en reposo, pero inferencia local solo en UE, EE. UU. y EAU; Copilot: procesamiento en el país aún por llegar). **No tenemos ninguna certificación ni informe de accesibilidad (VPAT)**; es el bloqueo de compra n.º 1 y es proceso, no código.
9. Oportunidad de oro: OpenAI está **desactivando la creación de GPTs personalizados** en algunos espacios Enterprise (corte 2026-10-26) [oficial-leída, resumen]; quien tenga GPTs necesita migrarlos. Ninguna herramienta de migración visible de nadie (búsqueda sin resultados).
10. Recomendación: seis apuestas en este orden: (a) certificación SOC 2 y página de estado/SLA, (b) presencia en Teams/Outlook y complementos de Office, (c) PowerPoint y cambios con control de cambios, (d) fuentes exactas visibles por respuesta y entregable, (e) tareas programadas desde el chat y formularios guiados, (f) accesibilidad (modo lista de la oficina 3D + VPAT).

---

## 2. Tabla de brechas priorizadas

Prioridad = impacto × esfuerzo: **P1** = impacto alto y esfuerzo bajo/medio (hacer ya); **P2** = alto impacto, esfuerzo alto (planificar); **P3** = impacto medio; **P4** = vigilar. Esfuerzo a ojo: B bajo (días), M medio (1-3 semanas), A alto (meses o proceso externo).

| # | Brecha | Quién la tiene | ¿Nosotros? | Impacto | Esfuerzo | Prio |
|---|---|---|---|---|---|---|
| 1 | Informe SOC 2 Tipo II / ISO 27001 (y 42001) | ChatGPT Ent., Anthropic, Writer, Glean, Dust | **No** (sin documento; `docs/seguridad-datos-y-retencion.md` es técnico) | Crítico (bloquea compra) | A (6-12 meses; empezar Tipo I) | P2 (iniciar ya) |
| 2 | Presencia en Teams: `@agente` en canal/chat y aprobar desde el mensaje | ChatGPT (Teams/Slack 2026-09-29), ServiceNow EmployeeWorks, Salesforce/Slack | Parcial: solo avisos y aprobación con tarjeta (`notify/messages.go` `TeamsPayload`); CLAUDE.md excluye Slack; hay `slackapp/` | Alto | M-A | P1/P2 |
| 3 | Complementos de Word, Excel, PowerPoint y Outlook | Microsoft (nativo), ChatGPT (Word/Excel/PPT), Claude (Excel/Word/PPT/Outlook) | **No** | Alto | A | P2 |
| 4 | Crear y editar PowerPoint con la plantilla de la empresa | ChatGPT for PowerPoint (GA 2026-07-06), Claude (habilidad pptx), Glean (mezclar diapositivas) | **No**: `officedoc/edit.go:123` rechaza `.pptx`; exportación solo docx/xlsx (`artifacts/export.go`) | Alto (ventas, dirección) | M | **P1** |
| 5 | Cambios con control de cambios y comentarios nativos en Word (redline) | Claude for Word, Copilot, Ironclad | **No**: `officedoc/edit_docx.go` reemplaza texto en su sitio sin control de cambios | Alto (Legal) | M | **P1** |
| 6 | Fuente exacta (archivo, página, celda) visible en cada respuesta y entregable | Glean (citas en artefactos, 2026-07), ChatGPT (fuentes bajo respuesta y memoria, 2026-06-25), Claude (API de citas por pasaje) | **Parcial**: marcadores de página y `Page` en `drive/chunksearch.go`; «Citada por» en `evidence/`; **«Fuentes por entregable» no empezado** (plan 09-12) | Muy alto (confianza) | M | **P1** |
| 7 | Tareas programadas y compartidas creadas por el empleado desde el chat | ChatGPT Work (2026-07-09, 08-25, 09-29), Copilot (indicaciones recurrentes), Notion (agentes) | **Parcial**: `triggers/schedule.go` (administrador); el chat no las crea | Alto | M | **P1** |
| 8 | Formularios guiados en lugar de prompts | Copilot Studio (tarjetas adaptables), Workspace Studio, Writer (playbooks) | **Parcial**: `requestlib` con `{{hueco}}`; existe artefacto `form` (`artifacts/types.go`) | Alto | B-M | **P1** |
| 9 | Extracción de campos de archivos a tablas, con agente asignado a una carpeta y registro de ejecuciones | Box Extract (agentes por carpeta, historial de ejecuciones) | **Parcial**: `artifacts/statement_import.go`, disparadores por eventos; sin «carpeta vigilada» | Alto (CxP, Legal, RR. HH.) | M | **P1** |
| 10 | Accesibilidad: VPAT/informe de conformidad (WCAG, EN 301 549) y alternativa al 3D | Google publica VPAT de Gemini en Workspace (2025-10) | **No** informe; 272 archivos con `aria-` en `frontend/src`; sin auditoría | Alto (compras públicas y UE) | M | **P1** |
| 11 | Página de estado, SLA contractual y política de soporte | Estándar en todos [no verificado el texto de cada SLA] | **No** (solo `docs/runbooks/gmail-live-checklist.md`) | Alto | B | **P1** |
| 12 | Residencia de datos por región (y procesamiento de IA en la región) | ChatGPT (10 regiones; inferencia solo UE/EE. UU./EAU), Gemini (multi-regiones US/UE y regiones por país), Copilot (en el país, por llegar) | **Parcial**: holding, BYOK, retención cero (`dataguard/`, `holding/`); no vi selector de región de despliegue | Alto | A | P2 |
| 13 | Análisis de hojas de cálculo con método visible (para no técnicos) | ChatGPT (complemento «Data», 2026-09-10), Copilot Analyst, Dust (consulta de tablas), Glean (Python/SQL) | **Parcial**: `artifacts/calc.go`, `sandbox/`; falta mostrar «cómo lo calculé» | Alto | M | P1 |
| 14 | Agente de conciliación con lista de excepciones, estado y enrutamiento | Microsoft Account Reconciliation Agent (desde Excel, por evento o calendario) | **Parcial**: `workflows/month_close.json`, SoD, ERP vía MCP; sin motor de emparejamiento ni lista de excepciones con estado | Alto (Finanzas) | M-A | P2 |
| 15 | Playbook de cláusulas de la empresa para revisar contratos | Ironclad (agente para Word con playbook), Claude plugin legal (en Cowork) | **Parcial**: `workflows/contract_review.json`; sin biblioteca estructurada de posturas | Alto (Legal) | M | P1 |
| 16 | Voz (dictado y conversación), también con archivos y proyectos | ChatGPT (2026-07-23, 08-07, 09-23), Glean (iOS) | **No** (sin `SpeechRecognition` ni transcripción de voz en el chat) | Medio-alto (móvil, campo) | B (dictado en navegador) | P1 |
| 17 | Pausar/reanudar/cancelar una tarea larga con panel de avance y carpeta de salidas | Copilot Cowork (preview) | **Parcial**: pausa por agente, «Detener todo» (`controls/`); no por tarea | Medio | M | P3 |
| 18 | Comparativas de adopción (entre departamentos y contra empresas similares) y avisos de uso | Microsoft (Copilot Dashboard, benchmarks, 2026-02), Glean (tendencia de opiniones) | **Parcial**: uso agregado, ROI (`roi_settings`), pulgar (`feedback/`); sin comparativa ni empujones | Medio-alto | M | P3 |
| 19 | Rol de «campeón» con sus propias cifras y cobertura | Microsoft (guía de campeón), Writer (35 % de jefes son campeones [terceros]) | **Parcial**: hito «campeones capacitados» en `rollout/rollout.go:44`; sin panel | Medio | B | P1 |
| 20 | Señales de revisión en el entregable («sin fuente», «calculado» o «leído») | Nadie con confianza calibrada verificada [no verificado]; Writer muestra acciones en lenguaje claro | **No** | Alto (diferenciador) | B-M | P1 |
| 21 | Lenguaje claro de lo que hizo el agente (traza para no técnicos) | Writer (descripciones en lenguaje claro y SQL), Copilot Cowork (vista previa) | **Parcial**: `sessiontrace/`, `/trazas` | Medio | B | P3 |
| 22 | Herramienta de migración (GPTs, prompts, agentes de otras plataformas) | Nadie visible; ChatGPT desactiva GPTs nuevos (corte 2026-10-26) | **Parcial**: registro de agentes externos (`extagents/`); sin importador de GPTs/prompts | Medio-alto (oportunidad) | M | P3 |
| 23 | OCR de documentos escaneados con citas | Box Extract (OCR; inglés, japonés, coreano, chino, cirílico); Claude no cita PDF escaneados | **Parcial**: detección `scanned` y páginas como imagen (`pdftext/`, `drive/vision.go`); sin OCR estructurado ni cita | Medio-alto (CxP, Legal) | M | P3 |
| 24 | Vista de conocimiento vigente: dueño, fecha de revisión, «vigente/caducado» | Box Hubs (colecciones curadas) [freshness explícita no verificada] | **Parcial**: retención por tipo (`docretention/`); sin vigencia por documento | Medio | B-M | P3 |
| 25 | Idiomas del producto y de la respuesta | Copilot Researcher 37 idiomas, Analyst 8 [oficial-resumen] | **Parcial**: es/en/pt (`frontend/src/lib/i18n/`) | Medio | M | P4 |

Otras filas que ya tenemos y se verificaron en esta sesión (para no volver a proponerlas): proyectos y biblioteca de archivos (`/biblioteca`, `/files`), comentarios y propuestas con aceptación humana (`artifacts/collab.go`), deshacer en archivos por restauración de versión (`drive/edit.go`), vista de páginas de PDF (`drive/vision.go`), pulgar de utilidad (`feedback/`), biblioteca de pedidos con publicar/proponer (`requestlib/`), PWA con notificaciones push (`frontend/public/sw.js`), capacitación con certificado (`academy/`), horas ahorradas estimadas (`roi_settings`, migración 796), delegación de administración (roles, funciones de dirección), tenants de prueba/ensayo (`rehearsal`, `employeetest`, `promotion/`, `demodata/`).

---

## 3. Detalle por área

### 3.1 Archivos y conocimiento

**Qué hace el mercado (hechos verificados)**
- **Archivos reales, no texto en el chat.** Claude crea y edita Excel, documentos Word, PowerPoint y PDF; se bajan o se guardan en Google Drive; disponible para Team y Enterprise, con controles de red y salida; el propio proveedor advierte que da acceso a internet al crear archivos y recomienda vigilar el chat [oficial-leída: claude.com/blog/create-files]. ChatGPT Work (2026-07-09) produce documentos, hojas, presentaciones y «Sites»; hay complementos de PowerPoint (GA 2026-07-06), Excel y Word (2026-09-17) [oficial-leída: notas de versión de OpenAI]. Copilot hace cambios en archivos con razonamiento («Agent Mode», integrado en la versión general): Word (nov. 2025), Excel web (dic. 2025), PowerPoint (feb. 2026) [oficial-resumen].
- **Biblioteca de archivos reutilizables**: ChatGPT lanzó «Library» (2026-06-11) con control del propietario sobre la referencia automática, y compartir archivos y carpetas (2026-09-09) [oficial-leída]. Copilot Notebooks reúne archivos, páginas, PDF, reuniones, correos, sitios de SharePoint y OneNote y genera documentos, presentaciones y guías (lanzamiento escalonado desde marzo 2026, sin UE ni Reino Unido) [oficial-resumen, deck de abril 2026].
- **Búsqueda con permisos vivos**: Box evalúa los permisos de Box al momento de la consulta; el agente solo ve lo que la persona puede ver [oficial-resumen]. ChatGPT sustituyó los conectores sincronizados administrados por aplicaciones en tiempo real para Drive, SharePoint y Teams, y dejó de ofrecer sincronización individual desde 2026-08-10 [oficial-leída]. Esto confirma la dirección «sobre la marcha, con los permisos de cada persona» que ya seguimos (OAuth por persona en construcción).
- **Extracción masiva**: Box Extract (agentes estándar y mejorados según el tamaño del archivo; agentes asignados a carpetas que se disparan al llegar contenido; OCR; plantillas de metadatos generadas con IA a partir de ejemplos). Limitación de Box: si a la persona se le bajan los permisos tras asignar la carpeta, la extracción corre pero no se registra [oficial-resumen]. Solo en el plan Enterprise Advanced.
- **Citas**: la API de Claude cita pasajes de PDF y texto; **no puede citar PDF escaneados ni imágenes dentro de PDF**; no mezcla documentos con y sin citas en una petición [oficial-resumen: platform.claude.com/docs/.../citations]. Glean enlaza sus artefactos a las fuentes (2026-07-15) [oficial-leída]. ChatGPT muestra bajo una respuesta personalizada qué chats o memorias se usaron (2026-06-25) [oficial-leída].
- **Análisis de hojas**: ChatGPT (complemento «Data» en Work, 2026-09-10: análisis, tableros e informes a partir de datos de negocio conectados) [oficial-leída]; Copilot Analyst (8 idiomas, 25 consultas combinadas al mes con Researcher por licencia) [oficial-resumen]; Dust (el agente convierte la pregunta en SQL sobre tablas de CSV, hojas o almacenes) [oficial-resumen]; Glean (chat de analítica con Python y SQL) [oficial-resumen].
- **Coedición**: el patrón dominante para entregables de IA es el de propuesta y aceptación; la coedición en tiempo real la dan Docs/Office. No encontré a nadie que ponga cursores en vivo entre persona y agente en un archivo.

**Dónde estamos**
- Sí: versiones, restauración, diferencia de texto (`drive/diff.go`), edición de docx/xlsx en su sitio (`officedoc/edit_docx.go`, `edit_xlsx.go`, límite de 50 operaciones y fórmulas solo SUM/AVERAGE), PDF con marcadores de página y rangos (`pdftext/`), visión de páginas, comentarios anclados y propuestas con aprobación humana y fusión de tres vías (`artifacts/collab.go`, `merge.go`), plantillas (`officetemplates/`, `artifacts/templates.go`), indexación semántica (`docindex/`), SharePoint/Drive con permisos de cada persona (`extdocs/`), importación desde enlace (`linkimports/`), retención por tipo (`docretention/`).
- No: PowerPoint (crear/editar), control de cambios en Word, citas de celda, OCR estructurado, vigencia por documento, «carpeta vigilada».

**Recomendaciones (en orden)**
1. **Fuentes exactas visibles** (fila 6). Cada afirmación del agente enlaza a archivo + versión + página (PDF) o hoja + rango (Excel). Ya tenemos marcadores de página y la lista de lo leído por tarea (`evidence`); falta guardarlo estructurado y pintarlo (el plan 09-12 ya lo describe para entregables financieros; amplíese a todo el chat). Limitación a decir al usuario: en PDF escaneado la cita es a la página, no al pasaje (Claude tiene el mismo límite).
2. **PowerPoint** (fila 4): generar desde una plantilla de la empresa (ventas, dirección, RR. HH. lo piden primero). Esfuerzo medio con un empaquetador OOXML como el de docx (`officedoc/docx.go`); la edición en su sitio de `.pptx` puede ser solo «reemplazar texto de la diapositiva N» al inicio.
3. **Control de cambios en Word** (fila 5): escribir `w:ins`/`w:del` con autor «Agente X» y comentarios; la persona acepta o rechaza en Word. Encaja con nuestra regla de que un humano decide la propuesta (`artifacts/collab.go`).
4. **Carpeta vigilada** (fila 9): disparador «llegó un archivo a la carpeta» (nuestros disparadores por eventos ya existen) que ejecuta una extracción con plantilla de campos y deja una tabla con registro de ejecuciones. Es el caso de más valor para Cuentas por pagar (facturas), Legal (contratos) y RR. HH. (CV, hojas de vida).
5. **Análisis de hoja con método visible** (fila 13): junto al resultado, «qué columnas usé y qué cálculo hice», reproducible con un clic. Es lo que convierte un número en algo que Finanzas acepta.
6. Vigencia por documento (fila 24): dueño + fecha de revisión + etiqueta «vigente/por revisar» que el agente respeta al citar; hoy nadie la ofrece de forma verificada, así que es diferenciador barato.
7. Coedición en vivo: **no** priorizar; el patrón de propuesta es más seguro para entregables del agente.

### 3.2 UX diaria para no técnicos

**Qué hace el mercado**
- **Presencia**: `@ChatGPT` en Slack y Teams para Enterprise (2026-09-29) [oficial-leída]; EmployeeWorks (Moveworks + ServiceNow) disponible en Teams, Slack y navegador, GA 2026-02-26 [oficial-resumen]; Slackbot de Salesforce con acciones y cliente MCP [oficial-resumen]; Copilot es nativo en Office; Gemini, en Gmail/Docs/Sheets/Chat.
- **Biblioteca de prompts**: Copilot Prompt Gallery con «me gusta», compartir por enlace o por equipo de Teams y **publicación para toda la empresa (GA 2026-06)** [oficial-resumen; foros reportan fallos, terceros]. Glean: plantillas de agentes y biblioteca de prompts [oficial-resumen].
- **Guiado sin prompts**: Copilot Studio recoge datos con tarjetas adaptables y aprobaciones en Teams y Outlook [oficial-resumen]; Workspace Studio (Google, desde 2026-03-19): se describe la tarea en lenguaje natural y se genera el agente, con plantillas (resumen diario de correo no leído) [oficial-resumen]; Writer: «Skills» y «Playbooks» creados en lenguaje natural por personas no técnicas (marzo 2026) [oficial-resumen]; Salesforce: constructor conversacional [oficial-resumen].
- **Tareas programadas**: ChatGPT Work: programadas, por disparador o monitor de cambios (2026-07-09); compartidas y por webhook (2026-08-25); tareas de equipo (2026-09-29) [oficial-leída]. Copilot Cowork: las indicaciones recurrentes piden aprobación al crearlas para poder correr sin supervisión [oficial-resumen]. Notion: agentes con horario o disparador, con créditos desde 2026-05-04 [oficial-resumen]. Glean: agentes que corren al cambiar el contenido (Jira, Salesforce, Gong) [oficial-leída].
- **Voz**: ChatGPT (con archivos y Proyectos, plugins y Work en voz); Glean (acceso directo de iPhone) [oficial-leída].
- **Móvil**: ChatGPT Codex en iOS; Glean en iOS; no vi detalle de la experiencia móvil de Copilot (no verificado).
- **Capacitación en el producto**: Microsoft (guías para «usuario de IA», «campeón de IA», «TI» de Cowork) [oficial-resumen]; Notion (Academy y plantillas de agentes) [oficial-resumen]. En ninguno vi certificado verificable (consistente con la revisión anterior).
- **Multilingüe**: Copilot Researcher en 37 idiomas, Analyst en 8 [oficial-resumen].

**Dónde estamos**
- Sí: chat con una sola entrada (`/asistente`), biblioteca de pedidos con publicar/proponer (`requestlib/`), «Necesita tu atención» y resumen de ausencia (`needsyou/`, `away/`), notificaciones push y PWA (`frontend/public/sw.js`, `manifest.webmanifest`), correo de entrada por departamento y widget de intranet (`channels/`), capacitación con certificado (`academy/`, `/capacitacion`), tour y asistente de alta (`components/onboarding`), interfaz en es/en/pt.
- Parcial: programación solo desde ajustes de administración; formulario guiado limitado a huecos de texto; Teams solo de salida.
- No: voz, complementos de Office, `@agente` en Teams, programación desde el chat.

**Recomendaciones**
1. **Tareas desde el chat** (fila 7): «cada lunes a las 8 resúmeme las facturas vencidas» crea un disparador con el permiso de la propia persona, con aprobación al crearlo (el modelo de Cowork), límite de frecuencia (ya hay `MinScheduleGapMinutes`), y compartible con el departamento por el líder. Reutiliza `triggers/`.
2. **Formularios guiados** (fila 8): extender `requestlib` para que cada `{{hueco}}` tenga tipo (texto, fecha, lista, archivo de la biblioteca, persona, importe) y se vea como un formulario; el líder define las listas. Es el cambio con mejor relación esfuerzo/adopción para Finanzas, RR. HH. y Legal, que no saben escribir prompts.
3. **Dictado** (fila 16): botón de micrófono en `/asistente` con reconocimiento del navegador (esfuerzo bajo; sin guardar audio por defecto, con aviso a quien lo use por privacidad). Conversación por voz completa, después.
4. **Teams** (fila 2): bot que recibe `@agente`, contesta en el hilo y lleva las aprobaciones; reutiliza el enrutador del chat (`channels/` ya dice «se enruta exactamente como el chat de esa persona»). **Decisión del dueño pendiente**: CLAUDE.md deja fuera Slack/Gmail; Teams/Outlook no están nombrados y son donde trabaja un corporativo con Microsoft 365.
5. Complementos de Office (fila 3): lo más caro; hacerlo después de PowerPoint y Word con cambios, y empezar por una barra lateral de Word/Excel que llame a la misma API.
6. Idiomas: añadir francés y alemán solo si hay un cliente que lo pida; mejor asegurar que el agente responda en el idioma de quien escribe.

### 3.3 Flujos por departamento que la gente sí usa

**Qué dice la evidencia**
- **Finanzas**: Microsoft publica un agente de conciliación que se inicia desde Excel, corre por evento (subida de archivo) o calendario, detecta huecos, asientos no registrados y diferencias de moneda, lleva el estado y enruta lo no resuelto; describe agentes con «lógica de revisión, controles y trazabilidad» incorporados [oficial-resumen]. No encontré fuente oficial de un agente de cuentas por pagar de Microsoft (no verificado).
- **Legal**: Claude para Word aplica cambios como control de cambios nativo [terceros, notas de prensa]; los comandos por cláusula están en un complemento legal de Cowork, separado del de Word a septiembre 2026 [terceros: gc.ai]; todo exige revisión de abogado [terceros]. Ironclad: agente de revisión para Word basado en el playbook del equipo legal y en el sistema de registro de contratos [terceros]. La disponibilidad de Claude para Word difiere según la fuente (GA frente a beta).
- **RR. HH.**: la selección y el filtrado de candidatos es de alto riesgo en el reglamento europeo de IA; la supervisión humana no basta si la IA ordena, puntúa o filtra; el cliente que implanta debe conservar los registros al menos 6 meses; las fechas de aplicación difieren entre fuentes (2026-08-02 frente a 2027-12-02 por la propuesta de aplazamiento) [terceros: Morgan Lewis, Seyfarth, Faegre Drinker]. Esto ya está recogido en la categoría «decisiones sobre personas» (en construcción).
- **Ventas / atención**: Agentforce Voice (teléfono, idiomas fr, it, de, es, pt, ja) y Slackbot [oficial-resumen]; nuestra decisión del 2026-11-24 deja voz saliente apagada.
- **«Bien hecho» se resume en tres rasgos comunes**: arranca donde ya trabaja la persona (Excel, Word, Teams), entrega un artefacto con estado y excepciones (no un texto), y registra quién revisó.

**Dónde estamos**
Tenemos catálogo de 15 flujos (`catalog/data/workflows/*.json`), reglas financieras (`finrules/`), SoD, firmas, ERP vía MCP, periodos cerrados. La brecha frente a Microsoft no es de gobierno sino de **entregable especializado**: no existe un objeto «conciliación» con partidas emparejadas, no emparejadas y su estado.

**Recomendaciones**
1. **Objeto «conciliación»** (fila 14) como artefacto de tabla con columnas fijas (partida, origen A, origen B, diferencia, estado, responsable, nota) y las reglas de emparejamiento visibles; el agente propone, el contador aprueba excepciones (SoD ya existe).
2. **Playbook de cláusulas** (fila 15): biblioteca por empresa (cláusula, postura aceptable, alternativa, escalamiento), versionada y aprobada por Legal; el agente la cita al marcar un contrato y produce redline (fila 5).
3. **Alta de empleado**: sin brechas nuevas frente a lo investigado; mantener la verificación de datos bancarios y el límite de sistemas del plan 09-12.
4. **Atención al cliente**: no se investigó a fondo; evitar nuevos desarrollos hasta que haya un cliente que lo pida (voz está apagada por decisión).

### 3.4 Adopción y valor

**Qué hace el mercado**
- Microsoft: Copilot Dashboard con **comparativas** entre cohortes internas y contra empresas similares (cifras calculadas con modelos aleatorizados, según [terceros: The Register]); panel de agentes (2026-02) con créditos usados y adopción por persona; «puntuación de adopción de IA» en el centro de administración con comparación entre iguales [oficial-resumen]. Requiere 50 licencias de Viva Insights o 1 de Copilot para procesar los datos [oficial-resumen]. No encontré una medida de ROI de negocio en 2026 en Microsoft (hueco de la búsqueda).
- Glean: tablero de agentes con adopción, usos principales, **horas ahorradas estimadas** y tendencia de opiniones (anunciado mayo 2026; no queda claro si es GA) [oficial-resumen]; límites mensuales por persona y por agente; controles de modelo por departamento (2026-07) [oficial-leída].
- ChatGPT: analítica movida a «Uso y perspectivas» con exportación por persona (2026-10-23); historial de 120 días [oficial-leída].
- Campeones y bibliotecas: según un artículo de MarketScale, el uso con apoyo de pares es aproximadamente el doble que el impuesto desde arriba, citando investigación que no pude verificar [terceros, **no verificado**]; un estudio de Writer (abril 2026) dice que solo el 35 % de los empleados ve a su jefe como campeón de IA [terceros]. Wharton 2025: 82 % usa IA cada semana y 46 % cada día (encuestados) [terceros]. No hay estudio que aísle qué hace usar IA a diario a un no técnico.

**Dónde estamos**
Horas estimadas con tarifa fijada por la empresa y sin tarifa por defecto, a propósito (`migrations/796_roi_settings.sql`); resultados medidos (`outcomes/`); pulgar de utilidad con motivo y conversión a caso de prueba (`feedback/`); uso agregado; hito de campeones en el despliegue por oleadas (`rollout/`); recompensas y capacitación (`rewards/`, `academy/`). Faltan: comparativa entre departamentos y contra la cohorte «sana», avisos de uso («tu equipo no ha usado X en 30 días») y panel de campeón.

**Recomendaciones**
1. **Panel de campeón** (fila 19): por departamento, 3-5 personas designadas ven su cohorte (quién no ha entrado, qué pedidos funcionan, qué votos negativos hay) sin ver contenido de chats (respeta el aviso de lectura de chats).
2. **Comparativa de adopción entre departamentos y contra su propio piloto** (fila 18) con mínimo de personas por grupo para no exponer individuos (Microsoft impone un mínimo).
3. **Informe ejecutivo mensual** con horas estimadas, resultados medidos y costo; deja claro lo estimado frente a lo medido (ya es nuestro criterio).
4. Avisos de uso (empujones) solo a la persona y al campeón, nunca a su jefe directo con nombres: riesgo de percibirse como vigilancia.

### 3.5 Confianza y trazabilidad para el usuario final

**Qué hace el mercado**
- **Aprobar con vista previa**: Copilot Cowork muestra un diálogo con la vista previa de la acción y un botón con el nombre de la acción (Enviar, Publicar, Crear), con «cancelar»; se aprueban acciones sobre dinero, datos personales a sitios externos, otras personas y cuentas; se puede pausar (tras el paso actual o al instante), reanudar o cancelar; los archivos creados aparecen en un panel con «Vista previa» y «Descargar». **La página no describe deshacer ni auditoría** [oficial-leída]. Está en vista previa.
- Copilot Studio: aprobación humana antes de una herramienta, en línea en Teams y en Copilot, con meta de GA 2026-09 y estado «en desarrollo» al momento de la consulta [oficial-resumen]; aprobaciones de varias etapas, con etapas de «aprobación por IA», en Teams, Outlook o el portal [oficial-resumen].
- Writer: el usuario ve en lenguaje claro qué hizo el playbook y las interacciones con sistemas (por ejemplo, el SQL enviado) [oficial-resumen].
- ChatGPT: fuentes de memoria visibles (2026-06-25) [oficial-leída]. Glean: citas en artefactos [oficial-leída].
- **Confianza numérica**: no encontré a ningún proveedor que muestre una puntuación de confianza calibrada por respuesta [no verificado]; lo que sí se ve son citas, vistas previas y aprobaciones.
- **Deshacer acciones externas** (por ejemplo, un correo ya enviado): nadie lo ofrece de forma documentada que yo encontrara. Deshacer en archivos (restaurar versión) sí es común.

**Dónde estamos**
Mejor que el mercado en gobierno: escalera de confianza por evidencia (`trust/`), aprobaciones con reglas por monto, doble aprobación, SoD, firmas, auditoría con cadena de hash y paquete de exportación (`audit/chain.go`, `audit/bundle.go`), deshacer en archivos (restaurar versión en `drive/edit.go`), memoria visible (`memory/`), traza de sesión (`sessiontrace/`), avisos de lectura de chats. Brecha: nada de eso le dice al **empleado** de un vistazo «de dónde sale esto y qué debo comprobar».

**Recomendaciones**
1. **Señales de revisión** (fila 20) en lugar de un porcentaje de confianza: etiquetas visibles por entregable («2 cifras sin fuente», «calculado por el agente, no leído de un archivo», «el archivo tiene 3 meses»), generadas a partir de la evidencia que ya se guarda. Diferenciador barato frente a quien no lo hace.
2. **Vista previa antes de cada acción externa** con el mismo estilo de botón que Cowork (verbo de la acción) y «aprobar siempre esta acción para este agente» enlazado a la escalera de confianza ya existente.
3. **Pausa por tarea** con panel de avance y carpeta de salidas (fila 17).
4. **Deshacer acciones externas reversibles** (borrador de correo creado, evento de calendario, fila en un archivo): una acción compensatoria registrada. Sería un primero en el mercado; esfuerzo alto, impacto medio; dejar para después de lo anterior.
5. Traza en lenguaje claro (fila 21): reescribir la vista `/trazas` con frases como «leí 3 archivos, calculé un total, pedí aprobación a Ana».

### 3.6 Lo que exigen los grandes corporativos y quizá nos falta

| Requisito | Qué se ve en el mercado | Nosotros |
|---|---|---|
| SOC 2 Tipo II, ISO 27001, ISO 27701, ISO 42001 | OpenAI: SOC 2 Tipo 2, ISO 27001:2022 y 27701 para ChatGPT Enterprise, sin ISO 42001 visible [oficial-resumen, tabla ilegible]; Anthropic: ISO 42001 (2025-01) y SOC 2 Tipo 2 para Team, Enterprise y API [terceros + oficial-resumen]; Writer: 27001, 27701, 42001 y SOC 2 Tipo II [oficial-resumen]; Glean: SOC 2 Tipo II e ISO 27001, y una etiqueta «ISO 42001» sin detalle [no confirmado]; Dust: SOC 2 Tipo II [oficial-resumen]. Un informe SOC 2 cubre solo los planes que nombra [terceros] | **No**. Primero SOC 2 Tipo I (3 meses) y luego Tipo II (ventana de observación 6-12 meses). Hay base: auditoría con cadena de hash, retención, RLS, BYOK |
| Residencia de datos | ChatGPT: en reposo en Australia, Canadá, Europa (EEE y Suiza), India, Japón, Singapur, Corea del Sur, EAU, Reino Unido y EE. UU.; inferencia en la región solo UE, EE. UU. y EAU [oficial-resumen]; Gemini Enterprise: multi-regiones US/UE y regiones por país; algunas funciones procesan fuera [oficial-resumen]; Copilot: procesamiento en el país previsto (Australia, India, EAU, Reino Unido, EE. UU. a fin de 2026; Canadá 2027; Japón 2028, según nota de abril 2026) [oficial-resumen] | Parcial (holding, BYOK, retención cero). Hay que decidir y publicar dónde corre el despliegue y qué proveedor de modelo ve los datos en cada región |
| Accesibilidad | Google publica informes VPAT 2.5 (Gemini en Workspace, 2025-10-08; Section 508 y EN 301 549) [oficial-resumen] | No hay informe. La oficina 3D es un riesgo de WCAG: ofrecer vista en lista con todo el contenido (la ruta `/office` ya tiene equivalentes de lista en otras vistas; verificar) |
| SLA, soporte, estado del servicio | Estándar; no leí los textos de SLA de nadie (no verificado) | No hay página de estado ni SLA firmable |
| Administración delegada | ChatGPT: gestor de grupo (2026-09-11), permisos aditivos (2026-08-13), plugins por rol (2026-10-08); Anthropic: roles personalizados; Microsoft: reasignar propietario de agentes [oficial-leída/resumen] | Sí (roles, funciones de dirección, líder de rama, SCIM) |
| Controles por departamento | Glean: modelos permitidos por departamento y límites por persona (2026-07) [oficial-leída] | Sí/en construcción (`piimode`, `dataguard`, `personquota`, niveles de modelo) |
| Entornos de prueba / sandbox | Microsoft: entornos de Power Platform; no encontré «tenant de prueba» de IA en nadie [no verificado] | Sí: ensayo, prueba de empleado, entornos y promoción, `demodata/` |
| Migración desde otras plataformas | Nadie visible. OpenAI desactiva GPTs nuevos en algunos espacios Enterprise (corte 2026-10-26) [oficial-leída, resumen] | Parcial (registro de agentes externos); sin importador |
| Mercado privado de agentes y habilidades | Anthropic: mercados privados de complementos, con instalación automática y GitHub privado (2026-02-24) [oficial-resumen]; Google: galería con agentes de socios aprobados por el administrador [oficial-resumen] | Parcial: catálogo por departamento y flujo de publicación en construcción; sin mercado de habilidades compartibles entre empresas (no es objetivo) |
| Precio y consumo | Notion cobra créditos desde 2026-05-04; Glean, créditos por persona [oficial] | Contrato con bolsa de consumo (`contract/`); sin cambio |

---

## 4. Cosas que NO conviene hacer (aunque la competencia lo anuncie)

- **Puntuación de confianza numérica por respuesta**: ningún proveedor verificado la ofrece y un porcentaje falso erosiona la confianza; usar señales concretas (fila 20).
- **Coedición con cursores en vivo agente-persona**: propuesta y aceptación es más segura y ya está construida.
- **Voz saliente / teléfono**: apagada por decisión; Agentforce Voice lo tiene, pero no es el cliente.
- **Mercado público de agentes**: ruido para un corporativo; mantener mercados privados por empresa.

---

## 5. Hoja de ruta sugerida (sin esfuerzo en fechas)

1. **Semana 1-2 (P1, bajo)**: dictado en el chat, página de estado y política de soporte/SLA, panel de campeón, señales de revisión en entregables, formularios guiados (tipos de hueco).
2. **Mes 1 (P1, medio)**: fuentes exactas visibles (también para el chat), tareas programadas desde el chat, PowerPoint, redline en Word, carpeta vigilada, análisis de hoja con método visible, playbook de cláusulas, informe de accesibilidad inicial y modo lista de la oficina.
3. **Trimestre (P2)**: SOC 2 Tipo I → II, `@agente` en Teams, residencia por región, objeto «conciliación», complementos de Office.
4. **Después (P3-P4)**: comparativa de adopción, pausa por tarea, deshacer acciones externas, OCR estructurado, vigencia por documento, importador de GPTs y prompts, más idiomas.

---

## 6. Fuentes

Leídas en esta sesión (WebFetch):
- Copilot Cowork, aprobar acciones antes de que corran (vista previa): https://support.microsoft.com/en-us/Microsoft-365-Copilot/cowork-take-control-actions
- Claude, crear y editar archivos: https://claude.com/blog/create-files
- Notas de versión de ChatGPT Enterprise y Edu (primeros 100 000 de 205 000 caracteres): https://help.openai.com/en/articles/10128477-chatgpt-enterprise-edu-release-notes
- Notas de versión de Glean, julio 2026: https://docs.glean.com/release-notes/releases/2026-07-15-july-release

Citadas en resultados de búsqueda (no abiertas enteras):
- Microsoft 365 Copilot, novedades y Agent Mode: https://techcommunity.microsoft.com/blog/microsoft365copilotblog/what-new-in-microsoft-365-copilot-january-2026/4488916 ; notas de versión: https://learn.microsoft.com/en-us/microsoft-365-copilot/release-notes ; blog de marzo 2026: https://microsoft.com/en-us/microsoft-365/blog/2026/03/09/powering-frontier-transformation-with-copilot-and-agents
- Copilot Dashboard y comparativas: https://techcommunity.microsoft.com/blog/viva_insights_blog/benchmarks-to-compare-copilot-adoption-coming-to-copilot-dashboard/4460432 ; https://learn.microsoft.com/en-ca/Viva/insights/org-team-insights/copilot-dashboard ; https://learn.microsoft.com/microsoft-365/admin/adoption/ai-adoption-score ; [terceros] https://www.theregister.com/2025/10/10/microsoft_copilot_viva_insights/
- Copilot Studio, aprobaciones: https://learn.microsoft.com/en-us/microsoft-copilot-studio/flows-advanced-approvals ; https://www.microsoft.com/en-us/microsoft-copilot/blog/copilot-studio/build-advanced-approvals-in-agent-flows/ ; hoja de ruta RM570434: https://mc.merill.net/message/RM570434
- Copilot Cowork: https://www.adoption.microsoft.com/copilot/cowork/it-admin/ ; https://learn.microsoft.com/en-us/training/modules/delegate-work-copilot-cowork/3-how-cowork-works
- Copilot Prompt Gallery: https://adoption.microsoft.com/copilot/prompt-gallery ; https://support.microsoft.com/microsoft-365-copilot/share-your-best-prompts-with-others
- Agente de conciliación de Microsoft: https://adoption.microsoft.com/en-us/scenario-library/finance/balance-sheet-reconciliation-agent/
- Copilot, procesamiento en el país: https://www.microsoft.com/en-us/microsoft-365/blog/2025/11/04/microsoft-offers-in-country-data-processing-to-15-countries-to-strengthen-sovereign-controls-for-microsoft-365-copilot/ ; https://learn.microsoft.com/microsoft-365/enterprise/advanced-data-residency
- Agente de gobierno en Power Platform: https://learn.microsoft.com/en-us/microsoft-365/admin/manage/agent-actions
- ChatGPT, residencia de datos: https://help.openai.com/en/articles/9903489-data-residency-and-compliance-for-chatgpt ; https://openai.com/index/expanding-data-residency-access-to-business-customers-worldwide ; estado de cumplimiento: https://openai.com/product-compliance-status/
- Claude, habilidades: https://support.claude.com/en/articles/12512180-use-skills ; archivos: https://support.claude.com/en/articles/12111783-create-and-edit-files-with-claude ; complemento de Word: https://www.claude.com/docs/office-agents/word ; citas: https://platform.claude.com/docs/en/build-with-claude/citations ; Cowork y mercados privados: https://claude.com/blog/cowork-plugins-across-enterprise y https://support.claude.com/en/articles/13837433-manage-plugins-for-your-organization ; ISO 42001: https://www.anthropic.com/news/anthropic-achieves-iso-42001-certification-for-responsible-ai
- Gemini Enterprise: https://cloud.google.com/gemini/enterprise/docs/agents-gallery ; https://cloud.google.com/blog/products/ai-machine-learning/the-new-gemini-enterprise-one-platform-for-agent-development ; Workspace Studio: https://workspaceupdates.googleblog.com/2025/12/workspace-studio.html ; residencia: https://docs.cloud.google.com/gemini/enterprise/docs/locations ; VPAT: https://services.google.com/fh/files/misc/google_gemini_in_workspace_vpat.pdf ; [terceros] https://thenextweb.com/news/google-cloud-next-ai-agents-agentic-era
- Glean: https://docs.glean.com/release-notes/releases/2026-02-25-february-release ; https://www.glean.com/press/glean-introduces-the-enterprise-agent-development-lifecycle-codifying-how-enterprises-build-govern-and-measure-ai-agents ; certificaciones: https://glean.com/legal
- Box: https://www.box.com/extract ; https://support.box.com/hc/en-us/articles/48036968223507-About-Box-Extract ; https://www.box.com/agents ; [terceros] https://www.techtarget.com/searchcontentmanagement/news/366637320/Box-releases-Box-Extract-its-AI-metadata-agent
- Notion: https://www.notion.com/blog/introducing-custom-agents ; https://www.notion.com/product/custom-agents
- Writer: https://writer.com/blog/writer-agent-skills-playbooks-press-release/ ; https://writer.com/blog/writer-iso-trust-center/ ; [terceros] https://fastcompany.com/91514911/writer-wants-to-be-the-go-to-ai-toolkit-for-the-enterprise ; https://venturebeat.com/technology/writers-ai-agents-can-actually-do-your-work-not-just-chat-about-it
- Dust: https://docs.dust.tt/docs/table-queries ; https://docs.dust.tt/docs/how-does-dust-handle-user-data
- ServiceNow EmployeeWorks / Moveworks: https://newsroom.servicenow.com/press-releases/details/2026/ServiceNow-launches-Autonomous-Workforce-that-thinks-and-acts-adds-Moveworks-to-the-ServiceNow-AI-Platform/default.aspx ; https://www.servicenow.com/community/servicenow-otto-articles/servicenow-employeeworks-the-ai-front-door-that-turns-employee/ta-p/3502086
- Salesforce: https://trailhead.salesforce.com/content/learn/modules/summer-26-release-highlights/see-whats-new-slack-agentforce-agentforce-sales ; https://www.itpro.com/uk/technology/artificial-intelligence/salesforce-just-launched-a-new-catch-all-platform-to-build-enterprise-ai-agents
- Langdock (solo terceros, sin página oficial leída; hospedaje en la UE, SaaS multi-inquilino/inquilino único/nube propia/local): https://sacra.com/c/langdock/ ; https://tldv.io/blog/langdock/
- EU AI Act y RR. HH. [terceros]: https://www.morganlewis.com/pubs/2026/06/changes-to-eu-ai-act-deadlines-what-it-means-for-employers-and-hr-technology-providers ; https://www.crowell.com/en/insights/client-alerts/artificial-intelligence-and-human-resources-in-the-eu-a-2026-legal-overview ; https://www.faegredrinker.com/zh/insights/publications/2026/6/draft-commission-guidelines-on-high-risk-ai-implications-for-the-workplace
- Adopción [terceros, calidad baja]: https://www.marketscale.com/industries/software-and-technology/from-pilot-to-daily-habit-how-enterprise-ai-adoption-is-actually-scaling-in-2026 ; https://knowledge.wharton.upenn.edu/special-report/2026-ai-adoption-report/ ; https://writer.com/blog/enterprise-ai-adoption-2026/

Código nuestro mirado: `backend/internal/{officedoc,artifacts,drive,pdftext,requestlib,feedback,triggers,channels,notify,rollout,academy,rewards,dataguard,extagents,linkimports,docretention,sessiontrace,trust,audit}`, `backend/internal/catalog/data/workflows/`, `backend/internal/infrastructure/postgres/migrations/796_roi_settings.sql`, `frontend/public/{sw.js,manifest.webmanifest}`, `frontend/src/components/onboarding`, `docs/architecture/{agent-vision-pdf,enterprise-and-ecosystem-roadmap}.md`.

Lo que NO verifiqué y conviene confirmar antes de decidir: (a) si el chat `/asistente` ya pinta alguna cita por página en la interfaz (busqué cadenas de texto, no probé la pantalla); (b) estado real de `slackapp/` frente a la decisión de CLAUDE.md; (c) texto de SLA de cualquier competidor; (d) si Glean tiene ISO 42001; (e) la experiencia móvil de Copilot; (f) disponibilidad actual (GA o beta) de Claude para Word y del panel de agentes de Glean.
