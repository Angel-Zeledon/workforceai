# Auditoría de negocio: datos, conocimiento, memoria y privacidad

Fecha: 2026-12-07. Área: dónde vive el conocimiento de un corporativo, cómo se protege y cuánto tiempo se guarda. Es una auditoría de lógica de negocio: no revisa código ni infraestructura. Solo hay hallazgos donde la app de verdad asume algo (con archivo y línea). Las fuentes web son resúmenes de búsqueda: marco como [no verificado] lo que no pude confirmar en el texto oficial.

Resumen en una frase: la app está muy bien construida para **guardar y aislar archivos dentro de sí misma**, pero un corporativo grande no guarda su conocimiento ahí, no lo protege por carpeta de departamento y no lo borra con un solo número para todo.

---

## 1. El conocimiento ya vive en otros sistemas, con sus propios permisos, y la app supone que se sube o se copia

**Gravedad: alta. Tamaño: L. Toca una decisión del dueño (regla v1 «sin integraciones de un proveedor»): requiere su visto bueno.**

**Qué asumimos**
- Que el saber de un departamento son los archivos que alguien sube o que llegan por un enlace público, un buzón de datos o una base de datos de solo lectura. Cada departamento tiene su carpeta `/Offices/<oficina>` (`docs/architecture/drive.md:15` y `:18`); las entradas son subir a mano, buzón, enlace público y consulta SQL (`docs/architecture/data-inboxes.md:1-8`, `docs/architecture/link-imports.md`, `docs/architecture/database-sources.md:18`).
- La importación por enlace solo descarga de direcciones públicas (guarda de red en `link-imports.md`, y `frontend/src/lib/i18n/es.json:5481`): un SharePoint, un Confluence o un Drive de la empresa, que están detrás de login, no son «un enlace que devuelve datos».
- La regla v1 (CLAUDE.md, «sin integraciones de un proveedor concreto») deja a SharePoint/OneDrive, Google Drive, Confluence, SAP y Salesforce fuera de la primera versión.
- Lo que ve la persona: una pantalla Archivos vacía que hay que llenar. El agente de RR. HH. contesta con lo que alguien subió, aunque sea una política vieja.

**Cómo funciona en realidad**
- En un corporativo, las políticas viven en SharePoint o Confluence, los contratos en un gestor documental, y los datos de negocio en SAP, Workday o Salesforce. Esos sistemas son el «sistema de registro»: ahí está la versión vigente y ahí están los permisos.
- Las plataformas de IA para empresas no copian y reorganizan: indexan el contenido **junto con sus permisos** (listas de acceso, grupos) y los comprueban en cada consulta. Glean lo documenta así; Microsoft Copilot solo usa lo que el usuario ya puede abrir en Microsoft 365. Copiar archivos a otra carpeta rompe esa cadena: la copia nueva ya no sabe quién podía ver el original ni si fue reemplazado.
- Una copia subida a mano se queda vieja. Un agente que contesta «¿cuántos días de vacaciones tengo?» con la política de hace dos años es peor que no contestar.

**Evidencia**
- Glean, permisos del sistema de origen en la indexación y comprobados en cada consulta: https://developers.glean.com/cookbook/permissions-aware-retrieval y https://docs.glean.com/security/security-principles. Un análisis independiente advierte que los permisos copiados pueden ir con retraso respecto al origen: https://dope.security/post/glean-ai-search-oversharing-governance
- Microsoft: Copilot usa el control de acceso y las etiquetas que ya existen y solo lo que el usuario ya puede abrir: https://learn.microsoft.com/copilot/plan/architecture-data-protection-auditing
- Conectores a SharePoint, Drive y Confluence como forma estándar de dar conocimiento a agentes (Freshservice, Oracle AI Agent Studio): https://support.freshservice.com/support/solutions/articles/50000013884-connect-your-apps ; https://docs.oracle.com/en/cloud/saas/fusion-ai/aiaci/supported-content-sources.html
- Dato que no encontré: una fuente que diga con todas las letras «las empresas no copian documentos». Es inferencia mía a partir de que todos los vendedores resuelven con conectores y permisos heredados [no verificado].

**Por qué nuestra lógica es incorrecta o insuficiente**
- «Todos sus agentes pasan por nosotros» no implica «todos sus archivos pasan por nosotros». Ningún comité de seguridad de un corporativo va a autorizar que se duplique la intranet en una herramienta nueva y se mantenga a mano.
- La regla v1 está pensada para no atar el producto a un proveedor, pero en la práctica deja al corporativo sin la forma normal de conectar su conocimiento. Sin una vía para leer **en vivo y con los permisos de la persona** lo que ya existe, el producto solo sirve para archivos nuevos que nacen aquí.
- Es una decisión del dueño y puede ser correcta como orden de entrega, pero no como estado final: hay que decirlo claramente al vender.

**Cómo cambiarla (propuesta)**
- Mantener la regla de no atarse a un proveedor, pero cambiar el contrato: una **«fuente de conocimiento»** genérica (MCP o API de la empresa) que entrega el documento **junto con quién puede verlo** (lista de personas o grupos) y que se consulta con la identidad de quien pregunta. Si la fuente dice que Ana no puede ver el documento, el agente de Ana no lo usa ni lo cita.
- Cada documento de fuente externa se muestra como referencia con enlace al original y fecha de última lectura; no se copia a la carpeta del departamento, salvo que alguien lo guarde a propósito.
- Decisión que sí es del dueño: si M365/Google Drive pasan de «última fase» a «primera integración». Mi lectura: un corporativo que usa Microsoft 365 no va a pasar de la demostración sin esa conexión. Con Drive/Dropbox/OneDrive como última fase (memoria del dueño) se pierde la venta antes de llegar.
- Empleado: nada nuevo que hacer; el agente simplemente encuentra la política vigente. Líder: elige qué fuentes ve su departamento. Dirección: aprueba fuentes y ve qué agentes las leen.
- Archivos probables: `backend/internal/docindex/`, `backend/internal/memory/retrieve.go`, `backend/internal/connections/`, pantallas de Conexiones.

---

## 2. Un agente lee sistemas de registro con una sola credencial, no con los permisos de quien pregunta

**Gravedad: alta. Tamaño: M-L.**

**Qué asumimos**
- Un administrador crea la conexión (host, usuario, contraseña) y decide «qué agentes la usan» (`docs/architecture/database-sources.md:18-20`). El límite real, dice el propio documento, son los permisos del usuario de la base (`database-sources.md:92-93`).
- Para los archivos sí existe la regla «un agente nunca ve más que la persona para la que trabaja» (`person_no_access`, `docs/architecture/drive.md:18`). No encontré el equivalente en las conexiones: la concesión es por agente, no por persona.
- Lo que ve la persona: el empleado de Ventas pregunta al agente «financiero» y este responde con cualquier tabla que su credencial de lectura alcance.

**Cómo funciona en realidad**
- SAP, Oracle y los ERP autorizan por **usuario y rol** (qué sociedad, qué centro de costos, qué campos). Auditoría interna y los auditores externos esperan poder demostrar que cada consulta se hizo con los derechos de una persona concreta. Una cuenta técnica compartida con lectura amplia es justo el hallazgo típico de una auditoría de controles de acceso.

**Evidencia**
- El mismo patrón que Glean y Microsoft aplican: comprobar permisos del usuario, no del conector (ver enlaces del punto 1).
- Pendiente de verificar en código: si el tercer cerrojo (`person_no_access`) también se aplica a `db.query` y a `custom_api`. Si lo hace, este hallazgo baja a media y solo se corrige el texto.

**Por qué es incorrecto**
- Aislamos con mucho cuidado los archivos por departamento, pero el mismo dato, una vez que está en una tabla, se sirve a quien tenga acceso al **agente**. El aislamiento por oficina se salta por la puerta de la conexión.

**Cómo cambiarla**
- Regla: toda conexión a un sistema de registro declara cómo se identifica quien pregunta: (a) con la identidad de la persona (OAuth por usuario, que ya está en camino con «MCP OAuth»), o (b) con una cuenta técnica **de un solo departamento** y solo para agentes de ese departamento. La opción (b) para toda la empresa solo la puede crear Dirección y queda marcada como «amplia».
- Líder: ve qué conexiones usa su departamento. Dirección: ve las conexiones amplias en el registro.
- Archivos probables: `backend/internal/connections/`, `backend/internal/gateway/`, `docs/architecture/database-sources.md`.

---

## 3. Los datos se protegen por carpeta de departamento, no por sensibilidad del documento

**Gravedad: alta. Tamaño: M-L.**

**Qué asumimos**
- Que quién puede ver un archivo lo decide la carpeta: el departamento abierto o privado (`drive.md:18`). La única marca que existe es una lista libre de etiquetas (`backend/internal/drive/types.go:99`); no encontré niveles de sensibilidad en el código.
- «Datos que no se comparten» es un cuadro de texto de las instrucciones de la empresa: «Nunca compartas datos de nómina» (`es.json:7665`, `:7669`, `:7675`). Es una indicación al modelo, no un control. La propia pantalla dice que esas instrucciones no dan permisos (`rules.platformFirst`).
- Lo que ve la persona: el líder de RR. HH. escribe «no compartas nómina» y cree que quedó protegido.

**Cómo funciona en realidad**
- Los corporativos clasifican la información en niveles (público, interno, confidencial, restringido) y las reglas siguen la **etiqueta del documento**: quién lo abre, si puede salir de la empresa, si un modelo externo puede leerlo, cuánto se retiene. Microsoft lo hace con etiquetas de sensibilidad y políticas de prevención de pérdida de datos que Copilot respeta; si la etiqueta cifra el archivo, Copilot ni lo resume si el usuario no tiene el derecho.
- Un mismo departamento tiene documentos de niveles distintos: en RR. HH. conviven el manual de vacaciones (interno) y los expedientes disciplinarios (restringido). Una carpeta de departamento privada para todo, o abierta para todo, no representa eso.

**Evidencia**
- Copilot respeta etiquetas y DLP: https://learn.microsoft.com/en-us/training/modules/purview-ai-secure-copilot/sensitivity-labels-copilot ; https://learn.microsoft.com/en-us/purview/ai-m365-copilot-considerations
- Nuestra propia revisión competitiva lo reconoce como «parcial» (`docs/competitive-review-2026-12-corporativo.md`, fila 22).

**Por qué es incorrecto**
- La unidad de protección que usamos (el departamento) no es la que usa la empresa (el documento y su nivel). Con el modelo actual, un corporativo tiene que elegir entre sellar todo un departamento (y entonces nada se comparte) o dejarlo abierto (y entonces el expediente disciplinario lo lee quien entra).

**Cómo cambiarla**
- Cuatro niveles por carpeta (que los archivos heredan y se pueden subir de nivel), con efectos reales: quién lo ve dentro del departamento, si un agente lo puede leer, si puede ir a un modelo externo o a otro departamento, y qué retención le toca. El nivel «restringido» exige lista explícita de personas.
- Dirección define los niveles y su regla por defecto; el líder los asigna; el empleado ve una etiqueta en cada archivo y el motivo cuando algo no se le permite.
- «Datos que no se comparten» deja de ser texto libre y pasa a ser «estas carpetas son restringidas».
- Archivos probables: `backend/internal/drive/`, `backend/internal/docindex/`, `backend/internal/memory/`, `backend/internal/sanitize/`, pantalla Archivos.

---

## 4. Retención: un número para todos los archivos, cuando la ley y la auditoría piden plazos por tipo de documento

**Gravedad: alta. Tamaño: M-L.**

**Qué asumimos**
- La retención es una política de la organización con tres números: chats, archivos y auditoría (`backend/internal/governance/retention.go:15-31`; pantalla «Retención y datos», `es.json:3660`). Pisos de 30, 30 y 365 días, tope de 3650.
- Un solo valor de «archivos» se aplica a todos los archivos de todos los departamentos. La memoria de los agentes no tiene plazo propio (la retención solo cubre chats, archivos y auditoría).
- Lo que ve el administrador: «Retención de datos: 90 días» como política de la empresa.

**Cómo funciona en realidad**
- Un corporativo tiene un **calendario de conservación por tipo de documento y por país**, firmado por Legal, Finanzas y Cumplimiento. Los plazos los fija la norma, no la herramienta, y un documento puede tener varios plazos.
- Ejemplos de México (verificar el texto vigente): el Código de Comercio art. 46 pide conservar libros y documentación mercantil 10 años; el Código Fiscal art. 30 pide, como regla general, 5 años para la contabilidad [fuentes secundarias, no verificado contra el DOF]. Un contrato, una factura, un expediente laboral y un chat de ayuda tienen plazos muy distintos.
- El plazo suele empezar en un **evento** (fin del contrato, baja del empleado, cierre del ejercicio), no en la fecha en que se subió el archivo.

**Evidencia**
- Los calendarios de retención se definen por tipo de registro y requisito legal, y un registro puede tener varios plazos: https://www.techtarget.com/searchcontentmanagement/definition/records-retention-schedule
- Plazos mexicanos: https://sdv.com.mx/compendio/codigo-comercio/articulo-46/ y https://sdv.com.mx/compendio/codigo-fiscal/articulo-30/ (compendios, no el DOF).
- Estándar de referencia: ISO 15489 (gestión de registros); no leí el texto.

**Por qué es incorrecto**
- Con un solo número, o se pone «conservar siempre» (y desaparece la retención, justo lo que pide el reglamento de privacidad) o se pone un plazo que borra contratos y facturas antes de tiempo. Ningún responsable de cumplimiento firmaría una política de 90 días para «archivos» de Contabilidad y Ventas a la vez.
- La conservación legal, que sí está muy bien resuelta, es la excepción; la regla general es el plazo por tipo.

**Cómo cambiarla**
- La retención se define **por carpeta o clase de documento** (hereda por el árbol de departamentos; el más estricto de los plazos mínimos y el máximo permitido gana), con evento de inicio. Valor por defecto: el de la empresa, como hoy.
- Líder: propone el plazo de sus clases dentro de lo que Dirección permite. Dirección: aprueba el calendario y lo descarga para auditoría.
- Empleado: sin cambios.
- Incluir la memoria de agentes y los archivos importados en la retención (hoy no tienen reloj).
- Archivos probables: `backend/internal/governance/retention.go` y `pg.go`, `backend/internal/legalhold/`, pantalla «Retención y datos».

---

## 5. La memoria del empleado se presenta como «privada y controlada por él», y no lo es

**Gravedad: alta (por jurisdicción: sobre todo UE; media en LatAm). Tamaño: M. Decisión del dueño sobre /recordar y memoria personal (2026-12-07): requiere su visto bueno.**

**Qué asumimos**
- Que un interruptor del empleado resuelve la privacidad de lo que los agentes recuerdan de él: «Que mis agentes recuerden cosas de mí» (`es.json:8212`, `pmem.switch`), con leer, corregir y «Borrar todo» (`pmem.clear.ask`, `es.json:8231`: «No se puede deshacer»).
- Que esa memoria es del empleado y solo suya (`backend/internal/offices/notes.go:54-55`: leer y escribir solo si es la propia persona).
- Pero: la conservación legal cubre también la memoria y «la persona afectada no ve nada: sus eliminaciones parecen normales, pero lo conservado no se borra» (`es.json:8678`; `backend/internal/legalhold/legalhold.go:1-4`). Y la exportación completa de la organización incluye todas las tablas (`docs/architecture/drive.md:18`, `backend/internal/tenantdata/README.md`).
- No encontré qué pasa con la memoria personal cuando la persona sale de la empresa.

**Cómo funciona en realidad**
- La empresa es la responsable del tratamiento de datos de sus empleados. El empleado no puede ser el único control: su consentimiento, dado a su empleador, normalmente no se considera libre [criterio habitual del grupo de protección de datos europeo; no lo verifiqué en esta sesión].
- En Alemania, un sistema técnico capaz de vigilar conducta o rendimiento necesita acuerdo con el comité de empresa (BetrVG §87(1) nº 6); el Tribunal Federal de Trabajo lo interpreta ampliamente (basta la posibilidad). Un tribunal de Hamburgo dijo que usar ChatGPT en sí no lo activa, pero que si el empleador **accede a los datos de uso** el análisis cambia. En esa misma línea, una memoria que registra cosas sobre cada persona es un tratamiento que RR. HH. y Legal tienen que poder describir en el aviso de privacidad.
- Y en términos de verdad: decirle al empleado «se borra todo» cuando una retención legal lo conserva en secreto es una afirmación falsa que la empresa tendría que justificar. Mantener el contenido en una investigación es legítimo; lo que no se sostiene es el mensaje.
- Microsoft tiene el mismo hueco (la retención no cubre la memoria de Copilot) y lo está corrigiendo; ver nota en `competitive-review-2026-12-corporativo.md` punto 4.

**Evidencia**
- Co-determinación y herramientas de IA: https://www.cov.com/en/news-and-insights/insights/2026/07/works-council-rights-in-ai-implementation-projects ; https://orrick.com/en/Insights/2024/09/AI-and-German-Co-Determination-What-Employers-Need-to-Know. Resumen de bufetes, sin leer las sentencias.
- Retención y memoria de Copilot: https://learn.microsoft.com/en-us/purview/retention-policies-copilot (la memoria queda fuera de las políticas) y https://office365itpros.com/2026/10/26/copilot-retention-policies-update/ (anuncio de soporte futuro).
- Solicitudes de acceso y cancelación de datos personales en México, nueva LFPDPPP en vigor desde 2025-03-21: https://www.diputados.gob.mx/LeyesBiblio/pdf/LFPDPPP.pdf. No pude confirmar el plazo exacto de respuesta [no verificado].

**Por qué es incorrecto**
- Mezcla dos cosas distintas: **preferencias de trabajo** («responde corto») que sí son del empleado, y **conocimiento sobre personas y trabajo** (lo que el agente aprende de una queja, un desempeño, un cliente) que la empresa tiene que poder gobernar. Hoy ambas viven en el mismo interruptor.

**Cómo cambiarla**
- Separar en la pantalla y en la regla: «Mis preferencias» (del empleado, interruptor, borrar) y «Conocimiento de trabajo» (del departamento, con plazo y conservación legal).
- Dirección puede **apagar la memoria personal por país o por departamento** (acuerdos con comité de empresa) y lo ve el empleado.
- El texto de «Borrar todo» dice la verdad cuando hay una retención: «Se borró de tu vista; la empresa puede conservar una copia por obligación legal». No hace falta decir cuál asunto.
- Regla de baja: al salir una persona, sus preferencias se borran y el conocimiento de trabajo pasa al departamento.
- Aviso de privacidad descargable que describe qué se recuerda, para qué y quién puede leerlo (RR. HH. y Legal lo piden antes de autorizar).
- Archivos probables: `backend/internal/offices/notes.go`, `backend/internal/scim/service.go` (baja), `frontend/src/lib/i18n/es.json` (`pmem.*`, `legal.hold.effect`), pantalla «Lo que recuerda tu agente».

---

## 6. La conservación legal se implementó como una función técnica; en la práctica es un proceso de Legal

**Gravedad: media. Tamaño: M.**

**Qué asumimos**
- Que basta con que el dueño o un administrador abra una conservación por persona, departamento o toda la empresa, y que la persona no se entere (`legalhold.go:1-4`, `es.json:8678`). La búsqueda y exportación para el área legal es solo del dueño, que puede delegar en un administrador (`es.json:8694`; `backend/internal/governance/http.go:33-34`).

**Cómo funciona en realidad**
- Una conservación legal es sobre todo un **aviso escrito de Legal a los custodios** (las personas que tienen la información), con acuse de recibo y recordatorios periódicos, más una orden a TI para detener los borrados automáticos. La preservación técnica es el complemento, no el sustituto; en el caso Zubulake se estableció la práctica de la orden escrita. Cuando los custodios no se enteran, la empresa no puede demostrar que cumplió su deber ni que los custodios la entendieron.
- Se abre por **asunto** (un litigio con varios custodios, sistemas y fechas), no por persona suelta, y se cierra por asunto.
- La llevan Legal o Cumplimiento, no TI ni el dueño de la cuenta.

**Evidencia**
- Aviso escrito, TI y RR. HH. enterados, seguimiento de acuses: https://legal.thomsonreuters.com/en/insights/articles/litigation-holds-what-in-house-counsel-need-to-know ; https://www.exterro.com/resources/blog/5-best-practices-for-managing-legal-holds ; https://www.findlaw.com/legal/technology/ediscovery-guide/implementation-considerations.html (blogs de vendedores y bufetes).
- Google y Microsoft ofrecen retención legal en sus herramientas de cumplimiento (`competitive-review-2026-12-corporativo.md`, filas 4 y 13).

**Por qué es insuficiente**
- Lo bueno (nada se borra, ni la memoria) es más de lo que ofrecen los grandes. Lo que falta es lo que hace que la conservación valga ante un juez y ante RR. HH.: aviso, asunto, y un responsable que no sea administrador de toda la plataforma. Para darle el permiso a Legal hoy hay que hacerlo administrador, con acceso a agentes, gasto y configuración.
- Es una decisión que la empresa puede querer mantener en secreto (investigaciones internas), pero el sistema debería dejarlo a su elección, no imponerlo.

**Cómo cambiarla**
- Entidad «asunto» con varios custodios y fechas; aviso opcional a custodios con acuse (por defecto activado; «sin aviso» exige motivo registrado).
- Rol «Legal y cumplimiento» separado del administrador, con solo conservación, búsqueda y exportación.
- Dirección ve cuántos asuntos hay abiertos, no su contenido.
- Archivos probables: `backend/internal/legalhold/`, `backend/internal/governance/legal_http.go`, roles y permisos, pantalla de Conservación legal.

---

## 7. El aislamiento estricto por departamento supone que el trabajo se queda dentro del departamento

**Gravedad: media-alta. Tamaño: L. Ya lo señala `docs/superpowers/specs/2026-12-07-uso-corporativo-de-la-ia.md` (punto 2) como «cada departamento sellado»; aquí se explica por qué la lógica de fondo está mal.**

**Qué asumimos**
- Una petición solo usa lo de la oficina desde donde se pidió (`backend/internal/application/office_scope.go:10-31`); la memoria, los archivos, las habilidades y el historial de otro departamento «no se cruzan». Compartir una carpeta es de solo lectura, con aprobación, de un departamento a otro y **nunca a General** (`backend/internal/drive/shares.go:209`).

**Cómo funciona en realidad**
- Los procesos transversales son la forma normal de trabajar: de la compra al pago (Compras, Recepción en Operaciones, Cuentas por pagar), del pedido al cobro, de la contratación a la baja. El control típico (la conciliación a tres bandas entre orden de compra, recepción y factura) existe porque tres funciones aportan cada una un documento. Las fallas más caras ocurren justo en los traspasos entre funciones.
- Los sistemas empresariales autorizan por **función sobre el registro** (puede ver la factura quien tiene el rol), no por quién pertenece a qué carpeta.

**Evidencia**
- P2P como cadena entre funciones y traspasos como punto de falla: https://www.corpay.com/en-NZ/resources/blog/procure-to-pay ; https://www.gep.com/info-guide/three-way-matching-accounts-payable-guide ; https://www.coupa.com/blog/procure-to-pay-automation/ (vendedores).

**Por qué es incorrecto**
- Aislar bien es correcto como **valor por defecto**, pero dejar solo un mecanismo (compartir una carpeta entera a mano, sin caducidad, sin General) empuja a la gente a duplicar documentos y a trabajar fuera de la herramienta. Un administrador que entra a un departamento privado ve «no existe» (`drive.md:18`) mientras la exportación completa lo incluye todo (`drive.md:18`): el aislamiento es real entre colegas pero no frente a Auditoría Interna ni Seguridad, que sí necesitan acceso, aunque sea controlado.

**Cómo cambiarla**
- Compartir **por documento y por motivo**, con caducidad, hacia un departamento, hacia General o hacia una persona; el que recibe la copia ve de dónde viene y si sigue vigente.
- Acceso de emergencia para Auditoría Interna / Seguridad a departamentos sellados, con motivo, aprobación y registro, en lugar de «ni los administradores ven nada».
- Un pedido entre departamentos que viaja con solo los documentos necesarios (ya está anotado como pendiente).
- Archivos probables: `backend/internal/drive/shares.go`, `backend/internal/application/office_scope.go`, `backend/internal/offices/`.

---

## 8. Residencia de datos y proveedor de modelo se tratan como futuro, y son condición de compra

**Gravedad: media. Tamaño: L (despliegue por región).**

**Qué asumimos**
- Un solo despliegue y un modelo de lenguaje externo (OpenAI, `memory/gemini-platform-llm`); sin selector de región ni claves del cliente (`docs/competitive-review-2026-12-corporativo.md`, fila 29; `docs/architecture/enterprise-and-ecosystem-roadmap.md`, filas de residencia y BYOK).

**Cómo funciona en realidad**
- Bancos, salud, sector público y empresas con filiales en la UE o Brasil piden en el cuestionario de proveedor **dónde se guardan los datos, quién es el subencargado (el proveedor del modelo) y bajo qué cláusulas se transfieren**. Si la respuesta es «un servidor y un modelo de Estados Unidos», la evaluación termina ahí. Esto es contractual antes que técnico.
- El RGPD (capítulo V) y la LGPD (art. 33) regulan las transferencias internacionales [no verificado en esta sesión: no abrí los textos].

**Por qué es insuficiente**
- Lo tratamos como un extra para «más adelante» (horizonte b-c). Para el cliente del que depende la meta («corporativos gigantes») es lo primero que se pregunta.

**Cómo cambiarla**
- Antes de código: una ficha de subencargados y ubicación de datos, descargable, que diga con honestidad qué proveedor ve qué. Después: elegir región al crear la empresa y modelo permitido por departamento.
- Archivos probables: `docs/`, ajustes de organización, `backend/internal/application/orgconfig.go`.

---

## Lo que sí está bien entendido

- La conservación legal que cubre también la memoria y la auditoría, y que gana a la retención, es lo que Microsoft hoy no hace con la memoria de Copilot (`competitive-review-2026-12-corporativo.md`, punto 4).
- Filtrar permisos **antes** de ordenar resultados en la búsqueda (`backend/internal/docindex/chunk.go:1-10`) es la forma correcta de recuperar con permisos.
- Que los datos de otros departamentos no lleguen al agente por defecto (`office_scope.go`) es el comportamiento seguro correcto como base.
- Separar la retención de contenido de la de auditoría, con pisos propios (`retention.go:15-18`).

---

## Preguntas para el dueño

1. La regla v1 («sin integraciones de un proveedor»): ¿aceptas que Microsoft 365 y Google Drive pasen a primera integración, o mantienes la «fuente de conocimiento» genérica con permisos (punto 1) como único camino y asumes que habrá ventas que no se cierren sin conector?
2. Memoria personal: ¿prefieres que el empleado conserve el control de «Mis preferencias» y que lo demás sea del departamento (punto 5), o que la empresa decida por país y departamento si existe?
3. Conservación legal: ¿quieres que el aviso al custodio sea el comportamiento por defecto (con la opción de no avisar con motivo), o seguir siempre en silencio?
4. Retención por tipo de documento (punto 4): ¿empezamos con cuatro clases (contratos y finanzas, personal, comunicaciones, trabajo diario) o esperas a que un cliente real dé su calendario?
