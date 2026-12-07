# Auditoría de negocio — Cómo trabajan los agentes (la metáfora central)

Fecha: 2026-12-07. Alcance: la idea de «contratar» agentes con una especialidad, ponerlos en un puesto de un departamento, medirlos, subirles la autonomía y darlos de baja. Sin cambios de código.

Método: leí lo que la app asume (código, textos y academia) y lo comparé con cómo los corporativos despliegan agentes en 2025-2026. Casi toda la evidencia de proveedores es **marketing propio** y lo marco así. Donde no encontré evidencia independiente, lo digo.

Resumen en una frase: la app está bien pensada como **registro y control de agentes** (alta, permisos, baja, auditoría). Está mal pensada en dos cosas: vende el agente como **empleado con puesto**, cuando el corporativo compra **mejorar un proceso** de punta a punta; y mide **actividad**, cuando el corporativo exige **resultado del proceso**.

---

## 1. La unidad de trabajo es el «puesto» (una profesión); en un corporativo la unidad es el **proceso**

**Qué asumimos**
- Se contrata «un contador», «un abogado», «un reclutador» y se le da una especialidad genérica por profesión: 13 plantillas (`backend/internal/roles/templates/*.json`, p. ej. `accounting.json:19`) y la lista de profesiones (`backend/internal/roles/professions.go:30-42`). La portada lo vende así: «Cada empleado de IA tiene una especialidad…» (`frontend/src/lib/i18n/es.json:3183`) y «Una IA con una especialidad (contador, abogada…)» (`es.json:5580`).
- Las plantillas de flujo reparten pasos **por especialidad**, no por el proceso real de la empresa. Ejemplo: en «Auditoría de gastos» el paso «ajustes» lo hace el agente de RR. HH. (`backend/internal/catalog/data/workflows/expense_audit.json:18`); en «Selección de proveedor» los pasos son operaciones, contabilidad, legal y análisis (`supplier_selection.json:13-18`).
- El resultado de un agente es un archivo en el departamento. Las herramientas internas son simuladas (`backend/internal/tools/fake_common.go:12-35`, citado en `docs/superpowers/specs/2026-12-07-uso-corporativo-de-la-ia.md` §0.1) y no hay escritura en el sistema donde la empresa registra su trabajo.
- Qué ve la persona: «Contratar → elige la especialidad → nombre y tono» (`es.json:1917`).

**Cómo funciona en realidad**
Los corporativos que obtienen retorno rediseñan **un proceso** (compra-a-pago, pedido-a-cobro, resolución de tickets, alta de empleado) y ponen al agente como un paso, con un dueño del proceso, reglas de excepción y el sistema de registro (ERP, ITSM, HRIS) al que el agente lee y escribe. Los proveedores que venden a corporativos lo plantean así: UiPath Maestro modela el proceso de punta a punta y coordina robots, agentes y personas; ServiceNow vende agentes dentro de flujos y una «torre de control» para gobernarlos. Quien sí usa el lenguaje de empleado (Workday, Salesforce) lo hace en el **registro y gobierno** de agentes y en el marketing, no como forma de organizar el trabajo.

**Evidencia**
- McKinsey, *The state of AI in 2025* (https://www.mckinsey.com/capabilities/quantumblack/our-insights/the-state-of-ai): el rediseño de flujos de trabajo es de los factores con más peso en el impacto de negocio; los de alto desempeño lo hacen casi tres veces más; no más del 10 % escala agentes en una función concreta. La edición 2026 (https://www.mckinsey.com/en/our-insights/the-state-of-ai) dice que el impacto en utilidades casi no se movió (37 %).
- MIT NANDA, *The GenAI Divide* (jul. 2025; resumen en Fortune, https://fortune.com/2025/08/18/mit-report-95-percent-generative-ai-pilots-at-companies-failing-cfo/): más de la mitad del gasto va a ventas y marketing, pero el mayor retorno está en automatización de oficina trasera. La cifra «95 %» es **preliminar**: los propios autores avisan de muestras pequeñas y definiciones distintas de éxito.
- UiPath Maestro (https://docs.uipath.com/maestro/automation-cloud/latest/user-guide/overview): orquestación de procesos largos entre sistemas de registro con personas, robots y agentes.
- ServiceNow AI Control Tower (https://www.servicenow.com/uk/company/media/press-room/ai-control-tower-knowledge-25.html): gobierna agentes propios y de terceros dentro de flujos. Nota: ServiceNow también dice que se puede supervisar la «plantilla de IA» como la humana, así que el lenguaje de empleado existe en el mercado; lo que no hacen es organizar el trabajo por profesión.
- Gartner (https://www.gartner.com/en/newsroom/press-releases/2025-06-25-gartner-predicts-over-40-percent-of-agentic-ai-projects-will-be-canceled-by-end-of-2027): más del 40 % de los proyectos de agentes se cancelarán a fines de 2027 por costos, valor poco claro o controles de riesgo débiles. Es una **predicción**, no un dato medido.
- Compra-a-pago: los agentes que se despliegan reúnen factura, orden y recepción, detectan la causa de la excepción y la enrutan a su dueño (https://adoption.microsoft.com/en-gb/scenario-library/finance/invoice-exception-agent). Evidencia de proveedor, sin cifras independientes.

**Por qué nuestra lógica es incorrecta o insuficiente**
Un director de finanzas no compra «un contador de IA»; compra «que la conciliación y las excepciones de cuentas por pagar cierren en dos días, no en ocho». Con la metáfora del puesto nadie es dueño del resultado: el agente contador, el de RR. HH. y el de operaciones hacen cada uno su parte, y la parte que se rompe es la entrega entre ellos y el registro en el sistema de la empresa. Además, un flujo de punta a punta que nace de la profesión genérica no coincide con el proceso de ningún cliente (el de gastos de un banco no pasa por RR. HH.). El trabajo que termina en un archivo obliga a alguien a volver a teclearlo en el sistema oficial: ahí se pierde el ahorro.

**Cómo cambiarla**
- Nueva regla: todo agente se da de alta **para un proceso** (o varios) con un **dueño del proceso**, no solo para una profesión. El puesto sigue sirviendo para permisos y jerarquía; el proceso sirve para saber qué se espera y cómo se mide.
- Ficha de proceso (mínima): nombre, dueño, entrada (de dónde llega el trabajo), pasos (qué hace el agente y qué hace la persona), regla de excepción (qué se escala y a quién), dónde se registra el resultado (conexión propia: API, base de datos o MCP de la empresa, ya permitidas en v1), medida de éxito (ver error 2).
- Las plantillas de flujo actuales pasan a ser **ejemplos editables** de proceso; el cliente cambia los pasos y quién los hace.
- Empleado: pide el trabajo igual; el sistema le dice qué proceso lo atiende. Líder: es dueño de los procesos de su rama. Dirección: ve procesos, no solo agentes.
- Tamaño: **L**. Archivos probables: `backend/internal/catalog/data/workflows/*`, `backend/internal/roles/*`, un módulo nuevo de procesos, `frontend/src/lib/i18n/es.json`, vistas de departamento y de contratación.
- Decisión del dueño — requiere su visto bueno: el texto de la portada y «Contratar» nacen de la metáfora del empleado.

**Gravedad: alta.**

---

## 2. Medimos actividad y «horas ahorradas estimadas»; el corporativo exige resultado del proceso contra una línea base

**Qué asumimos**
- El panel principal cuenta pedidos, tareas activas, tareas hechas, aprobaciones, errores y agentes activos (`es.json:364-371`).
- El retorno es «tareas completadas × minutos supuestos por tarea» (30 min por defecto: `backend/internal/application/roi.go:28`) y se compara con el costo de IA (`es.json:4920`). La propia app avisa que es «una estimación con supuestos, no un ahorro medido» (`es.json:4945`).
- No encontré en el código tiempo de ciclo, tasa de trabajo sin intervención humana, tasa de excepciones, errores detectados después, ni un plazo de servicio (SLA) por proceso. La búsqueda de esos términos solo apareció en módulos de calidad y visión, no en los paneles.

**Cómo funciona en realidad**
Los procesos se miden con indicadores del propio proceso: tiempo de ciclo, porcentaje que pasa sin tocar, porcentaje de excepciones, retrabajo, cumplimiento de plazo (SLA), costo por transacción. Se comparan con una **línea base** medida antes de encender el agente. Sin línea base, ninguna dirección financiera acepta el ahorro. Los números de los proveedores (Salesforce dice 83 % de resolución y 9 500 casos de TI resueltos; Microsoft habla de 60 % menos de tiempo de cobranza) son **autorreportados** y sin definición pública de qué cuenta como «resuelto».

**Evidencia**
- Salesforce, cifras propias de Agentforce, sin auditoría ni definición de «resuelto» (https://www.salesforce.com/customer-stories/agentforce-for-hr-it/ y https://www.salesforce.com/ap/news/stories/agentforce-customer-zero/).
- McKinsey 2025 y 2026 (enlaces del error 1): solo 39 % y 37 % atribuyen algún efecto en utilidades; los avances individuales no se vuelven resultado de empresa.
- Gartner (enlace del error 1): valor poco claro es una de las tres causas de cancelación.
- Compra-a-pago: los costos por factura y días de retraso por excepción que circulan son de proveedores (Peakflo, Kognitos), sin referencia independiente; sirven para saber **qué se mide**, no para usar sus cifras.

**Por qué nuestra lógica es incorrecta o insuficiente**
Multiplicar tareas por minutos supuestos premia el volumen: más tareas hechas parece más valor, aunque las revise una persona dos veces o se corrijan después. Un agente muy activo puede empeorar el proceso (más borradores que revisar). La app ya es honesta al decir «estimación», pero la honestidad no vuelve utilizable el número ante un comité de inversión.

**Cómo cambiarla**
- La medida pasa a ser **por proceso** (error 1): al dar de alta el proceso se registra la línea base (tiempo de ciclo y volumen de las últimas semanas, en cifras que la empresa escribe o importa por archivo) y la meta.
- Indicadores que la plataforma sí puede calcular sola: tiempo de ciclo, porcentaje terminado sin intervención, porcentaje escalado a persona, porcentaje corregido por la persona después, cumplimiento de plazo. Indicadores de calidad: una **muestra** de trabajos revisados por una segunda persona (ver error 3).
- «Horas ahorradas × minutos supuestos» pasa a ser secundario y se rotula como estimación.
- Empleado: nada de métricas (se mantiene). Líder: ve los indicadores de sus procesos. Dirección: ve el consolidado por rama de departamentos.
- Tamaño: **M**. Archivos probables: `backend/internal/application/roi.go`, `backend/internal/away`, `backend/internal/quality`, paneles de `frontend/src` y `es.json`.

**Gravedad: alta.**

---

## 3. La escalera de confianza sube la autonomía con aprobaciones humanas (95 %) y con 3 a 10 casos escritos por el dueño del agente

**Qué asumimos**
- Un agente empieza en «Me pregunta todo» y sube un nivel si en los últimos 30 días tiene al menos 20 decisiones, **95 % aprobadas**, menos de 10 % de tareas fallidas, calidad 75 y, además, aprueba **80 %** de su «Prueba de empleado» (`backend/internal/trust/assess.go:71-82`). El periodo de prueba dura 14 días y 10 decisiones (`assess.go:73-74`).
- La Prueba de empleado son **3 a 10 casos** (`backend/internal/employeetest/types.go:27-28`) que escribe quien administra al agente: qué se pide, qué debe tener y qué no debe hacer. El texto del paquete todavía habla de «dueño de un negocio pequeño» (`types.go:1-3`).
- Un ascenso lo acepta una persona con rol (`es.json:4651`); eso está bien. Lo que falla es la **evidencia** que le damos para decidir.

**Cómo funciona en realidad**
- Quien aprueba cada trabajo se cansa y aprueba por costumbre. Cuantas más aprobaciones, menos se mira cada una. Con el 95 %, el agente «gana» más libertad justo porque la persona dejó de revisar. Se llama sesgo de automatización y fatiga de aprobación.
- La práctica de despliegue de agentes: primero evaluar con un conjunto de casos reales anteriores (cientos, con respuesta conocida), luego correr en **modo sombra** (el agente trabaja pero no actúa y se compara con lo que hizo la persona), luego liberar a un porcentaje pequeño y vigilar con muestreo. Un conjunto fijo de casos no detecta cambios con el tiempo ni de modelo.
- En un corporativo, quién puede hacer qué lo fija una **matriz de autoridad** por tipo de acción y monto (control típico de SOX/COSO), no un nivel único por agente, y la revisión de un control la hace alguien **independiente** de quien opera.

**Evidencia**
- Fatiga de aprobación y que la supervisión humana se vuelve menos fiable al crecer el número de agentes: nota de IEEE Spectrum sobre el documento de Hugging Face y Data & Society (https://spectrum.ieee.org/agentic-ai-humans-in-loop). Es una posición de investigadores, no una medición en empresas; el 34 % que eligió «sesgo de automatización» viene de una encuesta citada por American Banker (https://www.americanbanker.com/news/another-potential-ai-problem-bored-humans-miss-ai-mistakes).
- Capgemini sobre «humano en el circuito o humano que hace clic en aprobar» (https://www.capgemini.com/insights/expert-perspectives/human-in-the-loop-or-human-clicks-approve/): mismo problema.
- Reglamento europeo de IA, artículo 14: quien supervisa debe poder detectar el sesgo de automatización (texto del reglamento en https://artificialintelligenceact.eu/article/14/; no abrí esta página, lo cito de la búsqueda y por la regla general).
- Práctica de evaluación previa y modo sombra: guías de practicantes (https://arize.com/glossary/shadow-testing-llms-agents/ y https://arize.com/glossary/canary-evaluation-ai-systems/). Son blogs y glosarios de proveedores de herramientas; no hay un estándar con un tamaño de muestra obligatorio, y lo digo expresamente.

**Por qué nuestra lógica es incorrecta o insuficiente**
Tres cosas se refuerzan en círculo: la persona que aprueba es la misma cuya costumbre sube la tasa, los 3 a 10 casos los escribe quien quiere el ascenso y la autonomía es una escalera por agente cuando el riesgo está en el **tipo de acción y el monto**. Con 3 a 5 casos, un 80 % son 2 a 4 aciertos: no demuestra nada. Para un corporativo auditado, «mi agente subió de nivel porque yo aprobé 95 %» no es un control: lo rechazaría el auditor interno.

**Cómo cambiarla**
- La aprobación sola deja de contar como evidencia de calidad. Para proponer un ascenso se exige además una **revisión de muestra por una segunda persona** (independiente de quien aprueba) sobre lo aprobado y sobre lo hecho sin aprobar. El porcentaje de la muestra sube con el riesgo del agente (`risk_tier` ya existe en las plantillas).
- La Prueba de empleado pasa a **conjunto de pruebas de aceptación**: el mínimo de casos crece con el nivel de riesgo (p. ej. 3 sigue valiendo para un agente verde en pruebas iniciales, y más para ámbar y rojo), pueden cargarse por archivo desde casos históricos con la respuesta conocida, quedan versionadas y se vuelven a correr al cambiar de modelo, instrucciones o habilidades. Quien administra el agente no puede ser el único que escribe los casos de su ascenso (el líder o control interno aporta una parte).
- El nivel «Sugiere» se usa como **modo sombra**: el agente prepara y se compara con lo que la persona hizo; el resultado de esa comparación es la evidencia de calidad antes de subir a «Pregunta cada vez».
- La autonomía se acota además por **tipo de acción y monto** de la matriz de autoridad de la empresa (la regla de piso por categoría y las reglas por monto ya existen: hay que hacerlas el criterio principal y el nivel de agente el secundario).
- Empleado: sin cambio. Líder: recibe la cola de muestra a revisar y propone el ascenso. Dirección: fija los porcentajes de muestra y quién revisa por independencia (un auditor interno puede ser el revisor).
- Tamaño: **M-L**. Archivos probables: `backend/internal/trust/assess.go` (y su documento en `docs/architecture/trust-ladder.md`), `backend/internal/employeetest/*`, `backend/internal/quality`, pantallas de confianza y Prueba de empleado, `es.json`.

**Gravedad: alta.**

---

## 4. «Contratar», «periodo de prueba», «ascender» y «dar de baja» se usan como si el departamento fuera la autoridad; en un corporativo el alta de un agente es un cambio de sistema con riesgo y con representación de los trabajadores

**Qué asumimos**
- Contratar un agente es un asistente de pocos pasos: especialidad, nombre, quién le puede pedir (`es.json:1917`, `hire.step.3` en la misma zona). La dirección puede **delegar** la contratación al líder de cada departamento (`es.json:1875`).
- Se entrega a la persona un periodo de prueba con días y decisiones (`es.json:4615`), ascenso y baja (`es.json:8617-8628`).
- Los agentes llevan nombre de persona, género y tono (`roles/templates/accounting.json`, «Tomás Vidal», persona «Contador exacto y escéptico»).

**Cómo funciona en realidad**
- Un agente que lee datos de la empresa y ejecuta acciones es, para TI, riesgo y protección de datos, un **sistema nuevo**: pasa por intake (propósito, datos que toca, dueño, nivel de riesgo), revisión y aprobación del comité o la función que corresponda. Los proveedores que gobiernan agentes lo llaman registrar, configurar, activar y desactivar (Workday Agent System of Record, https://www.workday.com/en-us/artificial-intelligence/agent-system-of-record.html) y mantienen un **registro** central con bloqueo y reasignación (Microsoft Agent 365, https://learn.microsoft.com/en-us/microsoft-agent-365/builder/agent-registry). Se puede seguir hablando de «empleados» en marketing: Workday dice «gobernados como empleados» y Salesforce, «mano de obra digital»; pero la autoridad que activa un agente es la de TI/riesgo, no la del jefe de área.
- En Europa, antes de poner en servicio una IA de alto riesgo en el trabajo, el empleador debe informar a los representantes de los trabajadores y a los afectados (Reglamento de IA, art. 26.7: https://ai-act-service-desk.ec.europa.eu/en/ai-act/article-26). Las fechas de aplicación están en revisión; hay que comprobar el texto vigente. En Alemania el comité de empresa tiene derechos de información, consulta y codecisión sobre la IA (nota de Covington: https://www.cov.com/-/media/files/corporate/publications/2026/07/works-council-rights-in-ai-implementation-projects.pdf); en Países Bajos un comité llegó a pedir judicialmente que se prohibiera la instrucción de usar ChatGPT (nota de Freshfields, https://www.freshfields.com/en/our-thinking/blogs/technology-quotient/eu-ai-act-unpacked-17-the-role-of-employee-representatives-102jnt2). No encontré una fuente primaria sobre el artículo 64.4.d del Estatuto de los Trabajadores de España y no lo cito como verificado.
- Un agente no es un empleado: no tiene contrato ni responsabilidad; la responsabilidad es del dueño del proceso o del jefe que lo supervisa. Presentarlo con nombre, rostro y «jefe» puede diluir la rendición de cuentas.

**Evidencia** — la de arriba. No encontré fuente que mida si la metáfora «contratar/despedir» provoca rechazo concreto en RR. HH. o en sindicatos; es un **riesgo plausible**, no un hecho medido.

**Por qué nuestra lógica es incorrecta o insuficiente**
La app permite que un líder dé de alta un agente en tres pasos sin ficha de riesgo ni datos que toca, y la baja se parece a despedir a alguien. Para el comprador (TI, riesgo, RR. HH. y asesoría laboral) eso es una señal de que no entendemos quién autoriza un sistema. El problema no es la palabra en sí: es que el alta de un agente no deja la **evidencia** que un corporativo debe tener (quién lo autorizó, para qué, con qué datos, con qué riesgo, a quién se avisó).

**Cómo cambiarla**
- «Alta» exige una **ficha** (propósito, proceso al que sirve —error 1—, dueño responsable, datos y conexiones que toca, nivel de riesgo que ya trae la plantilla). Según el riesgo, la activación la aprueba un administrador, no el líder; la delegación al líder (`es.json:1875`) aplica solo a agentes de riesgo bajo.
- Dar de baja ya conserva memoria y archivos; añadir que se registra el motivo y quién aprobó. Se mantiene.
- Para trabajadores en países con representación: documento descargable con qué hace el agente, qué datos usa, a quién afecta y quién responde, para que el cliente lo entregue a sus representantes. (Enlace con el error 6 de `docs/auditoria-negocio/adopcion-y-despliegue.md`, que trata la medición de personas.)
- En las vistas de líder y dirección y en contratos y ventas, usar «alta/baja de agente» y «prueba de aceptación»; la vista del empleado puede conservar «tu asistente». «Contratar», «ascenso» y «periodo de prueba» son decisión del dueño — requiere su visto bueno.
- Tamaño: **M** (la ficha y la regla por riesgo) + textos. Archivos probables: `backend/internal/agentcatalog`, `backend/internal/governance`, flujo de contratación en `frontend/src`, `es.json`.

**Gravedad: media.**

---

## 5. La especialidad genérica y el «tono» se presentan como lo que hace valioso al agente; en un corporativo lo valioso es el **procedimiento de la empresa**, y hoy un agente puede trabajar sin él

**Qué asumimos**
- La especialidad define «lo que sabe hacer de fábrica y no se edita» (`es.json`, `agentcfg.specialty`) con una persona y un tono (`accounting.json:19`). Habilidades, instrucciones y memoria del departamento son opcionales.
- Si el departamento no tiene el especialista, «esas tareas las hará la asistente» (`es.json:5729`, `e1.tpl.missing`). Si falta alguien del mismo departamento y especialidad, no hay sustituto (`es.json:4498`).
- El agente queda listo para trabajar aunque el departamento no haya cargado una sola política o procedimiento: «Cada agente del departamento puede ocupar un puesto…» (`es.json:7014`).

**Cómo funciona en realidad**
Lo que decide si un agente de contabilidad, compras o legal es útil es el contexto propio: plan de cuentas, política de gastos, matriz de autoridad, guía de revisión de contratos, manual de procedimientos. El informe del MIT atribuye el fracaso a que las herramientas no retienen contexto ni se adaptan, no a la calidad del modelo. Workday, cuando habla de agentes por rol, los define por **habilidades configurables** conectadas a datos del cliente, no por una personalidad (https://workday.com/en-gb/artificial-intelligence/agentic-ai.html).

**Evidencia**
- MIT NANDA vía Fortune y Computing (enlaces del error 1): causa principal es el aprendizaje y el contexto; las propias fuentes advierten que la muestra y la definición de éxito son discutibles.
- Workday (enlace arriba): roles con habilidades configurables y acceso a datos definido.
- Informe interno que ya lo detecta: sin fuente oficial con dueño y vigencia no hay camino limpio para las políticas (`docs/superpowers/specs/2026-12-07-uso-corporativo-de-la-ia.md` §0.3).

**Por qué nuestra lógica es incorrecta o insuficiente**
Dar de alta un «contador exacto y escéptico» sin sus políticas produce un agente que escribe con seguridad sobre reglas que no conoce. Que la asistente haga en silencio el trabajo de un especialista que no existe es peor: nadie en la empresa ha decidido que una asistente general puede ejecutar ese trabajo.

**Cómo cambiarla**
- La especialidad es el **punto de partida de permisos y riesgo**; el tono y el nombre quedan como presentación.
- Un agente no pasa de «Sugiere» a trabajo real hasta que el departamento le ha dado al menos una **fuente oficial** de su materia (documento con dueño y fecha de vigencia). Si falta, la pantalla lo dice en lenguaje llano.
- Cuando falta el especialista, la asistente **avisa** que no es de su especialidad y deja borrador, no ejecuta; el líder decide si da de alta al especialista (se cambia el texto de `e1.tpl.missing` y la regla).
- Tamaño: **M**. Archivos probables: `backend/internal/roles`, `backend/internal/docindex`, `backend/internal/officetemplates`, `es.json`.

**Gravedad: media.**

---

## 6. El empleado elige a qué agente hablarle; en la práctica el corporativo ofrece **una entrada única** que enruta al especialista

**Qué asumimos**
- El empleado con varios agentes «los elige como quien cambia de conversación» (`CLAUDE.md`; implementación en `frontend/src/components/simple/SimpleHome.tsx:9-11, 17-35` y «Tus asistentes», `es.json:7920`). Sin enrutamiento automático que yo haya encontrado.

**Cómo funciona en realidad**
Los proveedores que venden autoservicio de empleado ponen **un solo punto de entrada** y enrutan: Microsoft Employee Self-Service con un agente padre que dirige a agentes de dominio (https://learn.microsoft.com/en-us/microsoft-365/copilot/employee-self-service/multi-agent-hub), Glean con enrutamiento automático por prioridad (https://docs.glean.com/administration/managing-agents/agent-routing), Oracle con un «Employee Concierge» (https://docs.oracle.com/en/cloud/saas/readiness/hcm/26a/hcom-26a/26A-hcm-common-wn-f42388.htm). Advertencia honesta: la afirmación «los empleados prefieren una sola entrada» aparece **solo en textos de proveedores**; no encontré un estudio independiente que la mida.

**Por qué nuestra lógica es incorrecta o insuficiente**
El empleado de un corporativo no sabe qué agente es el «analista» y cuál el «contador»; con cinco agentes, se equivoca de uno, y entonces obtiene una respuesta mala o ninguna. En el modelo de puestos, elegir es una tarea que la empresa le pasa a la persona.

**Cómo cambiarla**
- Con dos o más agentes, la conversación por defecto es una sola («Mi asistente»), que **pasa el trabajo** al agente adecuado entre los que esa persona ya puede usar (la autorización la sigue decidiendo el servidor). Elegir a mano queda como opción secundaria. Con un solo agente, nada cambia.
- Empleado: una conversación; líder y dirección: sin cambio.
- Tamaño: **M**. Archivos probables: `frontend/src/components/simple/SimpleHome.tsx`, `backend/internal/commands` o `application` (enrutamiento).
- Decisión del dueño — requiere su visto bueno (contradice la frase de `CLAUDE.md` sobre elegir como quien cambia de conversación).

**Gravedad: media.**

---

## 7. La oficina 3D como pantalla para dirigir un corporativo

**Qué asumimos**
- «La oficina siempre en 3D» (`CLAUDE.md`, decisión del dueño). En la app es una opción que el usuario activa («Activa la Oficina 3D…», `es.json:6583-6584`) y un aviso dice que gasta recursos del equipo (`es.json:7399`); existe también la vista Lista (`es.json:3`).

**Cómo funciona en realidad**
Todo el mercado de gobierno de agentes que revisé presenta **registros, tablas y paneles**: el registro de Microsoft Agent 365, la torre de control de ServiceNow, el System of Record de Workday (enlaces del error 4). No encontré evidencia, a favor ni en contra, de que una vista 3D ayude o dañe la compra en un corporativo. Lo que sí es verificable por lógica: un corporativo tiene equipos con navegadores restringidos y escritorios virtuales; hay requisitos de accesibilidad; y con cientos o miles de agentes, una sala 3D no sirve para encontrar el que falla.

**Por qué nuestra lógica es (posiblemente) insuficiente**
No es un error de concepto grave: el 3D es diferenciador de demostración y de adopción por empleados. El supuesto débil es creer que sirve para **dirigir** a escala. Eso depende de medirlo, no de opinar.

**Cómo cambiarla**
- No quitar el 3D. Dejar la tabla/lista (con filtros por rama de departamentos, estado y riesgo) como vista de trabajo de líderes y dirección, y medir en los pilotos qué vista usan.
- Tamaño: **S** (medición y orden de pantallas). Decisión del dueño — requiere su visto bueno.

**Gravedad: baja.**

---

## Lo que sí está bien entendido

- Un registro único de agentes (propios y de terceros) con alta, permisos, baja y auditoría es exactamente lo que venden Workday y Microsoft (enlaces del error 4).
- El primer nivel es supervisado y ningún ascenso es automático (`backend/internal/trust/assess.go:1-18`, `es.json:4651`): coincide con la guía de oversight humano.
- La app dice con honestidad que el ahorro es una estimación (`es.json:4945`), mejor que lo habitual en el mercado; falta darle un sustituto medible (error 2).
- Dar de baja conserva archivos y memoria y no borra nada bajo retención legal (`es.json:8626`).

## Preguntas para el dueño

1. ¿Aceptas que el proceso (con dueño, línea base y sistema donde se registra) sea la unidad principal y el puesto quede para permisos? Es el cambio más grande y afecta portada, contratación y plantillas de flujo (errores 1 y 2).
2. ¿Quién debe autorizar el alta de un agente en tu corporativo ideal: el líder, la dirección o TI/riesgo según el nivel de riesgo, y qué hacemos con el vocabulario «contratar / ascenso / periodo de prueba» en las vistas de líder y dirección? (error 4).
3. ¿Aceptas que la autonomía se gane con revisión de muestra por una segunda persona y casos de prueba que no escribe solo quien administra el agente, aunque suba el trabajo de quien lo supervisa? (error 3).
4. ¿Con varios agentes, el empleado debe hablar con uno solo que reparte el trabajo, o seguir eligiendo? (error 6).
