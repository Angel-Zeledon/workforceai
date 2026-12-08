# Auditoría de negocio: dinero, compra y precios

Fecha: 2026-12-07. Área: cómo un corporativo grande compra, presupuesta y paga la IA. Solo análisis; no se cambió código.

Cómo leer: «Qué asumimos» cita archivo y línea de lo que hace la app hoy. Las fuentes de internet son páginas de proveedores, de organismos y de analistas; donde una fuente es de un proveedor o una encuesta patrocinada, lo digo. Lo que no pude confirmar lo marco como tal.

Resumen en una línea: la app cobra y presupuesta como un producto para un equipo (tarjeta, mes calendario, tope duro, plan por organización), y un corporativo compra con contrato, orden de compra, factura con impuestos, presupuesto anual por centro de costos y cobro por consumo con compromiso.

---

## 1. Los planes Gratis/Pro/Max están medidos para un equipo, no para un corporativo (gravedad: alta, tamaño L)

**Qué asumimos**
- El catálogo tiene tres planes: Pro 29 USD/mes con 10 personas y 12 USD de IA al mes; Max 99 USD/mes con 50 personas y 45 USD de IA al mes (`backend/internal/policy/plans.go:69-74`). No hay un plan por encima de Max ni «a medida».
- Esos 45 USD son el tope duro de IA de **toda la organización**, no de cada departamento (`plans.go:23`, `planpage.ai` en `frontend/src/lib/i18n/es.json:156`).
- La propia pantalla describe Pro como «para los departamentos de una empresa» (`es.json:173`), y la landing muestra los precios públicos (`landing/i18n.js:45`, `:329`).
- Lo que ve la dirección de un corporativo: «Estás en el Plan Max · 45 USD de IA este mes · 50 personas». Lo que `CLAUDE.md` dice que vendemos: cientos de personas, cientos de agentes, subdepartamentos.

**Cómo funciona en realidad**
- Los proveedores que venden IA a corporativos cobran por usuario más consumo, con un fondo común de créditos de toda la empresa, y lo negocian. Salesforce: licencia de Agentforce por usuario más «Flex Credits» a 500 USD por cada 100 000 créditos; los créditos sin usar no pasan al siguiente periodo contratado. Microsoft: paquetes de 25 000 créditos de Copilot por 200 USD al mes, compartidos por todo el tenant, y pago por uso (0,01 USD por crédito) como respaldo para el exceso.
- En ambos casos el consumo es de **toda la empresa**, se reparte entre áreas y se puede crecer sin cambiar de plan.

**Evidencia**
- Salesforce, precios de Agentforce (licencia por usuario, Flex Credits, sin traspaso de créditos): https://www.salesforce.com/agentforce/pricing/ y https://www.salesforce.com/blog/flex-credits/ (consultado 2026-12; las cifras varían por país, el propio proveedor lo avisa).
- Microsoft, paquetes de capacidad de Copilot (25 000 créditos por 200 USD, compartidos en el tenant, exceso a pago por uso): https://learn.microsoft.com/en-us/microsoft-365/copilot/pay-as-you-go/copilot-capacity-packs
- Microsoft, Copilot Studio, facturación: https://learn.microsoft.com/microsoft-copilot-studio/billing-licensing
- Nuestro análisis previo ya anotaba que el asiento se aplana en 20-30 USD y lo que se negocia es el consumo y la gobernanza: `docs/competitive-review-2026-12-corporativo.md:15`.

**Por qué nuestra lógica es incorrecta**
- Un corporativo de 1 000 personas no cabe en «50 personas». Con 45 USD de IA al mes para toda la empresa, el tope se acaba en pocos días de uso real y todos los departamentos se detienen a la vez (ver error 4).
- Los planes de autoservicio ponen el límite en la cantidad de cosas (personas, proyectos, tareas); un comprador corporativo negocia un volumen de consumo y un número de personas con descuento por tramos.
- Como los topes están en el plan y no en el contrato, la primera conversación con un corporativo termina en «no hay plan para nosotros».

**Cómo cambiarla**
- Añadir un cuarto nivel «Corporativo» que no se elige en pantalla: lo crea el equipo comercial con **tres números pactados por contrato**: personas incluidas, fondo de consumo de IA (el tope duro pasa a ser el compromiso más un margen pactado) y departamentos. Sin precio público.
- Mantener Gratis/Pro/Max solo como la puerta de entrada de un equipo piloto. Ver error 6.
- Líder y empleado no ven cambios; dirección ve «Fondo contratado», «consumido» y «renovación», en vez de un plan con nombre.
- Datos/reglas: el `Tier` pasa a poder cargarse por organización (hoy es un catálogo fijo en código) y el tope se lee de ahí.
- Archivos probables: `backend/internal/policy/plans.go`, `notify` (plan por organización), `frontend/src/components/.../PlanPage`, `landing/i18n.js`.
- Qué se queda: el principio «pasar un límite nunca borra nada».

**Decisión del dueño que toca esto**: el precio público de la landing («Pro 29 / Max 99») es decisión del dueño; mantenerlo como único camino contradice la meta de «mayor proveedor de corporativos grandes». Requiere su visto bueno.

---

## 2. Se cobra con tarjeta, en dólares, cada mes, sin contrato, orden de compra ni factura fiscal (gravedad: alta, tamaño L)

**Qué asumimos**
- Todo el cobro pasa por ONVO Pay con tarjeta: «tu tarjeta va directo a ONVO» (`es.json:195`), «Pagar con otra tarjeta» (`es.json:~201`), suscripción mensual o anual (`backend/internal/billing/service.go`, `onvo.go`). El cambio de plan cobra «ahora su precio completo» y «lo que queda del periodo no se reembolsa» (`es.json:207`).
- Solo existe «la persona dueña de la organización» para cambiar plan (`es.json:189`).
- No encontré en `backend/internal/billing` factura, número de orden de compra, datos fiscales del comprador ni moneda local.

**Cómo funciona en realidad**
- Un corporativo no paga SaaS con tarjeta de una persona. El proceso típico: cuestionario de seguridad del proveedor (50 a 400 preguntas, a veces antes de entrar a la licitación), revisión legal del contrato marco y del acuerdo de datos, alta del proveedor en el sistema de compras, **orden de compra**, factura contra la orden y pago a 30, 60 o más días.
- Los plazos de pago a proveedores de grandes empresas son de decenas de días: en Países Bajos el estándar más común entre grandes empresas es 60 días, y la directiva europea fija 60 días como techo salvo pacto; el Banco de Francia reporta que más de la mitad de las grandes empresas paga más tarde del límite legal.
- La factura debe cumplir la regla fiscal del país del comprador. Ejemplo de México: pagar a un proveedor extranjero de servicios digitales puede obligar al comprador a retener IVA y a emitir su propio comprobante de retención; las fuentes que encontré son de contadores y se contradicen en el detalle, así que esto **no está verificado** en el texto oficial (LIVA art. 5-A y SAT). La conclusión que sí se sostiene: el área de impuestos del cliente tiene que intervenir y necesita una factura, no un recibo de tarjeta.
- Muchos corporativos compran por el mercado de su nube (AWS/Azure) para que el gasto cuente contra su compromiso con esa nube; las condiciones de elegibilidad de AWS cambiaron en 2025 y no pude confirmarlas en la página oficial.

**Evidencia**
- Cuestionarios de seguridad como paso previo y de 50-400 preguntas: https://www.isc2.org/insights/2026/06/vendor-security-credentials-and-functionality y https://drata.com/learn/tprm/vendor-security-questionnaire
- Plazos de pago de grandes empresas: https://kpmg.com/nl/en/home/insights/2025/05/supplier-payment-terms-index.html (promedio 46 días, 60 el más común); directiva de morosidad: https://single-market-economy.ec.europa.eu/smes/sme-strategy/late-payment-directive_en ; Banque de France: https://www.banque-france.fr/system/files/2026-11/BDF266_5_Delais-de-paiement_EN.pdf
- Compra por el mercado de la nube y compromiso: https://docs.aws.amazon.com/marketplace/latest/buyerguide/buyer-private-offers.html
- Retención de IVA por servicios digitales del extranjero (fuente secundaria, sin verificar): https://www.edifact.com.mx/masinfo/retencion-de-iva-en-servicios-digitales.html

**Por qué nuestra lógica es incorrecta**
- Asume que quien usa el producto es quien lo paga, con tarjeta y sin intermediarios. En un corporativo el que usa, el que aprueba el gasto, el que firma y el que paga son cuatro áreas distintas, y ninguna es «el dueño con tarjeta».
- Una tarjeta de crédito corporativa tiene límite bajo y los controles de gasto de la empresa la bloquean para compras recurrentes de proveedores nuevos.
- Sin factura con los datos fiscales del cliente y sin orden de compra, Cuentas por pagar no puede pagar aunque Dirección quiera.

**Cómo cambiarla**
- Para clientes «Corporativo» (error 1): cobro **por factura anual o trimestral**, en la moneda pactada, con número de orden de compra y datos fiscales del cliente guardados en la organización, vencimiento a 30-60 días y estado de la factura visible a quien la paga. Puede empezar manual (el equipo comercial emite y la app solo registra «contrato vigente hasta», fondo y fechas).
- Un rol de **Finanzas/Compras** que ve contrato, fondo, consumo y facturas pero no el contenido del trabajo (hoy hay propietario, administrador, miembro y lector; no hay rol de finanzas).
- Tarjeta (ONVO) se queda solo para Pro/Max.
- Qué cambia: empleado y líder, nada; dirección: nueva sección «Contrato y facturas».
- Archivos probables: `backend/internal/billing/` (modo «contrato» sin ONVO), `backend/internal/auth` (rol), páginas de plan en `frontend/src/components/settings`.

---

## 3. Presupuesto por mes calendario y por departamento aislado; el corporativo presupuesta por año y por centro de costos (gravedad: alta, tamaño M)

**Qué asumimos**
- Todo presupuesto es mensual y se reinicia el día 1 en horario UTC (`plans.go:23`; `es.json:153`). Presupuestos de departamento, de agente, de puesto y cupo por persona son «USD al mes» (`es.json:3673`, `:4102`, `:8251`).
- El centro de costos existe como una etiqueta del departamento (`frontend/src/components/org/DepartmentEditor.tsx:17-58`); no encontré que los informes de gasto lo usen para agrupar ni exportar (los informes agrupan por agente, proyecto, oficina o persona: `frontend/src/content/capacitacion/direccion.json:1089`).
- Lo que ve un líder: «Gasto del mes» y «Presupuesto mensual», sin año fiscal, sin trimestre, sin lo que queda del año.

**Cómo funciona en realidad**
- Las grandes empresas presupuestan por ejercicio fiscal (que no siempre es el año calendario) por centro de costos, con reproyección trimestral. El gasto de IA oscila mucho de un mes a otro (cierres, campañas); un tope mensual rígido castiga justo los meses de más trabajo, y lo no usado no se arrastra.
- La práctica de FinOps pide mostrar el costo a cada área (showback) siempre, y cargarlo al presupuesto de cada área (chargeback) según la política contable de la empresa; para eso se asigna por jerarquías, etiquetas y proyectos. El cargo interno necesita el código del centro de costos en el reporte.
- Deloitte reporta que 53 % de los directores financieros revisan el costo de la IA solo después de gastado; CloudZero, que el área financiera es la dueña más frecuente del presupuesto de IA pero la que menos puede desglosarlo. O sea: lo que necesitan es el desglose por centro de costos, no un freno por mes.

**Evidencia**
- FinOps Foundation, asignación de costos (jerarquías, etiquetas, showback/chargeback): https://www.finops.org/framework/capabilities/cost-allocation/
- Showback siempre, chargeback según la política contable (resumen de un blog de proveedor que cita la guía de la Fundación): https://www.getmaxim.ai/articles/finops-for-ai-showback-and-chargeback-for-llm-spend/
- Deloitte, CFOs revisan costos de IA a posteriori: https://techtarget.com/it-strategy/news/366652678/AI-cost-controls-lag-as-CFOs-influence-grows-Deloitte-finds ; CloudZero, informe 2026: https://www.cloudzero.com/fy2027-ai-spend-survey-report/ (encuestas de proveedores; úsalas como indicio, no como cifra exacta).

**Por qué nuestra lógica es incorrecta o insuficiente**
- El ciclo de vida del dinero de un corporativo es: presupuesto anual → asignación a centro de costos → reproyección trimestral → cargo interno mensual. La app solo implementa el último eslabón y lo usa como tope.
- Un cierre de mes que cae el 31 a las 18:00 hora de México/Centroamérica (reinicio en UTC) deja un día «raro» cada mes en los informes que Finanzas concilia.
- Los topes mensuales por agente, por puesto y por persona, más los de departamento, multiplican las cifras que alguien tiene que mantener cada año: en 200 agentes y 40 departamentos son cientos de números que nadie del lado financiero reconoce.

**Cómo cambiarla**
- Presupuesto con **periodo configurable**: año fiscal (mes de inicio), con «reparto por mes» opcional. Regla simple: el presupuesto del departamento es anual, con aviso a 80 % **del ritmo esperado** además del total, y lo no gastado en un mes se arrastra al siguiente dentro del ejercicio.
- Los topes hijos (subdepartamento, agente, persona) se expresan en **porcentaje del presupuesto del padre**, no en cifras fijas, para que bajen solos por el árbol.
- Informe «Cargo por centro de costos»: gasto del periodo por código de centro de costos y subdepartamento, descargable en CSV con el código y el periodo fiscal, como base de showback; el cargo contable lo hace Finanzas en su sistema.
- Zona horaria: mostrar y cortar el mes en la zona de la organización.
- Dirección/Finanzas: ven el árbol con presupuesto anual, consumo, proyección al cierre. Líder: su rama. Empleado: sin cambios.
- Archivos probables: `backend/internal/governance/reports.go`, `backend/internal/policy/spendcap.go`, `backend/internal/orgchart`, `frontend/src/components/admin` (pestaña de gasto), `frontend/src/components/org/DepartmentEditor.tsx`.

---

## 4. Pausar el trabajo al 100 % del presupuesto como regla general (gravedad: alta, tamaño M) — decisión del dueño, requiere su visto bueno

**Qué asumimos**
- Al llegar al 100 % del presupuesto del departamento, «los agentes del departamento dejan de empezar trabajo nuevo hasta que se suba el presupuesto» (`es.json:3672`); el cupo de IA del plan es «tope duro: la IA nunca gasta por encima» (`es.json:162`, `:137`); al agotarse el cupo por persona, no arrancan pedidos nuevos (`es.json:8249`); un agente al tope «se pausa hasta que alguien lo amplíe» (`es.json:4104`). El lema «la IA nunca gasta por encima del tope» se vende como virtud (`landing/i18n.js:329`).
- Para ampliar, el cupo por persona se pide al líder y el presupuesto «lo sube» quien tenga permiso (`es.json:8244`, `:8260`).

**Cómo funciona en realidad**
- Los proveedores no cortan el servicio por defecto: Microsoft lo diseña con paquetes prepagados y **pago por uso como respaldo** para el exceso; el paquete es un colchón y la factura de exceso es normal. Salesforce igual: los créditos son un fondo, y comprar más es un trámite comercial, no una caída.
- Para un departamento de cobranza, tesorería o atención, que el agente se detenga el día 24 del mes porque se agotó el presupuesto es una interrupción operativa; la empresa prefiere que siga, con aviso inmediato y aprobación del presupuesto en horas, no en el siguiente ciclo. Los procesos que dependen de plazos externos (impuestos, pagos, contratos) no pueden esperar al día 1.
- Un trámite para subir presupuesto en un corporativo es una **transferencia presupuestal** entre centros de costos, con aprobación de Finanzas, que no ocurre «en el momento» en que el líder pulsa un botón.

**Evidencia**
- Microsoft: el paquete se combina con pago por uso «como red de seguridad» para el exceso; si no hay respaldo, el chat de Copilot deja de estar disponible: https://learn.microsoft.com/en-us/microsoft-365/copilot/pay-as-you-go/copilot-capacity-packs
- Salesforce, créditos como fondo comprable: https://www.salesforce.com/blog/flex-credits/
- Gartner indica que más de 40 % de los proyectos de agentes se cancelarán antes de fines de 2027 por costos crecientes, valor poco claro o controles de riesgo insuficientes: https://www.gartner.com/en/newsroom/press-releases/2025-06-25-gartner-predicts-over-40-percent-of-agentic-ai-projects-will-be-canceled-by-end-of-2027 . Sostiene que el control de costo es una necesidad real, y que el control debe ser **visible y anticipado**, no un corte.

**Por qué nuestra lógica es incorrecta o insuficiente**
- Confunde «control de gasto» con «detener». Los controles de gasto que importan a un corporativo son: ver el consumo a tiempo, pronosticarlo, aprobarlo y decidir qué trabajo es crítico. Detener es la última opción y la decide una persona, por tipo de trabajo.
- Un freno único al 100 % trata igual al agente de conciliación del cierre de mes y al agente de experimentos de Marketing.
- No distingue **quién** puede autorizar el exceso: con presupuestos en árbol, quien sube el tope debe estar por encima de quien lo fijó (una parte ya existe: `quota.leaderMax`, `es.json:8252`).

**Cómo cambiarla**
- Dar a cada tope un **modo**: «avisar» (por defecto en producción), «pedir aprobación de exceso» (el trabajo en curso sigue y llega una solicitud a quien aprueba el exceso, con un plazo de respuesta), y «detener» (para experimentos y cuentas de prueba). Hoy el modo «avisar / pausar y preguntar / bloquear» ya existe para los topes de «Seguridad y límites» (`direccion.json:1006`); lo que falta es que los **presupuestos de departamento y los cupos de persona** también lo usen, y que el valor por defecto de un departamento corporativo no sea «detener».
- Margen de exceso pactado (p. ej. hasta 125 % del compromiso, como hace Microsoft con su umbral de control), cobrado como consumo adicional en la factura siguiente. Esto necesita que el contrato del error 2 lo contemple.
- Lo que se queda: el tope duro del plan **Gratis** y de las cuentas de prueba, que sí deben cortar.
- Líder: recibe la solicitud con la alternativa «dar excepción X días». Empleado: mensaje claro, sin cambios de fondo. Dirección: decide los modos por departamento.
- Archivos probables: `backend/internal/policy/spendcap.go`, `backend/internal/governance/reports.go`, `frontend/src/components/admin` (nota `adm.spend.enforceNote`), y textos `es.json`.

---

## 5. El dinero se mide en el «costo del modelo para nosotros», no en lo que el cliente paga ni en una unidad que Finanzas pueda conciliar (gravedad: media, tamaño M)

**Qué asumimos**
- El tope de IA del plan es «en USD al costo de la plataforma» (`plans.go:5-8`, tarifas en `model_prices.json`); los precios se fijaron para que la IA cueste «aproximadamente el 40 % del precio» (`plans.go:61-63`). Todas las pantallas muestran «gastado», «estimado» y «tope» en USD de costo de modelo (`es.json:135`, `:3666`, `:8250`).
- Con modelo propio del cliente, «el costo lo ve tu proveedor, no esta plataforma» (`direccion.json:1073`).

**Cómo funciona en realidad**
- El cliente conoce lo que **paga** (créditos o paquete a un precio de lista) y presupuesta eso. El costo interno del proveedor es un dato de margen que no se comparte: Salesforce y Microsoft exponen «créditos» o «acciones» con precio, no el costo de tokens. Los modelos suben y bajan de precio; si el cliente presupuesta en nuestro costo, su presupuesto cambia sin que haya cambiado su factura.
- Para repartir cargos internos (error 3) la unidad tiene que ser la misma que la de la factura.

**Evidencia**
- Unidad de consumo propia del proveedor: https://www.salesforce.com/blog/flex-credits/ ; https://learn.microsoft.com/microsoft-copilot-studio/billing-licensing (créditos a 0,01 USD).
- Nuestra revisión previa ya muestra que los competidores cobran en créditos o por usuario: `docs/competitive-review-2026-12-corporativo.md:15`.

**Por qué nuestra lógica es incorrecta**
- Mezcla la unidad de costo (nuestra) con la unidad de venta (la del cliente). Si el precio de un modelo baja, el cliente ve que «gasta menos» pero su compromiso sigue igual; si sube, «se queda sin cupo» sin cambio de contrato.
- Un número que Finanzas no puede ver en su factura no se concilia.

**Cómo cambiarla**
- Definir la **unidad de venta** (p. ej. «créditos» con un precio fijo por crédito, o «USD facturables») y mostrar presupuestos, consumo y topes en esa unidad. El costo real del modelo queda interno (margen).
- Para clientes con clave propia: mostrar el consumo estimado por la plataforma como referencia, claramente marcado, porque la factura la emite el proveedor del modelo.
- Archivos probables: `backend/internal/policy/plans.go`, `model_prices.json` y quien convierte el costo a gasto, pantallas de costos en `frontend/src/components/admin` y `dashboard`.

---

## 6. La evaluación se supone self-serve (cuenta gratis, 1 USD de IA) cuando un corporativo evalúa con un piloto con criterios de éxito (gravedad: media, tamaño M)

**Qué asumimos**
- «Empieza gratis, sin tarjeta» es el primer mensaje de la landing (`landing/i18n.js:45`, `:334`) y el plan Gratis «para probar el producto de verdad» tiene **1 USD de IA al mes** (`plans.go:69`, `es.json:172`, `landing/i18n.js:329`). Existe una cuenta de prueba por `/auth/trial` limitada por IP (`backend/internal/auth/handlers.go:162`, límite 3 al día).
- Cualquiera con un correo crea una organización. El producto no tiene un «modo piloto» con objetivos, patrocinador, fechas y informe final.

**Cómo funciona en realidad**
- Gartner dice que gran parte de los proyectos de agentes son experimentos o pruebas de concepto «guiados por la moda», y que deben justificarse con retornos claros ligados a resultados de áreas como finanzas, RR. HH. u operaciones. BCG: 51 % de los directores comerciales reportan más demanda de pruebas de valor a la medida.
- Los compradores corporativos piden un piloto acotado, con patrocinador, personas nombradas, criterios de éxito escritos y fecha de decisión. Los analistas del sector señalan que una prueba gratis sin compromiso atrae curiosos, y que las pruebas con el nivel de capacidad más alto dan una imagen falsa del producto contratado (fuentes de blogs: indicio, no cifra).
- Paralelamente, la seguridad del cliente suele vetar herramientas que sus empleados se dan de alta por su cuenta; la verificación del dominio de correo (`direccion.json:487`) ya apunta a ese problema, pero la landing sigue animando a registrarse solo.

**Evidencia**
- Gartner, proyectos de agentes cancelados y criterios de valor: https://www.gartner.com/en/newsroom/press-releases/2025-06-25-gartner-predicts-over-40-percent-of-agentic-ai-projects-will-be-canceled-by-end-of-2027
- BCG, pruebas de valor a la medida (51 %): https://www.bcg.com/publications/2026/ai-products-need-a-new-commercial-model
- Pilotos pagados o con compromiso (blogs de proveedores, indicio): https://resources.rework.com/libraries/deal-closing/pilot-programs ; https://dev.to/faiso0ole/the-free-trial-trap-why-enterprise-ai-tool-trials-are-almost-always-misleading-4460

**Por qué nuestra lógica es incorrecta o insuficiente**
- 1 USD de IA permite una demo, no una evaluación de un flujo real de un departamento; el comité de evaluación no obtiene evidencia para decidir.
- El mensaje «sin tarjeta, solo tú» atrae al empleado curioso; el que decide la compra no es ese.

**Cómo cambiarla**
- Mantener el registro libre solo como puerta de entrada de un «campeón», pero ofrecer un **piloto de 30-60 días**: 1-2 departamentos, fondo de IA real pactado, patrocinador, 3 criterios de éxito escritos (p. ej. «tiempo de cierre», «% de tareas que pasaron sin rehacer») y un informe final que dirección descarga para su comité.
- La app ya tiene el panel de retorno (`roi.*`, `es.json:4902-4945`) y el de adopción; el piloto solo necesita fijar la línea base y las fechas.
- Empleado/líder: sin cambio. Dirección: «Crear piloto» con criterios y informe.
- Archivos probables: `landing/i18n.js`, `backend/internal/application/roi.go`, pantallas de dirección.

**Decisión del dueño que toca esto**: el mensaje «Empieza gratis, sin tarjeta» del hero. Cambiarlo a «Pide un piloto» (o sumarlo) requiere su visto bueno.

---

## 7. «Dueño de la organización» como único comprador, y presupuesto «que fija la dirección» como único dueño del dinero (gravedad: media, tamaño M)

**Qué asumimos**
- Solo «la persona dueña de la organización» cambia el plan (`es.json:189`; `direccion.json:969`). Roles: propietario, administrador, miembro, lector (`backend/internal/auth`). La pantalla de gasto dice «La dirección fija el presupuesto mensual de cada uno» (`es.json:3663`).
- El líder puede dar cupo a su gente hasta un máximo que fija la dirección (`es.json:8250`).

**Cómo funciona en realidad**
- El dueño del presupuesto de IA varía y a menudo no está claro. Una encuesta de Datarails (de un proveedor) dice que 84 % de las organizaciones tienen el presupuesto total de IA en manos del CFO o finanzas, 3 % de TI y 13 % sin dueño claro; Futurum (1 636 decisores, 2026) dice que cada vez más gasto se carga a presupuestos de unidades de negocio; Verdantix, que se concentra en funciones centrales de tecnología. CIO.com: 24 % no sabe qué área responde por las metas de IA.
- Es decir: el presupuesto lo puede fijar Finanzas, TI o el negocio. Lo único que se repite: quien paga **no** es quien administra los agentes.

**Evidencia**
- Datarails (encuesta de proveedor): https://www.datarails.com/?p=38186 ; Futurum 2H 2026: https://futurumgroup.com/insights/enterprise-ai-overruns-hit-46-9-is-the-reckoning-in-fy2027/ ; Verdantix 2026: https://www.verdantix.com/insights/blog/too-many-stakeholders-are-spoiling-the-ai-broth--key-insights-from-the-2026-verdantix-ai-global-survey ; CIO.com y Fortune, resumen en TechTarget: https://techtarget.com/it-strategy/news/366651960/AI-spending-shifts-beyond-IT-testing-CIO-CFO-decision-rights . Todas son encuestas de proveedores o de consultoras; sirven para decir «no hay un patrón único», no para fijar un porcentaje.

**Por qué nuestra lógica es incorrecta o insuficiente**
- Asume que quien administra la plataforma (dirección) es quien tiene el dinero. En la práctica Finanzas o TI fijan el monto y a la dirección de la plataforma le toca repartirlo; ni el uno ni el otro es necesariamente el «dueño» registrado al crear la cuenta (que suele ser quien se registró primero).
- Un solo dueño con el cambio de plan es un punto único de falla: cuando esa persona se va de la empresa, nadie más puede tocar el contrato.

**Cómo cambiarla**
- Separar tres capacidades: administrar la plataforma, **aprobar presupuesto** y **ver/pagar la factura** (el rol de Finanzas del error 2). El presupuesto de un departamento lo propone el líder y lo aprueba Finanzas/dirección, con historial.
- Permitir varios responsables de contrato y la transferencia del rol.
- Archivos probables: `backend/internal/auth` (roles), `backend/internal/governance`, pantallas de plan y gasto.

---

## 8. Cupo mensual por persona, con «pedir más a mi responsable»: un control de uso que parece lógico y que casi ninguna empresa usaría con empleados (gravedad: baja a media, tamaño S)

**Qué asumimos**
- Cada persona tiene un cupo mensual en USD con aviso al 80 % y bloqueo al 100 %; al llegar «pide más a mi responsable» (`es.json:8241-8264`).

**Cómo funciona en realidad**
- Los productos de IA para empleados cobran por usuario con uso razonable ilimitado; el control de consumo está a nivel de grupo/departamento y de **agentes** (que sí consumen sin límite natural). El control por persona existe para el uso intensivo (créditos premium), pero no como bloqueo diario para la plantilla general.
- Un empleado que pierde acceso a la herramienta a mitad de mes por una cuota en dólares percibe la IA como un recurso racionado; reduce la adopción, que es lo que la dirección mide.

**Evidencia**
- Precio por usuario con uso incluido y consumo aparte en agentes: `docs/competitive-review-2026-12-corporativo.md:15`; Microsoft, créditos por agentes y no por empleado: https://learn.microsoft.com/microsoft-copilot-studio/billing-licensing . Aquí el soporte es débil: no encontré una fuente que diga que el cupo por persona sea mala práctica, solo que no es la forma habitual. **Tómalo como hipótesis a validar con un cliente piloto.**

**Por qué nuestra lógica es incorrecta o insuficiente**
- Trasladamos al empleado un problema de presupuesto de la empresa. El cupo por persona debería ser una **red de seguridad contra abuso** (alto, invisible), no la medida de su trabajo.

**Cómo cambiarla**
- Que el cupo por persona sea opcional y esté «sin cupo» por defecto; el empleado no ve dólares; solo el aviso «uso alto, tu responsable fue avisado».
- Archivos probables: `es.json` bloque `quota.*` y su default.

---

## Lo que sí está bien entendido

- El panel «Nómina de IA y retorno» no vende un ahorro falso: estima horas con minutos por tarea editables, excluye tareas rehechas y dice «es una estimación con supuestos, no un ahorro medido» (`es.json:4938`, `:4945`). Eso es lo que un comprador pide como evidencia de valor, y la regla del dueño de no mostrar «ahorra N personas» al empleado es coherente: el valor se muestra a dirección, no al empleado.
- Los topes por departamento con aviso al 80 % y la estructura de centro de costos por departamento (`DepartmentEditor.tsx:17`) son la base correcta de showback; falta explotarla (error 3).
- «Pasar un límite nunca borra nada» (`es.json:162`) es la regla correcta para un contrato: el corporativo no acepta pérdida de datos por un tema de facturación.
- La nota de que con modelo propio el costo lo cobra el proveedor del modelo es honesta con lo que ocurre (`direccion.json:1073`).

## Preguntas para el dueño

1. ¿Aceptas un nivel «Corporativo» sin precio público, con contrato, factura y fondo de consumo pactado (errores 1 y 2)? Implica cambiar el mensaje de precios de la landing.
2. ¿El valor por defecto de un presupuesto de departamento puede pasar de «detener al 100 %» a «avisar y pedir aprobación del exceso», dejando «detener» solo para pruebas y experimentos (error 4)?
3. ¿La unidad de venta será «créditos» propios o «USD facturables» (error 5)? Define cómo se presupuesta en todas las pantallas.
4. ¿Cambiamos «Empieza gratis, sin tarjeta» por un piloto guiado con criterios de éxito, o conviven los dos (error 6)?
5. ¿Creamos el rol de Finanzas/Compras separado del dueño (errores 2 y 7)?
