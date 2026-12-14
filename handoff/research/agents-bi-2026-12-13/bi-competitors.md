# Competidores BI: cómo hacen lo que hace Power BI (investigación, 2026-12-13)

Objetivo: entender el patrón de mercado para una capa de reporting "tipo Power BI" en mymlflow, dirigida a analistas de datos. Implementación clean-room: aquí solo hay comportamientos y patrones, sin código DAX/LookML ni texto copiado.

## 0. Nivel de verificación (leer primero)

Fechas de las fuentes: las páginas de Microsoft Learn que se leyeron enteras llevan fecha de actualización entre 2026-10 y 2026-12.

- VERIFICADO leyendo la página oficial completa: Power BI RLS (Learn, act. 2026-11-24), relaciones del modelo (act. 2026-10-07), deployment pipelines (act. 2026-12-09), refresco de datos (act. 2026-10-01), Copilot (act. 2026-11-20).
- PARCIAL, solo resultados de búsqueda (títulos y extractos de páginas oficiales, sin abrir la página): paginated reports/embedding, dataflows Gen2, workspaces/roles, Tableau (RLS, Pulse), Looker (LookML, access_filter), Metabase (Data Studio, sandboxes, alertas, embedding), Superset (semantic layer, RLS, alertas), Qlik (Section Access, modelo asociativo), Sigma (RLS, input tables), Hex (Notebook agent, Threads).
- DÉBIL o no oficial: embedded SDK de Superset (solo texto de Preset, un proveedor comercial; la página oficial no apareció), Mode (solo páginas de marketing y comparadores; sin docs de Definitions/Helix), Evidence (README de GitHub y resúmenes de terceros), Grafana (solo índice de introducción y resúmenes; RLS de Grafana no encontrado), Tableau Next (página de marketing de Salesforce).
- NO VERIFICADO en esta sesión (lo sé por conocimiento general, puede estar desfasado): precios y licencias de todos los productos, límites exactos de Tableau/Looker/Qlik/Sigma, modelo de móvil y temas de Power BI (la búsqueda no devolvió la página), Qlik NPrinting/Insight Advisor, Looker Studio, DAX y su semántica de filtro de contexto (solo se confirmó vía el artículo de relaciones), Mode/Hex scheduling, Grafana RLS.
- Si hace falta decidir algo caro con esto, abrir la página oficial de cada punto antes.

## 1. Estado del repo (lo que ya existe en mymlflow)

Leído: handoff/ledger design-metrics, design-charts, design-chatdata, design-share, design-dataprep, design-featstore2, design-analyst-dash; código en services/api/pycaret_server/ask_data, metrics, sharing. Solo existe design-analyst-dash.md de la wave ANALYST (las ramas feat/studio-v2-analyst-dash, -sql, -reports, -pivot existen, pero no hay notas de diseño de sql/reports/pivot en el ledger: lo de esas tres ramas lo deduzco del encargo, no está verificado).

- Capa de métricas gobernadas (metrics/): slug + fuente de datos + versiones (draft, approved, superseded), agregación sum/count/count_distinct/avg/ratio, expresión con gramática propia segura, filtros por defecto, columna temporal, unidad/moneda, sinónimos es/en, aprobación solo por admin, auditoría. Sin SQL, sin joins entre fuentes, sin razón de razones, sin permisos por métrica.
- DSL Ask your data (ask_data/dsl.py, executor.py): plan JSON estricto v1 (filtros AND, group_by hasta 3 con partes de fecha y bins, hasta 6 agregaciones incluyendo `metric`, sort, limit 200, tipo de gráfico), ejecutado con pandas con topes de filas, memoria y tiempo; el LLM solo propone el plan.
- Gráficos: Plotly en la web, SVG en dashboards, PNG kaleido en shares; gráficos por modelo con caché.
- Shares (sharing/): enlace secreto público de solo lectura, snapshot congelado con allowlist, HTML sin scripts, CSP estricta, expiración, revocación, tope por workspace.
- Dataprep: recetas (join, union, filter, group_by, pivot, compute con expresiones propias) que producen un dataset derivado; es lo más parecido a Power Query/dataflows que hay.
- Dashboards (rama analyst-dash, diseñada, no verificado que esté mergeada): documento JSON versionado (30 versiones), hasta 24 paneles (kpi/table/bar/line/pie/text), hasta 6 filtros globales (rango de fechas, categórico), share congelado, límite por plan. Pendiente declarado en su propio diseño: email programado, drill-through, joins entre fuentes, pin desde Ask, caché por panel, layout drag-and-drop.
- Ya existe también: roles de workspace (admin/editor/viewer), derivados con auto-recompute (refresco), feature store, MCP de lectura de métricas.

## 2. Fichas por producto (comportamientos, en español)

### 2.1 Microsoft Power BI
1. Modelo semántico: tablas importadas o por DirectQuery, con relaciones entre ellas; se recomienda esquema en estrella (hechos y dimensiones). Una relación propaga filtros de una tabla a otra, sin imponer integridad (VERIFICADO).
2. Relaciones: cardinalidad 1:N, N:1, 1:1, N:N; dirección del filtro simple o bidireccional (esta última penaliza rendimiento y puede crear rutas ambiguas); solo una ruta activa entre dos tablas, las demás inactivas y activables por cálculo; un N:N o una relación entre fuentes se vuelve "limitada" (sin expansión de tabla, join interno) (VERIFICADO).
3. Medidas DAX: cálculos definidos en el modelo que se evalúan en el contexto de filtro de cada visual, no por fila; existen funciones para cambiar la relación activa, la dirección o aplicar filtros a tablas no relacionadas (VERIFICADO solo el listado de funciones, no su semántica completa). Es el mayor foso del producto y la curva de aprendizaje más cara.
4. Lienzo de informe: visuales sobre un modelo, interacción por defecto de filtrado cruzado y resaltado cruzado entre visuales, drill-through a página o a otro informe del mismo workspace/app pasando el contexto de filtro, marcadores, segmentadores (la parte de cross-report drill-through apareció en un resultado oficial; el resto NO VERIFICADO en detalle).
5. RLS: roles con una expresión verdadero/falso por tabla; estático (valor fijo) o dinámico (según el usuario conectado y una tabla de mapeo); los roles son aditivos; solo afecta a Viewer, no a Admin/Member/Contributor; "ver como rol" para probar; no oculta columnas (eso es seguridad a nivel de objeto); con identidad efectiva para embebido (VERIFICADO). Sin rol asignado = no ve nada.
6. Dataflows: transformación Power Query centralizada y reutilizable; Gen1 es legado, la inversión nueva va a Gen2 sobre capacidad Fabric (PARCIAL).
7. Deployment pipelines: 2 a 10 etapas (por defecto desarrollo, test, producción); se despliega copiando contenido entre etapas con "emparejado" de elementos, reglas por etapa y API REST de automatización; hay plan de despliegue con orden y acciones (VERIFICADO). Complementa la integración con Git.
8. Copilot: chat con los datos, resumen de informes, creación de páginas de informe, ayuda para escribir consultas DAX, descripciones de medidas; requiere capacidad de pago (F2 o superior, o Premium P1); recomiendan "preparar el modelo para IA" y respuestas verificadas por el autor en apps; el Copilot independiente y el de apps se anunciaron como en retirada, el del propio informe no (VERIFICADO, Learn 2026-11-20).
9. Paginated reports: informes de formato fijo para imprimir/PDF, con paginación; embebibles y desplegables por pipelines (en vista previa); no admiten dataset push al embeber (PARCIAL).
10. Embedding: "para tu organización" (el usuario ve con su identidad, requiere licencia) y "para tus clientes" (la app posee los datos, requiere capacidad; el RLS se pasa como identidad efectiva en el token) (PARCIAL/VERIFICADO en la parte RLS).
11. Workspaces y apps: roles Admin/Member/Contributor/Viewer; las apps publican contenido curado para consumidores; suscripciones por email con licencia Pro/PPU (PARCIAL).
12. Refresco: importación completa o parcial (incremental), DirectQuery sin refresco, programado hasta 8 al día en capacidad compartida y hasta 48 en Premium/PPU/Fabric, pasarela para on-premises, notificación de fallo; una clave duplicada en el lado "uno" hace fallar el refresco completo (VERIFICADO; el 8 al día es de memoria y NO VERIFICADO).

### 2.2 Tableau
1. Libros y fuentes de datos publicadas; modelo con relaciones (capa lógica) y joins; cálculos propios (campos calculados, cálculos de nivel de detalle, de tabla) NO VERIFICADO en esta sesión.
2. RLS: varias vías, desde filtros de usuario manuales (sencillos pero de mucho mantenimiento y obligan a republicar) hasta políticas de datos sobre conexiones virtuales, que Tableau recomienda en la mayoría de los casos y exigen Data Management (PARCIAL, página oficial).
3. Hay que bloquear en el servidor que el espectador quite el filtro (denegar edición web, descarga, permisos) (PARCIAL).
4. Pulse: definiciones de métrica (metadatos centrales) sobre las que los usuarios siguen métricas con su propio alcance de filtros y tiempo; permisos separados para crear definiciones y ver métricas; resúmenes con insights automáticos (PARCIAL).
5. Tableau Next: capa semántica integrada en Data 360 de Salesforce y agentes (Agentforce); solo información de marketing, NO VERIFICADO como producto.
6. Embebido: JWT con atributos de usuario para controlar el acceso a datos (PARCIAL).
7. Fortaleza reconocida: visualización flexible a nivel de píxel; debilidad: gobernanza y modelado repartidos entre workbook, fuente y servidor (opinión, NO VERIFICADA).

### 2.3 Looker / LookML
1. El modelo es código: un modelo = conexión + conjunto de Explores; un Explore es el punto de entrada de consultas (el FROM); las vistas definen dimensiones y medidas sobre tablas o tablas derivadas (PARCIAL, docs oficiales).
2. Las medidas se definen una vez en la capa de modelado y todo (dashboards, API, chat) las lee: es el patrón que design-metrics ya cita.
3. Joins declarados en el Explore con cardinalidad, de modo que el motor genera el SQL correcto sin que el analista escriba joins (NO VERIFICADO en esta sesión, conocimiento general).
4. RLS: `access_filter` por Explore con un campo y un atributo de usuario; los atributos se asignan a grupos o usuarios, y el del usuario pisa al del grupo; hay también access grants por atributo para ocultar campos (PARCIAL).
5. Control de versiones con Git, entornos de desarrollo por analista, validadores de contenido (NO VERIFICADO).
6. Programaciones y alertas por email/Slack/webhook, embedding con SSO (NO VERIFICADO, la búsqueda no devolvió esas páginas).
7. Lo que implica para nosotros: modelo declarativo + generación de consultas + permisos por atributo; el precio es una curva de aprendizaje de modelado y que el analista no puede improvisar fuera del modelo.

### 2.4 Metabase
1. Modelo de datos en capas: Data Studio con Biblioteca (tablas y métricas curadas), Glosario de términos para personas y agentes, métricas como lógica de agregación guardada, y las "transforms" que crean una tabla persistente en la base (los "models" se sustituyen por transforms según una guía) (PARCIAL; páginas con mezcla de blogs).
2. Publicar tablas y métricas es de planes Pro y Enterprise (PARCIAL).
3. Permisos: sandboxes (RLS y seguridad a nivel de columna) solo en planes de pago (PARCIAL).
4. Embedding modular: modo invitado (sin autenticación, "guest embedding") y modo autenticado con SSO; antes se llamaban embedding firmado y estático (PARCIAL).
5. Alertas por email, Slack o webhook; página de admin para ver y editar todas las alertas; en planes de pago se pueden limitar los destinatarios a dominios aprobados (PARCIAL).
6. Fortaleza: preguntas guiadas sin SQL para quien no es analista, más editor SQL; coste: el modelado es más ligero que LookML.

### 2.5 Apache Superset
1. Capa semántica ligera: datasets con columnas virtuales, métricas y certificación; el admin decide qué campos y agregaciones se ofrecen (PARCIAL, extracto oficial).
2. RLS: reglas de filtro por tabla asignadas a roles (y ahora a otros sujetos) (PARCIAL).
3. Alertas e informes programados por email y Slack, con documentación dedicada (PARCIAL).
4. Embedding: SDK que incrusta un dashboard en un iframe con tokens de invitado de corta vida y RLS por cliente; la fuente es de Preset, NO una página oficial de Apache (DÉBIL).
5. Es el mayor referente open source de "todo en uno", con editor SQL (SQL Lab) y constructor de gráficos; el modelo de relaciones entre tablas es pobre (NO VERIFICADO, conocimiento general: se resuelve con datasets virtuales basados en SQL).

### 2.6 Grafana
1. Orientado a observabilidad y series temporales: paneles sobre fuentes de datos, variables de plantilla que hacen un dashboard reutilizable (PARCIAL).
2. Alertas como ciudadano de primera clase, definidas en UI o aprovisionadas con archivos o Terraform (PARCIAL).
3. Dashboards como código y aprovisionamiento para gestionar muchos equipos (PARCIAL).
4. Dashboards públicos/compartidos sin acceso a la organización (PARCIAL).
5. Informes PDF programados son función de Enterprise (PARCIAL).
6. Permisos por carpeta, dashboard y fuente de datos en Enterprise; RLS por fila no encontrado (NO VERIFICADO).
7. Lección: alertas y "dashboards as code" bien resueltos; no es un modelo semántico de negocio.

### 2.7 Qlik
1. Modelo asociativo: las selecciones se combinan con AND entre campos y el motor colorea valores seleccionados, posibles, alternativos y excluidos; mostrar lo que queda excluido es parte del descubrimiento (VERIFICADO en la página oficial de Qlik Cloud, según el extracto).
2. Section Access: tabla de seguridad con usuario y nivel de acceso, comparada con el proveedor de identidad; sin acceso válido no se abre la app; el campo de grupo no existe en algunos planes (PARCIAL).
3. Datos cargados vía script de carga y modelo en memoria; la seguridad vive en la propia app (conocimiento general, NO VERIFICADO).
4. Insight Advisor, Qlik Answers, NPrinting para informes programados: NO VERIFICADO, la búsqueda no los devolvió.
5. Lección: el filtrado asociativo con "valores excluidos visibles" es diferenciador de exploración; difícil de copiar sin su motor.

### 2.8 Sigma
1. Hoja de cálculo sobre el almacén de datos en vivo, sin extraer datos; modelos de datos y libros (conocimiento general, NO VERIFICADO el detalle).
2. RLS por atributo de usuario (recomendado), por pertenencia a equipo o por email; no aplicar RLS desde un control, solo en el elemento; borrar un atributo hace que las fórmulas evalúen a nulo; puede asignar un rol de Snowflake por usuario para usar sus políticas de fila y máscara (PARCIAL, docs oficiales).
3. Tablas de entrada (input tables) y write-back al almacén: los usuarios de negocio capturan datos que vuelven a la base, con registro de ediciones; disponible en Snowflake, Databricks y Redshift (PARCIAL).
4. Embedding con valores de atributo pasados en la URL firmada (PARCIAL).
5. Diferenciador: write-back y planificación/captura de datos por el usuario de negocio.

### 2.9 Hex
1. Notebook colaborativo SQL + Python con apps publicadas y programación (programación NO VERIFICADA aquí).
2. Notebook agent para generar y editar celdas con lenguaje natural (editor o superior) y Threads, interfaz conversacional para quien no programa (rol Explorer o superior); lo publicado alimenta el contexto de Threads; hay integración con Slack y MCP (PARCIAL).
3. Modeling workbench y sincronización de modelos semánticos existentes (dbt/Cube NO VERIFICADO) (PARCIAL).
4. "Chat with App" para consumidores de apps publicadas (PARCIAL).
5. Lección: el flujo analista escribe, publica, y el consumidor conversa con lo publicado, con la capa semántica como contexto de la IA.

### 2.10 Mode
1. Flujo SQL + notebook Python/R sobre informes; ThoughtSpot adquirió Mode y la oferta posterior se llama Analyst Studio (PARCIAL, fuentes comerciales).
2. Embebido de marca blanca para productos (fuente de terceros, DÉBIL).
3. Definitions (capa de métricas) y Helix (motor de datos): NO VERIFICADOS, la búsqueda no los devolvió.
4. Lección: el analista de SQL entra por la consulta guardada, no por el modelo; encaja con el editor SQL de la wave ANALYST.

### 2.11 Evidence
1. BI como código: Markdown con SQL incrustado y componentes preconstruidos; genera un sitio estático desplegable en cualquier hosting (PARCIAL, README y resúmenes).
2. Páginas con plantillas por bucles (existe una página "loops"; no se leyó) y proyecto bajo Git (PARCIAL).
3. Hay un producto hospedado, Evidence Studio (PARCIAL).
4. Lección: versionado por Git, revisión por PR y despliegue estático encajan con nuestro share congelado sin scripts.

## 3. Síntesis

### 3.1 Las 12 capacidades de un BI moderno, ordenadas por cuánto empujan a dejar de pagar Power BI/Tableau (mi criterio, no medido)

1. Conectores y datos frescos (refresco programado, incremental, varias fuentes). Sin datos al día no hay informe.
2. Dashboards interactivos con filtros globales, cross-filter y drill-through. Es lo que ve el jefe del analista.
3. Capa semántica con medidas calculadas (una definición, un número en todas partes).
4. Modelo con relaciones entre tablas (estrella, cardinalidad, ruta de filtros). Es lo que permite analizar sin escribir joins.
5. Compartir y distribuir: workspaces, apps, enlaces, suscripciones por email, PDF programado.
6. Seguridad por fila por visor (RLS dinámica), imprescindible para pasar de "uso del equipo" a "uso de la empresa".
7. Alertas sobre métricas.
8. Autoservicio con IA / lenguaje natural sobre el modelo gobernado (Copilot, Pulse, Threads).
9. Embedding y white-label (el segundo motivo de compra en software que se revende).
10. Informes de formato fijo / paginados (facturas, PDF imprimibles).
11. Ciclo de vida: versionado, entornos, despliegue entre etapas, Git.
12. Apariencia y móvil: temas, plantillas, vista móvil, tamaños de lienzo.

### 3.2 Tabla capacidad x quién la tiene (S = sí y nativo, P = parcial o de pago/enterprise, N = no o no verificado; basada en lo investigado, con las lagunas del apartado 0)

| Capacidad | Power BI | Tableau | Looker | Metabase | Superset | Grafana | Qlik | Sigma | Hex | Mode | Evidence | mymlflow (tras ANALYST) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 Refresco programado de datos | S | S | S | P | P | S | S | S | S | S | P (build) | P (derivados auto-recompute) |
| 2 Dashboards + filtros + drill | S | S | S | S | S | S | S | S | P | S | P | P (filtros globales; sin drill) |
| 3 Medidas calculadas gobernadas | S (DAX) | P (Pulse, campos calc.) | S (LookML) | P (Data Studio, pago) | P (métricas de dataset) | N | S (script/expr.) | S | P | P (no verificado) | N | S (metrics, gramática propia) |
| 4 Relaciones entre tablas | S | S | S (joins en Explore) | P | N/P | N | S (asociativo) | P | P | N | N | N (dataprep join sí; sin modelo) |
| 5 Distribución (apps, email, PDF) | S | S | S | S | S | P (PDF Enterprise) | S | S | S | S | P | P (share público; reports en rama) |
| 6 RLS por visor | S | S | S | P (pago) | S | P (permisos, sin RLS verificado) | S | S | P | P | N | N (solo roles de workspace) |
| 7 Alertas | S | S | S | S | S | S | S | S | P | P | N | P (rama reports) |
| 8 IA lenguaje natural | S (Copilot) | S (Pulse/Next) | P | P | N | N | P | P | S | P | N | S (ask_data + metric) |
| 9 Embedding | S | S | S | S | S (SDK) | P | S | S | P | S | N | N |
| 10 Informes paginados | S | P | P | N | N | N | P (NPrinting) | P | N | N | N | N |
| 11 Ciclo de vida / entornos | S | P | S (Git) | P | P | S (as code) | P | P | P | N | S (Git) | P (versiones del dashboard) |
| 12 Temas, plantillas, móvil | S | S | S | P | P | P | S | S | P | P | P | N |

Nota: "N" en celdas de competidores puede significar "no encontrado en esta sesión", no necesariamente ausente.

### 3.3 Qué es realista construir sobre lo que ya hay

Encaja con poco esfuerzo (el diseño y el código existentes lo soportan):
- Medidas calculadas "estilo DAX light": la gramática de metrics/expr.py ya acepta + - * / y funciones; ampliar a medidas que combinan otras medidas y a comparaciones temporales (periodo anterior, acumulado del año) con plan de ejecución propio en pandas. NO hace falta un lenguaje tipo DAX con contexto de filtro arbitrario; el contexto de filtro de un dashboard ya existe (filtros globales).
- Cross-filter entre paneles: los filtros globales ya se traducen a filtros del DSL por panel; hacer que un clic en un panel establezca un valor de filtro global es sobre todo trabajo de web.
- Drill-through: un panel que abre otro dashboard o un plan Ask con el valor elegido como filtro; la tabla de planes y el render ya lo permiten.
- Plantillas y temas de dashboard: es solo un campo más en el documento JSON y en el snapshot de share (CSS por tema ya existe en la página pública con light/dark).
- RLS por visor v1: atributo de usuario (o equipo) -> filtro obligatorio añadido al plan antes de ejecutar, igual que ya se añaden los filtros globales; aplicable a render, a Ask y a snapshots de share (el share congela una vista, así que se genera como un "usuario" fijo). Es el patrón de Looker access_filter y de Sigma por atributo; la ventaja es que el executor es nuestro.
- Modelo con relaciones, versión mínima: definir en la fuente de datos (o en una "vista modelo") pares tabla-clave-cardinalidad y que el planner resuelva joins con la receta de dataprep (que ya sabe hacer join y as_of). Realista si se limita a estrella: una tabla de hechos y dimensiones, sin N:N ni bidireccional.
- Refresco: ya hay recompute automático de derivados; añadir "refrescar este dataset a cierta hora" y avisar en fallo. Para conectores externos, ver las limitaciones de ask_data (no consulta conectores SQL sin copia almacenada).
- Embedding v1: reutilizar el share (enlace secreto, CSP, sin scripts) como iframe permitido por dominio, con expiración corta. Un embebido con identidad (RLS por usuario final) es una fase posterior.
- Móvil: la página de share ya es responsive; falta la vista móvil del editor y orden de paneles distinto.

Ya sería caro o arriesgado:
- Un lenguaje de medidas con contexto de filtro arbitrario (CALCULATE y relacionados): enorme coste de diseño y de formación, y es justo el foso de Power BI. No recomendado.
- Informes paginados de formato fijo: otro motor de layout; aproximar con PDF desde el render del dashboard.
- Modelo asociativo estilo Qlik: requiere motor propio en memoria.
- Write-back estilo Sigma: requiere escritura en el almacén del cliente; fuera de la regla de plataforma DS/MLE.
- Copilot que crea informes completos: el LLM es solo asesor por regla del repo; se puede hacer proponiendo un documento de dashboard que el usuario aprueba.

### 3.4 Huecos que quedan tras los 4 agentes de ANALYST

Lo que cubren (según el encargo y design-analyst-dash; el resto de ramas NO verificadas): dashboards con filtros globales y share, editor SQL + constructor visual, informes programados + alertas, pivots/cohortes/embudos.

Quedan sin cubrir, de mayor a menor impacto en el reemplazo:
1. Modelo semántico con relaciones entre tablas (el diseño de métricas prohíbe joins entre fuentes; dataprep resuelve el join a mano pero no es un modelo reutilizable).
2. Lenguaje de medidas calculadas más rico: ratio solo entre dos métricas, sin razón de razones, sin comparaciones temporales, sin acumulados.
3. RLS por visor (hoy solo roles de workspace; el diseño de métricas dice "sin permisos por métrica").
4. Drill-through y cross-filter (declarado como pendiente en el diseño del dashboard).
5. Refresco de datos programado con aviso y de conectores externos (hoy solo uploads y derivados).
6. Embedding con identidad.
7. Temas, plantillas de dashboard y vista móvil.
8. Distribución al estilo "app" (paquete curado de dashboards para un grupo) y suscripciones por usuario (parte puede estar en la rama reports, no verificado).
9. Ciclo de vida entre entornos (dev, test, prod) y exportación a Git de dashboards y métricas; las versiones de dashboard ya cubren parte.
10. Informes paginados/PDF de formato fijo.
11. Semántica compartida con la IA: usar la capa de métricas y el glosario como contexto (ya se hace en ask_data para métricas aprobadas), pero sin respuestas verificadas por el autor ni catálogo de dashboards como contexto.

### 3.5 Recomendación de orden (juicio mío)

1) RLS por atributo con filtro obligatorio en el plan (rápido y desbloquea ventas a empresa). 2) Cross-filter y drill-through en el dashboard. 3) Medidas con comparaciones temporales y composición. 4) Modelo en estrella mínimo con relaciones para unir fuentes. 5) Refresco programado con alerta de fallo. 6) Embedding por iframe con dominio permitido. 7) Temas y plantillas. Lo demás, después de validar con analistas reales.

## 4. Fuentes consultadas (oficiales cuando se indica)

- Power BI RLS: learn.microsoft.com/en-us/power-bi/enterprise/service-admin-rls (redirige a la página de Fabric security), leída entera.
- Deployment pipelines: learn.microsoft.com/en-us/power-bi/create-reports/deployment-pipelines-overview (redirige a Fabric), leída.
- Relaciones: learn.microsoft.com/en-us/power-bi/transform-model/desktop-relationships-understand, leída.
- Refresco: learn.microsoft.com/en-us/power-bi/connect-data/refresh-data, leída por grep de los apartados de límites.
- Copilot: learn.microsoft.com/en-us/power-bi/create-reports/copilot-introduction, leída.
- Resultados de búsqueda (sin abrir): learn.microsoft.com embed paginated reports, dataflows gen2, service-roles-new-workspaces, desktop-cross-report-drill-through; help.tableau.com (rls_options_overview, publish_userfilters, pulse_intro, pulse_create_metrics); docs.cloud.google.com/looker (what-is-lookml, param-explore-access-filter, admin-panel-users-user-attributes); metabase.com docs (data-modeling, data-studio) y llms.txt; superset.apache.org (user-docs, admin-docs/security); help.qlik.com (section access, associative selection model); help.sigmacomputing.com (row-level-security, input-tables, user-attributes); learn.hex.tech (notebook-agent, threads); docs.thoughtspot.com (Analyst Studio notebook); github.com/evidence-dev/evidence y docs.evidence.dev; grafana.com/docs (introduction, dashboards).
