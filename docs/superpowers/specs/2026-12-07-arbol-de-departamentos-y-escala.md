# Árbol de departamentos y operación a gran escala

Fecha: 2026-12-07. Estado: propuesta de diseño (sin cambios de código). Producto: corporativos grandes con departamentos y subdepartamentos (ver `CLAUDE.md`, 2026-12-07). Relacionado: `2026-12-07-puesto-agente-configuracion-design.md` (herencia empresa › departamento › puesto › especialidad › agente).

Método: «verificado» = leído en el código (archivo:línea). «Estimado» = cálculo de orden de magnitud, **no medido**; la primera pieza del plan (§8, E0) es medirlo con datos sintéticos antes de decidir umbrales.

---

## 1. Resumen para el dueño

### El modelo en seis líneas

1. **Un solo árbol**: la empresa (General) es la raíz; cada departamento tiene un padre y puede tener hijos («Finanzas › Cuentas por pagar › Proveedores nacionales»). Cada nodo es una oficina con sus agentes, archivos, memoria y conversación propios. Hasta 6 niveles por debajo de General.
2. **El árbol ya existe a medias**: el organigrama (`orgchart`) ya guarda el departamento padre, valida ciclos y profundidad y la pantalla de departamentos ya deja elegirlo. Lo que **no** lo sabe es todo lo demás: oficinas, permisos, presupuestos, reglas, panel de dirección, selector y 3D tratan los departamentos como una lista plana. El trabajo es hacer que esas piezas lean el árbol.
3. **Un líder gestiona su rama, no ve su contenido privado**: el líder de un nodo administra la estructura de todo lo que cuelga de él (crear subdepartamentos, nombrar líderes, contratar si se le delegó, bajar presupuesto). Los chats, pedidos, archivos y memoria de un hijo privado siguen siendo solo de sus miembros (D3); el líder de arriba ve números, no contenido, salvo lo que se le **escala** a propósito (solo ese caso).
4. **Lo de arriba baja, y gana lo más estricto**: reglas («Cómo trabajamos»: primero la del padre, luego la del hijo), techos de autonomía, topes de gasto y «Nada sale sin aprobación» se heredan hacia abajo; un hijo puede apretar pero nunca aflojar. El presupuesto del hijo no puede pasar de lo que le queda al padre y el gasto de los hijos se suma al del padre.
5. **Dirección ve todo en forma de árbol**: el panel de dirección y los informes (adopción, gasto) se despliegan por ramas con totales por rama; el selector de oficina se vuelve un árbol con buscador; el 3D de cada nodo muestra solo los agentes de ese nodo.
6. **Escala**: hoy el sistema carga «todo» en memoria o en cada petición y tiene topes pensados para una empresa chica (20 agentes, 10–50 puestos de usuario, 200 departamentos, 8 llamadas simultáneas). Para 500 departamentos / 2 000 agentes / 20 000 personas hay que cambiar cómo se leen los datos (índices, paginación, resúmenes mensuales, modelo perezoso) y crear un plan Enterprise con topes por contrato.

### Los mayores riesgos de escala (ordenados)

| # | Riesgo | Dónde (verificado) | Por qué duele a 500 / 2 000 / 20 000 |
|---|---|---|---|
| 1 | **Cada llamada al modelo lee todo el historial de gasto** bajo un candado global | `application/budget.go:199-217` (`Reserve` toma `b.mu` y llama `ListUsage`), `application/budget_dept.go:84-105`, `postgres/store.go:437-446` (`SELECT … FROM usage_entries WHERE org_id=$1 ORDER BY ts, id`, sin filtro de fecha) | Con 2 000 agentes el gasto crece a millones de filas; cada reserva las trae y filtra en memoria, y las demás llamadas esperan el candado. Es el primer muro. |
| 2 | **El panel de dirección y otros informes cargan todo y filtran en memoria** | `api/direction.go:74-111` (todas las tareas, pedidos, aprobaciones y todo el uso), `api/direction_adoption.go:23` (hasta 300 000 entradas de auditoría), `person_quota.go:66`, `roi.go:200`, `chat.go:1005` | Cada apertura del panel por un administrador lee millones de filas. |
| 3 | **`GET /offices` es cuadrático** | `api/offices.go:98-111`: por cada oficina recorre **todos** los agentes y calcula `Rights`; además `officeFolderPath` (`:87`) hace 2 consultas por oficina y `drive/service.go:290-312` recorre todos los hijos de `/Oficinas` | 500 oficinas × 2 000 agentes = 1 millón de evaluaciones de derechos, 1 000 consultas y respuestas con las listas de miembros de las 500 oficinas. |
| 4 | **El modelo de oficinas se reconstruye entero** | `offices/service.go:94-170` (caché 10 s por empresa; todas las consultas de personas, miembros, agentes, accesos, extras, responsables), `service.go:31` y `Fresh()` en cada escritura; `wmu` (`service.go:~40`) es **un solo candado para todas las empresas** | Cada alta de miembro reconstruye el modelo (20 000 personas) y las altas masivas se serializan entre empresas. Sin `singleflight`, al vencer el caché N peticiones lo reconstruyen a la vez. |
| 5 | **Topes de plan hechos para una empresa pequeña** | `policy/plans.go:70-74` (MaxAgents 20 en todos los planes; MaxSeats 10/10/50), `api/roles.go:17` (`maxAgentsPerOrg = 20`, usado en 6 sitios), `orgchart/hierarchy.go:13-14` (200 departamentos, 8 niveles), `positions/types.go:32` (30 puestos por oficina), `application/queries.go:80` (`MaxParallelPerOrg: 8`) | Un corporativo con 2 000 agentes no puede ni existir; con 8 llamadas simultáneas toda la empresa hace cola. |
| 6 | **Nombres de departamento como llave** | índice único `departments_name_uq (org_id, lower(name))` en `750_departments.sql:24`; presupuesto traducido a nombre en `cmd/server/governance.go:86-101`; guardia por nombre en `budget_dept.go:21-33` | Con un árbol es normal tener dos «Proveedores nacionales» bajo ramas distintas: hoy el segundo se rechaza y el presupuesto se confundiría. |
| 7 | **Interfaz con todo en una lista** | `OfficeSelect.tsx:20,62` (todas las filas, sin buscador), `DirectionPanel.tsx:81` (una tarjeta por oficina), `officesApi.ts` (todo de una vez) | 500 filas ilegibles; sin paginación en agentes, personas ni aprobaciones. |

---

## 2. Inventario: todo lo que supone una lista plana de departamentos

### 2.1 Hallazgo clave: el árbol ya existe en el organigrama, y se pierde en la frontera

- `orgchart.Department` ya tiene `ParentID` (`orgchart/types.go:42`), validación de ciclos y profundidad (`hierarchy.go:66-105`, `MaxDepth = 8`, `MaxDepartments = 200`, `:13-14`), `WouldCycle` y `Descendants` (`hierarchy.go:136-155`), y `DeleteDepartment` rechaza borrar uno con hijos (`orgchart/service.go:295-307`). La pantalla ya lo edita (`components/org/DepartmentEditor.tsx:15-29`, `OfficesPanel.tsx:67,116`). Las plantillas de industria ya crean departamentos con padre (`orgchart/industry.go:189`). Las reglas de delegación entre personas ya cuentan «el departamento y sus subdepartamentos» (`orgchart/delegation.go:85`). `teamLead` y `canManageAgentAccess` ya suben por la cadena de padres para saber si alguien es jefe (`cmd/server/permissions.go:61-90`, `api/folder_access.go:55-90`, con tope de 32 saltos).
- **La frontera lo descarta**: al construir las oficinas, el adaptador copia solo `ID, Name, HeadUser` (`cmd/server/offices.go:52`) y `offices.Dept` no tiene padre (`offices/types.go:123`). Desde ahí todo lo que depende de oficinas (derechos, presupuesto, reglas, panel, home, selector) es plano.

### 2.2 Backend

| # | Qué supone «plano» | Archivo:línea |
|---|---|---|
| 1 | Una oficina = un departamento; `Office` sin padre, ruta ni nivel | `offices/types.go:123-160` |
| 2 | El modelo se arma con una lista de oficinas; General se inserta como oficina virtual de la que todos son miembros y los administradores son líderes | `offices/model.go:27-80` (`:41` General) |
| 3 | Un líder es líder **solo** de su oficina; `CanManage` = admin o líder directo | `offices/model.go:169-172, 195-200` |
| 4 | Derechos de un agente: dueño = líder de **su** oficina; ver trabajo = miembro u oficina abierta | `offices/model.go:214-250` (`Rights`, `CanSeeWork`) |
| 5 | `OfficesOf(user)` recorre todas las oficinas | `offices/model.go:175-183` |
| 6 | Convertir un departamento en oficina (`Enable`) crea la membresía solo con quienes están colocados **en ese** departamento | `offices/service.go:212-290` |
| 7 | `Disable`/cierre y borrado: solo miran agentes propios de esa oficina | `offices/service.go:294-330`; `orgchart/service.go:295-345` |
| 8 | Reglas de la casa: texto de la empresa + el de **una** oficina | `houserules/houserules.go:250-275` (`Effective`), `:120-130` (permisos) |
| 9 | Presupuesto por departamento: tope por id pero el guardia lo traduce a **nombre** y compara por nombre; el gasto suma solo los agentes de ese nodo | `cmd/server/governance.go:86-123`; `application/budget_dept.go:21-100`; `governance/directory.go:39-95`; `governance/http.go:227-309`; `governance/pg.go:369-401` |
| 10 | Aviso de presupuesto: `Notified(dept)` = líderes de ese nodo + dirección | `governance/directory.go:75-95` |
| 11 | Delegación del líder: dos interruptores globales (invitar, contratar), iguales para todos los departamentos | `offices/delegation.go:7-12`; `api/offices_delegation.go` |
| 12 | Puestos: `reports_to` dentro del mismo departamento, máximo 30 por oficina | `positions/types.go:32, 50-70`; `positions/service.go`; `positions/rules.go` |
| 13 | Valores por defecto y techos por departamento (P5/P6 en construcción): un solo nivel departamento → agente | `2026-12-07-puesto-agente-configuracion-design.md` §3; `positions/limits.go` (techos), `application/permissions.go` |
| 14 | Home del empleado y del líder: «líder» = líder directo de alguna oficina | `api/home.go:48-58` |
| 15 | Panel de dirección: una fila por oficina, sin padre; cuenta agentes por oficina propia | `api/direction.go:23-177` |
| 16 | Adopción: filtro `office=<id>` exacto; el líder ve «las oficinas que lidera» | `api/direction_adoption.go:11-40` |
| 17 | Aprobaciones y «Necesita tu atención»: el destinatario es el responsable → líder de **su** departamento → dirección | `needsyou/needsyou.go:19-29` (`KindAgentChange`, `KindUnowned`), `api/academy.go`, `api/feedback.go`, `api/person_quota.go` (varios usan `IsLead`) |
| 18 | Notas de memoria: ámbitos `office / person / company` (sin «rama») | `offices/types.go:44-50`; `offices/notes.go`; `818_memory_office_scope.sql` |
| 19 | Carpeta de archivos de cada oficina: una carpeta plana bajo `/Oficinas/<nombre>` | `drive/service.go:277-312` (`EnsureOfficeFolder`, `OfficeFolder`) |
| 20 | Agentes con varias oficinas («también trabaja en») entre oficinas hermanas, con aceptación del otro líder | `offices/agent_offices.go`; `832_agent_offices.sql` |
| 21 | Responsable del agente: líder de su oficina | `offices/responsible.go` |
| 22 | Nombre único global de departamento | `750_departments.sql:24`; `orgchart/hierarchy.go:76-85` |
| 23 | Etiqueta de texto `agents.department` con el **nombre** (se sincroniza al renombrar) | `750_departments.sql:13`; `orgchart/service.go:271-289` (`retag`) |
| 24 | Topes de plan por empresa (no por departamento) | `policy/plans.go:70-74`; `api/roles.go:17,123-128`; `agent_clone.go:73-78`; `agent_catalog.go:369`; `office_templates.go:700-705`; `teams.go:128-130`; `teams_catalog.go:120,300`; asientos `cmd/server/main.go:479` |
| 25 | Cola de llamadas por empresa, sin reparto entre departamentos | `application/orgqueue.go:14-15, 225-229`; `queries.go:17-20, 80`; `config/config.go:202` |
| 26 | SCIM: `/Groups` son los **roles** (dueño/administrador/miembro), no departamentos; no mueve a nadie de departamento | `scim/http.go:407-411` |
| 27 | Equipos listos / plantillas de industria / plantillas de oficina crean departamentos en una lista | `api/teams.go:187-193, 320, 403, 538`; `orgchart/industry.go:159-189`; `api/office_templates.go` |
| 28 | Mesa de ayuda / pedidos entre departamentos (en construcción): no encontré código aún; `requestlib` es una biblioteca de plantillas de pedido, no un buzón | `requestlib/requestlib.go` |

### 2.3 Frontend

| # | Qué supone «plano» | Archivo:línea |
|---|---|---|
| F1 | Selector de oficina: todas las filas, General primero, orden alfabético, sin búsqueda; con una sola oficina no hay selector | `components/nav/OfficeSelect.tsx:20,31,62`; `lib/currentOfficeLogic.ts:15-28` (`officeChoices`) |
| F2 | «Oficina actual» y `inOffice`: igualdad exacta de id (una rama no incluye a sus hijos) | `lib/currentOfficeLogic.ts:30-48`; `lib/currentOffice.ts` |
| F3 | El 3D dibuja los agentes de la oficina actual (base o «también en») | `lib/currentOfficeLogic.ts:55-100`; `components/office/OfficeScene.tsx`, `EditorLayer.tsx`, `LabelLayer.tsx` |
| F4 | Lista de oficinas y alta: «convertir un departamento en oficina», orden plano | `lib/officesLogic.ts:61-80`; `lib/officesApi.ts` |
| F5 | Panel de dirección: una tarjeta por oficina, ordenado por «necesita atención» o nombre | `components/direction/DirectionPanel.tsx:59-81`; `lib/directionLogic.ts`; `lib/directionApi.ts` |
| F6 | Ficha de departamento y aterrizaje del líder: un `leadOffice` único | `lib/deptLogic.ts:122-135, 214-235` |
| F7 | Home por niveles (`person/department/direction`): el líder recibe `office_ids` planos | `lib/homeLogic.ts`, `lib/home.ts` |
| F8 | Editor de departamentos y panel de organigrama (**ya** con padre, pero sin ruta ni arrastrar para mover) | `components/org/DepartmentEditor.tsx`, `OfficesPanel.tsx:67,116` |
| F9 | Filtros por oficina en agentes, tareas, aprobaciones, chat | `components/agents/AgentsList.tsx`, `dashboard/workspace/*`, `needsyou/NeedsYouView.tsx` |

---

## 3. Diseño del árbol

### 3.1 Estructura

- **Raíz**: General (la oficina de toda la empresa). Sus hijos directos son los departamentos de primer nivel. En la base, un departamento con `parent_id = ''` es hijo de General (así ya funcionan hoy todos los datos).
- **Nodo = departamento = oficina.** En corporativos grandes se acaba el paso opcional «convertir un departamento en oficina»: crear un departamento crea su oficina (la visibilidad por defecto es abierta salvo que se herede privada, ver 3.3). `Enable`/`Disable` quedan solo para datos antiguos.
- **Profundidad**: máximo 6 niveles por debajo de General (hoy el código permite 8; no se baja si algún cliente ya usa 7–8: antes de bajar el tope se cuenta en producción). Aviso amable al pasar de 4 («Un árbol tan profundo cuesta más de entender»).
- **Nombres y rutas**: el nombre debe ser único **entre hermanos**, no en toda la empresa (índice nuevo `(org_id, parent_id, lower(name))`). Cada nodo tiene una **ruta** legible: «Finanzas › Cuentas por pagar › Proveedores nacionales». La pantalla muestra el nombre corto con la ruta como subtítulo si hay duplicados o en buscadores y avisos. Los errores y avisos usan la ruta, nunca el id.
- **Id estable**: el id no cambia al renombrar o mover (todo —presupuesto, reglas, archivos, auditoría— cuelga del id). La etiqueta `agents.department` sigue siendo solo una etiqueta con el nombre corto.
- **Límites** (por plan): departamentos por empresa, hijos por nodo (sugerido 100 para que el árbol sea legible), puestos por departamento, agentes por departamento (ver §5).

### 3.2 Líderes por nodo y qué puede hacer el líder del padre en los hijos

Cada nodo tiene sus propios líderes (hoy `office_members.role = 'lead'`, sin cambios). Quien lidera un nodo es **líder de rama** de todo lo que cuelga de él. Se distinguen dos poderes:

| Poder | Líder del nodo | Líder de un ancestro (no miembro del hijo) | Miembro del hijo | Dirección |
|---|---|---|---|---|
| Ver estructura (nombre, ruta, líderes, nº de personas y de agentes, estado) | Sí | **Sí, de toda la rama** | Solo su nodo | Todo |
| Ver números (adopción, gasto, aprobaciones pendientes por antigüedad) | Sí | **Sí, de toda la rama** | No | Todo |
| **Gestionar la estructura**: crear/renombrar/mover subdepartamentos dentro de su rama, nombrar y quitar líderes de nodos **inferiores**, añadir/quitar miembros, abrir/cerrar visibilidad solo hacia **más cerrado** | Sí | **Sí en su rama** | No | Sí |
| Contratar / configurar agentes | Si la dirección lo delegó | **Sí en su rama**, si se delegó (3.6) | No | Sí |
| Fijar presupuesto de un hijo (≤ lo que le queda al padre) | No sobre sí mismo | **Sí**, dentro de su propio tope | No | Sí |
| **Ver contenido** (chats, pedidos, tareas, archivos, memoria, actividad de los agentes) | Si es miembro (los líderes lo son) | **No, a menos que sea miembro del hijo o que el hijo sea abierto** (D3) | Sí | Igual que hoy: no en oficinas privadas de las que no es miembro |
| Recibir lo que se le **escala** | Sí | Sí, solo ese caso (3.7) | – | Sí |

Reglas que se fijan:

1. Gestionar la estructura **no** da acceso al contenido. `CanManage` hoy mezcla las dos cosas (`model.go:195-200`: miembros, visibilidad, agentes y memoria); se separa en `CanManageStructure(v, office)` (líder de la oficina o de cualquier ancestro, o administrador) y `CanSeeWork` (sin cambios: miembro u oficina abierta). La edición **de la configuración** de un agente de un hijo privado (nivel, tope, herramientas) sí es estructura; leer lo que dijo, no.
2. **Un líder nunca puede quitar ni degradar a quien lo lidera a él** (solo la dirección o un líder superior).
3. **Visibilidad heredada**: un hijo de una oficina privada es privado y no puede abrirse (la más estricta gana). Un padre abierto puede tener hijos privados.
4. **Pertenecer no sube ni baja**: ser miembro del hijo no te hace miembro del padre, y al revés (la membresía de General sigue siendo «todos»). El conteo de «personas de la rama» es un número calculado, no una lista de miembros.
5. Los líderes que hoy ya existen quedan igual; los líderes de un nodo con hijos ganan estructura y números de la rama automáticamente (§7, no hay migración de datos de personas).
6. Un nodo sin líder cae al **líder más cercano por encima** (y, si no hay, a la dirección). Hoy cae a todos los administradores (`model.go:62-64`).

### 3.3 Herencia hacia abajo (qué baja y cómo)

Una regla única, la misma de la especificación de puesto/agente: **valores** (lo más concreto gana) y **límites** (gana el más estricto). El orden ampliado es:

`Empresa › [Departamento raíz › … › Departamento hoja] › Puesto › Especialidad › Agente`

| Cosa | Cómo baja | Detalle y dónde se calcula |
|---|---|---|
| **Cómo trabajamos** (reglas de la casa) | **Se concatenan, padre primero**: empresa, luego cada ancestro de arriba a abajo, luego el propio nodo | `houserules.Effective` pasa de dos capas a una cadena `[]Capa{Alcance, Nombre, Texto}`. Topes: 4 000 caracteres por capa (como hoy, `890_house_rules.sql`) y **12 000 en total** para no inflar el prompt; el editor de un nodo muestra «te quedan N caracteres» tras lo heredado y lo heredado va en solo lectura con el nombre de su dueño. Un hijo no puede borrar ni contradecir lo de arriba (se anota «Prevalece lo de arriba»). Una versión nueva en un padre afecta a toda la rama a la siguiente conversación. |
| **Presupuesto mensual** | Dos reglas: (a) **asignación**: la suma de los topes de los hijos de un nodo con tope no puede pasar del tope del nodo; fijar uno mayor se rechaza con «A «Finanzas» le quedan 2 000 USD por repartir»; bajar el tope de un padre por debajo de lo asignado se rechaza y muestra a qué hijos bajar. (b) **gasto**: el gasto de un nodo = suyo + de todos sus descendientes («gasto de la rama»); la guardia revisa **todos los ancestros con tope**, el más estricto bloquea primero. Un nodo sin tope hereda el del ancestro más cercano que lo tenga (no tiene tope «propio», cuenta contra el de arriba). Los avisos de 80 % / 100 % van a los líderes del nodo que se pasa y a sus ancestros. |
| **Techo de autonomía, topes de gasto de agente y «Nada sale sin aprobación»** | El **más estricto de la cadena**: techo efectivo = mínimo(especialidad, puestos, departamentos de la rama). «Nada sale sin aprobación» es un interruptor que **solo se puede encender**: encendido en cualquier ancestro, queda encendido abajo y no se puede apagar en un hijo (se muestra «Fijado por Legal»). El nivel **inicial** de un agente nuevo sí es un valor (gana el más cercano) pero nunca pasa el techo. | Se guarda el valor propio del agente sin tocarlo (el agente conserva lo que eligió); el efectivo se calcula al usarlo, de modo que mover una rama o subir un techo no pierde datos. |
| **Delegación del líder** | Los interruptores globales (invitar, contratar) se mantienen y se añade, por nodo, **«no delegar aquí»** (más estricto gana: apagado en un ancestro, apagado en la rama). La dirección es quien delega; un líder **no puede delegar** más de lo que tiene. | `offices/delegation.go` hoy es una fila por empresa (`842_lead_delegation.sql`); se añade una tabla de excepciones por nodo. |
| **Puestos** | Un puesto de un hijo **puede reportar a un puesto del padre o de cualquier ancestro** (no a hermanos ni a primos). Los **límites del puesto superior valen como techo** del inferior (la regla `pos.rule` ya hace esto dentro de un departamento: habilidades, carpetas, autonomía, gasto). El organigrama dibuja la línea que cruza de departamento. No hay herencia de habilidades ni carpetas entre puestos de nodos distintos (solo techos). | `positions/rules.go`, `positions/service.go`: validar que `reports_to` esté en la misma oficina o en un ancestro y que no haya ciclo. |
| **Memoria y conocimiento** | La memoria **no cruza** (un nodo no lee las notas privadas de otro). Lo nuevo: el líder puede **publicar a la rama** una nota o carpeta («Conocimiento de Finanzas»), y los hijos la leen como conocimiento heredado de solo lectura. Nada sube: lo del hijo no llega al padre (salvo que el líder del hijo lo publique a la empresa, como hoy). | Ámbito nuevo `branch` en las notas (`offices/notes.go`), con campo `published_down`. Las carpetas publicadas se montan como lectura en el hijo (`folder-access`). |
| **Conexiones, habilidades y herramientas** | Un ancestro puede **prohibir** (lista de bloqueo) una conexión o herramienta para toda su rama; un hijo solo puede añadir lo que no esté prohibido. Lo contrario (obligar) no existe en v1. | `connections` ya tiene ámbito oficina (`820_connections_office.sql`); se añade la lectura por cadena de ancestros. |
| **Visibilidad abierta/privada** | La más cerrada de la cadena. | `Model.effectiveVisibility(office)`. |
| **Horarios y zona** | Valor: el más cercano. | – |

### 3.4 Aprobaciones y escalamiento

- **Ruta de una aprobación**: el responsable del agente → líder(es) del nodo del agente → (pasadas N horas sin respuesta; hoy `StaleAfter = 24 h`, `needsyou.go:50`) líder del **padre** → … → dirección. Cada salto es configurable por nodo en horas (por defecto 24 h por nivel, tope de 3 saltos antes de caer a la dirección para que no se pierda).
- **Quién puede decidir**: el líder del nodo y, cuando le llega por escalamiento, los de arriba. Un líder de arriba que **no** recibió el escalamiento ve el conteo («3 aprobaciones pendientes en Cuentas por pagar, la más antigua de 2 días») pero no el detalle si el hijo es privado.
- **Lo escalado se ve**: al escalar, el ítem se **entrega** al líder superior con el detalle que pidió el agente (la solicitud, el costo, el riesgo) y queda en la auditoría («escalado a Mariana Ruiz por falta de respuesta»). No se abre el resto del hijo.
- **Doble aprobación y montos grandes**: se puede fijar por nodo «a partir de X USD sube un nivel»; gana el más estricto de la cadena.
- **Ausencias**: la suplencia por ausencia (`837_approval_absences.sql`) se mantiene; si el líder está ausente y no hay suplente, el escalamiento salta de inmediato al padre.

### 3.5 Mesa de ayuda y pedidos entre departamentos (diseño; no hay código aún)

- Un pedido se **dirige a cualquier nodo** del árbol. Entra en la bandeja de ese nodo (sus líderes y sus agentes receptores). Si el nodo no tiene líder ni agentes, se **entrega al ancestro más cercano que sí responda**, y así se le dice al solicitante («Se envió a Finanzas porque Cuentas por pagar aún no tiene responsable»).
- El solicitante ve su pedido y su estado (como cualquier pedido). El nodo que recibe ve el pedido y quién lo hizo; los líderes de arriba del nodo receptor ven el número y la antigüedad, no el contenido (si es privado).
- Un pedido **no da acceso** a nada: si requiere que el agente de otro departamento lea archivos, esa petición va por «pedir acceso» al líder dueño, no por herencia.
- Informes de la mesa por nodo con total de la rama (mismo mecanismo que el resto de informes de §3.8).

### 3.6 Líder de rama y contratar/crear

- «Crear subdepartamento»: el líder de un nodo lo crea bajo su nodo y él (o quien designe) es líder del nuevo; nace con el presupuesto en cero (o sin tope, hereda) y con el techo/«Nada sale sin aprobación» de la rama. Máximo de hijos/profundidad/plan.
- «Contratar en un hijo»: el líder de un ancestro con delegación puede contratar en cualquier nodo de su rama; el asistente de contratación pide el nodo y muestra la ruta.
- La dirección puede marcar un nodo como «solo dirección crea aquí».

### 3.7 Qué ve cada nivel de vista (los tres de `CLAUDE.md`)

- **Empleado**: nada cambia. Su `/asistente`, sus agentes, sin árbol. Si lo pide el líder del nodo, puede ver el nombre y la ruta de su departamento.
- **Líder de departamento**: su rama como un árbol (su nodo arriba, sus hijos debajo, con conteos y «necesita atención»); entrar a un hijo abre la ficha de ese nodo con las mismas pestañas; para un hijo privado solo ve estructura y números y un cartel «Solo los miembros ven el contenido».
- **Dirección**: el árbol completo de la empresa más General.
- `GET /me/home` (`home.go:30-60`) sigue devolviendo `level`, y para `department` devuelve `office_ids` (nodos que lidera, **solo los de más alto nivel de su rama**) más `branch_root_ids`; el frontend ordena por jerarquía.

### 3.8 Informes, adopción y panel de dirección como árbol

- Cada fila del panel y de los informes lleva `own` (el nodo) y `branch` (nodo + descendientes): personas, agentes, trabajo en curso, aprobaciones pendientes, gasto del mes, certificados, utilidad (pulgares).
- **Despliegue perezoso**: `GET /direction/tree?parent=<id>` devuelve los hijos directos con sus totales de rama (de una tabla resumen, §5.4); se piden al abrir cada rama. Arriba, una barra «Lo que necesita atención» con los 10 nodos más antiguos con aprobaciones pendientes, sin importar la profundidad (ruta completa visible).
- **Atención hacia arriba**: un nodo muestra el punto rojo de «necesita atención» si él o cualquier descendiente tiene algo pendiente; el número es de la rama.
- **Privacidad**: igual que hoy (`direction.go:17-20`, `direction_adoption.go:11-20`): números y nombres, nunca el texto de una conversación ni pedido; los privados salen solo con números.
- **Gasto**: el informe de gasto por departamento muestra la columna «de la rama» y «propio», con el tope asignado y lo no repartido.
- **Exportaciones** (auditoría, uso): una por rama (`?root=<id>`), paginadas por lotes.

### 3.9 Selector de oficina y 3D

- **Cada nodo es una oficina** y su escena 3D muestra **solo los agentes de ese nodo** (no los de sus hijos). Desde la escena de un padre, los hijos aparecen como **puertas** (carteles) con su nombre y su conteo («Cuentas por pagar · 12 agentes · 2 por revisar»); tocar una puerta cambia al 3D del hijo. Esto reutiliza el modelo de oficina actual (`lib/officeLayout.ts`, `660_office_layout.sql`) y no dibuja más personajes de los que caben. Tope de agentes dibujados por escena (sugerido 40); si el nodo tiene más, se muestra la vista de lista multiagente (decisión previa: «la lista = espacio de trabajo») con el aviso «Este departamento tiene N agentes; mostramos los 40 más activos en 3D».
- **Selector**: pasa a ser un **árbol plegable con buscador**: arriba «Mis departamentos» (los que lidero o donde soy miembro) y «Recientes»; debajo el árbol completo según lo que puede entrar (privados bloqueados con candado como hoy); busca por nombre y por ruta. Escribe «prov» y aparece «Finanzas › Cuentas por pagar › Proveedores nacionales». Teclado completo (flechas, Enter). Se carga por ramas (virtualización) para 500 nodos.
- **Ámbito «mi rama»**: además de «Todas mis oficinas» y de una oficina, una opción «Esta oficina y lo que cuelga de ella» para listas (agentes, aprobaciones, tareas). `inOffice` pasa a recibir un conjunto de ids (el nodo y sus descendientes) en vez de igualdad (`currentOfficeLogic.ts:30-48`).

### 3.10 Mover, fusionar y borrar

**Mover un subárbol** (cambiar de padre):
- Quién: la dirección, o un líder que lo sea del **ancestro común** de origen y destino.
- Validaciones: sin ciclos (`WouldCycle` ya existe), profundidad máxima del resultado, nombre único entre los nuevos hermanos (si choca, se propone renombrar), presupuesto del nuevo padre (lo asignado cabe en lo que le queda; si no, se le dice cuánto falta).
- **Vista previa antes de aplicar** («Esto cambia a 340 personas y 28 agentes»): qué reglas heredará («Cómo trabajamos» de Legal se añadirá a toda la rama»), qué techos bajan («9 agentes pasarán de «Solo lo importante» a «Me pregunta todo»; sus ajustes propios se conservan»), qué líderes ganan o pierden poder sobre la rama, qué conexiones quedan prohibidas, qué presupuesto se mueve.
- Efectos: cambia `parent_id`, `path` y `depth` de todo el subárbol en **una sola transacción**; el gasto pasado del mes sigue donde se hizo (no se reescribe), pero cuenta a la nueva rama desde el cambio; auditoría con origen y destino; los enlaces y carpetas por id siguen funcionando; la carpeta de archivos se mueve al nuevo lugar (o, si se mantienen planas con el id, solo cambia la ruta mostrada).
- Una oficina **privada** puede moverse bajo un padre abierto (sigue privada); una abierta **no** puede moverse bajo un padre privado salvo que se cierre (aviso de que su historial se sella).

**Fusionar A en B** (A desaparece):
- Pasan a B: miembros (unión; el rol más alto gana), agentes (con sus ajustes y puestos; los puestos con el mismo nombre se renombran o se unen por decisión del líder), carpetas de archivos, notas de memoria (con «viene de A»), reglas de la casa (el texto de A se anexa al de B bajo un encabezado y A queda en el historial), presupuesto (suma, topado por el padre) y conexiones.
- Los hijos de A pasan a ser hijos de B. Se guarda un **alias** `id_viejo → id_nuevo` (tabla `department_aliases`) para que enlaces, notificaciones y auditoría antiguos sigan resolviendo.
- Si A es privada y B abierta (o la unión abre contenido), se pide confirmación explícita de la dirección: el historial de A pasa a ser visible para B (mismo criterio que `errPrivateOffice` en `offices/service.go:~280`).
- Se hace como **trabajo en segundo plano** con progreso, no en la petición, y es reanudable (en un árbol grande son miles de filas).

**Borrar un nodo con hijos**:
- Hoy se rechaza (`orgchart/service.go:306-308`). Se mantiene el rechazo por defecto y se ofrece un asistente con tres salidas: (1) **subir los hijos al padre** (por defecto), (2) **moverlos a otro nodo**, (3) **borrar la rama completa** (solo dirección, con el recuento exacto y escribir el nombre; los agentes se **dan de baja** —no se borran— usando el flujo de baja ya existente `960_agent_retirement.sql`; los archivos van a «Archivo de la empresa»; respeta retención legal `legalhold`).
- Personas del nodo borrado: quedan **miembros del padre** (no se quedan sin departamento), y las del paso 3 también.
- Borrado **suave con 30 días para deshacer** (`archived_at`); un nodo archivado desaparece de selectores y paneles pero conserva su historial. Una oficina privada no se borra mientras sea privada (`errPrivateOffice`): primero se abre.

---

## 4. Modelo de permisos en una tabla (resumen)

| Acción | Empleado | Líder del nodo | Líder de un ancestro | Dirección |
|---|---|---|---|---|
| Usar un agente del nodo | Si es miembro/compartido | Sí | No (salvo miembro) | Sí, menos privados ajenos |
| Ver contenido del nodo | Si es miembro | Sí | No (abierto: sí; privado: no) | Abiertos sí; privados no |
| Ver números de la rama | No | Sí | Sí | Sí |
| Configurar agente del nodo | No | Si delegado | Si delegado, en su rama | Sí |
| Subir un tope o aflojar una regla de un ancestro | No | No | Solo la suya | Solo en el ancestro dueño |
| Escalamientos | – | Recibe | Recibe cuando le toca | Recibe |
| Mover/fusionar/borrar rama | No | Solo dentro de su rama | Dentro de su rama | Sí |

---

## 5. Escala: 500 departamentos, 2 000 agentes, 20 000 personas

### 5.1 Qué se rompe y por qué (todo verificado salvo las cifras)

| Zona | Hecho | Efecto a escala (estimado) |
|---|---|---|
| **Modelo de oficinas** (`offices/service.go:94-170`, `model.go:27-100`) | Se construye con **todas** las personas, miembros, agentes, accesos, extras y responsables de la empresa; caché de 10 s por empresa (`TTL`, `:31`); cada escritura llama `fresh()` y lo reconstruye; sin `singleflight`; `wmu` (candado de escrituras) es del servicio, **no por empresa**. | Cada alta de miembro con 20 000 personas reconstruye todo; una carga masiva (alta de 500 departamentos con miembros) es cuadrática (≈ N reconstrucciones). Al expirar el caché, varias peticiones lo reconstruyen a la vez. Un administrador que edita bloquea las escrituras de **todas** las demás empresas. |
| **`GET /offices`** (`api/offices.go:98-139`) | Por cada oficina: lista de miembros con detalle, recorrido de todos los agentes con `Rights` y `officeFolderPath` (2 consultas + escaneo de `/Oficinas`, `drive/service.go:296-309`). | ≈ 1 M `Rights` + 1 000 consultas + miles de personas serializadas en cada carga de pantalla. Segundos de CPU. |
| **`OfficesOf`** (`model.go:175-183`) | Recorre todas las oficinas por persona; el panel de capacitación lo llama por cada persona (`direction.go:130-140`). | 20 000 × 500 = 10 M comprobaciones por apertura del panel. |
| **Presupuesto** (`budget.go:199-217`, `budget_dept.go:84-110`) | `Reserve` toma el candado y lee `ListUsage` **entero** y `ListAgents` de la empresa en cada llamada con tope de departamento. | Es el primer muro de rendimiento (ver riesgo 1). Con árbol, sumaría revisar N ancestros y N descendientes: hay que rediseñarlo, no extenderlo. |
| **Panel de dirección y adopción** (`direction.go:74-111`, `direction_adoption.go:23`) | Todas las tareas/pedidos/aprobaciones/uso y hasta 300 páginas de auditoría por petición. | Cada apertura = varias lecturas completas de las tablas más grandes. |
| **Home y listas de agentes** (`home.go:35-44`) | Cada empleado que abre la app lee `ListAgents` de toda la empresa (`postgres/store.go:289-291`) y recorre `Rights`. | 20 000 personas × 2 000 agentes por carga de home; con un pico de entrada a las 9:00 sobrecarga la base. |
| **Cola de llamadas** (`orgqueue.go`, `queries.go:80`) | 8 llamadas simultáneas por empresa para **toda** la empresa; sin reparto entre departamentos. | 2 000 agentes → un departamento ocupado deja sin servicio a los demás; esperas de minutos. |
| **Topes de plan** (`plans.go:70-74`, `roles.go:17`, `hierarchy.go:13-14`, `positions/types.go:32`) | Valen para un negocio pequeño. | Imposible dar de alta 2 000 agentes (tope 20), 20 000 personas (tope 50 asientos), 500 departamentos (tope 200). |
| **SCIM** (`scim/http.go:255-264, 407`) | Lista de usuarios paginada en memoria (carga todos y corta); los grupos son solo roles; no asigna departamento. | Con 20 000 personas la carga es pesada y nadie puede colocar personas en departamentos por SCIM: se haría a mano. |
| **Pertenencia** (`office_members`) | Una fila por persona y oficina; sin índice por persona. | `OfficesOf(user)` y `ListMembers` leen filas por empresa entera. |
| **Frontend** (`OfficeSelect.tsx`, `DirectionPanel.tsx`, listas) | Todo en una lista sin búsqueda, sin virtualizar, sin paginar. | 500 tarjetas / 500 filas / miles de nombres en memoria del navegador. |
| **3D** | Dibuja los agentes de la oficina actual (`currentOfficeLogic.ts:55-100`). | Con «Todas mis oficinas» o un nodo con cientos de agentes, el 3D se arrastra. Hay que acotar. |
| **Carpetas de archivos** | Una carpeta por oficina, plana (`/Oficinas/<nombre>`), buscada recorriendo hijos. | 500 hijos directos de `/Oficinas` y búsqueda lineal. |

### 5.2 Qué cambiar (resumen; el detalle técnico va en el anexo)

1. **Lectura de gasto por periodo y resumen**: nunca más `ListUsage` entero. Consulta con `ts >= inicio_de_mes` y una tabla de acumulados mensuales por agente y por departamento que se actualiza al registrar cada uso. La guardia lee ≤ 500 filas, sin candado global.
2. **Modelo en dos partes**: (a) un **esqueleto del árbol** (departamentos, padre, ruta, líderes) en memoria, pequeño (≤ 2 000 nodos), con caché larga e invalidación al escribir; (b) la **pertenencia y los accesos se consultan por persona/agente** con índices, no se cargan todos. Las 79 llamadas a `Model` (`api/*`) siguen usando los mismos métodos (`IsLead`, `CanManage`, `Rights`, `CanSeeWork`, `OfficesOf`); lo que cambia es de dónde sacan los datos. Se activa por empresa cuando supera un umbral (p. ej. > 50 departamentos o > 2 000 personas); por debajo se mantiene el modelo completo actual.
3. **Candados por empresa** (`wmu` → mapa de candados por organización) y `singleflight` + «sirve lo viejo mientras refresca» al vencer el caché.
4. **Paginación y árboles en las API** (cursor): `GET /offices/tree` (esqueleto mínimo), `GET /offices/{id}/members?cursor`, `GET /offices/{id}/agents?cursor`, `GET /directory?cursor`, aprobaciones y personas con cursor. Respuestas con conteos, no listas completas.
5. **Resúmenes por rama** (§5.4) para panel y adopción; el informe de adopción deja de leer 300 000 entradas de auditoría por petición.
6. **Plan Enterprise** (§5.3) con topes por contrato, cola con reparto justo.
7. **Frontend**: árbol con buscador, virtualización, carga por ramas, tope de agentes en 3D, listas paginadas.
8. **Banco de pruebas de escala** (datos sintéticos en una base temporal local, sin Docker) que fija los umbrales reales.

### 5.3 Topes por plan para Enterprise

El catálogo actual (`plans.go`) vende Free/Pro/Max para uso individual y se abandona ese público. Se crea un plan **Enterprise por contrato**: no está en el `Catalog` público (`IsCatalogPlan`/`HardCapped` quedan como están para los planes de catálogo) y sus topes viven en una tabla `org_limits` por empresa (valores contratados) que `policy.TierOf` mezcla. Valores de partida (a confirmar con el dueño y con la medición de E0):

| Tope | Hoy | Enterprise (partida) | Dónde |
|---|---|---|---|
| Agentes por empresa | 20 (`plans.go:70-74`, `roles.go:17`) | 5 000 (máx. de sistema 20 000) | 6 sitios usan la constante `maxAgentsPerOrg`: pasar todos a `planLimits` |
| Agentes por departamento (nuevo) | – | 200 | para que 3D y lista sean legibles |
| Puestos de usuario (`MaxSeats`) | 10 / 10 / 50 (`plans.go:70-74`, `main.go:479`) | 25 000 | contar con `COUNT(*)`, no con listas |
| Departamentos por empresa | 200 (`hierarchy.go:13`) | 2 000 | constante → por plan |
| Profundidad | 8 | 6 desde General | – |
| Hijos por nodo (nuevo) | – | 100 | – |
| Puestos por departamento | 30 (`positions/types.go:32`) | 100 | – |
| Llamadas simultáneas por empresa | 8 (`queries.go:80`) | 64 (contratable hasta 200) | y límite real del proveedor del modelo |
| Reparto entre departamentos (nuevo) | – | cada nodo con presupuesto o prioridad tiene una cuota mínima de la cola; el excedente se reparte por turno | `orgqueue.go` |
| Almacenamiento | 500 MB–50 GB | por contrato | – |
| Presupuesto IA mensual | 1–45 USD | por contrato; tope por nodo desde el árbol | – |

### 5.4 Resúmenes en lugar de recorridos

Tres tablas pequeñas, actualizadas por quien registra el hecho (no recalculadas por el lector):

- `dept_spend_month (org_id, dept_id, period, own_usd)`: gasto propio del mes por departamento. El gasto de rama se suma en memoria sobre el árbol (≤ 2 000 filas).
- `dept_activity_week (org_id, dept_id, week, people_active, conversations, requests_done, approvals_decided, approval_median_secs)`: reemplaza la lectura de auditoría del informe de adopción (`direction_adoption.go`); se llena con un trabajo incremental.
- `dept_pending (org_id, dept_id, approvals, oldest_at)`: pendientes por nodo para el punto rojo del panel.

### 5.5 Límites de lo que dejo sin resolver

- El cuello real a 2 000 agentes también está **fuera** de este código: el límite de tokens/min del proveedor del modelo y el número de réplicas del `agent-runtime`. Hay que acordarlo con el dueño (qué plan del proveedor) y medir con E0.
- `MaxParallel: 4` (`queries.go:80`) es por pedido, no por empresa; no lo toco aquí.

---

## 6. Migración desde los departamentos planos de hoy

Todo departamento actual ya queda como **hijo directo de la empresa** sin tocar nada: `parent_id = ''` significa «hijo de General» y es lo que tienen hoy los departamentos creados sin padre. Los que ya tienen padre (plantillas de industria, `industry.go:189`) conservan su árbol. La migración solo **añade** columnas e índices y recalcula la ruta; no mueve datos de personas, agentes ni presupuesto.

Migración propuesta `1010_department_tree.sql` (el último número usado es `990_agent_change_requests.sql`), idempotente como las demás, con su `down`:

```sql
-- 1010_department_tree.sql — ruta, nivel y archivado del departamento; nombre único entre hermanos.
ALTER TABLE departments ADD COLUMN IF NOT EXISTS path        TEXT NOT NULL DEFAULT '';  -- '/dept_a/dept_b/'
ALTER TABLE departments ADD COLUMN IF NOT EXISTS depth       INT  NOT NULL DEFAULT 1;   -- 1 = hijo directo de General
ALTER TABLE departments ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ;

-- 1) Ruta y nivel de lo que ya existe (los planos quedan en nivel 1).
WITH RECURSIVE t AS (
  SELECT org_id, id, '/' || id || '/' AS path, 1 AS depth
    FROM departments WHERE parent_id = ''
  UNION ALL
  SELECT d.org_id, d.id, t.path || d.id || '/', t.depth + 1
    FROM departments d JOIN t ON d.org_id = t.org_id AND d.parent_id = t.id
   WHERE t.depth < 12
)
UPDATE departments d SET path = t.path, depth = t.depth
  FROM t WHERE d.org_id = t.org_id AND d.id = t.id;

-- 2) Nombre único entre hermanos (antes: en toda la empresa). Es una relajación: todo lo que cumplía lo viejo cumple lo nuevo.
DROP INDEX IF EXISTS departments_name_uq;
CREATE UNIQUE INDEX IF NOT EXISTS departments_sibling_name_uq
  ON departments (org_id, parent_id, lower(name)) WHERE archived_at IS NULL;

-- 3) Índices para el árbol y la pertenencia (sin ellos, a 500/20 000 cada consulta recorre la tabla).
CREATE INDEX IF NOT EXISTS departments_parent_idx ON departments (org_id, parent_id);
CREATE INDEX IF NOT EXISTS departments_path_idx   ON departments (org_id, path text_pattern_ops);
CREATE INDEX IF NOT EXISTS office_members_user_idx ON office_members (org_id, user_id);
CREATE INDEX IF NOT EXISTS office_members_office_idx ON office_members (org_id, office_id, role);
CREATE INDEX IF NOT EXISTS usage_entries_org_ts_idx ON usage_entries (org_id, ts DESC);   -- si no existe ya

-- 4) Resúmenes (§5.4) y alias de fusión.
CREATE TABLE IF NOT EXISTS dept_spend_month (
  org_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  dept_id TEXT NOT NULL, period DATE NOT NULL, own_usd NUMERIC(14,6) NOT NULL DEFAULT 0,
  PRIMARY KEY (org_id, dept_id, period));
CREATE TABLE IF NOT EXISTS department_aliases (
  org_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  old_id TEXT NOT NULL, new_id TEXT NOT NULL, merged_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (org_id, old_id));
-- Más: dept_activity_week, dept_pending, org_limits, office_delegation_overrides, notes.published_down.
-- Cada tabla nueva con RLS y la política tenant_isolation, como 750_departments.sql.
```

Notas de la migración:

- El `UPDATE` recursivo no inventa padres; si un padre no existe (dato corrupto) esa fila queda con `path = ''` y `depth = 1`, y el arranque de la aplicación la lista como «sin ruta» y la repara con `ValidateDepartments`.
- **Presupuesto**: `department_limits.department` ya guarda el **id** desde `846_department_budget_by_office.sql`; no hay datos que migrar, solo cambiar la guardia (`cmd/server/governance.go:86-123`) para que use ids y deje de convertir a nombre.
- **Reglas de la casa y notas** ya están por id de oficina (`890_house_rules.sql`, `818_memory_office_scope.sql`): se leen sin cambios, solo cambia el cálculo de la cadena.
- **Reversible**: el `down` quita columnas y tablas nuevas y restaura `departments_name_uq` **solo si** no hay nombres repetidos (si los hay, el `down` se detiene con un mensaje).
- **Despliegue**: respaldo antes (`deploy/vps/backup.sh`), migración, pruebas en producción con una cuenta de prueba (`/auth/trial`) creando 3 niveles de departamentos. Las pruebas de Postgres de cada pieza necesitan `TEST_DATABASE_URL` (si no, se saltan y la suite parece verde).
- **Compatibilidad hacia atrás**: mientras ninguna empresa tenga hijos, todo se comporta como hoy (el árbol de una sola capa es el caso plano). El código nuevo se activa leyendo `depth > 1` o con el flag `DEPT_TREE`.

---

## 7. Decisiones para el dueño

1. **Profundidad máxima**: ¿6 niveles bajo General? (El código permite 8.)
2. **¿Se acaba el concepto «oficina opcional»?** Propuesta: en empresas grandes cada departamento es oficina desde que se crea.
3. **¿El líder de un padre ve el contenido de los hijos abiertos?** Propuesta: sí, igual que cualquier empleado de la empresa; de los privados, no (solo números y lo escalado).
4. **Escalamiento por defecto**: 24 h por nivel y máximo 3 saltos antes de la dirección.
5. **Presupuesto de un nodo sin tope**: ¿hereda y compite con el tope del ancestro (propuesto) o queda libre?
6. **Tope de agentes por departamento**: 200 (propuesto) y 40 en 3D.
7. **Plan Enterprise**: ¿topes por contrato como en §5.3? ¿Quién lo da de alta (solo nosotros)?
8. **Proveedor del modelo**: confirmar el plan de límite de tokens para 64 llamadas simultáneas.

---

## 8. Plan de trabajo en piezas independientes (S ≤ 1 día, M 2–4 días, L ≥ 1 semana)

Cada pieza lista **los archivos que posee** (no se toca el mismo archivo desde dos piezas a la vez) y de qué depende. Orden: E0 y A primero; B–D en paralelo; el resto después. Las piezas de texto nuevo usan claves i18n con prefijo propio (`tree.*`, `scale.*`) para no chocar entre sí (`npm run check:i18n`, `errors.test.mjs`, `tsc --noEmit`).

### Fase 0. Medir

- **E0 · Banco de pruebas de escala (M)**. Generador de datos sintéticos (500 departamentos en 5 niveles, 2 000 agentes, 20 000 personas, 12 meses de uso) en un clúster local temporal de Postgres y un script que mide tiempos de: `GET /offices`, `GET /me/home`, `/direction/departments`, `Reserve`, `/direction/adoption`, alta masiva. Archivos: `backend/cmd/scalebench/*` (nuevo), `backend/internal/demodata/scale.go` (nuevo). Depende de: nada. **Entrega** las cifras reales que reemplazan las «estimadas» de este documento y fijan los umbrales del modo perezoso.

### Fase 1. Fundamentos del árbol (backend)

- **A · Árbol en el modelo de oficinas (L)**. `offices.Dept` y `Office` ganan `ParentID`, `Path`, `Depth`, hijos; el adaptador de `cmd/server/offices.go` pasa el padre; índices (intervalos de entrada/salida para «¿es ancestro?» en O(1)); `IsLeadOfBranch`, `CanManageStructure`, `effectiveVisibility`, `Descendants(office)`; `CanManage` se divide (§3.2); `CanSeeWork` no cambia. Reglas de líder más cercano. Archivos: `backend/internal/offices/model.go`, `types.go`, `service.go` (solo los tipos y la construcción), `backend/cmd/server/offices.go`, pruebas nuevas `tree_test.go`. Depende de: migración 1010 (pieza M1). Bloquea: B, C, D, F, G.
- **M1 · Migración y esquema (S)**. `1010_department_tree.sql` + `down` + prueba Postgres de la recursión y del índice. Archivos: `backend/internal/infrastructure/postgres/migrations/1010_*.sql`, `backend/migrations/down/1010_*.sql`, `postgres/orgchart_store.go` (campos `path`, `depth`, `archived_at`). Depende de: nada. Va junto con A.
- **B · Presupuesto en árbol (L)**. La guardia pasa de nombres a **ids**; reserva revisa cada ancestro con tope; gasto de rama; regla de asignación (suma de hijos ≤ padre); tabla `dept_spend_month` y lectura por mes (`ListUsageSince`); `Reserve` deja de leer todo el uso ni llama `ListAgents`; avisos a líderes del nodo y ancestros. Archivos: `backend/internal/application/budget_dept.go`, `budget.go` (solo `Reserve`/`departmentStatus`), `cmd/server/governance.go`, `governance/directory.go`, `governance/http.go`, `governance/pg.go`, `postgres/store.go` (`ListUsageSince`, acumulados). Depende de: A (padre en la guardia), M1. Independiente de C, D, E.
- **C · Reglas de la casa en cadena (S–M)**. `houserules.Effective` devuelve la cadena empresa → ancestros → nodo con tope total; el editor muestra lo heredado en solo lectura. Archivos: `backend/internal/houserules/houserules.go`, `houserules_test.go`, `backend/internal/api/houserules.go`. Depende de: A. Frontend de esta pieza: `frontend/src/components/dept/HouseRules*.tsx` (los que ya existan).
- **D · Límites heredados por la cadena (M)**. Techo de autonomía, tope de gasto de agente y «Nada sale sin aprobación» = el más estricto de la cadena de departamentos (se suma al de puesto/especialidad ya construido). Archivos: `backend/internal/application/permissions.go`, `backend/internal/positions/limits.go` (lectura de cadena), ajustes de departamento (P5). Depende de: A y de P5/P6 de la especificación de puesto. **No** combinar con otra pieza que toque `permissions.go`.

### Fase 2. Comportamiento sobre el árbol

- **E · Delegación y líderes de rama (M)**. Excepción por nodo («no delegar aquí»), líder de rama puede crear subdepartamentos y nombrar líderes de nodos inferiores, y «nadie baja a quien lo lidera». Archivos: `backend/internal/offices/delegation.go`, `offices/service.go` (`AddMember`, `Enable`), `api/offices_delegation.go`, migración `office_delegation_overrides`. Depende de: A.
- **F · Aprobaciones con escalamiento por rama (M)**. Ruta responsable → nodo → padre → dirección; entrega del ítem escalado; configuración por nodo; conteos para ancestros. Archivos: `backend/internal/needsyou/needsyou.go`, `api/needsyou*.go`, `api/approvals*.go`, `application/approvals*` (donde se decide el destinatario). Depende de: A.
- **G · Memoria y conocimiento publicados a la rama (M)**. Ámbito `branch`, `published_down`, lectura de heredado para el agente, carpetas publicadas montadas en lectura. Archivos: `backend/internal/offices/notes.go`, `memory/*`, `api/folder_access.go`, `drive/service.go` (montaje). Depende de: A.
- **H · Puestos entre niveles (S–M)**. `reports_to` puede apuntar a un puesto de un ancestro; límites del superior como techo; organigrama dibuja la línea. Archivos: `backend/internal/positions/service.go`, `rules.go`, `api/positions.go`, `frontend/src/components/positions/*`. Depende de: A. No paralelo con P4/P6 de la especificación de puesto (mismo servicio).
- **I · Mover, fusionar y borrar ramas (L)**. Servicio con vista previa, transacción, tareas en segundo plano, alias, borrado suave y 30 días para deshacer. Archivos: `backend/internal/orgchart/service.go` (`DeleteDepartment`), nuevo `backend/internal/orgchart/branch.go`, `api/orgchart_branch.go` (nuevo), `offices/service.go` (cierre), `drive/service.go` (mover carpeta). Depende de: A, B (presupuesto al mover), C, D (vista previa de efectos).
- **J · Mesa de ayuda y pedidos entre nodos (M)**. Pedido dirigido a cualquier nodo con entrega al ancestro más cercano que responda. Archivos: nuevos `backend/internal/helpdesk/*`, `api/helpdesk.go`. Depende de: A y de la pieza de «ayuda entre departamentos» en construcción (coordinar el contrato).

### Fase 3. Escala

- **K · Modelo perezoso y candados por empresa (L)**. Esqueleto del árbol cacheado; pertenencia y acceso por consulta con índices; `singleflight` + sirve-lo-viejo; `wmu` por empresa; umbral por empresa. Mantiene las firmas de `Model` para no tocar las 79 llamadas. Archivos: `backend/internal/offices/service.go`, `model.go`, `store.go`, `postgres/offices.go`. **Es la única pieza que reestructura `offices/service.go`/`model.go` a fondo: va después de A y antes de I si I necesita velocidad; coordinar para que A y K no editen a la vez** (A primero, K sobre su resultado). Depende de: A, E0.
- **L · Paginación y respuestas con conteos (M)**. `GET /offices` deja de devolver miembros y agentes por oficina; nuevos `GET /offices/tree`, `/offices/{id}/members`, `/offices/{id}/agents`, `/directory` con cursor; `officeFolderPath` en lote o guardado en la fila. Archivos: `backend/internal/api/offices.go`, `api/directory*.go`, `drive/service.go` (`OfficeFolder` por índice de `ref_id`), `api/home.go` (no leer todos los agentes). Depende de: A. Frontend se adapta en N.
- **M2 · Resúmenes para panel e informes (L)**. Tablas `dept_activity_week`, `dept_pending`; trabajo incremental que las llena desde auditoría/aprobaciones; `GET /direction/tree?parent=` y adopción desde las tablas; exportaciones por rama. Archivos: `backend/internal/api/direction.go`, `direction_adoption.go`, `direction_tree.go` (nuevo), `backend/internal/summaries/*` (nuevo), migración. Depende de: A, B (gasto), E0.
- **O · Plan Enterprise y topes por contrato (M)**. `org_limits`, `policy.TierOf` mezcla; reemplazar `maxAgentsPerOrg` por `planLimits` en los 6 sitios; topes de departamentos, hijos, puestos, asientos; cola con reparto justo por nodo. Archivos: `backend/internal/policy/plans.go`, `api/roles.go`, `agent_clone.go`, `agent_catalog.go`, `office_templates.go`, `teams.go`, `teams_catalog.go`, `cmd/server/main.go` (asientos), `application/orgqueue.go`, `orgchart/hierarchy.go` (topes por parámetro). Depende de: nada (puede ir en paralelo con A). Conflicto posible con A solo en `orgchart/hierarchy.go` (A no lo toca).
- **P · SCIM con departamento (M)**. Atributo de empresa «department»/«managerId» → colocación de la persona y membresía; `/Groups` de departamentos opcional; paginación real en la base. Archivos: `backend/internal/scim/*`, `auth/*` (lectura), `orgchart/service.go` (colocación, solo la función de colocar: acordar con I). Depende de: A.

### Fase 4. Interfaz (cada una en archivos propios)

- **Q · Selector de oficina en árbol con buscador (M)**. `OfficeSelect.tsx`, `lib/currentOfficeLogic.ts` (`officeChoices` en árbol, `inOfficeSet`), `lib/currentOffice.ts`, pruebas `.mjs`. Depende de: L (`/offices/tree`).
- **R · Panel de dirección en árbol (M)**. `DirectionPanel.tsx`, `lib/directionLogic.ts`, `lib/directionApi.ts`; despliegue perezoso, barra de atención. Depende de: M2.
- **S · Vista del líder de rama y árbol de organización (M)**. `components/org/OfficesPanel.tsx` (con ruta, mover por selección, asistente de mover/fusionar/borrar), `DepartmentEditor.tsx`, `lib/deptLogic.ts` (`landingPath` para líder de rama), `lib/homeLogic.ts`. Depende de: I, L.
- **T · 3D con puertas y tope (M)**. `components/office/*`, `lib/currentOfficeLogic.ts` (solo `agentsInScene`; coordinar con Q: **Q posee el archivo, T le pide una función nueva al terminar Q**), `lib/officeLayout*.ts`. Depende de: A, L.
- **U · Textos y errores de lenguaje llano (S)**. Todos los textos nuevos en `es.json` con prefijo `tree.*`/`scale.*`, `lib/errors.ts` (errores como «Esta rama ya no tiene presupuesto sin repartir»). Va con cada pieza; una sola persona revisa el vocabulario («departamento», «rama», «ruta»).

### Orden y paralelismo

1. **Primero**: E0 (medir), M1+A (esquema y árbol en el modelo; secuenciales), O (plan Enterprise; independiente).
2. **Después, en paralelo** (no comparten archivos): B, C, D*, E, F, G, H*, L. (*D y H esperan a la serie P4/P6 de la especificación de puesto si esa pieza sigue en curso.)
3. **Luego**: K (modelo perezoso, sobre el resultado de A), M2, P, J.
4. **Después**: I (mover/fusionar/borrar; necesita B, C, D).
5. **Interfaz**: Q (tras L), R (tras M2), S (tras I y L), T (tras Q).

Conflictos conocidos y reglas:
- `offices/service.go` y `offices/model.go`: A y K (en ese orden), y E toca `service.go` solo en `AddMember`/`Enable` (después de A).
- `application/permissions.go`: solo D.
- `application/budget*.go`: solo B (la pieza de la lista de «gasto/uso» de otras especificaciones no debe tocarlo).
- `orgchart/service.go`: I (borrar/mover) y P (colocación); se divide en `branch.go` y `placement.go` nuevos para no editar a la vez.
- `positions/service.go`: H y P4/P6 de la especificación de puesto, en serie.
- `es.json`: solo claves nuevas con prefijo propio (ver arriba).

---

## Anexo técnico

### A.1 Cambios de tipos (backend)

```go
// offices/types.go
type Dept struct { ID, Name, ParentID, HeadUser string; Depth int; Path string }   // + padre, ruta
type Office struct {
    // …existentes…
    ParentID string   `json:"parent_id"`   // "" para los de primer nivel (General es la raíz)
    Path     []string `json:"path"`        // ids desde el nivel 1 hasta este nodo
    Depth    int      `json:"depth"`
    Children []string `json:"children"`
}
// model.go
func (m *Model) Ancestors(id string) []string          // del padre hacia General
func (m *Model) Descendants(id string) []string        // O(k) con orden de entrada/salida
func (m *Model) IsLeadOfBranch(user, office string) bool // líder del nodo o de un ancestro
func (m *Model) CanManageStructure(v Viewer, office string) bool
func (m *Model) EffectiveVisibility(office string) string // private si algún ancestro lo es
```

`CanManage` actual (`model.go:195-200`) se conserva para «contenido y memoria» (admin o líder directo, sin cambios de comportamiento) y se añade `CanManageStructure`. Los lugares que hoy usan `CanManage` para cambios de estructura (`AddMember`, `RemoveMember`, `SetVisibility` en `service.go`; `api/offices.go`) se cambian a `CanManageStructure` y siguen exigiendo ser miembro para el contenido.

### A.2 Guardia de presupuesto con árbol

```
Reserve(org, agent, estimate):
  dept := departmentOf(agent)                       // id, no nombre
  chain := [dept] + Ancestors(dept)                 // del hoja a la raíz
  spend := dept_spend_month(org, period)            // ≤ 2 000 filas, una consulta
  for node in chain with limit(node) > 0:
      used := Σ own_usd de node y descendientes     // en memoria sobre el esqueleto
      if used + reserved[node] + estimate > limit(node): return Exceeded(node)
  reserved[node] += estimate para cada nodo con tope de la cadena
```

El candado global `b.mu` se sustituye por candado por empresa y el contador de reservas en vuelo por nodo (hoy `b.reserved[bkey(org, ScopeDepartment, n)]`, `budget_dept.go:~172`). Al registrar el uso se hace `UPSERT dept_spend_month … own_usd += cost` en la misma transacción que `usage_entries`.

Regla de asignación al fijar el tope de `n`: `limit(n) ≤ limit(parent) − Σ limit(hermanos con tope)` y `Σ limit(hijos con tope de n) ≤ limit(n)`.

### A.3 Reglas de la casa en cadena

`Text{Company, Office, OfficeName}` (`houserules.go:241-247`) pasa a `Text{Layers []Layer}` con `Layer{Scope, Ref, Name, Body}` ordenadas empresa → ancestros → nodo; el consumidor (prompt del agente) concatena con encabezados. Compatibilidad: se mantienen `Company` y `Office` como campos derivados mientras se migra el consumidor.

### A.4 Rutas de API nuevas o cambiadas

| Ruta | Para qué |
|---|---|
| `GET /offices/tree` | esqueleto: `{id, name, parent_id, path_names, depth, leads_count?, can_enter, general}` (sin miembros ni agentes); ETag |
| `GET /offices/{id}/children` | hijos directos con conteos de rama |
| `GET /offices/{id}/members?cursor=` · `…/agents?cursor=` | listas paginadas |
| `POST /offices` `{name, parent_id, visibility}` | crea departamento + oficina bajo un padre |
| `POST /offices/{id}/move` `{parent_id, dry_run}` · `POST /offices/{id}/merge` `{into, dry_run}` · `DELETE /offices/{id}?mode=lift|move|all&to=` | §3.10 con vista previa |
| `GET /direction/tree?parent=` | panel en árbol, desde resúmenes |
| `GET /me/home` | añade `branch_root_ids` |
| `PUT /offices/{id}/budget` | tope con regla de asignación; respuesta con «por repartir» |
| `PUT /offices/{id}/escalation` | horas por nivel |
| `POST /helpdesk` `{to_office_id, …}` | §3.5 |

Todas con RLS por `org_id`; el servidor sigue decidiendo qué se ve (la vista solo presenta).

### A.5 Paginación

Cursor por `(updated_at, id)` o `(name, id)` según la lista, `limit` por defecto 50, máximo 200; la respuesta lleva `next_cursor`. Los `Store.List*` de oficinas, miembros y accesos ganan variantes `…Page` y `…ByOffice`, `…ByUser`. SCIM `/Users` usa `OFFSET` o cursor en SQL, no carga todo (`scim/http.go:255-264`).

### A.6 Índices y consultas clave

- `office_members (org_id, user_id)`: `OfficesOf` y «mis departamentos» en O(k).
- `departments (org_id, path text_pattern_ops)`: subárbol con `WHERE path LIKE '/a/b/%'`.
- `agent_access (org_id, owner_kind, owner_id)` y `(org_id, home_office)` (verificar los existentes en `815_offices.sql`).
- `usage_entries (org_id, ts DESC)` + consulta `WHERE ts >= $period` (hoy sin filtro, `postgres/store.go:437-446`).
- `agents (org_id, department_id)` — el departamento del agente hoy sale de `agent_jobs.department_id` + `agent_access`; se materializa el nodo del agente en una columna indexada.
- `folders (org_id, ref_id)` para `OfficeFolder` en O(1) en vez de recorrer `/Oficinas` (`drive/service.go:296-309`).

### A.7 Pruebas necesarias por pieza

- Backend: pruebas de tabla del árbol (ciclos, profundidad, nombres entre hermanos, derechos de líder de rama contra D3, visibilidad heredada, mover con vista previa, fusionar con alias, borrar con tres salidas, presupuesto con asignación y gasto de rama, reglas en cadena con tope). Pruebas de Postgres reales (con `TEST_DATABASE_URL`; sin ella se saltan): migración 1010 sobre datos planos y con árbol, índice por hermanos, recursión, RLS de las tablas nuevas. La carga E0 mide, no es prueba de aceptación.
- Frontend: `npm run test:unit` (lógicas puras: árbol del selector, `inOfficeSet`, panel perezoso, formatos de ruta), `npm run check:i18n`, `npx tsc --noEmit -p .`, y `errors.test.mjs` para los mensajes nuevos (sin texto técnico).
- Producción: respaldo, despliegue, prueba con cuenta de `/auth/trial` creando 3 niveles, líder de rama y empleado, mover y fusionar; nunca con la empresa real del dueño.

### A.8 Lo que no encontré o no verifiqué

- No encontré código de mesa de ayuda ni de pedidos entre departamentos (está «en construcción»); §3.5 es diseño, sin referencias.
- No leí `application/permissions.go` ni las piezas P5/P6 en curso; §3.3 supone que exponen una cadena de límites que se pueda extender con departamentos.
- Las cifras de §1 y §5.1 («≈ 1 M `Rights`», «millones de filas») son cálculos de orden de magnitud a partir de los bucles leídos, no mediciones.
- No comprobé si `usage_entries` ya tiene un índice por `(org_id, ts)` ni los índices de `agent_access`/`office_members` (815/832/920): hay que mirarlo antes de la migración 1010 (los `CREATE INDEX IF NOT EXISTS` lo toleran).
- El «20 por oficina» del encargo: en el código el tope de 20 agentes es **por empresa** (`roles.go:17`, `plans.go:70-74`); no encontré un tope de agentes por oficina (sí 30 puestos por oficina, `positions/types.go:32`).
