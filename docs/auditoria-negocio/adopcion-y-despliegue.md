# Auditoría de negocio: cómo un corporativo adopta y despliega el producto

Fecha: 2026-12-07. Área: evaluación, compra, despliegue por oleadas, identidad, capacitación y comunicación a empleados.
Alcance: solo lógica de negocio. No se cambió código. Cuando una decisión es del dueño y descansa en una premisa dudosa, está marcada «decisión del dueño — requiere su visto bueno».

Nota sobre las fuentes: casi todo lo que hay en la web sobre ciclos de compra son blogs de proveedores y firmas de capital riesgo (cifras orientativas, no estadística). Lo más sólido son las guías oficiales de Microsoft para desplegar Copilot, la documentación de Okta/SCIM, las preguntas y respuestas oficiales de la Comisión Europea sobre alfabetización en IA y los análisis de despachos sobre comités de empresa. Lo marco donde una cifra es débil.

---

## 1. «Creas la cuenta y en cinco minutos la empresa está lista»: no hay evaluación, ni seguridad, ni producción separada

**Qué asumimos**
- La landing promete «Tu primera tarea, en cinco minutos» y «Crea la cuenta de tu empresa con tu correo… sin tarjeta» (`landing/index.html:481-482`, `:519`). Cualquier persona, con cualquier correo, crea una «empresa» y puede cargar datos reales desde el minuto uno (`backend/internal/auth/handlers.go:244-255`, `companySignup` convierte todo registro en empresa).
- No existe estado «en evaluación» frente a «en producción», ni paso de contrato, ni paquete para seguridad y legal. Lo que ve la persona: una oficina y un chat listos para usar.
- Nuestro propio centro de confianza reconoce que no hay SOC 2 / ISO 27001, ni prueba de penetración externa, ni SAML, ni elección de región, ni copia de respaldo fuera del servidor, y que la IA pública corre en simulación (`landing/confianza/seguridad/index.html`, sección «Lo que todavía no tenemos»; `landing/confianza/proteccion-de-datos/index.html`).

**Cómo funciona en realidad**
En un corporativo de miles de personas no compra quien se registra. Decide un comité: patrocinador de negocio, TI/CIO, seguridad (CISO), legal o protección de datos (DPO), compras y finanzas. Antes de que entre un solo dato real, seguridad y legal hacen una evaluación del proveedor, ahora con preguntas específicas de IA: informes SOC, términos de entrenamiento con los datos, y el proveedor del modelo y los subprocesadores. La evaluación se gradúa según el riesgo del caso de uso. Los ciclos de compra de software corporativo se citan entre 6 y 12 meses, con seguridad entre 4 y 8 semanas y contratación entre 4 y 12 semanas (cifras de blogs de proveedores, orientativas). Algunas compras de IA pasan además por un comité de riesgo de modelos.

**Evidencia**
- [GEP, lista de revisión de proveedores de IA](https://www.gep.com/blog/mind/ai-vendor-due-diligence-checklist) y [SecureWorld, evaluación de seguridad de proveedores de IA](https://www.secureworld.io/industry-news/maturing-ai-vendor-security-assessment): la evaluación es de seguridad, privacidad, riesgo operativo y gestión del proveedor; un informe SOC no basta si los términos de entrenamiento no están claros; hay que mirar también al proveedor del modelo.
- [SC Media](https://www.scworld.com/perspective/why-traditional-procurement-breaks-down-for-ai-risk-and-governance): seguridad suele entrar tarde, cuando negocio ya eligió proveedor.
- [Foundation Capital](https://foundationcapital.com/ideas/what-it-takes-to-win-enterprise-ai-deals) y [Pedowitz](https://www.pedowitzgroup.com/how-long-are-enterprise-software-journeys): ciclos de varios meses y comités grandes (fuentes de proveedores).

**Por qué nuestra lógica es incorrecta**
La promesa de «cinco minutos» describe a una persona que prueba una herramienta, no a un corporativo que la adopta. Un comprador corporativo lee esa promesa como señal de que no entendemos su proceso, y la primera vez que seguridad abre el centro de confianza se encuentra con una lista de ausencias que son requisitos de entrada, no mejoras futuras. Además, hoy nada impide que un empleado entusiasta suba datos reales antes de que seguridad opine: justo lo que el comité quiere evitar.

**Cómo cambiarla**
- Dos carriles explícitos. «Evaluación» (datos de ejemplo o no sensibles, sin conexiones reales, duración fija, pensado para que lo prueben varias personas del comité) y «Producción» (se activa cuando la empresa confirma el alta: contrato aceptado y un responsable de seguridad nombrado).
- Un «paquete para la revisión» descargable desde la propia cuenta: respuestas a cuestionario estándar, subprocesadores, retención, lista de controles y sus brechas, sin promesas.
- La landing cambia de «listo en cinco minutos» a «tu primera tarea en minutos, con datos de ejemplo; el despliegue real, por fases». La promesa de velocidad se mantiene solo para el primer valor, no para la adopción.
- Decisión del dueño — requiere su visto bueno: con SOC 2, pentest, región y respaldo externo inexistentes, el primer cliente realista no es un gigante regulado sino un corporativo mediano o un departamento sin datos regulados. La meta «mayor proveedor para gigantes» es de largo plazo y esta secuencia debe ser explícita.
- Tamaño: M (estado de la organización, textos, paquete de revisión). Archivos: `landing/index.html`, `landing/i18n.js`, `backend/internal/auth/*` (estado de organización), `frontend/src/lib/i18n/es.json`, `landing/confianza/*`.

**Gravedad: alta.**

---

## 2. Un plan por tarjeta con tope de 50 personas y 20 agentes para una empresa de miles

**Qué asumimos**
- El catálogo de planes es Gratis, Pro y Max. Asientos: Gratis 10, Pro 10, Max 50. Agentes: 20 en todos, porque «a new office already has 7… every plan gets the full office (20)» (`backend/internal/policy/plans.go:66-74`; `backend/internal/api/roles.go:17`, `maxAgentsPerOrg = 20`). No existe un plan corporativo (`policy/plans_test.go:42` comprueba que `enterprise` no es un plan válido). La IA tiene un tope mensual de 1 a 45 USD por organización.
- La landing aún dice «2 personas» para Gratis (`landing/index.html:508`) mientras el código dice 10: ni siquiera coinciden.
- `CLAUDE.md` dice «cientos de personas y de agentes» y subdepartamentos; el modelo comercial sigue pensado para un equipo de 10 a 50.

**Cómo funciona en realidad**
Un corporativo no compra con tarjeta ni con un plan de lista. Negocia un contrato anual o plurianual con orden de compra, factura, condiciones de pago, volumen y presupuesto aprobado por finanzas. Los agentes no son 20: son decenas por departamento. El presupuesto de IA lo reparte finanzas por área (centro de costos), no un tope único.

**Evidencia**
- [LevelPath, cuánto debe durar una compra de software corporativo](https://www.levelpath.com/blog/how-long-should-an-enterprise-software-purchase-take) y [Pedowitz](https://www.pedowitzgroup.com/how-long-are-enterprise-software-journeys): contratación y compras como etapa más larga.
- La [guía de Microsoft para desplegar Copilot](https://www.microsoft.com/insidetrack/blog/microsoft-365-copilot-for-executives-sharing-our-deployment-and-adoption-journey-at-microsoft/) describe un despliegue a más de 300.000 personas por fases: la unidad de compra es la empresa, no un asiento suelto.

**Por qué nuestra lógica es incorrecta**
Un tope de 50 asientos y 20 agentes hace imposible el despliegue de cualquier corporativo sin que alguien en el servidor edite un número a mano. Es la contradicción más visible entre lo que decimos que somos (CLAUDE.md) y lo que el producto permite.

**Cómo cambiarla**
- Plan «Corporativo por contrato»: asientos, agentes y bolsa de IA los fija el contrato por organización; facturación por factura y orden de compra, no por tarjeta; el presupuesto de IA es una bolsa de empresa repartida por departamento (la jerarquía de presupuestos que ya existe baja por el árbol).
- Los planes de lista (Gratis/Pro/Max) quedan como evaluación o piloto, no como forma de comprar el producto.
- Corregir la inconsistencia de la landing.
- Decisión del dueño — requiere su visto bueno: modelo de precio corporativo (por persona, por agente, por consumo o mixto).
- Tamaño: M (modelo de límites por organización) a L (facturación por contrato). Archivos: `backend/internal/policy/plans.go`, `backend/internal/api/billing.go`, `backend/internal/api/roles.go`, `landing/index.html`.

**Gravedad: alta.**

---

## 3. La prueba de 24 horas con seis departamentos no se parece a lo que un corporativo hace para decidir

**Qué asumimos**
- «Probar sin registrarte» crea en un clic una empresa de ejemplo con RR. HH., Ventas, Contabilidad, Legal, Compras y Atención al cliente, y una sola persona la usa durante 24 horas (`backend/internal/auth/trial.go:33`, `DefaultTrialTTL = 24h`; `backend/internal/api/teams.go:524-560`, `provisionTrialCompany`; texto `trial.body` en `frontend/src/lib/i18n/es.json:44`).
- La demostración es de amplitud: todos los departamentos a la vez.

**Cómo funciona en realidad**
Una evaluación corporativa es un piloto: uno o dos casos de uso, en uno o dos departamentos, con un grupo acotado de personas, semanas de duración y criterios de éxito definidos de antemano. La guía de Microsoft despliega por fases: un grupo técnico, luego un par de áreas de negocio, luego las áreas que dan soporte o aprueban el uso (soporte, RR. HH., legal, seguridad y comités de empresa) y después toda la empresa. Los pilotos de IA que no definen criterios de éxito no pasan a producción; una estimación de terceros dice que solo entre el 15 % y el 20 % de las pruebas de concepto de IA llegan a producción (cifra débil, de un resumen de analistas).

**Evidencia**
- [Microsoft Inside Track, despliegue de Copilot](https://www.microsoft.com/insidetrack/blog/microsoft-365-copilot-for-executives-sharing-our-deployment-and-adoption-journey-at-microsoft/): fases 0 a 3, comités de empresa, seguridad y legal incorporados desde el principio, campeones por cohorte.
- [Insight Partners, vender IA a compradores corporativos](https://www.insightpartners.com/wp-content/uploads/2025/06/Insight-Partners-Selling-AI-to-Enterprise-Buyers.pdf) y [a16z](https://a16z.com/need-for-speed-in-ai-sales-ai-doesnt-just-change-what-you-sell-it-also-changes-how-you-sell-it/): los pilotos que convierten son cortos y con criterios de éxito explícitos.

**Por qué nuestra lógica es incorrecta**
Veinticuatro horas y una sola persona no permiten que lo evalúen el CISO, el DPO y el patrocinador, ni medir nada. Mostrar seis departamentos sin datos propios enseña que el producto «tiene de todo», pero no responde a la pregunta del comité: «¿mejora este proceso concreto nuestro?».

**Cómo cambiarla**
- La prueba de 24 horas queda como demostración rápida. Se añade un «Piloto»: la empresa elige uno o dos departamentos y uno o dos casos de uso, define una métrica de éxito por caso (volumen, tiempo de ciclo, calidad, no ahorro de personas) y una fecha de cierre; al terminar, el patrocinador recibe un informe de piloto con esas métricas y lo que falta para pasar a producción.
- El panel de adopción se ordena alrededor de ese piloto: personas invitadas, activas, solicitudes terminadas, tiempo de decisión de aprobaciones, por caso de uso.
- Tamaño: M. Archivos: `backend/internal/api/direction_adoption.go`, `backend/internal/api/teams.go` (alta del piloto), `backend/internal/auth/trial.go`, pantallas de dirección.

**Gravedad: alta.**

---

## 4. Las personas llegan por enlace de invitación y el departamento no viene de su sistema de identidad

**Qué asumimos**
- El dueño invita a líderes y empleados «por correo», pero la invitación es un enlace que se comparte a mano: «Comparte cada enlace con su persona» (`es.json:5708`; `backend/internal/auth/invitations.go:19-20`, «no e-mail is sent by the server yet»). Cada invitación ocupa un asiento hasta que se acepta o caduca (`es.json:5694`).
- El alta guiada crea agentes por profesión y coloca a la persona en un departamento (`backend/internal/api/teams.go:84-110`, `provisionMember`).
- SCIM y SSO sí existen (OpenID Connect, dominios verificados, SCIM 2.0: `docs/architecture/identity.md`), pero SCIM solo mapea tres grupos que equivalen a roles `admin`, `member` y `viewer` (`backend/internal/scim/service.go:367-435`). No lee departamento, centro de costos ni jefe directo. SAML no existe (documento de seguridad de la landing).
- La academia enseña SCIM como una más de las medidas que debe aprender el dueño (`frontend/src/content/capacitacion/direccion.json`, unidad `scim-altas-y-bajas`).

**Cómo funciona en realidad**
En un corporativo el sistema de identidad (Okta, Entra ID) y el sistema de personal son la fuente de verdad. Nadie reparte enlaces a 5.000 personas: se asigna la aplicación a grupos del directorio y las cuentas aparecen y desaparecen solas. El departamento llega como atributo del usuario (extensión empresarial de SCIM: `department`, `costCenter`, `manager`), y con «Group Push» solo viajan el nombre del grupo y sus miembros: no atributos del grupo. Muchas revisiones de seguridad exigen SAML. La baja de una persona la dispara RR. HH., no el administrador de la aplicación.

**Evidencia**
- [Okta, Group Push solo envía nombre y miembros](https://support.okta.com/help/s/article/okta-push-group-does-it-support-custom-group-attribute-for-group-push-mapping) y [guía de Robin con `department`, `costCenter`, `division`](https://support.robinpowered.com/hc/en-us/articles/360000309166): el departamento va por el mapeo de atributos del usuario, no por el grupo.
- [Documentación SCIM de Sentry](https://docs.sentry.io/organization/authentication/sso/okta-sso/okta-scim/) y [Contrast](https://docs.contrastsecurity.com/en/scim-2-0-with-okta.html): los grupos empujados no traen permisos; el administrador de la aplicación los configura.

**Por qué nuestra lógica es incorrecta**
Con SCIM actual, cada persona aparece con un rol pero sin departamento: alguien tiene que ubicarla a mano, uno por uno, y el árbol de departamentos que define qué ve cada líder no se alimenta del directorio. Para 5.000 personas, el «cada persona entra directamente en su nivel» de `CLAUDE.md` no se cumple sin trabajo manual. Y como el árbol cambia con reorganizaciones, la copia manual queda obsoleta en semanas.

**Cómo cambiarla**
- Mapeo de identidad a organigrama: el administrador define reglas «grupo o atributo del directorio → departamento y rol», y «jefe directo → líder». Quien llega sin regla queda en «sin asignar», sin agentes y sin acceso a datos de ninguna oficina, y se avisa a quien administra.
- La baja por SCIM debe pasar la oficina y los agentes de esa persona a su líder, no dejarlos huérfanos (ya hay desvinculación de agentes a revisar en `agent_lifecycle.go`).
- Los agentes por profesión (`provisionMember`) no se crean por cada persona en una carga masiva: se crean por departamento o puesto, una vez.
- SAML pasa de «no existe» a requisito de revisión (consulta a clientes reales antes de decidir si va antes que otras funciones).
- Las invitaciones por enlace se quedan para el piloto y los externos; el corporativo entra por identidad.
- Tamaño: L. Archivos: `backend/internal/scim/*`, `backend/internal/sso/*`, `backend/internal/api/teams.go`, `backend/internal/orgchart`, pantallas de identidad en ajustes.

**Gravedad: alta.**

---

## 5. «Dirección» es una sola persona que hace todo; en un corporativo esos pasos son de cinco áreas distintas

**Qué asumimos**
- Dirección = «dueño y administradores» y se les asignan juntos: dominio verificado, SSO, MFA, SCIM, roles, aprobaciones, gasto de IA, retención de datos, proveedores de modelos, conexiones y auditoría (`CLAUDE.md`; `frontend/src/content/capacitacion/direccion.json:6-12`, una ruta de 4 horas para la misma persona).
- Hay cuatro roles fijos (owner, admin, member, viewer), sin roles personalizados; un admin solo puede asignar member y viewer; quien registró la cuenta es el dueño (`landing/confianza/seguridad/index.html`, sección Roles y permisos).
- El «líder de departamento» es una designación sobre un departamento, no un rol del sistema.

**Cómo funciona en realidad**
Esos pasos los hacen áreas distintas y cada una pide separación de funciones:
- Identidad (dominios en DNS, SSO, SCIM, MFA, cierre de sesiones): TI y seguridad. El registro DNS lo toca el equipo de redes, no el patrocinador.
- Retención, retención legal, exportación, proveedores de IA permitidos, subprocesadores: legal y DPO. Piden acceso de lectura a auditoría, no de administración.
- Presupuesto de IA y centros de costos: finanzas.
- Qué casos de uso se aprueban, con qué riesgo y qué agentes pasan a producción: un comité de gobierno de IA (patrocinador ejecutivo más TI, cambio y riesgo, según la guía de Microsoft).
- Organigrama, formación y comunicación: RR. HH. y cambio organizacional.
Quien «registró la cuenta» suele ser un champion de TI o negocio, no el responsable final de nada de lo anterior.

**Evidencia**
- [Microsoft, guía de adopción de Copilot](https://www.microsoft.com/en-us/microsoft-365/copilot/copilot-adoption-guide): consejo de IA con patrocinador ejecutivo, TI, cambio y riesgo.
- [Microsoft Inside Track](https://www.microsoft.com/insidetrack/blog/microsoft-365-copilot-for-executives-sharing-our-deployment-and-adoption-journey-at-microsoft/): seguridad, legal y comité de empresa participan desde el principio.
- [Delinea, preguntas de evaluación de proveedores de IA](https://delinea.com/blog/essential-ai-questions-for-vendor-security-assessments): la revisión se reparte entre seguridad, privacidad y gestión de proveedores.

**Por qué nuestra lógica es incorrecta**
Con una sola figura «Dirección» y roles fijos, o se da poder de administrador total a quien solo debería leer auditoría (legal, auditoría interna), o se bloquea a quien necesita configurar solo identidad (TI). Ningún CISO acepta que quien aprueba casos de uso sea también quien configura SSO y paga la factura.

**Cómo cambiarla**
- Pasar de «Dirección» a funciones: Seguridad y TI (identidad, conexiones, interruptor de emergencia), Cumplimiento (retención, exportación, auditoría de solo lectura, proveedores de IA), Finanzas (presupuestos), Gobierno de IA (aprueba pasar un agente a producción y su nivel de autonomía) y Responsable de la cuenta (contrato y personas). Pueden implementarse como permisos asignables en lugar de roles personalizados abiertos.
- La ruta de formación «Administración de la empresa» se divide por función (cada persona estudia solo su parte).
- Lo que se queda: los tres niveles de vista (empleado, líder, dirección) y que el servidor decida lo visible.
- Decisión del dueño — requiere su visto bueno: `CLAUDE.md` define «Dirección» como dueño y administradores; esta decisión se corrige a «funciones de gobierno».
- Tamaño: L. Archivos: `backend/internal/auth/rbac.go`, `backend/internal/governance`, `frontend/src/content/capacitacion/direccion.json`, pantallas de administración.

**Gravedad: alta.**

---

## 6. Medir quién usa la IA por nombre es, en muchos países, vigilancia que requiere pacto con la representación de los trabajadores

**Qué asumimos**
- El panel de adopción de Dirección y de cada líder muestra «{n} personas aún no han empezado» y descarga un CSV con el nombre de cada persona (`frontend/src/lib/i18n/es.json:8395`, `:8404`; `backend/internal/api/direction_adoption.go:11-16`, que lee la pista de auditoría de «chat.turn» y «request.created»). El informe de uso por persona del gobierno y el panel «Mi equipo» de la academia (progreso y último intento de examen por persona, CSV) siguen la misma idea (`backend/internal/api/academy.go:20-22`; `docs/architecture/governance.md`, informe `by=person`).
- Ninguna pantalla informa al empleado de que su uso queda registrado y puede aparecer en un listado con su nombre.

**Cómo funciona en realidad**
En Alemania, un sistema técnico capaz de vigilar conducta o rendimiento exige acuerdo del comité de empresa (§ 87 apdo. 1 n.º 6 BetrVG), aunque no esté pensado para vigilar; basta con que pueda. Un primer fallo de Hamburgo dijo que usar ChatGPT por voluntad propia desde el navegador no lo activa, pero es una sentencia de primera instancia y no cubre una plataforma del empleador que registra por persona. Algo parecido, con otras leyes, ocurre en Francia, Países Bajos, Italia y España (derecho de información a la representación de los trabajadores). En todos los casos, el RGPD pide base legal e información al empleado para un tratamiento que lista a personas por su uso. Microsoft involucra a los comités de empresa en la fase de apoyo, antes del despliegue general.

**Evidencia**
- [Orrick, IA y codeterminación alemana](https://orrick.com/en/Insights/2024/09/AI-and-German-Co-Determination-What-Employers-Need-to-Know) y [Covington, derechos del comité de empresa en proyectos de IA (2026)](https://www.cov.com/-/media/files/corporate/publications/2026/07/works-council-rights-in-ai-implementation-projects.pdf): la capacidad objetiva de vigilar basta; la tarea de cambios menores también requiere acuerdo; riesgo alto si se actúa sin él, incluyendo suspensión de la herramienta.
- [Bird & Bird, primera sentencia sobre IA y comité de empresa](https://cm.twobirds.com/en/insights/2024/germany/erstes-urteil-zu-rechten-des-betriebsrats-bei-einsatz-von-kuenstlicher-intelligenz): matiz del caso Hamburgo.
- [Microsoft Inside Track](https://www.microsoft.com/insidetrack/blog/microsoft-365-copilot-for-executives-sharing-our-deployment-and-adoption-journey-at-microsoft/): los comités de empresa moldearon la comunicación en Europa.
(Las fuentes son de despachos de abogados; la lectura jurídica concreta de cada país debe validarla un abogado laboral.)

**Por qué nuestra lógica es incorrecta**
El panel responde a la pregunta «¿quién no está usando?» como si fuera neutral. Para la empresa europea o latinoamericana con sindicato o representación, es una herramienta de control individual y puede bloquear el despliegue entero. Además, las métricas por persona crean el efecto contrario al deseado: la gente teme usar el chat con consultas personales.

**Cómo cambiarla**
- Por defecto, todo agregado por departamento, con un mínimo de personas (por ejemplo, no mostrar grupos de menos de diez). Los listados con nombre se activan solo si la empresa confirma en ajustes que tiene base legal y, cuando aplica, acuerdo con la representación; esa confirmación queda en la auditoría.
- «Aún no han empezado» se resuelve con un recordatorio que el sistema envía a quien no ha entrado, sin que el líder vea quién es.
- Aviso al empleado, en su primer ingreso, de qué se registra y quién puede verlo.
- Se conserva la decisión del dueño de no mostrar «ahorro de personas»: coincide con esto. Lo que falta es la métrica operativa por caso de uso para el patrocinador (ver error 3).
- Tamaño: M. Archivos: `backend/internal/api/direction_adoption.go`, `backend/internal/api/academy.go`, `backend/internal/governance`, `es.json`.

**Gravedad: alta** en la Unión Europea y países con representación laboral fuerte; media en el resto.

---

## 7. Examen y certificado del proveedor para todo empleado: se copió el modelo de formación de otro producto

**Qué asumimos**
- Tres rutas con certificación, incluida «Usuario certificado de mymlflow Oficinas» para el empleado de a pie: examen de 30 preguntas, 60 minutos, aprobado con 80 %, reintento a las 24 horas, certificado público con código verificable, y panel «Mi equipo» con CSV (`docs/superpowers/specs/2026-12-06-capacitacion-y-certificaciones-design.md`; `backend/internal/api/academy.go:20-28`).
- El origen fue una petición del dueño: «cópialos» (la academia de sus otros dos productos y el esquema de Azure), en el mismo documento, líneas 3-4.
- Un empleado debe hacer una ruta de unas tres horas para estar formado (`frontend/src/content/capacitacion/empleado.json`).

**Cómo funciona en realidad**
Las certificaciones de Microsoft, Salesforce o ServiceNow son para quien administra, desarrolla o implanta la plataforma, es decir, para administradores y socios. Al empleado final se le da formación breve integrada en el flujo de trabajo, comunicación, campeones y sesiones en vivo en su idioma y huso horario; Microsoft usó sesiones en vivo, guías rápidas y lecciones en su plataforma de aprendizaje, y avisa de que «para muchos la IA es emocional». La formación corporativa se registra en el sistema de aprendizaje de la empresa, no en el del proveedor.
Sobre la obligación europea de alfabetización en IA (artículo 4 del Reglamento de IA, aplicable desde febrero de 2025): la Comisión aclara que no exige medir el conocimiento de los empleados. La propuesta «ómnibus digital» de noviembre de 2025 la modificaba y no pude confirmar con el Diario Oficial la redacción vigente a hoy (una fuente dice que ya se publicó y entró en vigor en julio de 2026; otra la trata como propuesta). Lo que una empresa necesitará, en cualquier versión, es poder demostrar que tomó medidas de formación, no un examen de nota.

**Evidencia**
- [Comisión Europea, preguntas y respuestas sobre alfabetización en IA](https://digital-strategy.ec.europa.eu/en/faqs/ai-literacy-questions-answers): no obliga a medir los conocimientos.
- [IAPP, cambios a la alfabetización en el Reglamento](https://iapp.org/news/a/eu-ai-act-literacy-changes-may-complicate-more-than-simplify-compliance) y [Cuatrecasas, ómnibus de IA](https://www.cuatrecasas.com/en/portugal/technology-digital-media/art/proposal-amend-ai-act-digital-omnibus): estado de la reforma (verificar en el Diario Oficial antes de citarlo al cliente).
- [Microsoft Inside Track](https://www.microsoft.com/insidetrack/blog/microsoft-365-copilot-for-executives-sharing-our-deployment-and-adoption-journey-at-microsoft/): formación localizada en vivo, material autoguiado, campeones, comunicación previa y posterior al lanzamiento.

**Por qué nuestra lógica es incorrecta o insuficiente**
Un examen con nota para el empleado de base es fricción que el comité de cambio no pedirá y que RR. HH. no aceptará como condición de uso. Lo que la empresa necesita es otra cosa: un material corto que pueda poner en su propio sistema de formación, un registro de quién lo completó (como prueba de las medidas de alfabetización) y apoyo a los campeones. La certificación sí tiene sentido para administradores y para integradores y socios que implantarán el producto. Y al hacerla pública con nombre y apellido, se suma el problema del error 6.

**Cómo cambiarla**
- Empleado: módulo corto de 20 a 30 minutos sin nota y con constancia de finalización (fecha y versión del contenido) exportable como prueba de formación. Líder: guía del campeón, con el kit para la oleada de su departamento. Administradores y socios: certificación con examen, que se queda.
- Contenido exportable a otro sistema de formación y disponible en pt/en (hoy el contenido está solo en español, tres idiomas en la interfaz: la empresa multinacional lo necesita ya).
- El panel «Mi equipo» muestra porcentajes por departamento; el listado con nombre sigue las reglas del error 6.
- Decisión del dueño — requiere su visto bueno: reorientar la academia que pidió copiar; se conserva el motor de exámenes para la certificación de administradores.
- Tamaño: M. Archivos: `frontend/src/content/capacitacion/empleado.json`, `backend/internal/academy`, `backend/internal/api/academy.go`.

**Gravedad: media.**

---

## 8. Se despliega a «todas las oficinas» a la vez; no existe la oleada ni el criterio para pasar de una a otra

**Qué asumimos**
- La prueba y el alta crean los departamentos en bloque, cada uno con su paquete, y la landing dice «sumas una oficina por departamento» (`backend/internal/api/teams.go:524-560`; `landing/index.html:519`; `docs/competitive-review-2026-12-corporativo.md`, mejora «departamentos listos»).
- El panel de adopción trata a todo el que tiene acceso y no ha empezado como pendiente (`es.json:8393-8395`); no hay estado «este departamento entra en la oleada 2».
- La preparación de un departamento (qué datos puede tocar, quién es su campeón, qué casos de uso) no se pide en ningún paso.

**Cómo funciona en realidad**
El despliegue es por oleadas: un grupo piloto, luego áreas elegidas, luego el resto, y cada oleada tiene campeones propios, comunicación previa, formación y su responsable de negocio. Cada salto de una oleada a la siguiente lo decide un comité con los resultados de la anterior. La guía de Microsoft recomienda resolver antes la gobernanza de datos, porque la herramienta hereda los permisos existentes: una oficina con datos mal clasificados no debe entrar todavía.

**Evidencia**
- [Microsoft Inside Track](https://www.microsoft.com/insidetrack/blog/microsoft-365-copilot-for-executives-sharing-our-deployment-and-adoption-journey-at-microsoft/): oleadas, campeones dedicados por cohorte, patrocinadores.
- [Guía de adopción de Copilot](https://www.microsoft.com/en-us/microsoft-365/copilot/copilot-adoption-guide): consejo de IA, campeones identificados por el consejo, jefes o el panel de uso.

**Por qué nuestra lógica es incorrecta**
Un departamento «sin empezar» por decisión de la oleada aparece igual que uno que rechaza el producto, y el panel empuja a Dirección a presionar a quien todavía no debe entrar. Sin estado de oleada, tampoco hay a quién preguntar «¿está lista Contabilidad?».

**Cómo cambiarla**
- Cada departamento tiene un estado: «No incluido», «En piloto», «En despliegue», «En marcha», con fecha prevista, campeón nombrado y casos de uso. El panel de adopción solo mide a quien está en despliegue o en marcha.
- Antes de pasar a «En despliegue», una lista de preparación breve: responsable, campeón, casos de uso, nivel de datos permitido y aviso a la representación de los trabajadores si aplica.
- Tamaño: M. Archivos: `backend/internal/orgchart`, `backend/internal/api/direction_adoption.go`, pantalla de Oficinas.

**Gravedad: media.**

---

## Lo que sí está bien entendido

- El centro de confianza describe el estado real, incluidas las brechas, en vez de prometer certificaciones: es lo que un equipo de seguridad valora y evita el rechazo por engaño.
- El acceso por dominio verificado, SSO con OpenID Connect y SCIM con baja que cierra sesiones, y que SCIM nunca otorgue el rol de propietario, están en línea con cómo un corporativo gestiona identidades (el defecto está en lo que falta, no en lo que hay: error 4).
- Que la vista presente y el servidor decida el acceso, y que un departamento privado muestre solo conteos, respeta la separación que piden las empresas con áreas sensibles.
- No presentar «ahorro de personas» en las pantallas es prudente ante los comités de empresa (ver error 6).

## Preguntas para el dueño

1. **Secuencia de cliente:** ¿aceptas que el primer cliente realista es un corporativo mediano o un departamento sin datos regulados, hasta tener SOC 2, prueba de penetración, región elegible y copias fuera del servidor? (error 1)
2. **Modelo de compra corporativo:** ¿contrato anual con factura y orden de compra, y por qué unidad se cobra (persona, agente, consumo)? (error 2)
3. **«Dirección» como funciones:** ¿cambias la definición de `CLAUDE.md` para repartir la administración en Seguridad/TI, Cumplimiento, Finanzas y Gobierno de IA? (error 5)
4. **Medición por nombre:** ¿se vuelve agregada por defecto, con listados con nombre solo cuando la empresa confirma su base legal? (error 6)
5. **Academia:** ¿reorientas el examen para empleados a un módulo corto con constancia, y dejas la certificación para administradores y socios? (error 7)
6. **SAML:** ¿lo pedimos solo cuando un cliente real lo exija, o es requisito previo para vender a grandes? (error 4)
