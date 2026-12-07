# Puesto, especialidad y agente: un solo modelo y una sola pantalla de configuración

Fecha: 2026-12-07. Estado: propuesta de diseño (sin cambios de código). Producto: solo corporativos con departamentos (ver `CLAUDE.md`).

Queja del dueño: «siento muy ambiguo contratar agente vs contratar puesto; cada agente debería poder configurarse; piensa en muchos escenarios».

Nota de método: lo marcado «verificado» sale de leer el código (rutas, i18n, servicios). Lo marcado «no encontré» es resultado de buscar en `backend/internal/api` y puede tener una excepción que se me escapó; hay que confirmarlo antes de construir.

---

## 1. Inventario

### 1.1 Los conceptos y cómo se llaman hoy en pantalla

| Concepto real | Dónde vive | Cómo lo ve el usuario hoy | Problema |
|---|---|---|---|
| Plantilla de rol (13 JSON: contador, abogado, analista…) | `backend/internal/roles/templates/*.json`, `POST /agents/from-template`, `HireWizard.tsx` | «Elige un **puesto** para sumar un nuevo agente» (`hire.subtitle`), «{name} se unió como {title}» (`hire.done`), «Cargando **puestos**» (`hire.loading`), «Añade un nuevo agente de IA a partir de un **puesto**» (`settings.page.hire`) | Se llama «puesto» a lo que es una **especialidad** |
| Rol del agente (`agent.Role`) | `domain.Agent.Role`, `roles.AutonomyCeiling(a.Role)` | «Habilidades del **puesto** (solo lectura)» (`profile.roleSkills`), «Su **puesto** no permite este nivel» (`perm.reason.role_ceiling`), «Techo de este **rol**» (`trust.ceiling`), «Del **rol**» (`skills.via.role`), «Minutos por **rol**» (`roi.settings.roles`), «herramientas del **rol**» (`org.role.toolsHint`) | Tres palabras (puesto, rol, plantilla) para lo mismo; y «rol» choca con los roles de acceso de personas (`members.roles.*`: Dueño, Administrador, Miembro) |
| Puesto de un departamento | `backend/internal/positions`, `api/positions.go`, `/offices/{id}/positions`, `/agents/{id}/position`, i18n `pos.*` | «Puestos» (`pos.title`), «Gerente», «Su puesto» (`pos.agent.title`), «Cada agente de la oficina ocupa como mucho un puesto» (`pos.occ.help`) | Es el único uso correcto de «puesto», pero comparte pantalla y palabra con el anterior |
| Oficio / profesión | `roles/professions.go` (solo sugiere agentes; `officeFolders`) | «oficio» en `pos.skills.help` («además de las de su oficio») | Un tercer sinónimo, y la profesión además es un concepto de plantillas de oficina |
| Puesto del organigrama (`/agents/{id}/job`) | `orgchart`, `api/orgchart.go`; i18n `org.role.*`, `org.tab.roles` «Puestos», `org.roles.intro`, `hist.field.job` «el puesto» | «Puesto de {name}» (`org.role.title`): oficina, reporta a, escalamiento, responsabilidades, herramientas, **presupuesto mensual** | Cuarto «puesto»: distinto del de `positions` pero también tiene «reporta a». Hoy hay **dos líneas de reporte** (job.reportsTo y position.reports_to) |
| Cargo de persona | `custom.jobTitle` «Cargo», `org.person.jobTitle`, `hist.field.title` «el cargo» | Cargo del humano (y del agente en el historial) | Ok para personas; en historial del agente confunde |
| Equipo (catálogo de equipos listos) | `api/teams_catalog.go`, `teams.*` | «Equipos», «Contratar este equipo», «Empiezan con la autonomía y los límites de su puesto» (`teams.hire.rules`) | «equipo» también es una agrupación de personas (`settings.kw.members`) |
| Plantilla de oficina | `officetemplates`, `otpl.*` | «Guardar la empresa como plantilla», «Personas (puesto, nombre y tono)» | Otra «plantilla» (de empresa) distinta de la de agente y de la de proyecto (`tpl.*`) |
| Catálogo de agentes de la empresa | `agentcatalog`, `api/agent_catalog.go`, `AgentCatalog.tsx` | «Usar en mi departamento» | Es un agente ya afinado por un departamento; no se relaciona con puesto/especialidad |
| Ayudante temporal | `api/helpers.go`, flag `HELPERS_ENABLED` | Ayudantes por pedido | Ciclo de vida aparte, sin configuración propia |
| Agente personal de un empleado | `owner_person`, `/agents/{id}/access` | «quién puede usarlo» | Se configura en «Dónde y para quién trabaja» |
| Responsable | `PUT /agents/{id}/responsible`, `GET /agents/unowned` | `ResponsibleBits.tsx` | Es una persona, no un puesto |

### 1.2 Todo lo configurable de un agente: dónde vive, quién lo cambia, de dónde hereda

Pestañas actuales de la ficha (`AgentSheet.tsx`, `lib/agentSheetLogic.ts`): «Quién es», «Dónde y para quién trabaja», «Qué sabe hacer», «Permisos». Pero varias cosas viven en pantallas aparte (marcadas con ✱).

| Ajuste | Ruta / archivo | Pestaña o pantalla hoy | Quién lo cambia (servidor) | Hereda de |
|---|---|---|---|---|
| Nombre, aspecto | `PUT /agents/{id}/profile` (`v2.go`) | Quién es | `agents:write` (dirección) | Plantilla (semilla: nombre, colores) |
| Instrucciones, creatividad, especialidades (tags) | `profile` | Quién es | `agents:write` | Plantilla (persona, responsabilidades, avisos) |
| Tono | `PUT /agents/{id}/tone` (`orgconfig.go`) | Quién es | `agents:write` | Plantilla; «Cómo trabajamos» de la empresa |
| Versiones / historial / volver atrás | `/agents/{id}/versions`, `/profile/versions`, `agenthistory` | ✱ historial | lectura `workAgent`; restaurar `write` | – |
| Autonomía («nivel»): me pregunta todo / lo importante / solo / sugiere | `PUT /agents/{id}/permissions/level` | Permisos | Dirección o quien decide aprobaciones | **Techo del rol** (`roles.AutonomyCeiling(a.Role)`) y por defecto de la empresa (`/permissions/default`) |
| Excepciones por categoría y «piso» | `/permissions/exceptions/{category}`, `/floor/{category}` | Permisos | Igual; el piso solo lo levanta el dueño | Nivel del agente |
| Permisos «recordados» (alcances) | `/approvals/{id}/remember`, `/permissions/scopes` | ✱ ajustes | Quien decide la aprobación | – |
| Tope de gasto mensual | `PUT /agents/{id}/budget` (`cost.go`, exige `approvals:decide`) y también `org.role.budget` en el puesto del organigrama | ✱ costos / ✱ organigrama (dos sitios) | Dirección | Presupuesto del departamento → de la empresa |
| Habilidades | `/agents/{id}/skills/{skillId}` | Qué sabe hacer | `agents:write` | Plantilla («Del rol») + puesto («Del puesto») |
| Herramientas | `org.role.tools` (organigrama, solo se pueden **quitar**) | ✱ organigrama | Dirección | Plantilla |
| Conexiones (incluye MCP propios) | `/agents/{id}/connections` | ✱ Conexiones | Dirección | Empresa y departamento |
| Carpetas | `/agents/{id}/folder-access` + biblioteca del puesto | Permisos / ✱ puestos | Dirección o líder (del departamento) | Puesto → departamento (`Bounds.Defaults`) |
| Puesto del departamento | `/agents/{id}/position` | Dónde y para quién | Dirección o líder | – |
| Oficina principal y «también trabaja en» | `/agents/{id}/offices` (+ `accept`) | Dónde y para quién | Dirección / líderes (el otro líder acepta) | – |
| Quién puede usarlo (personal / compartido) | `/agents/{id}/access` | Dónde y para quién | Dirección / responsable | – |
| Responsable | `/agents/{id}/responsible` | Dónde y para quién | Dirección / líder | Líder de la oficina |
| Puesto del organigrama (reporta a, escalamiento, responsabilidades, horario) | `/agents/{id}/job`, `/agents/{id}/availability` | ✱ organigrama («Puestos») | `write` | – |
| Pausa / solo lectura / ensayo | `/agents/{id}/control`, `/agents/{id}/rehearsal` | ✱ ficha / panel de control | `controls:pause` | – |
| Confianza (ascenso/descenso) | `/agents/{id}/trust*` | ✱ confianza | Administrador/dueño | Techo del rol |
| Calidad, casos de oro, prueba de empleado | `/quality`, `/golden-cases`, `/employee-test` | ✱ calidad | `write` | – |
| Memoria | `/agents/{id}/memory` | ✱ memoria | `memories:write` | – |
| Proponer al catálogo | `/agents/{id}/catalog-proposal` | ✱ catálogo | Líder/responsable | – |
| Equipamiento (tienda) | `/agents/{id}/equipment/{slot}` | ✱ tienda | compra | – |

Reglas de la empresa y del departamento que el agente también obedece: «Cómo trabajamos» (`houserules`), instrucciones del departamento, presupuesto del departamento (`governance`), memoria de la oficina.

Lo que **no encontré** en las rutas (confirmar antes de construir): dar de baja o borrar un agente (solo existe pausar con `/control`), clonar un agente, editar varios agentes a la vez, ver «qué hereda del puesto» y «qué cambié solo en este agente», ni sucesión del responsable cuando una persona se va.

### 1.3 Herencia hoy (verificado en el código)

```
Plantilla de rol --> (techo de autonomía, habilidades base, herramientas, persona)
   Puesto del departamento --> (habilidades extra, carpetas; NO fija autonomía, tono ni presupuesto)
      Departamento --> (presupuesto mensual, instrucciones, carpetas por defecto)
         Empresa --> (nivel por defecto, «Cómo trabajamos», límites del plan)
Agente --> lo suyo (nombre, instrucciones, tono, nivel dentro del techo, tope, excepciones)
```

Hallazgos: (1) el **techo de autonomía lo da la especialidad (a.Role)**, no el puesto; la pantalla lo llama «su puesto no permite este nivel». (2) El puesto del departamento solo aporta habilidades y carpetas. (3) No existe «sobrescribir solo en este agente» como concepto visible: cada ajuste del agente simplemente pisa al heredado y no se ve cuál es cuál.

---

## 2. Escenarios (28) recorridos en la app de hoy

Veredictos: **claro**, **confuso**, **imposible**. «Hoy» describe lo que encontré en código y textos.

| # | Escenario | Hoy | Veredicto |
|---|---|---|---|
| 1 | Contratar 3 agentes de cuentas por pagar en Contabilidad | `HireWizard` pide «puesto» (en realidad especialidad: Contador) y se repite 3 veces; el puesto «Analista de pagos» de la oficina es otra pantalla (`pos.*`) donde luego se asigna cada agente a mano (`pos.occ.assign`). | Confuso |
| 2 | Cambiar los 3 a la vez (tono, habilidad, tope) | No encontré edición múltiple; hay que abrir 3 fichas y 3 rutas por cada ajuste. Lo único compartido es habilidades/carpetas del puesto. | Imposible |
| 3 | Uno de los 3 necesita una excepción (p. ej. pagar hasta 5 000) | Se puede por agente (excepciones de permisos, tope), pero no se ve cuál es «diferente al resto»; al cambiar luego el puesto no se sabe si la excepción sigue. | Confuso |
| 4 | Una líder de Ventas contrata en su departamento (delegación) | `mayHire` acepta miembros que lideran esa oficina si la dirección delegó; nunca en General. Funciona, pero el asistente no explica el límite («Esto lo hace la dirección», `hire.error.forbidden`) ni qué puede configurar ella después (el tope y los niveles exigen `approvals:decide`). | Confuso |
| 5 | Un puesto abierto, sin agente todavía («Gerente de cobranza») | El puesto existe (`positions`, ocupantes vacíos). No hay botón «Contratar para este puesto»; hay que ir a Contratar, elegir «puesto» (especialidad) y luego volver a asignar. | Confuso |
| 6 | Contratar «para el puesto X» directamente | `hireBody.PositionID` existe en el servidor (`positions.Check`), pero el asistente de contratación no parte del puesto. | Confuso |
| 7 | Borrar un puesto con agente ocupándolo | `Delete` borra y deja al ocupante «sin puesto»; quienes reportan suben al superior (`pos.delete.ask`). El agente conserva sus ajustes pero pierde habilidades y carpetas del puesto sin aviso previo detallado. | Confuso |
| 8 | Dos agentes para un puesto («2 cajeros») | Un puesto admite varios ocupantes en la lista, pero no hay «cupo»: no se puede decir «máximo 1» (Gerente) o «hasta 3». | Confuso |
| 9 | Un agente se muda de departamento | Cambia la oficina principal (`/offices`); sus carpetas y habilidades de puesto del departamento anterior dejan de aplicar; la memoria y archivos quedan atados a la oficina. No hay asistente «mudar» que muestre qué se queda y qué se va. | Confuso |
| 10 | Un agente trabaja para dos departamentos | «también trabaja en» (`/agents/{id}/offices`, el otro líder acepta). Funciona y la memoria no se cruza. Falta decir qué puesto tiene en el segundo. | Claro con una laguna |
| 11 | Ayudante temporal para el cierre de mes | Existe el ciclo de ayudantes (aceptar, parar, reintentar) pero atado a un pedido, con flag; no hay «contratar por 2 semanas» ni caducidad visible en la ficha. | Confuso |
| 12 | Usar un agente del catálogo de la empresa | «Usar en mi departamento» (`/agent-catalog/{id}/use`). Claro; pero no dice si el resultado sigue vinculado al original (¿se actualiza?) ni qué puesto toma. | Confuso |
| 13 | Un empleado recibe un agente personal | Se hace con acceso (`/access`) y oficina; el empleado nunca ve configuración (correcto), pero el líder/dirección no tienen una plantilla «agente personal» clara. | Confuso |
| 14 | Darle al agente el MCP de la empresa con solo algunas herramientas | Conexiones por agente existen (`/agents/{id}/connections`) y «herramientas permitidas» solo se pueden quitar en el organigrama, que no es donde se ve el MCP. Dos lugares. | Confuso |
| 15 | Limitar el gasto de un agente | `PUT /agents/{id}/budget` y además «Presupuesto mensual» en el puesto del organigrama (`org.role.budget`) y el del departamento. Tres sitios con la misma palabra. | Confuso |
| 16 | Cambiar tono, idioma e instrucciones | Tono y perfil en «Quién es»; el idioma no encontré dónde se fija por agente (sí a nivel empresa). Instrucciones del departamento y «Cómo trabajamos» se mezclan sin mostrar cuál gana. | Confuso |
| 17 | Se va el responsable del agente | Existe `/agents/unowned` y asignar responsable; no encontré sucesión automática (al líder del departamento) ni aviso a la dirección con un solo clic. | Confuso |
| 18 | Reorganización: fusionar o renombrar un departamento | Hay `DeleteOffice` (borra también sus miembros); no encontré fusionar. Los puestos, carpetas y memoria no se pueden mover como bloque. | Imposible |
| 19 | Un agente que nunca envía nada fuera sin aprobación | Nivel «Me pregunta todo» + piso (`floor`) por categoría. Se puede, pero se reparte entre nivel, excepciones y piso, y hay que entender las tres. No hay un solo interruptor «nada sale sin aprobación» ni puede fijarse a nivel de puesto o departamento. | Confuso |
| 20 | Mismo oficio, distinta antigüedad (junior / senior) | Solo con dos agentes sueltos con ajustes distintos; el techo lo da la especialidad, así que junior y senior comparten techo. No hay «nivel» del puesto (Analista I / II). | Confuso |
| 21 | Departamento regulado (Legal) con valores por defecto más estrictos | Hay nivel por defecto de la empresa (`/permissions/default`) pero no por departamento ni por puesto; Legal tiene que corregir agente por agente. | Imposible (por defecto) / Confuso (a mano) |
| 22 | Alta de un departamento completo de golpe | «Equipos» (`teams.*`: «Contratar este equipo») y plantillas de oficina (`otpl.*`) lo hacen; el equipo crea agentes con «autonomía de su puesto» pero **no crea puestos del departamento**. | Confuso |
| 23 | Dar de baja a un agente; qué pasa con su memoria y archivos | No encontré ruta de baja; solo pausa. Memoria (`/memory`) se puede borrar nota a nota. No hay destino de archivos ni traspaso. | Imposible |
| 24 | Recontratar (volver a activar un agente dado de baja) | Depende de la baja; solo existe «reanudar» tras pausa. | Imposible |
| 25 | Auditoría: quién cambió este agente y cuándo | `agenthistory` registra versiones y `audit` registra acciones (`position.deleted`…). Texto de historial: «cambió el puesto / el cargo / el rol» mezcla los conceptos. | Claro (datos) / Confuso (palabras) |
| 26 | Comparar y volver a una configuración anterior | `/versions/{v}/restore` con vista previa; las herramientas más libres no se restauran («se decide a mano en el puesto», `hist.reason.tools_freer`). | Claro |
| 27 | Clonar un agente (mismo ajuste, otro nombre) | No encontré ruta. El camino es contratar de nuevo y repetir todo. | Imposible |
| 28 | Cambio masivo: «todos los agentes de Ventas» pasan a nivel «Solo lo importante» | No encontré edición masiva ni por departamento ni por puesto. | Imposible |
| 29 | Un puesto con techo de permiso (Gerente puede hasta X, Asistente nunca firma) | Las reglas del puesto garantizan que un subordinado no tenga más habilidades/carpetas que su superior (`pos.rule`), pero **no incluyen autonomía ni gasto**. | Imposible |
| 30 | El empleado con 2 agentes elige con cuál hablar | `/asistente` con selector; claro para el empleado. La configuración, en cambio, no la ve y la pide al líder sin un camino: no hay «pedir un cambio a mi agente». | Confuso |

### Los 5 peores hoy
1. **#2/#28 Cambios en bloque** (varios agentes, todo un departamento): imposible.
2. **#23/#24 Dar de baja y recontratar**: imposible; la memoria y los archivos no tienen destino.
3. **#21/#29 Defaults y techos por puesto o departamento** (Legal estricto, Gerente vs Asistente): imposible.
4. **#1/#5/#6 «Contratar agente» vs «contratar puesto»**: el asistente de contratación usa la palabra «puesto» para otra cosa.
5. **#3/#15 Sin excepciones visibles y el tope de gasto en tres sitios**: nadie sabe qué ajuste es heredado y cuál es propio.

---

## 3. Modelo propuesto (una palabra por cosa)

Palabras que ya usa una persona de RR. HH. o TI de un corporativo:

| Palabra | Qué es | Quién lo define | Ejemplo |
|---|---|---|---|
| **Especialidad** | Lo que sabe hacer un agente: contador, abogado, analista. Es la plantilla de fábrica (hoy `roles/templates`). Fija la base: habilidades, herramientas, advertencias y un techo de autonomía recomendado. Se elige al contratar y no se edita (se copia al agente). | La plataforma | «Contador» |
| **Puesto** | Solo una casilla en el organigrama de **un** departamento: nombre, a quién reporta, especialidad sugerida, cupo, habilidades, carpetas, **techo de autonomía y de gasto**, valores iniciales (tono, nivel). | Dirección o líder del departamento | «Analista de pagos II», cupo 3 |
| **Agente** | El individuo: nombre, aspecto, instrucciones, tono, nivel de autonomía, conexiones, tope de gasto, responsable, a quién sirve. Ocupa 0 o 1 puesto del departamento. | Dirección / líder (el empleado no configura) | «Tomás Vidal» |
| **Departamento** (la UI ya dice «oficina») | Lugar con sus agentes, archivos, memoria. Aporta presupuesto, instrucciones y valores por defecto. | Dirección | «Legal» |
| **Equipo listo** | Paquete de puestos + agentes para un departamento (hoy «Equipos»). Renombrar «Equipos listos para contratar». | Plataforma/empresa | «Departamento de Cuentas por pagar» |
| **Plantilla de oficina** | Se renombra «Modelo de departamento» (exportar/importar). | Empresa | – |

Se acaban: «oficio» y «rol» (de agente) como palabras en pantalla; «puesto» deja de significar especialidad; «cargo» queda solo para personas.

### Herencia y excepciones (una sola regla)

Orden de lo más general a lo más concreto:

`Empresa  >  Departamento  >  Puesto  >  Especialidad (base)  >  Agente`

Reglas:
1. **Valores** (tono, nivel inicial, tope de gasto, instrucciones): el más concreto gana (Agente sobre Puesto sobre Departamento sobre Empresa).
2. **Límites** (techo de autonomía, tope de gasto, carpetas, herramientas): gana el **más estricto** de todos los niveles; un nivel inferior nunca puede superar al superior (la regla de `pos.rule` se extiende a todos los límites).
3. Cada ajuste de la ficha muestra su origen con una etiqueta: **«Heredado del puesto Analista de pagos II · Cambiar solo para este agente»**. Si el agente lo cambia: **«Propio de este agente · Volver al valor del puesto»**.
4. Si luego cambia el puesto, los ajustes **propios** no se tocan; el sistema avisa al guardar el puesto: «3 agentes tienen valores propios que no cambiarán (ver)».
5. Los cambios del puesto se aplican a **todos** sus agentes salvo los que tienen valor propio, con vista previa («Esto cambia a 3 agentes») y queda en auditoría.

### Cómo se lee la contratación

Un solo botón «Contratar un agente», en tres pasos cortos:
1. **¿Para qué departamento?** (líder: solo el suyo; dirección: cualquiera, incluida General).
2. **¿Para qué puesto?** Lista de puestos abiertos del departamento («Analista de pagos II · quedan 2 lugares») y la opción «Sin puesto (solo especialidad)». También el botón «Contratar» dentro de cada puesto abierto lo salta al paso 3 con el puesto fijado.
3. **¿Con qué especialidad?** Ya viene sugerida por el puesto; se puede cambiar dentro de lo que permite el techo. Nombre y responsable (por defecto el líder).

Frases: «Contratar un agente para el puesto Analista de pagos II» o «Contratar un agente sin puesto (Contador)». Con delegación, el líder ve el mismo asistente limitado a su departamento y con el mensaje «Tu dirección te permite contratar aquí; el tope de gasto y los niveles los fija el puesto».

### Pantalla única «Configurar agente»

Una sola ficha (la actual `AgentSheet`) con secciones fijas. Cada fila trae la etiqueta de origen y el botón «Solo para este agente».

| Grupo | Contenido | Quién edita |
|---|---|---|
| 1. Identidad | Nombre, aspecto, especialidad (solo lectura), instrucciones, tono, idioma, creatividad | Dirección; líder en su departamento (decidir si el líder puede instrucciones: **sí**, dentro de «Cómo trabajamos») |
| 2. Dónde trabaja | Departamento principal, otros departamentos, puesto, reporta a, a quién sirve (personal/compartido), horario | Dirección; líder (mover entre departamentos requiere ambos líderes) |
| 3. Qué sabe hacer | Habilidades (del puesto / de la especialidad / propias), conexiones y herramientas (incluido MCP propio con herramientas marcadas), carpetas | Dirección; líder dentro del techo del puesto |
| 4. Hasta dónde decide | Nivel de autonomía, «Nada sale sin aprobación» (un interruptor), excepciones, tope de gasto mensual, ensayo | Dirección (nivel y gasto); líder puede **bajar** pero no subir sobre el techo |
| 5. Responsable | Quién responde por el agente, suplente | Dirección; líder |
| 6. Historial | Versiones, comparar, volver, quién cambió qué | Lectura para líder; restaurar la dirección |
| 7. Ciclo de vida | Pausar, dar de baja (con destino de memoria y archivos), clonar, proponer al catálogo | Dirección; el líder pausa y propone |

El empleado **nunca** ve esta pantalla; ve su chat y un botón «Pedir un cambio a mi agente» que llega al líder.

### Cómo queda cada escenario (resumen)

| # | Con el modelo nuevo |
|---|---|
| 1 | Contratar 1 vez «para el puesto Analista de pagos» con cantidad 3 (o 3 lugares del cupo) |
| 2, 28 | Se cambia el **puesto** (y todos heredan) o se usa «Editar varios» (selección por departamento/puesto) con vista previa |
| 3 | «Solo para este agente»; queda marcado como propio |
| 4 | Asistente limitado al departamento de la líder con explicación |
| 5, 6 | Botón «Contratar» en el puesto abierto |
| 7 | Al borrar un puesto con ocupantes: exige elegir el puesto nuevo o «sin puesto» y muestra qué pierden |
| 8, 20 | Cupo y niveles de puesto (Analista I / II) |
| 9 | Asistente «Mover de departamento»: qué se queda (memoria) y qué se va (carpetas del puesto) |
| 11 | Ayudante con fecha de término visible |
| 12 | Catálogo = «Contratar copia de» con aviso «no se actualiza» (o suscripción explícita) |
| 14 | Una sección de conexiones con herramientas marcadas por agente |
| 15 | Un solo «Tope de gasto» con herencia Empresa/Dpto/Puesto/Agente |
| 17 | Suplente automático (líder del departamento) y aviso |
| 18 | «Fusionar/renombrar departamento» con traslado de puestos, agentes, memoria |
| 19 | Interruptor «Nada sale sin aprobación» heredable desde el puesto o el departamento |
| 21, 29 | Valores iniciales y techos por departamento y por puesto |
| 22 | El equipo listo crea puestos y agentes ocupándolos |
| 23, 24 | «Dar de baja» con destino de memoria/archivos y «Recontratar» desde bajas |
| 27 | «Clonar agente» |

---

## 4. Lista de cambios priorizada

Tamaño: S (≤ 1 día), M (2–4 días), L (≥ 1 semana). «Paralelo» = grupo de trabajo que no toca los mismos archivos que otro grupo.

### P1. Renombrar (palabras), sin lógica

Todo en `frontend/src/lib/i18n/es.json` (y en/pt si existen en el mismo directorio; `npm run check:i18n` lo vigila). Un solo agente para **todas** las claves de este bloque, para no chocar en el mismo archivo.

| Clave | Hoy | Nuevo texto |
|---|---|---|
| `hire.subtitle` | Elige un puesto para sumar un nuevo agente a tu empresa… | Elige la especialidad del nuevo agente. Empieza en «Me pregunta todo» y nunca puede aprobar por su cuenta. |
| `hire.loading` / `hire.loadError` / `hire.empty` | Cargando puestos… / No se pudieron cargar los puestos / No hay puestos disponibles | Cargando especialidades… / No se pudieron cargar las especialidades. / No hay especialidades disponibles. |
| `hire.done` | {name} se unió a tu empresa como {title}. | {name} se unió a {dept} con la especialidad {title}. |
| `settings.page.hire` | Añade un nuevo agente de IA a partir de un puesto. | Añade un agente a un departamento, con la especialidad que elijas. |
| `profile.roleSkills` | Habilidades del puesto (solo lectura) | Habilidades de su especialidad (solo lectura) |
| `perm.reason.role_ceiling` | Su puesto no permite este nivel. | Su especialidad no permite este nivel. |
| `perm.settings.defaultHelp` / `perm.settings.defaultRole` | …lo que permite el puesto de cada agente / El que trae cada puesto | …lo que permite la especialidad de cada agente / El que trae cada especialidad |
| `trust.ceiling` / `trust.locked` | Techo de este rol… / fuera de su rol | Techo de su especialidad… / fuera de su especialidad |
| `skills.via.role` / `skills.agents.help` / `skills.editor.toolsHint` | Del rol / …de un rol que la trae… / …lo deciden el rol y la organización | De la especialidad / …de una especialidad que la trae… / …lo deciden la especialidad y la organización |
| `org.tab.roles`, `org.agents.subtitle`, `org.roles.intro`, `org.role.title`, `org.role.roleOf`, `org.role.toolsHint`, `org.role.noTools` | «Puestos», «su puesto»… «Puesto de {name}», «rol {role}» | «Organigrama» / «Tus agentes, a quién reportan y en qué departamentos trabajan.» / «Línea de mando de cada agente…» / «Ficha organizativa de {name}» / «especialidad {role}» / «Solo puedes quitar herramientas de la especialidad…» |
| `roi.settings.roles`, `roi.source.role`, `roi.method.roles` | Minutos por rol… | Minutos por especialidad… |
| `teams.hire.rules`, `teams.skills.hint`, `teams.title` | …su puesto / Equipos | …su puesto y su especialidad / Equipos listos |
| `pos.skills.help` | …además de las de su oficio | …además de las de su especialidad |
| `pos.empty.body`, `pos.subtitle` | …Cada agente de la oficina puede ocupar un puesto. | …Cada agente del departamento puede ocupar un puesto; el puesto es el lugar, la especialidad es lo que sabe hacer. |
| `hist.field.job`, `hist.field.title`, `hist.field.role`, `hist.field.position`, `hist.reason.tools_freer`, `hist.reason.structural` | el puesto / el cargo / el rol / el puesto en la oficina | la ficha del organigrama / (quitar para agentes) / la especialidad / el puesto / …en la especialidad / el nombre, el cargo… |
| `e1.tpl.missing`, `stall.noCandidates` | …misma oficina y puesto | …mismo departamento y especialidad |
| `menu.suggested`, `conn.matrix.recommended` | …para este rol / …para su rol | …para esta especialidad / …para su especialidad |
| `otpl.*` (plantilla de oficina) | Plantilla… | Modelo de departamento (evitar «plantilla» para tres cosas) |

Tamaño: **S**. Archivos: `frontend/src/lib/i18n/es.json`, y componentes que contengan textos fijos (`HireWizard.tsx`, `AgentSheet.tsx`). Independiente de todo lo demás salvo que el resto de cambios añaden claves nuevas al mismo archivo: coordinar para que **P1 vaya primero** o que cada grupo cree claves con prefijo propio (`agentcfg.*`) y no edite las existentes.

### P2. Un solo camino de contratación (puesto primero)

- Asistente de 3 pasos (departamento, puesto, especialidad) y botón «Contratar» en cada puesto abierto. El servidor ya acepta `position_id` en `POST /agents/from-template`.
- Archivos: `frontend/src/components/agents/HireWizard.tsx`, pantalla de puestos (`pos.*`), `lib/agentOfficesLogic.ts` o nueva lógica `hireLogic.ts`. Backend: ninguno obligatorio; opcional endpoint de «puestos con lugares libres» en `api/positions.go`.
- Tamaño: **M**. Paralelo: sí (grupo FE-contratación).

### P3. Ficha única «Configurar agente» con origen de cada ajuste

- Reorganizar `AgentSheet.tsx` en los 7 grupos; mover tope de gasto, tono, autonomía, conexiones y carpetas a esa ficha (quitar «Presupuesto mensual» del puesto del organigrama, dejar uno solo). Etiqueta «Heredado de … · Cambiar solo para este agente».
- Backend: endpoint de lectura `GET /agents/{id}/config` que devuelve cada ajuste con `value`, `source` (empresa/departamento/puesto/especialidad/agente) y `inherited`; reunir lo que hoy está en 8 rutas. Archivos: nuevo `backend/internal/api/agent_config.go` (solo lectura), `lib/agentConfigApi.ts`, `lib/agentSheetLogic.ts`, `AgentSheet.tsx`.
- Tamaño: **L**. Paralelo: el endpoint de lectura (BE) y la reorganización de la ficha (FE) pueden ir en dos agentes si primero se fija el contrato JSON.

### P4. Puesto con límites y valores iniciales

- Ampliar `positions.Position` con: `suggested_specialty`, `capacity`, `autonomy_ceiling`, `spend_cap`, `default_tone`, `default_level`. Extender la regla «no más que el superior» (`positions/rules.go`, `Exceeds`/`Clamp`) a autonomía y gasto. Aplicar el techo más estricto en `application/permissions.go` (hoy solo usa `roles.AutonomyCeiling`). Migración de base y pruebas Postgres (ver `CLAUDE.md`: sin `TEST_DATABASE_URL` se saltan).
- Archivos: `backend/internal/positions/*`, `application/permissions.go`, `api/positions.go`, `domain` (tipo), migración SQL, `frontend` del editor de puestos.
- Tamaño: **L**. Paralelo: sí, pero toca `permissions.go`; no combinar con P6.

### P5. Valores por defecto por departamento (Legal estricto)

- Nivel por defecto, interruptor «Nada sale sin aprobación» y tope por departamento, heredados por sus agentes y puestos. Hoy solo existe el de la empresa (`/permissions/default`).
- Archivos: `backend/internal/offices/*` (campos del departamento), `api/permissions.go`, ajustes del departamento en frontend (`deptLogic.ts`).
- Tamaño: **M**. Depende de P4 en la parte de herencia; el campo del departamento puede construirse antes (paralelo con cuidado).

### P6. Valores propios (excepciones) y vista previa de cambios del puesto

- Guardar por agente la lista de ajustes «propios» (`overrides`); al guardar un puesto, calcular el impacto («3 agentes cambian, 1 tiene valor propio») reutilizando el patrón `Impact`/`dryRun` de `positions.Update`.
- Archivos: `backend/internal/agenthistory` (marcar origen en snapshots), `positions/service.go`, `api/positions.go`, nueva tabla/columna en el store del agente.
- Tamaño: **M**. No paralelo con P4 (mismo servicio).

### P7. Edición en bloque y clonar

- «Editar varios»: selección por departamento/puesto/lista; campos permitidos: tono, nivel, tope, habilidades, conexiones; vista previa y auditoría. «Clonar agente»: copia perfil, habilidades, conexiones, nivel; no copia memoria.
- Archivos: nuevo `backend/internal/api/agent_bulk.go` (+ `POST /agents/bulk` con `dry_run`, `POST /agents/{id}/clone`), `application` (servicio), lista de agentes en frontend (`AgentsList.tsx`).
- Tamaño: **M**. Paralelo: sí (archivos nuevos, salvo `AgentsList.tsx`).

### P8. Dar de baja, recontratar y suplencia del responsable

- «Dar de baja» con tres decisiones: memoria (archivar / traspasar al puesto o a otro agente / borrar), archivos (se quedan en el departamento), y «Recontratar» desde la lista de bajas. Responsable suplente automático (líder del departamento) y aviso a la dirección.
- Archivos: nuevo `api/agent_lifecycle.go`, `application`, `offices_responsible.go`, estado `retired` en `domain.Agent`, filtros en `listAgents`, `memory`.
- Tamaño: **L**. Paralelo: sí, aunque `domain.Agent` también lo toca P4 si añade campos; coordinar la migración.

### P9. Mover de departamento, fusionar y renombrar

- Asistente «Mover agente» (qué se queda, qué se va) y «Fusionar departamentos» (puestos, agentes, memoria, carpetas). Hoy `DeleteOffice` borra miembros.
- Archivos: `backend/internal/offices/service.go`, `api/offices*.go`, `positions` (reasignar), frontend de oficinas.
- Tamaño: **L**. Paralelo: sí, pero depende de P4 si hay límites por puesto.

### P10. Puesto abierto, cupo y borrar puesto ocupado

- Mostrar «lugares libres» y botón «Contratar» (ver P2); al borrar un puesto con ocupantes exigir destino (`positions.Delete` hoy borra y deja sin puesto) con lista de lo que pierden.
- Archivos: `positions/service.go` (`Delete`), `api/positions.go`, editor de puestos en frontend.
- Tamaño: **S–M**. No paralelo con P4/P6 (mismo servicio).

### P11. Unificar «puesto del organigrama» y «puesto del departamento»

- Quitar `job.reportsTo` en favor de `position.reports_to` para agentes con puesto; el organigrama lee de ahí. Quitar presupuesto del `job`. Se evita la doble línea de reporte.
- Archivos: `backend/internal/orgchart`, `api/orgchart.go`, `positions`, pantalla del organigrama.
- Tamaño: **M**. Después de P4.

### P12. Equipos listos crean puestos

- `POST /teams/{key}/install` crea los puestos del departamento y ocupa cada uno; vista previa dice «Puestos y agentes».
- Archivos: `api/teams_catalog.go`, `teams.go`, `positions`.
- Tamaño: **M**. Paralelo: sí si se acuerda el contrato con `positions`.

### P13. Ayudantes temporales y catálogo

- Fecha de término visible en la ficha (ayudante), contratación «por X días», y «Contratar copia desde el catálogo» con aviso de vínculo. Archivos: `api/helpers.go`, `agentcatalog`, `AgentCatalog.tsx`.
- Tamaño: **M**. Paralelo: sí.

### P14. «Pedir un cambio a mi agente» (empleado)

- Botón en `/asistente` que crea un pedido al líder (reusa «necesita tu atención» de `needsyou`). Tamaño: **S**. Archivos: la vista del asistente, `needsyou`. Paralelo: sí.

### Grupos de trabajo paralelos (sin tocar los mismos archivos)

| Grupo | Cambios | Archivos principales |
|---|---|---|
| A (primero, S) | P1 palabras | `es.json` |
| B | P2 + P10 (frontend de contratación y puestos) | `HireWizard.tsx`, pantalla de puestos |
| C | P3 (endpoint + ficha) | `api/agent_config.go` (nuevo), `AgentSheet.tsx`, `agentSheetLogic.ts` |
| D (backend, serie) | P4 → P6 → P5 → P11 | `positions/*`, `application/permissions.go`, `offices/*`, `orgchart` |
| E | P7 bloque y clonar | `api/agent_bulk.go` (nuevo), `AgentsList.tsx` |
| F | P8 baja y suplencia | `api/agent_lifecycle.go` (nuevo), `domain`, `memory` |
| G | P9 mover/fusionar | `offices/service.go`, `api/offices*.go` |
| H | P12, P13, P14 | `teams*`, `helpers.go`, `agentcatalog`, `needsyou` |

Orden sugerido: A, luego B y C y E y F en paralelo; D en serie por su cuenta; G y H al final. Cada grupo que añada textos nuevos usa claves con prefijo propio para no tocar claves existentes que edita A.

### Riesgos y decisiones abiertas para el dueño
1. ¿El techo de autonomía lo fija el puesto o sigue en la especialidad? Propuesta: ambos, gana el más estricto.
2. ¿Un agente de catálogo queda ligado al original (se actualiza) o es copia? Propuesta: copia, con aviso.
3. ¿El líder puede cambiar instrucciones y tono de sus agentes? Propuesta: sí; nivel y gasto, solo bajar.
4. Pruebas: los cambios de backend con base real requieren `TEST_DATABASE_URL` (CLAUDE.md) y despliegue con respaldo previo; el frontend debe pasar `check:i18n`, `errors.test.mjs` (sin texto técnico) y `tsc --noEmit`.
