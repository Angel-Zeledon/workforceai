# Auditoría de negocio: estructura de la empresa y personas

Fecha: 2026-12-07. Área: cómo la app modela la organización (oficinas, departamentos, líderes, roles, invitaciones, SCIM, puestos, ayudantes temporales, las tres vistas). Solo lógica de negocio; no se tocó código.

Cómo leer: cada error cita dónde lo hace la app (archivo:línea) y con qué fuente lo contrasto. Las fuentes son documentación oficial de los proveedores (Workday, Microsoft, Salesforce, ServiceNow), el estándar SCIM (RFC 7643) y notas de despachos de abogados; las leí vía búsqueda (resúmenes), no páginas completas, y lo digo donde importa. Donde una decisión es del dueño y descansa en una premisa dudosa, está marcado «decisión del dueño — requiere su visto bueno».

Resumen de errores:

| # | Error | Gravedad | Tamaño |
|---|---|---|---|
| 1 | «Dirección» = dueño y administradores de la plataforma: en un corporativo son personas distintas | alta | L |
| 2 | La privacidad de un departamento es «nadie entra» o «te metes tú mismo»: falta el acceso legítimo y controlado (legal, auditoría, seguridad) | alta | M |
| 3 | El líder y la empresa leen los chats de los empleados sin aviso ni regla por país | alta | M |
| 4 | Un solo árbol hace de organigrama, oficina, centro de costos, límite de privacidad y alcance del líder | alta | L |
| 5 | La gente y el organigrama se capturan a mano; SCIM solo trae roles. Cambios de área (movers) dejan accesos viejos | alta | L |
| 6 | Cada persona en un solo departamento; no hay matriz, equipos de proyecto ni «líder de mi rama» real | media | M |
| 7 | Todo departamento «sellado y privado por defecto»; los servicios compartidos (finanzas, RR. HH., TI) no caben | media | M |
| 8 | Todos son «miembros»: no existen externos, contratistas ni personas con fecha de fin | media | M |

---

## 1. «Dirección» es el dueño y los administradores de la plataforma

**Qué asumimos.** CLAUDE.md define tres niveles: empleado, líder y «Dirección (dueño y administradores)». En el código, «dirección» es literalmente `v.Admin` (rol owner o admin): `backend/internal/api/home.go:33` manda a cualquier admin a la vista de todos los departamentos; `offices/model.go:191,199,229-236` le da entrar a cualquier oficina, gestionarla y usar todos los agentes. El rol «dueño» (`auth/rbac.go:131`) es el único que cambia reglas de aprobación, levanta el bloqueo de emergencia y exporta para cumplimiento. La capacitación lo repite: «Dirección, es decir el dueño y los administradores» (`frontend/src/content/capacitacion/direccion.json`). Lo que se ve: quien configura la plataforma ve el negocio entero, y quien dirige el negocio tendría que ser administrador de la plataforma.

**Cómo funciona en realidad.** En un corporativo grande hay tres grupos distintos que la app funde en uno:
- **Quien administra el software** (TI, a veces el CISO o el equipo de identidad): configura, conecta, da accesos. No necesariamente debe leer el trabajo de Legal o Finanzas.
- **Quien dirige el negocio** (comité directivo, directores): quiere ver resultados y gasto de sus áreas, no administrar roles ni SCIM. El CEO no administra software.
- **Quien responde por cumplimiento y riesgo** (Legal, Auditoría interna, CISO): necesita acceso de lectura amplio y trazable, sin poder cambiar la configuración.

No existe un «dueño» en un corporativo: existe un administrador del inquilino (tenant), normalmente varios, con roles repartidos para que nadie junte todo (separación de funciones).

**Evidencia.**
- Microsoft Entra: los administradores se delegan por unidades administrativas, con roles acotados; incluso hay «unidades de gestión restringida» que protegen objetos frente a los administradores globales. https://learn.microsoft.com/en-us/entra/identity/role-based-access-control/admin-units-restricted-management
- Microsoft Purview eDiscovery: la búsqueda en contenido de usuarios es un grupo de roles aparte (eDiscovery Manager/Administrator), que Microsoft aconseja limitar a pocas personas por la sensibilidad de lo que ven. https://learn.microsoft.com/en-us/purview/edisc-permissions
- Workday: el acceso se reparte por grupos de seguridad ligados a la organización de supervisión, no a «un administrador que ve todo». https://doc.workday.com/admin-guide/en-us/manage-workday/organizations/hyy1482338118782.html

**Por qué nuestra lógica es incorrecta.** (a) Obliga a darle rol de administrador a los directivos para que «vean todo», justo lo contrario de lo que enseña nuestra propia capacitación («un líder no necesita ser administrador»). (b) El administrador de TI que instala la plataforma queda con acceso a todo salvo oficinas privadas, y aun ahí se puede meter (ver 2). (c) El abogado general o el jefe de auditoría no pueden recibir «solo cumplimiento»: `PermComplianceExport` está dentro de `ownerPerms` y solo se delega a un administrador que ya lo sea. (d) «El dueño» como persona única no existe en un banco o una industria; es una cuenta de arranque que debe repartirse.

**Cómo cambiarla.** Separar tres cosas que hoy son una:
- **Administrador de plataforma** (TI): configura, invita, conecta, pausa. Por defecto NO lee el contenido de oficinas.
- **Dirección**: rol de lectura de resultados (gasto, adopción, aprobaciones pendientes por departamento) en el alcance que se le dé (todo o una división); sin permisos de configuración.
- **Cumplimiento/auditoría**: rol propio con exportación y búsqueda, asignable a una persona que no es administradora, con alcance y registro.
- «Dueño» pasa a ser «administrador principal», con al menos dos personas obligatorias para acciones críticas (reglas de aprobación, levantar el bloqueo).
- Empleado y líder casi no cambian. Cambia la vista de Dirección (hoy una sola) y los textos «dueño y administradores».
- Archivos probables: `auth/rbac.go`, `offices/model.go`, `api/home.go`, `compliance/`, i18n y capacitación `direccion.json`. Tamaño **L**. Es una decisión del dueño — requiere su visto bueno (CLAUDE.md fija «Dirección = dueño y administradores»).

**Gravedad: alta.** Un corporativo no aceptaría que quien administra el software o quien dirige el negocio sea la misma persona con acceso a todo.

---

## 2. Privacidad de departamento: «nadie entra» o «te metes tú» (sin acceso legítimo y controlado)

**Qué asumimos.** Decisión D3: la Dirección no lee el contenido de un departamento privado (`offices/model.go:243-251`, `CanSeeWork`; spec `2026-11-09-empresa-departamentos-design.md` §6.2). Pero `CanManage` deja a cualquier admin gestionar cualquier oficina (`model.go:199`) y `AddMember` solo pide ser admin (`offices/service.go:356-387`): el administrador se agrega como miembro y lee todo. Lo único que queda es un renglón de auditoría `office.member_set`. Sin motivo, sin segundo aprobador, sin aviso al líder del departamento.

**Cómo funciona en realidad.** El acceso a contenido ajeno existe, pero es un proceso con nombre: un **caso** (investigación, requerimiento legal, auditoría) con motivo, alcance, fechas, aprobación de Legal o Cumplimiento, y un registro que el propio departamento puede ver después. Por eso Purview lo modela como «casos» a los que se asignan miembros, y Entra tiene unidades «restringidas» que ni el administrador global modifica. Hay dos extremos que un corporativo rechaza: que un administrador lea todo sin rastro, y que nadie pueda leer nada (Legal no podría atender un requerimiento judicial; Auditoría no podría auditar; el reglamento de muchos sectores lo exige).

**Evidencia.**
- Purview: los gestores de eDiscovery solo ven los casos de los que son miembros; los administradores de eDiscovery ven todos y Microsoft recomienda pocos. https://learn.microsoft.com/en-us/purview/edisc-permissions
- Entra: unidades de gestión restringida; solo los administradores asignados a esa unidad pueden tocar sus objetos. https://learn.microsoft.com/en-us/entra/identity/role-based-access-control/admin-units-restricted-management

**Por qué es incorrecto.** La regla no está mal por «proteger», está mal porque el control real es una puerta que cualquier admin abre sin fricción, y a la vez no hay una puerta legítima para Legal/Auditoría. Nuestra exportación de cumplimiento (`compliance/`) es otra pieza aparte que lee todo sin pasar por esa regla: dos caminos con reglas distintas al mismo contenido.

**Cómo cambiarla.** Un solo mecanismo de «acceso excepcional por caso»: quien lo pide da motivo y alcance (oficina, personas, fechas); lo aprueba Cumplimiento/Legal (no el mismo que lo pide); dura un tiempo; el líder del departamento recibe aviso (salvo que Legal marque confidencialidad de la investigación); queda en la auditoría. Quitar la posibilidad de que un admin se agregue solo como miembro de una oficina privada. Exportación de cumplimiento y acceso excepcional pasan por el mismo caso. Empleado: sin cambio. Líder: ve avisos de acceso a su oficina. Dirección/TI: pide casos, no abre puertas. Archivos: `offices/service.go`, `offices/model.go`, `compliance/`, `legalhold/`, auditoría, pantallas de Oficinas. Tamaño **M**.

**Gravedad: alta.** Es lo primero que revisaría un CISO o el área de Legal.

---

## 3. El líder (y la empresa) leen los chats de los empleados, sin aviso ni regla por país

**Qué asumimos.** El nivel empleado se vende como «un chat tipo ChatGPT, sin el trabajo de otros» (CLAUDE.md). Pero `CanSeeWork` (`offices/model.go:243`) declara que las solicitudes, tareas, reportes, actividad, **chats** y memoria de un agente los ve quien ve su oficina; el líder administra la oficina (`model.go:199`); el dueño exporta conversaciones «de cualquier persona» (`compliance/` cabecera) y las pantallas dicen solo «los administradores ven los costos de todos» (`es.json:3713`). No encontré en pantallas, invitación ni registro un aviso al empleado de quién puede leer sus conversaciones con el agente, ni un interruptor por país o por empresa.

**Cómo funciona en realidad.** Un chat con un agente es una herramienta técnica capaz de vigilar conducta. En Alemania, el Comité de Empresa tiene derecho de codeterminación sobre cualquier dispositivo técnico «capaz» de vigilar comportamiento o rendimiento aunque no esté pensado para eso (BetrVG §87(1) nº 6); sin su acuerdo se puede obtener una orden de cese. En la UE el Tribunal Europeo de Derechos Humanos (Bărbulescu, 2017) exige aviso previo al empleado, proporcionalidad y alternativas menos intrusivas antes de leer comunicaciones. En LatAm y España cambian los detalles (acuerdos con sindicatos, avisos de privacidad), pero la regla común es aviso y finalidad. Los empleados que no saben que su jefe puede leer lo que le preguntaron al agente («¿cómo pido una baja médica?», «¿cómo denuncio a mi jefe?») dejan de usarlo o lo usan mal.

**Evidencia.**
- Covington (julio 2026): acordar con el comité de empresa reglas de uso de IA y de IA «capaz de vigilar» antes de ponerla en producción; sin acuerdo hay riesgo de medidas cautelares. https://www.cov.com/en/news-and-insights/insights/2026/07/works-council-rights-in-ai-implementation-projects
- Orrick (2024) sobre IA y codeterminación alemana (matiz: usar ChatGPT como tal puede no caer en el nº 1, pero el nº 6 sobre vigilancia sí es amplio). https://orrick.com/en/Insights/2024/09/AI-and-German-Co-Determination-What-Employers-Need-to-Know
- Bărbulescu v. Rumanía (TEDH 2017), criterios de aviso y proporcionalidad: https://www.ropesgray.com/en/newsroom/alerts/2017/09/The-European-Court-of-Human-Rights-sets-out-criteria-for-lawful-monitoring (resumen de despacho; no leí la sentencia).
- Límite de mi evidencia: no encontré las guías actuales del Comité Europeo de Protección de Datos; las fuentes son notas de despachos.

**Por qué es incorrecto.** Asumimos que la empresa puede leer todo lo que pasa en su herramienta y que basta con «roles». En muchos países eso necesita aviso, finalidad y a veces acuerdo colectivo. Y nuestra promesa de «chat privado del empleado» no tiene respaldo: en la práctica es legible por su líder.

**Cómo cambiarla.** Regla explícita de **lectura de chats personales**: por defecto el líder ve actividad y resultados del departamento (qué se pidió y qué entregó el agente), NO el texto de los chats personales; el texto solo por caso (ver 2). Un aviso al empleado, visible la primera vez y en su asistente, que dice qué se guarda, quién puede leerlo y por cuánto tiempo. Interruptor por empresa/país («esta empresa requiere acuerdo con representantes»: exige que un administrador confirme que lo tiene antes de activar la lectura a terceros). Empleado: ve el aviso. Líder: ve resultados, no chats. Dirección: igual que arriba. Archivos: `offices/model.go`, `api/` de chats, `compliance/`, `AdminRetention`, textos. Tamaño **M**. Decisión del dueño — requiere su visto bueno (cambia lo que hoy ve el líder).

**Gravedad: alta** para clientes en Alemania, Francia, España, Brasil y otros con representación laboral fuerte; media en el resto.

---

## 4. Un solo árbol hace de organigrama, oficina, centro de costos, privacidad y alcance del líder

**Qué asumimos.** `orgchart.Department` es un nodo con un único `CostCenter` (texto) y `ParentID` (`orgchart/types.go:39-47`). Ese nodo es a la vez: la oficina (`offices/types.go:1-10`), el presupuesto (topes «por departamento», se hereda el más estricto), la frontera de privacidad (D3), la raíz de archivos y el ámbito del líder. CLAUDE.md pone como ejemplo «Finanzas › Cuentas por pagar › Proveedores nacionales»: mezcla función (Finanzas), subproceso y geografía (nacionales) en un solo árbol. Un corporativo sin más estructura: una sola «empresa». No existe entidad legal, país ni sede.

**Cómo funciona en realidad.** Los sistemas de personas y finanzas separan jerarquías distintas porque responden preguntas distintas. Workday: **organización de supervisión** (a quién reporta la gente), **centro de costos** (a quién se carga el gasto), **compañía** (entidad legal con su ID fiscal) y **ubicación** son tipos de organización diferentes; un trabajador reporta a un gerente en una y su gasto va a otro centro de costos. ServiceNow separa datos por **compañía/dominio** (una filial no ve los datos de otra, con un dominio padre que supervisa). Un grupo con holding, filiales y países tiene reglas legales, de datos y de moneda por entidad; un mismo departamento funcional («Finanzas») existe en varias entidades.

**Evidencia.**
- Workday, tipos de organización (supervisión, centro de costos, compañía, ubicación): https://doc.workday.com/workday-education/en-us/course-manuals/hcm-core-for-administrators/organizations-and-hierarchies.html (leído como resumen de búsqueda).
- ServiceNow, separación por dominio y compañía: https://www.servicenow.com/docs/r/platform-security/c_DomainSeparation.html

**Por qué es incorrecto.** Si las cuentas por pagar de México y de España son «el mismo» subdepartamento, una regla de presupuesto, de privacidad o de retención no sabe de qué entidad habla. Si son dos nodos, el árbol se multiplica y «Finanzas» deja de ser una función con política común. El centro de costos como un campo de texto en el nodo no admite que un equipo cargue a varios.

**Cómo cambiarla.** Mantener el árbol de oficinas como **unidad de trabajo y seguridad** y agregar, como atributos (no como árboles nuevos): **entidad legal/país** (obligatoria en grupos con varias; define moneda, retención y reglas de datos), **centro(s) de costos** (varios, con porcentaje) y **sede**. Las reglas «el más estricto gana» bajan por el árbol; las de entidad/país se aplican aparte. Un holding grande puede necesitar varios espacios (inquilinos) bajo una administración común: pregunta para el dueño. Empleado: nada. Líder: ve su gasto por centro de costos. Dirección: filtra por entidad/país. Archivos: `orgchart/types.go`, `hierarchy.go`, `governance/reports.go`, `application/budget_dept.go`, `retention`. Tamaño **L**.

**Gravedad: alta** para el cliente que decimos buscar (grupos con varias entidades); sin esto el producto no cuadra con su contabilidad.

---

## 5. La gente y el organigrama se capturan a mano; SCIM solo trae roles; los cambios de área dejan accesos

**Qué asumimos.** Las personas llegan por invitación con departamento, profesión y «es líder» escritos por quien invita (`auth/invitations.go:28-33`) o por SCIM. Pero SCIM solo mapea usuario y activo/inactivo: sus «Grupos» son únicamente los tres roles (`scim/service.go:367-374`) y la ficha de usuario solo toma `externalId`, `userName`, `displayName` y `active` (`scim/http.go:168,180,215`); no hay departamento, jefe, centro de costos ni puesto. El organigrama (departamentos, jefes, ubicación de cada persona) se mantiene a mano en la app (`orgchart/service.go:585-630`). Y cuando alguien cambia de área, `PutPlacement` solo cambia su ficha (`service.go:627`); la membresía de oficina (`offices` tabla de miembros) es otro dato que nadie toca.

**Cómo funciona en realidad.** La fuente de verdad de quién es quién y a quién reporta es el sistema de RR. HH. (Workday, SAP SuccessFactors, etc.), que alimenta al directorio (Entra, Okta) y de ahí a las aplicaciones. Ingresos, **cambios de área** y bajas llegan solos. El estándar SCIM ya prevé los campos: la extensión Enterprise lleva `department`, `division`, `organization`, `costCenter`, `employeeNumber` y `manager`. Un hallazgo clásico de auditoría (SOX, ISO 27001) es el acceso que sigue después de un cambio de área; por eso existen las **recertificaciones periódicas de acceso**.

**Evidencia.**
- RFC 7643 (SCIM), esquema de usuario Enterprise con department, costCenter, manager: https://www.rfc-editor.org/rfc/rfc7643
- Resumen práctico de los atributos: https://workos.com/guide/scim-attributes.md
- Workday como fuente del organigrama: https://doc.workday.com/admin-guide/en-us/manage-workday/organizations/hyy1482338118782.html

**Por qué es incorrecto.** Pedirle a una empresa de mil o diez mil personas que reconstruya su organigrama y mantenga membresías a mano es no verlo: se desactualiza el primer mes, y los agentes (con memoria personal y archivos) siguen con permisos del puesto anterior. La baja sí está cubierta (desactivar quita la membresía y los agentes del que se va pasan a su oficina), el **cambio de área no**.

**Cómo cambiarla.** (a) Leer por SCIM la extensión Enterprise (department, manager, costCenter) y mapearla a oficinas y jefes; las oficinas se crean/actualizan desde el directorio (con confirmación del administrador la primera vez). (b) Un «evento de cambio de área»: al moverse, quitar las membresías y accesos de la oficina anterior, preguntar al líder qué pasa con la memoria y los agentes personales, avisar al nuevo líder. (c) Recertificación trimestral: cada líder confirma quién sigue en su oficina. Empleado: no hace nada. Líder: recibe «Fulana entra/sale» y su lista trimestral. Dirección/TI: conecta una vez el directorio. Archivos: `scim/`, `orgchart/service.go`, `offices/service.go`, `auth/invitations.go`. Tamaño **L**. Nota: v1 prohíbe integraciones de un proveedor concreto, pero SCIM es un estándar genérico y ya está.

**Gravedad: alta.** Es lo que decide si TI aprueba la herramienta y si la empresa puede pasar una auditoría de accesos.

---

## 6. Cada persona en un solo departamento; no hay matriz ni equipos de proyecto; el líder no «ve su rama» de verdad

**Qué asumimos.** `Placement` es una persona en **un** departamento con **un** jefe (`orgchart/types.go:75-80`); un puesto pertenece a **una** oficina y reporta a un puesto de la misma (`positions/types.go:1-5`); un agente tiene un solo `DepartmentID` (`types.go:61-66`). CLAUDE.md promete que «un líder ve y gestiona su rama», pero `IsLead` es plano: compara contra la lista de líderes de esa oficina (`offices/model.go:169`) y la vista de líder solo lista oficinas que la persona lidera directamente (`api/home.go:49-56`); `Descendants` existe solo para reglas de delegación (`orgchart/delegation.go:85`).

**Cómo funciona en realidad.** Los organigramas reales tienen una línea principal (quién evalúa y paga) y líneas punteadas: matrices por producto, región o proyecto. Workday lo modela con «organizaciones de matriz»: una persona está en una sola organización de supervisión pero en varias de matriz; el gerente de supervisión conserva la autoridad final. En Salesforce la jerarquía de roles da por defecto a un gerente el acceso a los datos de sus subordinados, pero Salesforce misma recomienda que la jerarquía **no copie el organigrama** y permite apagar la herencia (en objetos personalizados) cuando hay datos sensibles.

**Evidencia.**
- Workday, organizaciones de matriz: https://doc.workday.com/admin-guide/en-us/manage-workday/organizations/steps_set_up_matrix_organizations_business_process.html
- Salesforce, jerarquía de roles: https://trailhead.salesforce.com/content/learn/modules/data_security/data_security_roles

**Por qué es incorrecto.** (a) Un especialista de datos que trabaja para Ventas y para Finanzas no cabe. La membresía de varias oficinas existe en la app, pero la ficha, el puesto y el agente son de una. (b) «Líder de rama» automático es lo correcto como valor por defecto (así funciona Salesforce), pero sin una forma de excluir un sub-área sensible (investigaciones dentro de RR. HH., por ejemplo) sería incorrecto el día que exista. Hoy ni siquiera existe: el líder del departamento padre no ve a los hijos, lo contrario de lo que dice CLAUDE.md.

**Cómo cambiarla.** Principal único (donde evalúa y carga costos) + pertenencias adicionales (equipos o proyectos) con fecha de fin. Líder de rama: hereda la vista y la gestión de sus sub-departamentos, con la opción «sellar» para áreas sensibles (el más estricto gana, como ya dice la regla del árbol). Empleado: elige con qué agente de qué equipo habla, ya lo hace. Líder: ve su rama y los equipos de proyecto que lidera. Archivos: `offices/model.go`, `api/home.go`, `orgchart`, `positions`. Tamaño **M**.

**Gravedad: media.** El árbol de ramas aún se está diseñando; mejor corregir la premisa ahora.

---

## 7. Todo departamento «sellado y privado por defecto»; los servicios compartidos no caben

**Qué asumimos.** El spec (`docs/superpowers/specs/2026-11-09-empresa-departamentos-design.md` §4.1 y §6.1) dice: «en la cara empresa el aislamiento es lo que se vende» y cada departamento nace privado. Resultado ya reconocido en `docs/superpowers/specs/2026-12-07-uso-corporativo-de-la-ia.md` (hallazgo 2): las plantillas de flujo típicas (propuesta, ingreso de empleado, selección de proveedor) usan agentes de varios departamentos y solo corren desde General.

**Cómo funciona en realidad.** Lo que se sella en un corporativo son tipos de información concretos (investigaciones de RR. HH., fusiones y adquisiciones, resultados financieros antes de publicarse, auditoría interna, datos médicos), no cada departamento. La mayoría del trabajo cruza áreas, y las áreas que más usan IA (finanzas, RR. HH., TI) suelen ser **centros de servicios compartidos** que atienden a todo el grupo; la encuesta de Deloitte sitúa finanzas, RR. HH. y TI como las tres funciones principales en esos centros. Se trabajan con **solicitudes y colas** (el modelo de ServiceNow), no con muros.

**Evidencia.**
- Deloitte, encuesta global de servicios compartidos (finanzas, RR. HH. y TI como las tres funciones principales): https://www2.deloitte.com/content/dam/deloitte/ie/documents/consulting/global-shared-services-2021-150621.pdf (leído como resumen de búsqueda).
- ServiceNow, dominios con padre que supervisa a los hijos: https://www.servicenow.com/docs/r/platform-security/c_DomainSeparation.html

**Por qué es incorrecto.** Sellar todo por defecto vuelve inútil el caso de uso central («pregúntale a RR. HH.», «pídele a Legal un NDA»), que es el que más adopta la IA según nuestro propio análisis. Lo que el cliente necesita es poder decir «esta información es confidencial» y el resto de las áreas conectadas.

**Cómo cambiarla.** Invertir el valor por defecto: departamentos **abiertos a consulta** (lo publicado como «oficial» lo ve toda la empresa) y marca de **confidencial** por carpeta o por tipo (RR. HH.: investigaciones; Finanzas: previo a publicación). Un «servicio» de un departamento: cola de solicitudes de otros departamentos que su agente atiende con sus permisos. Empleado: pregunta a cualquier servicio publicado. Líder: decide qué publica y qué es confidencial. Archivos: `offices/types.go`, `agentcatalog/`, drive, flujos. Tamaño **M**. Decisión del dueño — requiere su visto bueno (cambia el valor por defecto que hoy se vende).

**Gravedad: media.**

---

## 8. Todos son «miembros»: no hay externos, contratistas ni fecha de fin

**Qué asumimos.** La pertenencia es `{org, usuario, rol, creado}` (`auth/store.go:30-35`) sin tipo de trabajador, patrocinador ni fecha de fin; la invitación caduca en 24 h pero la persona invitada, no (`auth/invitations.go`). Los roles son dueño, administrador, miembro y lector. Solo en reuniones aparece «externo» como un correo suelto (`es.json:4294`).

**Cómo funciona en realidad.** Los corporativos tienen trabajadores contingentes (contratistas, consultores, outsourcing) y externos con acceso (auditores, proveedores). Workday los trata como tipo de trabajador distinto con fecha de fin y gerente patrocinador. Los accesos de externos son los que más se revisan en una auditoría y los que más se olvidan: la persona se va y la cuenta sigue.

**Evidencia.** Workday: «worker» incluye empleados y contingentes, todos con organización de supervisión. https://doc.workday.com/workday-education/en-us/course-manuals/hcm-core-for-administrators/organizations-and-hierarchies.html (no encontré la página específica de trabajadores contingentes; esta es la fuente general).

**Por qué es incorrecto.** Un contratista con rol «miembro» ve y usa lo que ve un empleado, y nada lo desactiva solo.

**Cómo cambiarla.** Tipo de persona (empleado, contratista, externo), patrocinador obligatorio y fecha de fin con aviso previo; los externos no reciben memoria de empresa ni agentes personales por defecto. Hereda del directorio si existe (ver 5). Archivos: `auth/`, `offices`, invitaciones. Tamaño **M**.

**Gravedad: media.**

---

## Lo que sí está bien entendido

- Que la oficina General sea virtual y de toda la empresa, y que un agente nunca quede sin responsable al irse su dueño (`offices/model.go`, regla «departed»).
- Que desactivar por SCIM quite la membresía y cierre las sesiones, y que no se pueda dar el rol de dueño por SCIM (`scim/service.go:274-310`).
- «El más estricto gana» al bajar por el árbol; coincide con cómo Workday y Entra tratan delegaciones acotadas.
- Que la vista solo presente y el servidor decida lo que cada persona puede hacer.

## Preguntas para el dueño

1. ¿Separamos «Dirección» (negocio), «Administrador de plataforma» (TI) y «Cumplimiento» (Legal/Auditoría)? Hoy los tres son «dueño o administrador». Es la corrección más grande y cambia CLAUDE.md.
2. ¿Cambiamos lo que ve el líder de los chats personales de sus empleados (por defecto, resultados sí, texto no)?
3. ¿Departamentos abiertos por defecto con marca de confidencial, en lugar de privados por defecto?
4. ¿Un grupo con varias empresas se atiende con un solo espacio con entidades/países como atributos, o con un espacio por empresa bajo una administración común?
5. ¿La fuente del organigrama pasa a ser el directorio de la empresa (SCIM con departamento y jefe) y la edición manual queda como excepción?
