# Auditoría de negocio: aprobaciones, autoridad y control interno

Fecha: 2026-12-07. Área: niveles de autonomía, confianza, reglas de aprobación, doble aprobación, «Te necesitan», quién aprueba, «Aprobar y no volver a preguntar», techo por puesto, delegación al líder.

Método: leí el código y los textos de la app y los contrasté con cómo un corporativo grande (más de 1.000 personas) gobierna quién puede aprobar qué. Solo cuento como error lo que la app asume de verdad (con archivo y línea) y lo que pude respaldar con fuentes. Las fuentes de proveedores (blogs de software de aprobaciones) son comerciales: las marco así.

Resumen: la app tiene un motor de aprobaciones serio (doble aprobación, sustitutos por ausencia, el agente nunca aprueba, auditoría), pero **modela la autoridad como los roles de la plataforma (dueño/admin/miembro) y no como la matriz de autorizaciones que Finanzas y el consejo fijan en una empresa real**. De ahí cuelgan casi todos los errores.

---

## 1. La «autoridad para aprobar» se modela con roles de la plataforma, no con una matriz de delegación de autoridad — Gravedad: ALTA · Tamaño: L

**Qué asumimos**
- Para exigir «un aprobador de más nivel según el monto», la regla solo admite `admin` u `owner`; el código rechaza cualquier otro (`backend/internal/policy/governance.go:134-136`, «amount tier role must be admin or owner»; `docs/architecture/06-permisos-autonomia.md` §8.4).
- Quien decide aprobaciones por rol es el `admin` (`backend/internal/auth/rbac.go:123-125`). Ese mismo rol invita gente, gestiona conexiones, da acceso a archivos y activa el interruptor de emergencia (`rbac.go:123-129`). La capacitación de Dirección lo confirma: el administrador «puede decidir aprobaciones, contratar agentes, gestionar conexiones, leer la auditoría y detener a los agentes» (`frontend/src/content/capacitacion/direccion.json:375`).
- Hay un solo umbral de monto para toda la empresa, por defecto 10.000 «USD» (`backend/internal/policy/config.go:5-6`), y el monto es un número sin moneda (`policy/governance.go:48-53`).
- Qué ve una persona: Dirección configura «Reglas de aprobación» (solo el dueño: `PermPolicyManage`, `rbac.go:41-44`) con tramos «sobre X, que apruebe un administrador».

**Cómo funciona en realidad**
En un corporativo, quién puede comprometer a la empresa y hasta cuánto lo fija una **matriz de delegación de autoridad (DoA)**: documento formal de qué cargos toman qué decisiones, con qué montos y bajo qué condiciones. La aprueba el consejo o la dirección y la mantienen Finanzas/Legal, no TI. Los montos dependen del cargo (gerente, director, VP, CFO, comité), del tipo de compromiso (compra, contrato, pago, contratación) y de la unidad de negocio. En SAP el aprobador se determina por valor y se busca en el dato maestro del centro de costo, no en un rol de administración del sistema. Y la empresa opera en varias monedas (10.000 pesos mexicanos no son 10.000 dólares). La separación de funciones exige además que quien administra el sistema (TI) no sea quien aprueba negocio.

**Evidencia**
- Qué es una DoA, cargos, montos y quién la fija (consejo/CEO/CFO): [Umbrex](https://umbrex.com/resources/frameworks/organization-frameworks/delegation-of-authority-doa-framework/) y [Sentra](https://www.sentra.app/articles/delegation-of-authority) (consultora y proveedor; ejemplos ilustrativos, no norma); [Crowe](https://www.crowe.com/ae/news/delegation-of-authority): debe cubrir también decisiones no financieras.
- SAP: el aprobador sale del centro de costo y los tramos dependen del valor: [SAP Help, Release Procedure](https://help.sap.com/saphelp_46C/helpdata/EN/75/ee14a355c811d189900000e8322d00/content.htm) y [SAP Learning](https://learning.sap.com/courses/purchasing-in-sap-s-4hana/releasing-purchase-requisitions).
- Separar TI de las áreas de negocio como segregación básica: [ISACA Journal 2012](https://www.isaca.org/resources/isaca-journal/past-issues/2012/what-every-it-auditor-should-know-about-proper-segregation-of-incompatible-it-activities) y [ISACA Journal 2022](https://www.isaca.org/resources/isaca-journal/issues/2022/volume-5/a-step-by-step-sod-implementation-guide).

**Por qué nuestra lógica es incorrecta**
Un CFO, un director de Compras o un gerente con firma no deberían ser «administradores de la plataforma» solo para aprobar, y un administrador de TI no debería aprobar un pago solo por serlo. Como la regla solo entiende «admin/owner», la empresa elige entre (a) dar rol de administrador (con interruptor de emergencia, conexiones y miembros) a los firmantes, o (b) dejar que TI apruebe lo que no le corresponde. Ninguna pasa una auditoría. Un umbral único en una moneda tampoco refleja una matriz por cargo y tipo de compromiso. Y cada aprobación guarda el rol del aprobador (`ApprovalDecision.Role`) pero no **con qué autoridad** decidió (qué límite vigente ese día), que es lo que un auditor pide ver. La responsabilidad legal final es de la empresa (ver punto 8); la matriz es lo que demuestra que quien aprobó podía hacerlo.

**Cómo cambiarla**
- Separar «administrar la plataforma» de «firmar»: una **Autoridad de aprobación** por persona o cargo del organigrama, con límites `{tipo de acción, moneda, monto máximo, rama del árbol}` y vigencia. La define Dirección con un rol de «Finanzas/Control», no solo el dueño.
- Tramos por autoridad, no por rol de plataforma; monto con moneda.
- Cada aprobación guarda la autoridad usada.
- Empleado: sin cambio. Líder: ve «hasta cuánto puedo aprobar»; lo que lo supera sube. Dirección: carga la matriz (importar tabla). Se queda: motor de dos capas y doble aprobación.
- Archivos: `backend/internal/policy/governance.go`, `policy/config.go`, `policy/engine.go`, `application/approvals.go` (`DecidesApproval`), `auth/rbac.go`, `offices/approvers.go`, Ajustes → Aprobaciones, `es.json`.

---

## 2. El aprobador es «el responsable de la oficina del agente»; no sigue al presupuesto ni sube por el árbol — Gravedad: ALTA · Tamaño: M

**Qué asumimos**
- Las aprobaciones de un agente van a los responsables de su oficina; si no hay, a los administradores (`backend/internal/offices/approvers.go:7-11`; solo se recorre `o.Leads` de esa oficina, línea 189; capacitación `direccion.json:691`).
- Una oficina sin líder **no sube al líder del departamento superior**: cae en los administradores de la plataforma, aunque CLAUDE.md dice que el líder ve y gestiona su rama.
- Qué ve una persona: «Te necesitan» solo muestra lo que puede decidir ahora (`docs/architecture/needs-you.md`).

**Cómo funciona en realidad**
El aprobador de un gasto es el **dueño del centro de costo / presupuesto** al que se carga, más el dueño del proceso cuando aplica (compras, legal, seguridad), y se **escala por la cadena jerárquica** si falta o no responde. El jefe de quien pide y el dueño del presupuesto cumplen funciones distintas. (El código ya resuelve la oficina «desde la que se pidió», `approvers.go:36-45`: buen paso. Falta el presupuesto y la cadena.)

**Evidencia**
- SAP: pasos sucesivos (jefe de proyecto, jefe de departamento, responsable del centro de costo, controller) y aprobador tomado del centro de costo: [SAP Help, Release con Workflow](https://help.sap.com/saphelp_46c/helpdata/EN/fd/45c2769d6411d189b60000e829fbbd/content.htm); [hilo de la comunidad SAP](https://archive.sap.com/discussions/thread/3816791).
- Aprobación por etapas con aprobadores distintos por paso: [Microsoft Learn, aprobaciones avanzadas](https://learn.microsoft.com/en-us/microsoft-copilot-studio/flows-advanced-approvals). UiPath enruta a usuario o grupo y, si no hay destinatario válido, deja la tarea sin asignar en vez de enviarla a la persona equivocada: [UiPath, escalaciones](https://docs.uipath.com/agents/automation-cloud/latest/user-guide/agent-escalations).

**Por qué nuestra lógica es insuficiente**
Un sub-departamento (Finanzas › Cuentas por pagar › Proveedores nacionales) sin líder propio dejaría sus aprobaciones en TI, no en «Cuentas por pagar». Y el líder de una oficina aprueba el gasto de sus agentes, pero el gasto es del presupuesto de quien pidió, que puede estar en otro departamento. Sin presupuesto en la ecuación, la aprobación es la opinión de un líder, no un control financiero.

**Cómo cambiarla**
- Orden del aprobador: (1) dueño del presupuesto del departamento que carga el gasto; (2) responsables de la oficina; (3) responsable del departamento superior, subiendo por el árbol; (4) administradores solo como último recurso, avisando a Dirección. Si hay rol requerido (punto 1), se salta a quien lo alcance.
- Cada departamento declara su dueño de presupuesto (puede ser el líder).
- Empleado: sin cambio. Líder: recibe también lo de sub-departamentos sin líder. Dirección: ve a dónde cae lo que no tiene dueño.
- Archivos: `backend/internal/offices/approvers.go` (`resolve`), `offices/model.go`, `api/needs_you.go`, capacitación.

---

## 3. «El que pide no aprueba» está apagado por defecto, justificado por «equipos de una persona» — Gravedad: ALTA · Tamaño: S

**Qué asumimos**
- `forbid_self_approval` viene **apagado** «por compatibilidad con equipos de una persona» (`docs/architecture/06-permisos-autonomia.md:241`); `NoSelfApproval` solo se activa con esa regla o con doble aprobación (`application/policyflow.go:353`, `application/approvals.go:427`).
- Efecto: un líder que encarga algo a un agente de su departamento puede aprobar su propia solicitud (con monto o envío externo), salvo que alguien haya activado la regla.

**Cómo funciona en realidad**
Quien inicia una operación no la aprueba: es la regla más básica del control interno (separación de funciones, «maker-checker»). En un corporativo es política obligatoria y los auditores la prueban, sobre todo en pagos, compras y accesos. CLAUDE.md ya descartó al público de «una persona sola».

**Evidencia**
- Separar a quien solicita, aprueba y ejecuta: [ISACA Journal 2022](https://www.isaca.org/resources/isaca-journal/issues/2022/volume-5/a-step-by-step-sod-implementation-guide); [Zluri](https://www.zluri.com/eye-on-identity/segregation-of-duties-it-access-provisioning) (blog comercial). SOX se apoya en evidencia de que la revisión ocurrió y de que el dueño aprobó: [NHIMG/SafePaaS](https://nhimg.org/articles/sox-segregation-of-duties-is-becoming-an-identity-control-problem/) (comercial).

**Por qué nuestra lógica es incorrecta**
El valor por defecto protege un caso que el producto ya no atiende y deja sin protección al que sí atiende. Un corporativo que olvide activarlo tendría un hallazgo de auditoría desde el primer día.

**Cómo cambiarla**
- Por defecto **encendido** para toda aprobación con efecto externo, monto o riesgo medio/alto; relajable solo para riesgo bajo interno, por regla de Dirección.
- Si el único aprobador posible es quien pide, sube al siguiente (punto 2) en vez de quedarse bloqueada.
- Archivos: `policy/governance.go`, `application/policyflow.go`, `docs/architecture/06-permisos-autonomia.md`, textos.

---

## 4. Quien está controlado puede aflojar su propio control, y para siempre — Gravedad: ALTA · Tamaño: M — decisión del dueño (2026-11-03): requiere su visto bueno

**Qué asumimos**
- El responsable del equipo del agente (el líder) cambia el nivel y pone excepciones «Nunca preguntar» por categoría (mensajes, publicar, gastos con monto); solo el «piso» (pagos, contratos, borrado) lo quita el dueño (`06-permisos-autonomia.md:356`).
- «Aprobar y no volver a preguntar» crea con un clic esa excepción para el agente (`06-permisos-autonomia.md:364`). Los alcances de proyecto/lote duran 30 días (`application/permissions.go:641`), pero la excepción a nivel de agente **no tiene vencimiento ni revisión**.
- Diseño aprobado por el dueño: «dejar de aprobar lo rutinario» (`docs/superpowers/specs/2026-11-03-permisos-de-aprobacion-design.md`).

**Cómo funciona en realidad**
El diseño de un control lo fija quien no es el controlado (Finanzas, Riesgo, Cumplimiento: la «segunda línea»); el responsable del proceso lo opera. Reducir un control es un cambio con aprobación y evidencia, y las excepciones a una política tienen **dueño, motivo, vencimiento y revisión periódica**. Delegar autoridad es un acto explícito del titular, acotado y documentado, no un efecto lateral de aprobar una vez.

**Evidencia**
- Delegaciones formales con alcance, umbrales y exclusiones: [Scottish Public Finance Manual](https://www.gov.scot/Topics/Government/Finance/spfm/delegauth) (sector público; la práctica es la misma).
- Los controles se prueban con evidencia de que el dueño aprobó y de que las excepciones se resolvieron: [NHIMG/SafePaaS](https://nhimg.org/articles/sox-itgc-governance-is-the-real-audit-battleground/) (comercial); ITGC de accesos y cambios: [Wolters Kluwer](https://www.wolterskluwer.com/en/expert-insights/itgc-sox-the-foundations).

**Por qué nuestra lógica es incorrecta**
Un líder con plazos tiene el incentivo de apagar la pregunta que le estorba, y lo hace con un clic: una decisión sobre un caso se convierte en autorización permanente para una clase de acciones (p. ej. enviar correos externos), a nombre de quien dio el clic. Una excepción sin vencimiento ni revisor es lo que un auditor marca como «excepción de política sin dueño ni fecha».

**Cómo cambiarla**
- Todo cambio que **reduce** supervisión (nivel más alto, «Nunca preguntar», «no volver a preguntar») en categorías con efecto externo o monto lo **propone** el líder y lo **acepta una segunda persona** (Dirección o el rol de Control). En internas o riesgo bajo puede seguir inmediato.
- Toda excepción lleva motivo y dueño y **vence a los 90 días** por defecto; Dirección ve «excepciones por vencer» y las recertifica o caen.
- Se queda: el piso, los alcances de 30 días, el registro en auditoría.
- Archivos: `application/permissions.go`, `policy/permissions.go`, `api/permissions.go`, `needsyou` (fuente nueva), `approvals/RememberApproval.tsx`, `settings/ApprovalSettings.tsx`.

---

## 5. Las aprobaciones solo se deciden dentro de nuestra app; no pueden ser un paso del flujo que la empresa ya tiene — Gravedad: ALTA · Tamaño: M

**Qué asumimos**
- Toda aprobación se resuelve en «Te necesitan» o la bandeja (`docs/architecture/needs-you.md`, `approvals-inbox.md`). Los tokens de API no pueden aprobar (`backend/internal/governance/tokens.go:30-31`) y el webhook público solo avisa que hay una aprobación pendiente (`backend/internal/webhooks/types.go:16,23`, `approval.requested`); no hay entrada para que otro sistema devuelva la decisión.
- Pagos y contratos se justifican con la aprobación de la app (`06-permisos-autonomia.md` §9.2).

**Cómo funciona en realidad**
En un corporativo las aprobaciones de compras, pagos, altas de proveedor y accesos viven en el ERP, el sistema de compras o la herramienta de flujos (SAP, Coupa, Oracle, ServiceNow, Workday), porque ahí están la matriz de autoridad, las delegaciones y la evidencia que revisa la auditoría. Una aprobación en una app aparte no sustituye el control: es un segundo control paralelo (doble trabajo) o una vía lateral que el auditor no reconoce. Los proveedores que venden agentes a corporativos hacen que la aprobación sea **un paso dentro del flujo del cliente**.

**Evidencia**
- Copilot Studio: la aprobación es una acción que pausa el flujo hasta que responden los asignados: [Microsoft Learn](https://learn.microsoft.com/en-us/microsoft-copilot-studio/flows-advanced-approvals).
- ServiceNow: aprobaciones inteligentes y puertas de acción dentro de su motor de flujos, con registro de si decidió IA o humano: [Intelligent Approvals](https://www.servicenow.com/docs/r/zurich/build-workflows/explore-intelligent-approvals.html), [Use an AI agent action](https://www.servicenow.com/docs/r/zurich/build-workflows/workflow-studio/use-an-ai-agent-action.html).
- UiPath: tareas humanas asignadas a usuarios o grupos del directorio del cliente: [agent escalations](https://docs.uipath.com/agents/automation-cloud/latest/user-guide/agent-escalations).
- Salesforce describe el visto bueno humano en decisiones de alto riesgo como parte de sus guardarraíles: [Salesforce](https://www.salesforce.com/welcome-to-the-agentic-enterprise/ai-guardrails/). No encontré documentación oficial del mecanismo exacto; no lo afirmo.

**Por qué nuestra lógica es insuficiente**
La meta es que «todos sus agentes pasen por nosotros». Eso solo funciona si nuestra aprobación convive con la de ellos. Hoy solo hay un camino: que la persona entre a nuestra app. Un jefe de compras no aprobará en dos sitios.

**Cómo cambiarla** (sin integrar un proveedor concreto: regla v1)
- Dos formas genéricas: (a) **aprobación externa**: la acción queda «pendiente de aprobación externa» y un sistema de la empresa, con una llamada firmada, devuelve aprobar/rechazar y quién (queda en nuestra auditoría con esa identidad externa); (b) **referencia**: nuestra aprobación puede exigir un número de documento aprobado en otro sistema antes de ejecutar.
- Empleado: sin cambio. Líder: ve «en espera de aprobación en el sistema de la empresa». Dirección: configura por categoría «se aprueba aquí» o «allá».
- Archivos: `application/approvals.go` (estado nuevo), `webhooks/`, `api/` (decisión externa), `governance/tokens.go` (alcance acotado), `needs_you.go`.

---

## 6. Se toma la tasa de aprobación como prueba de que el agente es fiable, y la bandeja se optimiza para aprobar rápido — Gravedad: MEDIA · Tamaño: M

**Qué asumimos**
- La escalera de confianza propone subir de nivel con ≥20 decisiones y ≥95 % aprobadas, sin rechazos de alto riesgo, tras 14 días y 10 decisiones de prueba (`backend/internal/trust/assess.go:76-77`; `docs/architecture/trust-ladder.md`). También hay criterios de calidad y una prueba de empleado (`assess.go:80-81`), pero la tasa de «sí» sigue siendo el criterio central.
- La bandeja rápida facilita aprobar con una tecla, deslizando o con «aprobar las N» (`docs/architecture/approvals-inbox.md`) y sugiere subir el umbral cuando se aprobó el 95 % en 30 días.
- Ascender lo acepta un solo `admin`/`owner` (`trust/service.go:416-428`).

**Cómo funciona en realidad**
Una tasa de aprobación alta mide lo que hacen los **revisores**, no la calidad del agente: si la gente aprueba sin leer (fatiga de aprobación), el agente «sube de nivel» y se revisa menos justo cuando el control ya estaba debilitado. Reguladores y literatura lo tratan como riesgo central del «humano en el circuito» (sesgo de automatización). Y subir la autoridad de un agente es un cambio con aprobación del dueño del proceso y de riesgo, no decisión de un administrador solo.

**Evidencia**
- Más volumen de aprobaciones, menos lectura; escalar más no es más seguro: [arXiv 2606.08919](https://arxiv.org/pdf/2606.08919) (preprint, sin revisión de pares); [TechTarget](https://www.techtarget.com/it-strategy/news/366649960/The-human-in-the-loop-is-falling-asleep) (prensa especializada).
- Ley de IA de la UE: el art. 14 pide que quien supervisa sea consciente del exceso de confianza en la salida; el art. 26 obliga al usuario a asignar supervisión a personas con competencia y autoridad: [art. 14](https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-14), [art. 26](https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-26), [análisis académico](https://www.cambridge.org/core/journals/european-journal-of-risk-regulation/article/automation-bias-in-the-ai-act-on-the-legal-implications-of-attempting-to-debias-human-oversight-of-ai/C97C85015056C09326944DE55CBC4D2C). La aplicación a sistemas de alto riesgo fue aplazada (diciembre de 2027 según la página oficial); verificar en el Diario Oficial.

**Por qué nuestra lógica es incorrecta o insuficiente**
Bajar de nivel por incidente es automático y reversible: eso está bien. El error es el ascenso: «mucha gente dijo sí» no demuestra que el agente acierte, y la experiencia diseñada (tecla, gesto, lote) premia la velocidad, no la lectura.

**Cómo cambiarla**
- El criterio principal del ascenso pasa a ser **resultado**: muestreo de acciones aprobadas revisadas a posteriori por otra persona (no la que aprobó) y cero incidentes. La tasa de «sí» queda como dato informativo.
- Ascender en categorías con efecto externo exige dos personas (líder y Dirección/Control).
- Mostrar a Dirección la proporción de aprobaciones resueltas en pocos segundos (alerta de «aprobar sin leer»).
- Archivos: `trust/assess.go`, `trust/service.go`, `approvals/ApprovalsInbox.tsx`, `quality/`.

---

## 7. Una aprobación sin respuesta caduca como rechazo y no escala; el plazo es incoherente — Gravedad: MEDIA · Tamaño: S

**Qué asumimos**
- El plazo por defecto de una aprobación interactiva es 30 minutos y al vencer se rechaza (`backend/internal/application/queries.go:82`, `approvals.go:206`, `ApprovalExpiredNote`). En el despliegue es 12 h (`deploy/vps/docker-compose.yml:110`) y la capacitación dice 30 minutos (`direccion.json:699`). Las de proyectos nunca caducan: solo recuerdan cada hora (`approvals.go`, `WaitReminding`).
- Los recordatorios van a los mismos aprobadores; no hay «si en X horas no responde, pasa al siguiente». Existen sustitutos registrados por ausencia (`offices/approvers.go:25-29`): acierto, pero depende de que alguien los registre antes.

**Cómo funciona en realidad**
Las aprobaciones tardan horas o días; los sistemas tienen **SLA y escalamiento**: vencido el plazo, la solicitud sube al jefe del aprobador o a su delegado, y solo se cierra por política tras mucho más tiempo y con aviso. Rechazar en silencio por no contestar es peor que esperar.

**Evidencia**
- Enrutamiento a grupos y tarea sin asignar antes que a la persona equivocada: [UiPath](https://docs.uipath.com/agents/automation-cloud/latest/user-guide/agent-escalations); patrón de puertas de aprobación: [BMC](https://www.bmc.com/it-solutions/agentic-orchestration/human-approval-gates-design.html) (proveedor).

**Por qué nuestra lógica es insuficiente**
El empleado que pide algo a las 16:00 y cuyo líder está en reunión recibe un «rechazado por tiempo» a las 16:30 sin que nadie haya decidido. La capacitación promete un comportamiento y el despliegue hace otro.

**Cómo cambiarla**
- Un plazo por categoría, la misma cifra en producto y capacitación. Al vencer el primer plazo, **escala** al siguiente de la cadena (punto 2) y avisa a quien pidió; el rechazo automático solo tras un plazo largo configurable por Dirección (no cuenta contra el agente, ya es así).
- Archivos: `application/approvals.go`, `application/queries.go`, `deploy/vps/docker-compose.yml`, `direccion.json`, `needsyou` (urgencia).

---

## 8. La unidad de riesgo que se presenta es «el nivel del agente», no la acción ni el proceso — Gravedad: MEDIA · Tamaño: M

**Qué asumimos**
- Cada agente trabaja con un nivel («Me pregunta todo», «Solo lo importante», «Trabaja solo») y las excepciones cuelgan debajo (`06-permisos-autonomia.md` §11; `direccion.json:724`: «Cada agente trabaja con un nivel de permiso que decide cuánto te pregunta»). «Trabaja solo» sin excepciones conserva solo el piso.

**Cómo funciona en realidad**
Las empresas gestionan el riesgo **por proceso y tipo de transacción** (qué se hace, cuánto vale, con quién), clasificado por Riesgo/Finanzas, no por cuánta confianza se tiene en quien lo hace. Los productos para corporativos ponen las puertas en la **acción**.

**Evidencia**
- ServiceNow: puntos de control en el flujo y puertas por acción: [ServiceNow, agentic workflows](https://www.servicenow.com/community/now-assist-articles/in-product-experience-for-agentic-workflows/ta-p/3507831) (comunidad del proveedor).
- Salesforce: los guardarraíles definen qué acciones puede ejecutar el agente: [Salesforce](https://www.salesforce.com/welcome-to-the-agentic-enterprise/ai-guardrails/).
- Responsabilidad: la empresa responde por lo que hace o dice su agente; no sirvió alegar que el bot era otra entidad: [ABA, Moffatt v. Air Canada](https://www.americanbar.org/groups/business_law/resources/business-law-today/2024-february/bc-tribunal-confirms-companies-remain-liable-information-provided-ai-chatbot/) (tribunal pequeño, no precedente de apelación).

**Por qué nuestra lógica es insuficiente**
El motor ya decide por categoría y monto (bien), pero lo que el cliente ve y configura primero es un nivel por agente, que lleva a pensar «este agente es de confianza» en vez de «estos tipos de acción, en esta rama del organigrama, necesitan estas firmas». La responsabilidad no se traslada al agente ni al botón «aprobar»: es de la empresa, y lo que la defiende es poder mostrar que la persona que aprobó tenía autoridad (punto 1).

**Cómo cambiarla**
- La pantalla principal de permisos pasa a ser una **tabla por tipo de acción** (categoría × monto × destinatario) con quién aprueba cada fila, heredada por la rama del organigrama; el nivel por agente queda como atajo que rellena la tabla.
- Archivos: `agent/PermissionsSection.tsx`, `settings/ApprovalSettings.tsx`, `es.json`, capacitación.

---

## Lo que sí está bien entendido
- El agente nunca aprueba y no tiene vía HTTP para hacerlo (`approvals.go`, `isAgentPrincipal`; `06-permisos-autonomia.md` §8.5): es el principio que piden los reguladores.
- Doble aprobación con dos personas distintas, rechazo definitivo, solicitante fuera de la doble aprobación (§8.3) y sustitutos por ausencia con ambos nombres en la auditoría (`approvals.go`, `onBehalf`).
- Las reglas de empresa solo añaden supervisión; quitar el piso es solo del dueño; cada aprobación explica qué regla la pidió.
- Bajar de nivel por incidente es automático y reversible, y un agente no puede subirse el nivel a sí mismo.

## Preguntas para el dueño
1. ¿Quién fija en sus clientes los límites de aprobación: Finanzas o el dueño de la cuenta? Propongo un rol «Control/Finanzas» que edita la matriz, separado de «administrador» (puntos 1 y 2).
2. ¿Aceptas que «Aprobar y no volver a preguntar» y «Nunca preguntar» en acciones con efecto externo pasen a requerir una segunda persona y venzan a los 90 días? Cambia lo aprobado el 2026-11-03 (punto 4).
3. ¿Cambiamos el valor por defecto a «el que pide no aprueba», ya que el producto no atiende equipos de una persona? (punto 3).
4. ¿Permitimos que ciertas categorías (pagos, compras) se resuelvan en el sistema de la empresa mediante una llamada genérica firmada? (punto 5; respeta la regla v1 de no integrar un proveedor concreto).

---

## Implementado 2026-12-09: descuento, margen, funciones incompatibles y cierre de periodo
- **Descuento y margen en la matriz de autoridad** (`policy/pricing.go`, `policy/pricing_facts.go`): el servidor lee el % de descuento y el margen de los campos del pedido y del texto libre («10.000 con 35 % de descuento», «margen del 4 %»; formatos 10.000,50 y 10,000.50; «35%», «35 %», «0,35»), y de precio de lista/precio/costo. Si campo y texto discrepan usa el peor caso. Tramos por defecto: más de 10 % líder, 20 % responsable del presupuesto, 30 % dirección; margen mínimo 10 %, margen negativo a la dirección. Configurable en Ajustes > Reglas de aprobación. Si el precio o el descuento cambian tras aprobar, la huella de la aprobación ya no coincide y se pide de nuevo.
- **Funciones incompatibles entre solicitudes** (`policy/sod.go`, `application/sod.go`): libro por persona de lo que hizo (alta o cambio de proveedor, datos bancarios, asiento preparado); quien lo hizo no aprueba el pago del proveedor (por nombre, RFC/NIT o cuenta) ni revisa/firma el asiento o el cierre de ese periodo, en otra solicitud, otro día o con otro departamento; un sustituto arrastra el trabajo de la persona a quien sustituye. Modo por empresa: bloquear (por defecto), pedir segunda persona o apagar.
- **Cambio de datos bancarios** (`workflows/supplier_bank_change.json`): paso obligatorio de verificación por llamada al número del maestro, firmado por una persona distinta de quien pidió el cambio, y aprobación aparte.
- **Cierre de mes**: ajustes con preparador distinto del revisor (matriz anterior); la firma del contralor cierra el periodo; un periodo cerrado no admite asientos (acciones y pasos de ajuste se bloquean) hasta que la función de finanzas lo reabra con motivo por escrito (`POST /periods/{periodo}/reopen`, auditado).
- Limitaciones: la persona que aprueba una alta o un cambio no queda en el libro (solo quien lo pidió); la clasificación de acciones es por nombre de herramienta/acción y campos conocidos.
