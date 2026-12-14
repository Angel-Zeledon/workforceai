# Marketing y Comunicación, y Dirección / PMO / Estrategia: fricción cero con cómo ya trabaja cada área

Fecha: 2026-12-13. Alcance: investigación (sin cambios de código) para corporativos grandes con departamentos y subdepartamentos, MX/ES/LatAm primero. Complementa `2026-12-09-comparativa-lideres-y-logica-por-departamento.md`, `adopcion-y-despliegue.md` y `docs/competitive-review-2026-12-no-tecnicos.md` sin repetirlos.

Convenciones: **[verificado]** = lo vi en una fuente oficial o de un despacho/analista abierta o resumida en esta sesión; **[proveedor]** = cifra de un vendedor; **[NO VERIFICADO]** = no lo pude confirmar (se dice el hueco). Estado nuestro: **sí / parcial / no**, con ruta. «No» = busqué en `backend/internal` y no apareció.

Límites honestos de esta investigación: la búsqueda web es de EE. UU. y devuelve resúmenes; casi no hay fuentes públicas sobre cómo aprueban comunicados las grandes empresas mexicanas, ni sobre el CONAR de México, ni sobre agencias y PR en LatAm. Esas partes se apoyan en práctica general y están marcadas. Nada de lo de abajo viene de entrevistas con clientes.

---

## 0. Resumen (10 líneas)

1. Marketing no se frena por falta de texto: se frena por **revisión** (alucinaciones, legal/cumplimiento, marca). En una encuesta de 2.003 líderes B2B, 48 % dice que revisar alucinaciones es de lo que más tiempo roba, 37 % que la revisión legal/cumplimiento recorta el ahorro de la IA, solo 4 % ahorra tiempo en todas las etapas y 40 % pierde tiempo copiando entre herramientas desconectadas [verificado, Optimizely, proveedor de software].
2. Lo que el comprador ya espera de «marca»: **Brand Kit** (Microsoft, Canva, Adobe) con plantillas, voz y modo estricto que obliga a usar solo layouts aprobados [verificado, Microsoft MC1470415 vía resumen]. Nosotros tenemos «Cómo trabajamos» (tono y glosario en texto) pero **ni plantilla de PowerPoint ni revisión de afirmaciones**.
3. **Los entregables de Dirección son PowerPoint, Excel y PDF con la plantilla de la empresa.** Hoy no leemos ni creamos `.pptx` (`officedoc/edit.go:123` lo rechaza; ninguna extracción de texto de `.pptx` en el backend). Es el hueco n.º 1 de esta área.
4. La **información de consejo** tiene una regla propia: varias firmas de 2026 aconsejan **no** usar IA para grabar o redactar actas de consejo y limitar quién accede a lo que la IA genera (descubrimiento judicial, retención) [verificado, firmas; son de EE. UU./RU]. Para «juntas de consejo» el producto debe ser un **borrador para el secretario, con sellado, sin transcripción retenida**, no un generador de actas automático.
5. **OKR**: Microsoft retiró Viva Goals el 2025-12-31 sin sustituto [verificado, FAQ de Microsoft]: hay hueco real de herramienta. Nuestros `goals` son texto libre sin métrica, meta, valor actual ni check-in (`goals/types.go`): no sirven aún como OKR.
6. **Reuniones → acciones → responsables**: ya extraemos decisiones y acciones con dueño y fecha en es/en/pt y exigimos paso humano antes de crear tareas (`meetings/minutes.go`, `service_minutes.go`). Es de lo mejor que tenemos; falta el ritmo (reunión recurrente → seguimiento automático de lo pendiente de la anterior).
7. **Estado semanal / informe mensual**: Microsoft (Planner Agent, Project Manager agent) y PwC ya automatizan el borrador de estado y los recordatorios a quien no lo entregó [verificado, resumen]. Tenemos `quarterly_review.json`, `daily_briefing.json` y proyectos con compuertas, pero **sin informe semanal recurrente ni «quién no entregó»**.
8. **Etiquetado de contenido con IA** (UE, art. 50 del Reglamento de IA, exigible desde 2026-08-02; código de prácticas final del 2026-06-10) [verificado, Comisión Europea]: afecta a deepfakes y a texto con IA sobre asuntos de interés público. Marketing de una multinacional con operación en la UE necesita una marca «generado con IA» en lo que publica. No lo tenemos.
9. **MX**: la publicidad debe ser veraz, comprobable y clara (LFPC art. 32, según fuentes secundarias; el texto oficial no lo abrí) y la nueva ley de datos personales (DOF 2025-03-20) exige nuevo consentimiento para una finalidad distinta a la del aviso (art. 11) [verificado vía despachos]. Eso se traduce en «cada afirmación del anuncio con su soporte» y «no usar la base de clientes para otra campaña sin revisar el aviso».
10. Recomendación: seis apuestas en este orden: (a) **PowerPoint con plantilla y lectura de `.pptx`**, (b) **revisión de afirmaciones con biblioteca de afirmaciones aprobadas y soporte**, (c) **calendario editorial con estados y tareas recurrentes**, (d) **OKR con métrica, meta, valor y check-in alimentado por datos**, (e) **paquete de consejo y de comité con fuentes por cifra y sellado**, (f) **voz de marca como paquete versionado con ejemplos y «guion de revisión»**.

---

## 1. Lo que ya existe y sirve a estas áreas (inventario corto)

| Pieza | Qué hace | Archivo | Para estas áreas |
|---|---|---|---|
| Flujo «Campaña de marketing» | 6 pasos: objetivo, mensajes, presupuesto por canal, métricas, **revisión legal**, plan final «sin publicar nada» | `backend/internal/catalog/data/workflows/marketing_campaign.json` | Buena base; el paso legal es un agente que redacta, no una lista de afirmaciones con soporte |
| Flujo «Planificación de evento» | objetivo, lugar, presupuesto, invitaciones, contratos, cronograma | `workflows/event_planning.json` | Sirve para eventos; sin calendario de hitos con fechas reales ni proveedores |
| Flujo «Revisión trimestral» | finanzas, embudo, operación, desvíos, prioridades, resumen ejecutivo | `workflows/quarterly_review.json` | Base de «junta trimestral»; sin fuentes por cifra ni plantilla de la empresa |
| Flujo «Planificación presupuestaria» | supuestos, ingresos, gastos, nómina, consolida, resumen para dirección | `workflows/budget_planning.json` | Falta el ciclo anual real (ver 4.5) |
| Resumen diario de la asistente | un paso, usa lo disponible y marca lo que falta | `workflows/daily_briefing.json` | Base del asistente de dirección |
| Profesión «marketing» sin plantilla propia | usa roles `sales` y `analyst`; el propio código dice «No marketing template yet» | `backend/internal/roles/professions.go:34-35` | No hay agente de marca, redes, prensa ni comunicación interna |
| Sin paquete de departamento para marketing ni dirección | `For` devuelve «sin paquete» para marketing, dirección, educación | `backend/internal/deptpacks/deptpacks.go:244` (paquetes: contabilidad, RR. HH., legal, operaciones, compras, ventas, soporte) | El líder de Marketing abre una oficina vacía |
| Rol Project manager | plan, ruta crítica, riesgos, reporte de avance | `backend/internal/roles/templates/project_manager.json` | Bueno para PMO |
| Proyectos con plantillas, compuertas, hitos y esperas, planificador, recuperación, monitor | motor de plan por nodos (agente, compuerta de aprobación, hito, espera) | `backend/internal/projects/` (`templates.go`, `engine.go`, `planner.go`, `monitor.go`) | Base del portafolio; plantillas incorporadas: cierre financiero, apertura de sucursal, genérica (`templates.go:29-109`). Ninguna de campaña ni de lanzamiento |
| Objetivos | título, descripción, periodo libre, fecha; máx. 10 activos; se enlazan a pedidos y proyectos; informe dice «Contribuye a…» | `backend/internal/goals/`, `docs/architecture/goals.md` | Es «para qué», no medición |
| Resultados | ciclo, excepciones, retrabajo, vs línea base del líder; no mide ahorro | `backend/internal/outcomes/` | Mide agentes, no KPIs del negocio |
| Reuniones y actas | sala, enlace de proveedor, Google/Microsoft calendario, ICS, acta a partir de notas pegadas, extractor determinista (decisiones, acciones, dueño, fecha), tareas solo tras paso humano | `backend/internal/meetings/`, `docs/architecture/meetings.md` | Muy cerca de «acta → acciones → responsables» |
| Rituales | resumen de pie («stand-up») y retrospectiva de cada agente, deterministas | `backend/internal/rituals/` | Es del agente, no del comité |
| Cómo trabajamos | texto de empresa y de oficina (tono, idioma, firma, glosario, a quién escalar), versionado, máx. 4.000 caracteres por capa | `backend/internal/houserules/houserules.go` | Es nuestra «voz de marca» hoy |
| Plantillas de oficina (guardar un departamento y llevarlo a otra empresa) | roles, instrucciones, tono, habilidades, flujos, horarios, objetivos | `backend/internal/officetemplates/` | Sirve para replicar el departamento de Marketing entre filiales |
| Disparadores por horario (cron, zona horaria) | agenda tipo cron cada ≥5 min | `backend/internal/triggers/schedule.go` | Motor de «cada lunes»; lo configura un administrador, no el empleado |
| Biblioteca de pedidos con huecos `{{x}}` | publicar, proponer, archivar, contar usos | `backend/internal/requestlib/` | Base de formularios de marketing |
| Archivos Office | edita `.docx` y `.xlsx` en su sitio; exporta docx/xlsx; **`.pptx` se guarda pero no se lee ni se crea** | `backend/internal/officedoc/`, `artifacts/export.go`, `drive/names.go:188` | Hueco central |
| Presupuesto anual y topes por departamento | panel de presupuesto anual, contracargo, topes con tres acciones | `frontend/src/components/direction/AnnualBudgetPanel.tsx`, `backend/internal/budgetcaps/` | Es presupuesto **de IA**, no el presupuesto de marketing o de la empresa |
| Vista Empresa | pestañas: departamentos, resultados (resultados/adopción/informes), despliegue, pilotos, presupuesto, trazas, revisiones, plataforma | `frontend/src/lib/companyHomeLogic.ts:33-42`, `frontend/src/components/company-home/` | Contenedor natural de «Tablero de dirección» |

---

## 2. MARKETING Y COMUNICACIÓN

### 2.1 Calendario editorial y de campañas

**Ritmo real**
- Semanal: reunión de contenido (qué sale esta y la próxima semana), estado de piezas por responsable. Mensual: calendario del mes siguiente cerrado con anticipación y revisión de métricas. Trimestral: plan de campañas y presupuesto por canal. Anual: calendario comercial y plan de marca.
- En México el calendario comercial lo marcan eventos fijos de comercio: Hot Sale (25 mayo-2 junio 2026, organizado por la AMVO, 9 días) y El Buen Fin (13-17 noviembre 2026, cambió de jueves-lunes a viernes-martes) [verificado, prensa; confirmar con AMVO y elbuenfin.org]. Las ediciones 2027 aún no se anuncian [NO VERIFICADO]. Una campaña de retail o consumo se prepara con meses de anticipación; el calendario editorial nace del calendario comercial.
- Estados que usan los equipos: borrador, revisión legal, revisión de marca, aprobado, programado, publicado, retirado, con un responsable por estado y fechas límite de aprobación [verificado, guía de Sked Social; es práctica de proveedor].

**Documentos**: calendario editorial (hoja de cálculo, Google Calendar o módulo de la herramienta de gestión), brief de campaña, guía de marca (brand book), matriz de mensajes, plan de medios, reporte de campaña.

**Sistemas**: HubSpot, Marketo, Salesforce Marketing Cloud (correo y automatización); Hootsuite, Sprout Social, Emplifi (redes); Canva, Adobe (creatividad); Asana, Monday, Workfront (trabajo); hoja de Excel o SharePoint como realidad de muchos equipos. [Las marcas son de práctica general; no verifiqué cuota de mercado en México.]

**Quién aprueba**: la marca (brand manager o dirección de marca) para identidad y voz; legal/cumplimiento para afirmaciones, promociones y datos; el vocero o dirección de comunicación para lo que habla en nombre de la empresa. En sectores regulados (farma, banca) es un comité formal: en farma, la revisión MLR (médica, legal, regulatoria) tarda en promedio 21 días por pieza y 65 % de las piezas necesitan 3 a 5 rondas [proveedor, Veeva].

**Dónde la IA genera fricción y qué quitó la fricción**
| Fricción | Evidencia | Cómo lo resolvieron otros |
|---|---|---|
| El texto sale «genérico» y fuera de tono | 25 % de líderes publica contenido con IA que saben que no es de marca cuando hay presión de plazo [verificado, Optimizely] | Microsoft: Brand Kit con plantilla, voz y habilidades de marca publicadas en Markdown por el gestor de marca; modo estricto que solo permite layouts aprobados [verificado]. Adobe: validación de marca con IA a partir de guías subidas, conexión a bibliotecas de avisos legales y de afirmaciones aprobadas [verificado, páginas de Adobe] |
| La revisión legal es cuello de botella | 37 % [verificado, Optimizely]; farma 21 días de media [proveedor] | Veeva: agente de «revisión previa» que corre las comprobaciones antes de enviar a revisión y vincula afirmaciones aprobadas con su referencia; el revisor humano conserva la decisión [proveedor] |
| Cambiar entre herramientas | 40 % [verificado, Optimizely] | Trabajar donde ya están: Canva con aprobaciones empresariales (varios aprobadores, grupos, por plantilla de marca) [verificado, ayuda de Canva] |

**Quick wins semana 1** (entradas y salidas exactas)
1. *Revisor de afirmaciones*: entrada = texto de una pieza (post, correo, anuncio) + (opcional) archivo de «afirmaciones aprobadas». Salida = tabla: afirmación | tipo (precio, comparación, salud, ambiental, garantía, plazo) | soporte encontrado en archivos de la empresa (archivo, página) o «sin soporte» | riesgo | cambio sugerido. Nada se publica. Lo firma una persona de legal.
2. *Pieza en cinco canales*: entrada = un brief (producto, público, mensaje, cta) → salida = versión LinkedIn, correo, nota interna, texto de prensa, guion corto, cada una en el tono de «Cómo trabajamos» y marcada «borrador».
3. *Calendario del mes* desde un Excel existente: entrada = el `.xlsx` del equipo → salida = el mismo archivo con columnas de estado, responsable y fecha de aprobación completadas y lista de huecos y choques (dos piezas el mismo día en el mismo canal, o fecha de Buen Fin sin pieza).

**Qué tenemos / falta**
- Redactar y «sin publicar nada»: **sí** (`marketing_campaign.json`). Tono y glosario: **parcial** (`houserules`, 4.000 caracteres, sin ejemplos buenos/malos ni palabras prohibidas estructuradas).
- Calendario editorial con estados y fechas: **no** (no hay objeto «pieza de contenido»; lo más parecido son tareas y proyectos).
- Revisión de afirmaciones con soporte: **no**. Hay un paso «legal_review» que redacta y el chat con fuentes de Drive (`drive/chunksearch.go`), pero **«fuentes por entregable» figura como no empezado** en el plan del 09-12 (según `competitive-review-2026-12-no-tecnicos.md`).
- Publicar en redes: **no y por decisión** (CLAUDE.md deja fuera Slack/Gmail y similares; se genera borrador, lo publica la persona o la herramienta de la empresa). Mantenerlo: reduce riesgo legal y evita entrar a competir con Hootsuite/Sprout.

### 2.2 Marca y tono (brand book)

**Ritmo y documentos**: el brand book cambia poco (anual o en rebranding); lo que cambia a diario son plantillas y ejemplos. Documentos: guía de identidad (PDF), guía de tono, plantillas PowerPoint/Word/Canva, biblioteca de logotipos, glosario de productos, lista de palabras que no se dicen.
**Quién aprueba**: dirección de marca; las excepciones, el CMO. En un corporativo multi-filial, marca corporativa fija y filiales adaptan.
**Fricción**: «suena a ChatGPT» y 66 % teme convergencia de marca (todas las marcas suenan igual) [verificado, Optimizely]; solo 30 % dice que su voz es inconfundible [verificado, mismo]. La causa es que la guía vive en un PDF y el agente no la usa.
**Qué funciona**: tratar la voz como un artefacto que se instala, se versiona y se prueba, no como un texto pegado: Microsoft publica «habilidades de marca» en Markdown [verificado]; Canva «Brand Intelligence» (abril 2026; [NO VERIFICADO] plan y alcance exactos).
**Quick win semana 1**: entrada = brand book PDF + 10 piezas aprobadas y 5 rechazadas con motivo → salida = «Guion de voz» (rasgos, palabras sí/no, 6 ejemplos antes/después, reglas por canal) que se pega en «Cómo trabajamos» tras aprobación del líder de marca, y una prueba: 5 pedidos tipo cuyo resultado el líder califica.
**Tenemos**: `houserules` (texto, versiones, por oficina): **parcial**. No hay: lectura estructurada de un brand book, ejemplos, lista de palabras prohibidas con comprobación automática, ni «prueba de voz».

### 2.3 Aprobaciones de contenido y legales

**Realidad**: revisión en cascada (marca → legal → vocero) con plazos; el sector regulado tiene comité formal. En MX, la publicidad debe ser veraz, comprobable y clara y no inducir a error o confusión (LFPC art. 32) y Profeco puede iniciar procedimiento por infracciones (art. 123) [fuentes secundarias; texto oficial no abierto: abrir diputados.gob.mx antes de citar al cliente]. Datos: nueva LFPDPPP en vigor desde 2025-03-21; nuevo consentimiento si la finalidad cambia (art. 11); el regulador pasó a la Secretaría Anticorrupción y Buen Gobierno [verificado vía EY, Garrigues, Littler]. Autorregulación publicitaria: CONAR existe en Chile y Brasil con reglas sobre IA e influencers (Chile, 7.ª edición 2025) y España tiene código de influencers con sección de IA [verificado]; **CONAR México: [NO VERIFICADO]**, no hallé su código.
**Fricción**: el legal recibe la pieza sin saber qué afirma, sin soporte y a última hora; el marketer no sabe qué ya fue aprobado.
**Qué funciona**: (1) biblioteca de afirmaciones aprobadas con referencia y vigencia; (2) revisión previa automática antes de legal; (3) humano decide [Veeva, Adobe].
**Tenemos**: aprobaciones con aprobador y tramos (`policy/governance.go`), SLA de aprobaciones (`approvalsla/`), auditoría con cadena de hashes (`audit/chain.go`); aprobación **de la acción**, no un circuito de revisión de **contenido** con revisores por rol y estados: **parcial**.

### 2.4 Redes sociales y creatividad

**Ritmo**: diario/semanal; respuestas a comunidad en horas; reporte semanal. **Sistemas**: Hootsuite, Sprout, Emplifi, Canva, Adobe. **Aprueba**: community manager propone, marca y legal aprueban lo sensible; crisis: comunicación + legal.
**Fricción**: respuestas a clientes y a críticas con IA sin supervisión; etiquetado de IA (UE art. 50: deepfakes y texto de interés público) [verificado]; influencers y publicidad encubierta (Chile, Brasil, España con códigos propios) [verificado].
**Quick win**: entrada = 20 comentarios o menciones exportados → salida = clasificación (queja, duda, elogio, riesgo legal/crisis), respuesta sugerida en tono de marca y lista de «escalar a legal/vocero».
**Tenemos**: **no** para redes (sin conexión a plataformas sociales; LinkedIn existe como conexión, `connections/`), solo generar y clasificar. Suficiente para empezar.

### 2.5 Prensa y relaciones públicas

**Ritmo**: comunicados por evento (resultados, nombramientos, producto), monitoreo diario, informe semanal/mensual de cobertura, manual de crisis. **Documentos**: comunicado, boletín, preguntas y respuestas para vocero, declaración holding, dossier. **Sistemas**: Meltwater, Cision (monitoreo; práctica general, **no verifiqué uso en LatAm: [NO VERIFICADO]**). **Aprueba**: dirección de comunicación, legal; el vocero autorizado; en cotizadas, relaciones con inversionistas y cumplimiento (información privilegiada). Sullivan & Cromwell publica que la coordinación legal-comunicación es clave en crisis [verificado solo el título del capítulo].
**Fricción**: confidencialidad (embargo, información privilegiada), riesgo de que un borrador salga antes de tiempo, citas atribuidas a un directivo que no las dijo.
**Quick win**: entrada = nota interna de hechos + citas ya aprobadas → salida = comunicado + Q&A de 10 preguntas difíciles + lista de afirmaciones que requieren soporte; todo «embargado», visible solo para la oficina de Comunicación.
**Tenemos**: **parcial** (agente redactor genérico; sellado por departamento sí: `goals` D3 y oficinas privadas). Sin plantilla de comunicado, sin «citas solo aprobadas», sin monitoreo de medios.

### 2.6 Comunicación interna

**Ritmo**: comunicados de dirección (mensual/trimestral), boletín semanal, avisos de cambio, preguntas de empleados tras un anuncio. **Sistemas**: Outlook, Teams, Viva Engage/SharePoint; Microsoft describe enviar un mismo anuncio por Outlook, Teams y Viva Engage con métricas consolidadas [verificado]. **Aprueba**: dirección general y RR. HH.; en Europa, representación de los trabajadores (ver `adopcion-y-despliegue.md` §6). [Flujo de aprobación en corporativos mexicanos: NO VERIFICADO, sin fuente.]
**Fricción**: el mismo mensaje se reescribe para cada audiencia; el empleado pregunta lo mismo en cinco canales; tono demasiado corporativo.
**Quick win**: entrada = anuncio de dirección → salida = versión para empleados, versión para líderes con «preguntas probables y respuestas», versión corta para pantalla, todo en la voz de la empresa y con fecha en el calendario.
**Tenemos**: **parcial**: avisos y aprobación por tarjeta de Teams (`notify/messages.go`), sin integración de intranet ni canal de anuncios.

### 2.7 Eventos

**Ritmo**: plan anual de eventos, cronograma hacia atrás desde la fecha, juntas semanales de producción. **Documentos**: brief, presupuesto, contratos de proveedores, agenda, lista de invitados, post-mortem. **Aprueba**: finanzas (presupuesto), legal (contratos, consentimiento de datos de asistentes), dirección (patrocinios). **Fricción**: proveedores y fechas viven fuera de la herramienta.
**Quick win**: entrada = nombre, fecha, aforo, presupuesto → salida = cronograma hacia atrás con responsables, lista de contratos a revisar, presupuesto por partida.
**Tenemos**: **sí, base** (`event_planning.json`); falta fecha real que genere recordatorios y tareas con dueño.

### 2.8 Investigación de mercado

**Ritmo**: estudios trimestrales o por lanzamiento; seguimiento de competencia mensual. **Documentos**: informe de agencia (PDF/PPT), tabulados (Excel), resumen. **Fricción**: los estudios son propiedad de la agencia (licencia) y no deben mezclarse con otros clientes; las cifras deben llevar fuente y base muestral. **Aprueba**: dirección de marketing; compras si hay contrato.
**Quick win**: entrada = informe de la agencia (PDF) → salida = resumen de una página con cifras, base muestral y página de origen de cada cifra, y 5 preguntas para la agencia.
**Tenemos**: **parcial** (lectura de PDF por páginas `drive/vision.go`, análisis de hojas `artifacts/calc.go`); sin cita página por cifra en el entregable.

### 2.9 Agencias

**Ritmo**: brief → propuesta → aprobación → producción → entrega, con retainer mensual y revisión trimestral. **Documentos**: brief, contrato marco, orden de compra, entregables. **Aprueba**: marketing, compras y legal. **Fricción**: la agencia ya usa su IA; el corporativo necesita saber qué material de la marca sale a herramientas de la agencia [NO VERIFICADO, no hallé guías de cláusulas de IA para agencias; los resultados fueron de contratación pública de EE. UU. y no aplican].
**Quick win**: entrada = objetivo + público + presupuesto + restricciones → salida = brief estándar de una página y lista de comprobación de recibo de entregables vs brief.
**Tenemos**: **parcial**: el registro de agentes externos (`extagents/`) permite gobernar el agente de una agencia como externo; sin portal de agencia (`portal/` es de clientes).

### 2.10 Qué falta para Marketing en una línea
Agente de marca y comunicación con paquete de oficina (no hay `deptpacks/packs/marketing.json`), voz estructurada, banco de afirmaciones aprobadas, circuito de revisión de contenido, calendario editorial con recurrencia y plantilla PowerPoint.

---

## 3. DIRECCIÓN / PMO / ESTRATEGIA

### 3.1 Comité de dirección y juntas ejecutivas

**Ritmo**: comité semanal o quincenal (asuntos y decisiones), revisión mensual de negocio (MBR), revisión trimestral (QBR) y planeación anual. Agenda corta, paquete previo, minuta con acuerdos y responsables.
**Documentos**: agenda, paquete previo (PowerPoint o PDF con plantilla), tablero de KPIs, minuta/acta, seguimiento de acuerdos.
**Sistemas**: Outlook/Teams (calendarios y reuniones), PowerPoint, Excel, Power BI/Tableau, SharePoint.
**Quién aprueba**: director general (agenda y asuntos), CFO (cifras), secretario del comité (minuta).
**Fricción con IA**: (1) el directivo quiere **una página** y que cada cifra tenga fuente; (2) quiere **su plantilla**; (3) la minuta tiene dueño y fecha o no sirve; (4) confidencialidad.
**Qué funciona**: Microsoft, en su despliegue a 300.000 personas, empezó por gobernanza de datos, puso a los ejecutivos en la primera fase y trabajó con comités de empresa; la velocidad vino de que empleados mostraron a otros cómo lo usaban [verificado, guía de Microsoft Inside Track; autoinformada]. Teams recap genera notas y acciones sugeridas; **el responsable de cada acción es débil** en la documentación oficial y **no hay envío nativo a Planner** (solo prompt de comunidad) [verificado, resumen].
**Quick wins semana 1**
1. *Una página para el director*: entrada = informe largo (PDF/Word/Excel) → salida = una página: 3 hechos, 3 riesgos, 3 decisiones que se piden, cada cifra con «archivo, página/celda» y un aviso si una cifra no se pudo rastrear.
2. *Minuta con acuerdos*: entrada = notas pegadas o transcripción → salida = decisiones, acciones con dueño y fecha, lista de «sin dueño» para que la persona asigne antes de crear tareas (ya lo hacemos; ver 3.7).
3. *Paquete previo del comité*: entrada = 4 a 6 archivos de las áreas + agenda → salida = `.pptx` con la plantilla de la empresa: portada, agenda, una diapositiva por asunto con «decisión que se pide», anexo de fuentes.

### 3.2 OKR / KPI y cuadro de mando

**Ritmo**: OKR trimestrales con revisión semanal o quincenal (confianza), cierre y calificación al final del trimestre; si son anuales, seguimiento mensual [verificado, Tability, Leapsome, Viva Goals: «colaborar, crear, check-in, cerrar»]. Puntaje 0,7 como éxito habitual [verificado, Profit.co; es convención de proveedor]. KPIs: tablero mensual.
**Sistemas**: Viva Goals se retiró el 2025-12-31, sin reemplazo anunciado por Microsoft; alternativas: WorkBoard, Profit.co, Quantive, Teamflect, Zoho Sprints, etc. [verificado, FAQ de Microsoft; comparativa de terceros, no independiente]. Power BI, Tableau, Excel; Copilot en Power BI genera resumen ejecutivo del informe con notas al pie que enlazan a los visuales, y se puede suscribir por correo; **no puede enviar resúmenes por rol sin Power Automate y seguridad por fila** (opinión de foros) [verificado, Microsoft Learn].
**Fricción**: los OKR se escriben una vez y no se actualizan; el valor actual está en otro sistema; cada director pide un formato.
**Qué funciona**: conectar el valor actual a la fuente (hoja, base de datos, API) y que la persona solo confirme el comentario y la confianza.
**Quick win**: entrada = lista de 3 objetivos y sus resultados clave en Excel + una hoja con el valor actual → salida = tablero con avance %, tendencia, confianza propuesta y «sin actualizar en 14 días».
**Tenemos**: `goals` = título, descripción, periodo, fecha, estado, máximo 10, enlace con trabajo: **parcial** (sirve de «para qué»). **No hay** resultado clave con métrica, meta, valor, origen del dato, check-in ni calificación. `outcomes/` mide el trabajo de los agentes, no los KPIs del negocio: **no** para OKR.

### 3.3 Juntas de consejo

**Ritmo**: trimestral (a veces bimestral), con comités de auditoría y prácticas societarias en cotizadas mexicanas (Código de Principios y Mejores Prácticas de Gobierno Corporativo del CCE, 4.ª edición, feb. 2025, voluntario) [verificado]; frecuencia exacta: [NO VERIFICADO]. Paquete enviado al menos una semana antes y a menudo de más de 200 páginas [verificado, Diligent y guías de portales; vendedores].
**Documentos**: agenda, paquete (informe del director, financieros, riesgos, cumplimiento, asuntos a votar), actas, acuerdos.
**Sistemas**: portales de consejo (Diligent, Board Intelligence, Azeus); el secretario del consejo compila.
**Aprueba**: presidente y director general fijan agenda; secretario redacta; el consejo aprueba el acta.
**Fricción específica con IA** [verificado, firmas 2026: Harvard Law School Forum (Skadden), Clifford Chance, Foley, White & Case, Debevoise sobre decisión de la Cancillería de Delaware 2026-09]:
- Transcripciones y actas generadas por IA pueden ser descubribles y crear registros que hay que conservar; hay quien aconseja **no usar IA para grabar o redactar actas**.
- Limitar acceso a lo generado, contratos con confidencialidad y prohibición de entrenar con los materiales, apagar dispositivos con IA durante asesoría legal, y política escrita de uso de IA por consejeros.
- Esto es de EE. UU. y RU; **cómo aplica a una sociedad mexicana: [NO VERIFICADO]**, requiere un abogado corporativo.
**Qué debe hacer el producto**: para consejo, **modo «borrador para el secretario»**: sin grabación ni transcripción retenida, el resultado solo lo ve el secretario hasta que lo libere, versión final firmada por una persona, retención conforme a la política (ya existe `docretention/`, `legalhold/`).
**Quick win**: entrada = informes de las áreas + paquete del trimestre anterior → salida = borrador de «informe del director general» y checklist de «qué cambió contra el trimestre pasado», para revisión del secretario.
**Tenemos**: sellado de oficina, retención y conservación legal, auditoría: **parcial/sí** para la parte de seguridad; **no** hay paquete de consejo ni modo «sin transcripción».

### 3.4 Informes ejecutivos y asistentes de dirección

**Ritmo**: resumen diario de agenda y pendientes; informe semanal del director; preparación de viajes y reuniones. **Sistemas**: Outlook, Teams, calendarios, correo. **Aprueba**: el propio ejecutivo; el asistente prepara y filtra.
**Fricción**: el asistente humano gestiona agenda y confidencias; delegar a un agente exige permisos explícitos sobre el calendario y el correo del ejecutivo, y que nada salga sin su visto bueno.
**Quick win**: «briefing del día»: entrada = calendario del día y archivos de las reuniones → salida = una página con por reunión: objetivo, 3 antecedentes con fuente, qué se espera del ejecutivo y qué decidir; sin enviar nada.
**Tenemos**: `daily_briefing.json` (un paso, usa «lo disponible»): **parcial**; calendarios Google/Microsoft por persona (`calendar/`, `meetings/`): **sí**; «preparar reunión con archivos» (`meetings` tiene brief): **parcial** [no abrí el código del brief].

### 3.5 Presupuesto anual y planeación

**Ritmo**: ciclo anual de varios meses (unos cinco, según una guía) que se construye hacia atrás desde la fecha de aprobación del consejo; muchas empresas combinan presupuesto anual con pronóstico continuo [verificado, Aleph, Stout, Wolters Kluwer; proveedores]. Fechas típicas de septiembre-noviembre: [NO VERIFICADO]. Dos mitades: arriba-abajo (FP&A) y abajo-arriba (departamentos).
**Documentos**: supuestos, plantillas de captura por departamento (Excel), consolidado, presentación al comité y al consejo.
**Sistemas**: Excel, Anaplan, SAP BPC/Oracle, Planful, Vena [práctica general; sin conectores nativos nuestros, ver comparativa del 09-12].
**Fricción**: cada departamento entrega en su formato; el consolidado se rehace; los supuestos no tienen fuente.
**Quick win**: entrada = las plantillas de Excel de 5 departamentos → salida = consolidado con comprobación de sumas, lista de celdas faltantes por departamento y resumen de desvíos contra el año anterior.
**Tenemos**: `budget_planning.json`: **parcial** (6 pasos, redacta; sin plantilla de captura por departamento ni calendario del ciclo). Los topes y presupuesto anual de IA existen (`AnnualBudgetPanel.tsx`), pero no son el presupuesto del negocio.

### 3.6 Gestión de proyectos y portafolio (PMO)

**Ritmo**: estado semanal por proyecto (semáforo, logros, siguiente, riesgos), revisión mensual del portafolio, comité de dirección trimestral, cierre con lecciones aprendidas. PMI 2026: 97 % gestionó al menos un proyecto complejo; con PMO, 63 % vs 57 % lo califica de muy exitoso; el PMO pasa de control a orquestación [verificado, PMI Pulse 2026 vía nota de prensa].
**Documentos**: plan, registro de riesgos y problemas, informe de estado, acta del comité, cierre.
**Sistemas**: MS Project, Planner, Jira, Asana, Monday, Smartsheet; Power BI para el portafolio.
**Aprueba**: patrocinador y comité de dirección por compuerta; finanzas para presupuesto.
**Fricción**: «el estado semanal es un trámite»; los gerentes de proyecto no lo entregan a tiempo.
**Qué funciona**: Planner Agent / Project Manager agent redactan el correo de estado desde el avance; un agente puede comprobar quién no entregó el informe mensual y recordar, y agendar las juntas de gobierno recurrentes [verificado, resumen de Microsoft; no probé el producto].
**Quick win**: entrada = lista de proyectos (Excel/Project exportado) con avance → salida = semáforo por proyecto, diferencias con la semana anterior, riesgos nuevos, «sin actualización en 7 días» y borrador del informe al comité.
**Tenemos**: **sí, base fuerte**: proyectos con dependencias, compuertas, hitos, esperas, planificador y monitor (`projects/`), rol project manager. **Falta**: informe semanal automático, vista de portafolio (varios proyectos, un semáforo), plantilla de lanzamiento de campaña/producto, importar un plan de MS Project/Planner (no hallé importador: `grep` de `mpp`/`planner` sin resultados en `backend/internal`).

### 3.7 Reuniones → acciones → responsables

**Tenemos y es fuerte**: extractor determinista de decisiones y acciones (es/en/pt), dueño por `@nombre`, `owner:` o primera persona, fecha por `AAAA-MM-DD`, `OwnerID` si coincide con un asistente, y **tareas solo tras un paso humano** (`meetings/minutes.go`, `meetings/types.go:106-116`, `service_minutes.go`).
**Falta**: (1) seguimiento: al abrir la reunión siguiente de una serie, mostrar acuerdos abiertos de la anterior; (2) asignar a quien no estaba en la sala; (3) fechas relativas («para el viernes»), hoy solo `AAAA-MM-DD`; (4) series recurrentes (el ICS existe, no vi serie con memoria); (5) modo sellado de consejo (ver 3.3).

### 3.8 Qué falta para Dirección en una línea
Plantilla PowerPoint, una página con fuentes por cifra, OKR con datos reales, tablero de portafolio y seguimiento de acuerdos entre reuniones, y paquete de consejo sellado.

---

## 4. Fricciones transversales y cómo se quitaron

| Fricción | Dato | Cómo lo quitaron | Nuestra respuesta |
|---|---|---|---|
| «No usa nuestra plantilla» | Copilot lee las diapositivas de ejemplo de la plantilla, luego layouts; exige `.pptx/.potx`, marcadores de posición (no cuadros de texto), diseñada en PowerPoint de escritorio; si hay pocas diapositivas de ejemplo cae al patrón y sale «menos de marca»; no cambia tamaños de fuente [verificado, soporte de Microsoft]. Modo estricto de marca (septiembre 2026) [verificado, MC1470415 vía resumen]. ChatGPT para PowerPoint «trabaja dentro de plantillas existentes donde sea posible», pero fuentes personalizadas y plantillas complejas fallan [verificado, ayuda de OpenAI y guías] | Cargar la plantilla una vez por el gestor de marca; la IA siempre trabaja desde ella; revisión de «fuera de plantilla» | **Plantilla de empresa y de departamento** (ver C1) |
| Una cifra sin fuente | Nadie con calibración verificada [competitive-review, no verificado]; Copilot en Power BI pone notas al pie hacia los visuales [verificado] | Citas por cifra | Fuentes por entregable (ver C3) |
| Confidencialidad del consejo | ver 3.3 | Sellado, sin grabación, política escrita | C7 |
| Marca convergente | 66 % lo teme [verificado] | Voz como paquete con ejemplos; revisión humana | C4 |
| Etiquetado de IA | UE art. 50 [verificado] | Marca visible y registro de qué piezas llevan IA | C8 |

---

## 5. Cambios propuestos (implementables, con ruta y tamaño)

B = días, M = 1-3 semanas, A = más.

**C1. Crear y editar PowerPoint con la plantilla de la empresa** (M)
- Qué: leer `.pptx` (texto, notas, tablas) y crear/editar con la plantilla. La empresa sube **una vez** su `.potx/.pptx` (como los «Brand Kit» de Microsoft); el servidor extrae layouts y marcadores y construye cada diapositiva solo con layouts de la plantilla («modo estricto»: no inventar layouts). Salida de una página de resumen y de paquete.
- Dónde: nuevo `backend/internal/officedoc/pptx.go` (lectura y escritura OOXML, mismo estilo que `docx.go`), quitar `.pptx` de la lista de rechazo (`officedoc/edit.go:123`), formato `pptx` en `artifacts/export.go`, almacén de plantilla por empresa/oficina junto a `officetemplates/` (hoy sirve a otra cosa: llevar un departamento a otra empresa).
- Criterios de aceptación: un `.pptx` con 3 layouts → deck de 6 diapositivas con marcadores rellenos, sin cuadros sueltos, abierto sin reparar en PowerPoint; si la plantilla tiene menos de 2 diapositivas de ejemplo, avisar.
- Riesgo: fuentes y diseños complejos fallan hasta en los grandes [verificado]; probar con 3 plantillas reales del cliente.

**C2. Revisor de afirmaciones y biblioteca de afirmaciones aprobadas** (M)
- Qué: (a) lista por empresa de **afirmaciones aprobadas** (texto, producto, país, soporte = archivo, vigencia, aprobó, fecha); (b) un paso «revisión previa» que divide una pieza en afirmaciones y las cruza con la lista y con los archivos; (c) tabla de salida (afirmación, tipo, soporte, riesgo, cambio); (d) la envía a legal como aprobación con la tabla adjunta.
- Dónde: nuevo paquete `backend/internal/claims/` (almacén por oficina, sellado D3), paso en `workflows/marketing_campaign.json` y plantilla de pedido en `requestlib`; reutilizar aprobaciones (`application/approvals.go`).
- Aceptación: pieza con 5 afirmaciones, 2 con soporte, 3 sin → 3 marcadas «sin soporte»; ninguna publicada; el revisor legal ve de dónde sale cada soporte.
- Nota legal: LFPC art. 32 (MX) [secundaria; verificar texto]; UE: reglas propias. **No afirmar cumplimiento**; es una ayuda al revisor.

**C3. Fuentes por entregable (archivo, página, celda) y «solo lo rastreable»** (M)
- Qué: cada cifra de un resumen ejecutivo, informe o paquete lleva su origen; si no se pudo rastrear, se marca. Es el punto 4 del resumen de `competitive-review-2026-12-no-tecnicos.md` («no empezado»); aquí es la condición de usar la IA para Dirección y Consejo.
- Dónde: `artifacts/` (metadatos de cita), `drive/chunksearch.go` (ya guarda `Page`), plantilla de «una página».

**C4. Voz de marca como paquete versionado y probado** (B-M)
- Qué: pestaña «Voz» en Cómo trabajamos: rasgos, palabras sí/no, ejemplos antes/después, reglas por canal; lista de palabras prohibidas con comprobación automática antes de entregar; «prueba de voz» (5 pedidos tipo que el líder califica) al guardar una versión.
- Dónde: `backend/internal/houserules/` (nueva sección estructurada, mismos versionado y capas empresa/oficina; subir `MaxChars` o nueva capa de ejemplos), comprobación en el runtime antes de «hecho».
- Aceptación: una palabra prohibida en el texto → la tarea vuelve a rehacer antes de pedir aprobación; la versión se puede restaurar.

**C5. Calendario editorial con estados, responsables y recurrencia** (M)
- Qué: objeto «pieza» (título, canal, fecha de salida, estado: borrador / revisión de marca / revisión legal / aprobada / programada / publicada / retirada, responsable por estado, vínculo a la campaña y a las afirmaciones). Vista mes/semana; **tareas recurrentes** («cada lunes preparar el calendario de la semana siguiente», «el día 25 cerrar el mes que viene») creadas por la persona desde el chat sobre `triggers/schedule.go`; hitos comerciales precargados por país (Hot Sale, Buen Fin) editables.
- Dónde: `backend/internal/calendar/` ya existe para reuniones y ICS; nuevo `contentcal/` o extensión de proyectos (nodo de tipo «pieza»); exportar a ICS y a Excel (`artifacts/export.go`).
- Aceptación: arrastrar una pieza cambia fecha y avisa al revisor; una recurrente no dispara dos veces (usar la clave de ocurrencia existente).

**C6. OKR con métrica, meta, valor y check-in desde datos reales** (M-A)
- Qué: ampliar `goals` con resultados clave (métrica, unidad, inicio, meta, valor actual, origen: hoja de Excel/Drive, base de datos, API propia, manual), calificación 0-1, confianza y comentario de check-in semanal; árbol (corporativo → departamento → subdepartamento) con avance que sube; alertas «sin actualizar»; el valor se lee de la fuente y la persona confirma. Resultado: tablero para el comité y base del «informe del mes».
- Dónde: `backend/internal/goals/` (hoy sin métrica), `connections/database_service.go` y `connections/customapi/` para el valor, `triggers/` para el check-in, `frontend/src/components/company-home/` (sección en «Resultados»).
- Aceptación: un KR enlazado a una celda de Excel cambia de 40 a 55 % al actualizarse el archivo, y la bitácora dice quién lo confirmó. Mantener la regla de no mostrar «ahorro de personas».
- Oportunidad: Viva Goals ya no existe [verificado].

**C7. Paquete de consejo y de comité, sellado** (M)
- Qué: plantilla «Paquete de consejo» (agenda, informe del director, financieros, riesgos, asuntos a votar, anexo de fuentes) y «Paquete de comité»; flujo con **liberación** por el secretario; modo «borrador para el secretario» (sin transcripción retenida, resultado visible solo para él hasta liberar, sin copia en el chat de otros); política de retención por defecto corta para borradores.
- Dónde: `workflows/` (`board_pack.json`, `committee_pack.json`), oficina privada «Consejo» con D3 (`officeaudience/`), `docretention/` y `legalhold/` existentes, función de Dirección «secretario del consejo».
- Aceptación: un borrador no aparece en la búsqueda ni en trazas de otros; liberar crea la versión oficial con el nombre de quien la liberó.
- Nota: la recomendación sobre actas por IA es de firmas de EE. UU./RU; validar con un abogado corporativo local antes de prometer nada.

**C8. Etiqueta «generado con IA» y registro de piezas con IA** (B-M)
- Qué: al exportar o marcar una pieza como externa, opción de añadir la leyenda y guardar en la bitácora qué pieza llevó IA; por país (UE sí por art. 50; MX [NO VERIFICADO] sin obligación equivalente hallada).
- Dónde: `artifacts/export.go`, `audit/`.

**C9. Informe semanal de estado y vista de portafolio** (M)
- Qué: cada proyecto genera semanalmente un borrador de estado (semáforo, logros, siguiente, riesgos, decisiones pedidas) a su responsable; el PMO ve el portafolio (todos los proyectos, un semáforo, lo que no se actualizó); un correo/notificación al que no entregó. Importar un plan desde Excel/MS Project (CSV/XLSX) como proyecto.
- Dónde: `projects/monitor.go`, `triggers/schedule.go`, vista nueva en Empresa › Resultados, `notify/`.

**C10. Acta → acuerdos con seguimiento entre reuniones** (B-M)
- Qué: series de reunión; al abrir la siguiente, lista de acuerdos abiertos de la anterior (con dueño y fecha); fechas relativas («para el viernes») resueltas contra el calendario; los acuerdos sin dueño se piden a la persona antes de crear tareas (ya hay paso humano).
- Dónde: `meetings/minutes.go` (fechas), `meetings/service_minutes.go`, `calendar/ics.go`.

**C11. Paquetes de departamento «Marketing y Comunicación» y «Dirección / PMO»** (B)
- Qué: `deptpacks/packs/marketing.json` y `direction.json` con 8-10 pedidos listos (brief, pieza en cinco canales, revisor de afirmaciones, comunicado y Q&A, calendario del mes, una página, minuta, estado semanal, OKR check-in, paquete de comité); rol propio «Marca y comunicación» en `roles/templates/` en vez de reusar `sales`/`analyst` (`professions.go:34-35`).
- Aceptación: al crear la oficina de Marketing hay 8 pedidos útiles sin escribir nada.

**C12. Formularios guiados para los pedidos de marketing y dirección** (B-M)
- Qué: en vez de `{{huecos}}` de texto, campos con tipo (canal, país, fecha, archivo, público), listas y valores por defecto de la empresa. Ya hay artefacto `form` (`artifacts/types.go`).

**C13. Glosario de la empresa** (B)
- Qué: términos, siglas y nombres de producto con definición y «no traducir»; comprobación automática; comparte capa con Voz (C4). Hoy es texto libre dentro de `houserules`.

**C14. Métricas de éxito por sub-área** (B)
Medir **tiempos de ciclo y retrabajo** (`outcomes/`), no «ahorro de personas»:
| Sub-área | Métrica | Fuente |
|---|---|---|
| Contenido | tiempo de borrador → aprobado; rondas de revisión por pieza; % de piezas con afirmaciones sin soporte detectadas antes de legal | calendario editorial + revisor |
| Prensa | tiempo de hecho → comunicado aprobado | pieza + aprobaciones |
| Dirección | tiempo de preparación del paquete; % de cifras con fuente; acuerdos cerrados a tiempo | C3, C10 |
| PMO | % de proyectos con estado a tiempo; diferencia entre semáforo declarado y real | C9 |
| OKR | % de KRs con dato fresco (<14 días) | C6 |
Línea base la fija el líder (ya existe en `outcomes/`).

**C15. Integración con Teams y Outlook para el ejecutivo** (A; ya en el plan general)
`@agente` en Teams y complemento de PowerPoint/Outlook son del documento competitivo; aquí solo se señala que **sin PowerPoint (C1) no hay valor para Dirección** y con Teams el uso se multiplica.

---

## 6. Tabla priorizada (impacto × esfuerzo)

Prioridad: P1 = impacto alto y esfuerzo bajo/medio, hacer ya; P2 = alto impacto, esfuerzo alto, planear; P3 = medio.

| # | Cambio | Área | Estado hoy | Esfuerzo | Prio |
|---|---|---|---|---|---|
| 1 | C1 PowerPoint con la plantilla de la empresa (leer y crear) | Dirección y Marketing | no | M | P1 |
| 2 | C3 Fuentes por cifra en cada entregable («una página», paquete) | Dirección | parcial | M | P1 |
| 3 | C2 Revisor de afirmaciones + biblioteca de afirmaciones aprobadas | Marketing | no | M | P1 |
| 4 | C11 Paquetes «Marketing y Comunicación» y «Dirección / PMO» + rol de marca | ambas | no | B | P1 |
| 5 | C4 Voz de marca estructurada con ejemplos, palabras prohibidas y prueba | Marketing | parcial | B-M | P1 |
| 6 | C5 Calendario editorial con estados, responsables y recurrencia | Marketing | no | M | P1 |
| 7 | C10 Acta → acuerdos con seguimiento entre reuniones y fechas relativas | Dirección | parcial (fuerte) | B-M | P1 |
| 8 | C6 OKR con métrica, meta, valor desde datos y check-in | Dirección | parcial (solo «para qué») | M-A | P1/P2 |
| 9 | C9 Informe semanal de estado y vista de portafolio; importar plan de Excel | PMO | parcial | M | P1 |
| 10 | C12 Formularios guiados en los pedidos | ambas | parcial | B-M | P1 |
| 11 | C7 Paquete de consejo sellado y modo «borrador para el secretario» | Dirección | parcial (seguridad sí, flujo no) | M | P2 |
| 12 | C14 Métricas de éxito por sub-área en Resultados | ambas | parcial | B | P1 |
| 13 | Tareas recurrentes creadas por el empleado desde el chat (dependencia de C5/C9) | ambas | parcial (solo admin) | M | P1 |
| 14 | C8 Etiqueta «generado con IA» y registro de piezas con IA | Marketing | no | B-M | P2 |
| 15 | C13 Glosario de empresa con comprobación | ambas | parcial | B | P3 |
| 16 | Presupuesto anual del negocio: plantilla de captura por departamento y consolidado con comprobación de sumas | Dirección | parcial | M | P2 |
| 17 | Clasificador de comentarios y menciones con escalamiento a legal/vocero | Marketing (redes y prensa) | no | B | P3 |
| 18 | Plantillas de proyecto: lanzamiento de campaña, lanzamiento de producto, evento | PMO y Marketing | no (solo 3 plantillas) | B-M | P3 |
| 19 | «Embargo»: piezas de prensa visibles solo para Comunicación y vocero hasta liberar | Marketing | parcial (oficina privada) | B | P3 |
| 20 | C15 Presencia en Teams y complemento de PowerPoint/Outlook (referencia al documento competitivo) | ambas | no | A | P2 |

---

## 7. Quick wins de la semana 1 (resumen para el piloto)

| # | Quick win | Entrada | Salida | Con lo que ya hay |
|---|---|---|---|---|
| 1 | Pieza en cinco canales | brief + Cómo trabajamos | 5 versiones borrador | sí (pedido en `requestlib`, agente sales) |
| 2 | Revisor de afirmaciones (versión manual) | texto + archivo de soporte | tabla afirmación/soporte/riesgo | parcial: pedido a mano; la tabla fiable llega con C2/C3 |
| 3 | Una página para el director | informe largo | resumen con cifras y origen | parcial: sin cita rastreable hasta C3 |
| 4 | Minuta con acuerdos | notas pegadas | decisiones + acciones con dueño y fecha | sí (`meetings`) |
| 5 | Estado semanal de proyectos | Excel de avance | semáforo y diferencias | parcial (manual hasta C9) |
| 6 | Consolidado de presupuestos | 5 Excel departamentales | consolidado + faltantes | parcial (`artifacts/calc.go`) |
| 7 | Comunicado + Q&A difícil | hechos + citas aprobadas | comunicado y 10 preguntas | sí (agente redactor) |
| 8 | Briefing del día del ejecutivo | calendario + archivos | una página por reunión | parcial (`daily_briefing`) |

Regla de oro del piloto: **cada quick win termina en «borrador»**; nada se publica ni se envía solo.

---

## 8. Lo que no pude verificar

- Cómo aprueban comunicados las grandes empresas mexicanas (dirección general, legal, RR. HH.), y qué ritmo de comunicación interna usan: no hay fuentes públicas halladas.
- El código del CONAR de México y su trato de IA e influencers; la existencia de obligaciones mexicanas de etiquetado de IA.
- El texto oficial vigente del art. 32 de la LFPC (solo fuentes secundarias) y su relación con las reglas de promociones.
- Uso de Meltwater/Cision y de portales de consejo en LatAm; frecuencia de sesiones del consejo en México; fechas del ciclo presupuestal por empresa; Hot Sale y Buen Fin 2027.
- Alcance y plan exacto de «Brand Intelligence» de Canva (abril 2026); disponibilidad de ChatGPT para PowerPoint (fuentes contradicen: beta vs. disponible general) y su manejo del patrón de diapositivas.
- Si Teams asigna responsables de acción con fiabilidad y si hay envío nativo a Planner (solo hallé prompts de comunidad).
- Las cifras de Optimizely y Veeva son de proveedores de software; PMI Pulse 2026 viene de la nota de prensa, no leí el informe.
- No probé ningún producto de la competencia; no abrí `meetings` brief ni los textos de todos los flujos de i18n.

---

## 9. Fuentes

- Microsoft, [Keep your presentation on-brand with Copilot](https://support.microsoft.com/en-US/PowerPoint/copilot/keep-your-presentation-on-brand-with-copilot) (leída); [Brand Kit y habilidades en Copilot en PowerPoint](https://techcommunity.microsoft.com/blog/microsoft-copilot-blog/brand-kit-and-skills-in-copilot-in-powerpoint/4554932); [Brand kits](https://support.microsoft.com/topic/6bc8a5a7-5697-466b-9e1f-302a38d44afc); [MC1470415, adherencia estricta](https://mc.merill.net/message/MC1470415) (solo resumen de búsqueda); [Q&A de la comunidad sobre plantillas](https://learn.microsoft.com/answers/a/12962442).
- OpenAI, [ChatGPT for PowerPoint](https://help.openai.com/en/articles/20001242-chatgpt-for-powerpoint) (resumen).
- Optimizely, [Global Study 2026](https://www.optimizely.com/field-notes/guides/optimizely-2026-global-study) (leída; proveedor).
- Veeva, [Agentic AI for MLR](https://www.veeva.com/blog/agentic-ai-for-mlr-the-highest-impact-area-of-content/) y [Implementing AI in MLR](https://www.veeva.com/eu/blog/implementing-ai-in-mlr-5-learnings-for-biopharma-content-leaders/) (resumen; proveedor).
- Adobe, [GenStudio Brand Compliance](https://business.adobe.com/products/genstudio/performance-marketing/brand-compliance), [GenStudio en MAX 2025](https://news.adobe.com/news/2025/10/adobe-max-2025-genstudio).
- Canva, [Aprobación de diseños en Enterprise](https://www.canva.com/en_in/help/design-approval-for-enterprise/), [Brand controls](https://www.canva.com/en_in/help/brand-control/); Forrester, [Canva como plataforma de IA empresarial](https://www.forrester.com/blogs/canva-recasts-itself-as-an-ai-platform-for-enterprise-work/).
- Sked Social, [Flujo de aprobación en redes](https://skedsocial.com/es/blog/social-media-approval-workflow) (proveedor).
- Hot Sale y Buen Fin 2026: [Xataka México](https://www.xataka.com.mx/seleccion/hot-sale-2026-tiene-fecha-mexico-9-dias-promociones-internet-tiendas-fisicas), [Bloomberg Línea](https://www.bloomberglinea.com/latinoamerica/mexico/cuando-es-el-buen-fin-2026-en-mexico-fechas-y-cuantos-dias-duraran-los-descuentos/), [N+](https://www.nmas.com.mx/economia/el-buen-fin-2026-cambia-de-dias-cuando-es-fecha-inicio-detalles-temporada-ofertas/).
- Publicidad MX: [Ley Federal de Protección al Consumidor, Justia](https://mexico.justia.com/federales/leyes/ley-federal-de-proteccion-al-consumidor/capitulo-iii/); [IDC Online sobre publicidad engañosa](https://idconline.mx/corporativo/2026/11/04/publicidad-enganosa-como-detectarla-durante-el-buen-fin-2026); [El Imparcial](https://www.elimparcial.com/mexico/2026/10/12/como-denunciar-publicidad-enganosa-ante-profeco/).
- Datos MX: [EY, nueva LFPDPPP](https://www.ey.com/es_mx/technical/tax/boletines-fiscales/nueva-ley-federal-proteccion-datos-personal-posesion-particulares), [Garrigues](https://www.garrigues.com/es_ES/noticia/mexico-nueva-ley-federal-proteccion-datos-personales-posesion-particulares-introduce), [Littler](https://www.littler.com/news-analysis/asap/mexico-tiene-nueva-ley-en-materia-de-proteccion-de-datos-personales).
- Etiquetado de IA UE: [Código de prácticas, Comisión Europea](https://digital-strategy.ec.europa.eu/en/policies/code-practice-ai-generated-content), [Addleshaw Goddard](https://www.addleshawgoddard.com/en/insights/insights-briefings/2026/technology/eu-ai-act-code-practice-marking-labelling-ai-generated-content/).
- Códigos de autorregulación: [CONAR Chile, 7.ª edición](https://www.df.cl/marketing/conoce-las-principales-actualizaciones-de-la-7-edicion-del-codigo-de-etica), [Cuatrecasas, código de influencers (España)](https://www.cuatrecasas.com/es/latam/propiedad-intelectual/art/nuevo-codigo-conducta-publicidad-influencers-contenido-claves-practicas).
- Consejo: [Harvard Law School Forum, AI Drafting Board Minutes (junio 2026)](https://corpgov.law.harvard.edu/2026/06/22/ai-drafting-board-minutes-hold-up-wait-a-minute-its-complicated/), [Skadden](https://www.skadden.com/insights/publications/2026/06/the-informed-board/ai-drafting-board-minutes), [Clifford Chance](https://www.cliffordchance.com/insights/thought_leadership/across-the-board/articles/2026/03/generative-ai-tools-in-the-boardroom.html), [Debevoise sobre Delaware](https://www.debevoise.com/insights/publications/2026/09/delaware-chancery-decision-highlights-risks-of-ai), [Foley](https://www.foley.com/insights/publications/2026/09/the-board-directors-playbook-responsible-director-use-of-artificial-intelligence/), [White & Case](https://www.whitecase.com/insight-alert/ai-boardroom-privilege-and-recording-decisions); paquete de consejo: [Diligent](https://www.diligent.com/resources/blog/board-pack), [Board Intelligence](https://www.boardintelligence.com/blog/a-guide-to-creating-effective-board-packs).
- Gobierno corporativo MX: [Código CCE 2025, BMV](https://www.bmv.com.mx/docs-pub/MARCO_NORMATIVO/CTEN_MNOD/C%C3%B3digo%20de%20Principios%20y%20Mejores%20Pr%C3%A1cticas%20en%20Gobienro%20Corporativo%20CCE%20(11-02-25).pdf), [EY, 8 claves](https://www.ey.com/es_mx/services/financial-accounting-advisory-services/8-claves-mejores-practicas-gobierno-corporativo-2025).
- OKR: [Microsoft, retiro de Viva Goals](https://learn.microsoft.com/en-us/viva/goals/goals-retirement-faq); [ritmo del negocio en Viva Goals](https://learn.microsoft.com/en-us/viva/goals/viva-goals-healthy-okr-program/rhythm-of-business-overview); [Tability](https://tability.io/okrs/a-simple-weekly-ritual-to-track-okrs); [Weekdone](https://blog.weekdone.com/okr-scoring/); [Profit.co](https://www.profit.co/blog/okr-fundamentals/okr-best-practices-what-high-performing-teams-actually-do/).
- PMO: [Planner Agent, informes de estado](https://support.microsoft.com/office/d9c87789-da05-4606-b1ff-27fc4f1bf999); [Microsoft, automatizar actualización de proyectos con agente](https://support.microsoft.com/en-us/topic/42e4e155-0a29-4573-b0bf-74906a94ac35); [PwC, estado del PMO automatizado](https://www.pwc.com/us/en/tech-effect/innovation/automate-pmo-status-reporting.html); [PMI Pulse 2026](https://www.pmi.org/about/press-media/2026/pulse-why-complex-projects-fail-best-practices-are-not-enough-system-thinking); [PMI, PMO reinvention](https://www.pmi.org/blog/pmo-reinvention-leading-the-shift).
- Reuniones: [Copilot en Teams, resumen](https://support.microsoft.com/en-us/office/get-started-with-copilot-in-microsoft-teams-meetings-0bf9dd3c-96f7-44e2-8bb8-790bedf066b1), [Turn meetings into momentum](https://techcommunity.microsoft.com/blog/microsoftteamsblog/turn-meetings-into-momentum-with-microsoft-365-copilot/4545675).
- Power BI: [Copilot, resumen y narrativa](https://learn.microsoft.com/power-bi/create-reports/copilot-create-narrative), [Copilot pane](https://learn.microsoft.com/en-gb/power-bi/create-reports/copilot-pane-summarize-content).
- Presupuesto: [Aleph, calendario FY2027](https://www.getaleph.com/answers/fy2027-budget-calendar), [Stout](https://www.stout.com/en/insights/article/avoid-pitfalls-ensure-efficient-2027-annual-planning-cycle), [Wolters Kluwer](https://www.wolterskluwer.com/en/expert-insights/enterprise-budgeting-planning-forecasting-ultimate-guide), [Umbrex](https://umbrex.com/resources/chief-financial-officer-handbook/annual-finance-calendar/).
- Despliegue: [Microsoft Inside Track, Copilot para ejecutivos](https://www.microsoft.com/insidetrack/blog/microsoft-365-copilot-for-executives-sharing-our-deployment-and-adoption-journey-at-microsoft/); [Viva Engage en comunicación interna de Microsoft](https://www.microsoft.com/insidetrack/blog/supercharging-our-internal-communications-at-microsoft-with-viva-engage).
- Barreras de IA en marketing: [BCG 2026](https://www.bcg.com/publications/2026/making-the-agentic-marketing-transformation-a-reality), [Deloitte CMO](https://deloitte.com/us/en/programs/chief-marketing-officer/articles/ai-cmos-experimentation-adoption.html).
- Crisis legal-comunicación: [Sullivan & Cromwell, guía de gestión de crisis](https://www.sullcrom.com/SullivanCromwell/_Assets/PDFs/News/LL-the-guide-to-corporate-crisis-management-sixth-edition.pdf) (solo el título del capítulo).
