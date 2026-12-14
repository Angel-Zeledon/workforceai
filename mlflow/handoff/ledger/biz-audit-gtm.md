# Auditoria de logica de negocio: GTM (2026-12-07)

Area: quien compra y quien usa, proceso de compra, precios y planes, cobro y facturacion, onboarding, modelo de equipo, agencias, academia, soporte.
Alcance: lectura del worktree `sv2-int19` (solo lectura), sitio `apps/site`, docs, `progress.md`, `market-research-2026-11-30.md` y `-12-07.md`, y busqueda web del 2026-12-07. Fuentes marcadas **[oficial]** (regulador, proveedor o ley), **[tercero]** (consultora, prensa, blog de proveedor). No es asesoria legal ni fiscal: los puntos fiscales (G2) deben pasar por un contador de Costa Rica antes de cobrar en real.

Lo que NO repito de las notas anteriores: precio en EUR, plan Starter (el dueno dijo "ahora no" el 2026-12-07, `progress.md:915`), marca "MLflow", pagina de estado como funcion. Solo aparecen si cambian una conclusion.

## Tabla resumen (ordenada por severidad e impacto)

| ID | Titulo | Sev. | Esf. |
|---|---|---|---|
| GTM-1 | La web vende un producto (licencia autoalojada de 20.000 USD, "sin registro") y la app vende otro (SaaS Free/Pro/Team) | alta | S |
| GTM-2 | Se cobra sin datos fiscales del cliente y sin comprobante fiscal valido en ningun pais | alta | M-L |
| GTM-3 | Cobro solo con tarjeta, solo mensual, sin subir de plan a mitad de ciclo y con baja a Free a los ~3 dias de un rechazo | alta | M |
| GTM-4 | El producto supone un operador con perfil de datos; la pyme LatAm casi nunca lo tiene | alta | M |
| GTM-5 | La cuenta de la empresa es el "espacio de trabajo personal" de un empleado; invitar exige que el otro ya tenga cuenta | media | M |
| GTM-6 | Modo agencia: todos los clientes dentro del workspace de la agencia, sin traspaso, precio fijo de Team | media | M-L |
| GTM-7 | Demo: una por IP durante 365 dias, 24 h y sin poder ensenarla a nadie | media | S |
| GTM-8 | Los planes prometen lo que la infraestructura no da (GPU, 400 pruebas simultaneas) y no miden lo que cuesta | media | S-M |
| GTM-9 | Cumplimiento y DPA escritos para la UE; el comprador LatAm revisa otras leyes y la pagina de confianza esta en blanco | media | M |
| GTM-10 | Ningun canal de soporte ni compromiso de respuesta, aunque se venden endpoints de produccion | baja-media | S |

---

## GTM-1. La web vende un producto y la app vende otro
**Severidad:** alta. **Area:** posicionamiento, precio, proceso de compra.

**Que asumimos**
- `apps/site/lib/home-copy.ts`: titulo meta "self-hosted visual machine learning platform ... Platform license $20,000 USD; contact sales"; seccion de precios "One license. The whole platform" con un unico precio; FAQ "¿Cuanto cuesta? La licencia de la plataforma cuesta $20,000 (USD)"; "¿Donde se guardan mis datos? En tu propio servidor ... No se nos envia nada"; contacto "La plataforma se vende por licencia".
- `apps/site/lib/app-url.ts`: "Existing customers sign in here. There is no self-serve sign-up" y `SALES_EMAIL = 'sales@mlflow.es'` (dominio viejo).
- `apps/site/AGENTS.md` lo fija como regla: "Pricing: platform license $20,000 USD. Primary CTA is Contact sales ... No self-serve sign-up".
- `apps/site/content/docs/*/resources/faq.mdx:83-89`: mismo precio, y "Public sign-up is off by default ... ask sales".
- Pero la realidad del producto es otra: registro publico abierto desde el 2026-11-23 (`progress.md:780`), planes Free / Pro 99 USD / Team 399 USD en ONVO (`progress.md:735`), cuotas en `services/api/pycaret_server/config.py:DEFAULT_PLAN_LIMITS`, y la propia app dice en Uso y plan: "¿Necesitas la licencia ... para tus propios servidores? La vende nuestro equipo comercial" (`apps/web/src/i18n/locales/es/settings.json`, `usagePlan.licenseNote`).
- Ademas la memoria del proyecto indica que no se deben vender licencias nuevas hasta terminar la reescritura limpia (licencia FSL).

**Como funciona en el sector**
- El comprador B2B quiere comprar sin vendedor: 61 % en 2025 y 67 % en 2026 prefieren una experiencia sin representante; 70 % prefiere una compra totalmente digital. En pymes el porcentaje solo puede ser mayor, porque no hay comite de compras.
- En el nicho que estudiamos, los productos para pyme publican precio y dejan probar (Julius 20-45 USD, KNIME Team 99 EUR); los de "contactar ventas" (DataRobot, Dataiku, Akkio) apuntan a gran empresa o agencias grandes (`market-research-2026-11-30.md`, secc. 1 y 5).
- Una licencia perpetua de software empresarial se acompana casi siempre de un mantenimiento anual del 18-22 % del precio; sin el, el comprador no tiene actualizaciones ni soporte y el vendedor no tiene ingresos recurrentes.
- La madurez de datos de la pyme LatAm es baja: el BID reporta que el 70 % de las empresas de su Chequeo Digital esta en etapa inicial en datos y analitica y solo el 3 % habia construido modelos analiticos. Esa pyme no puede operar un servidor propio con Postgres, Redis, copias y actualizaciones (lo que pide `apps/site/content/docs/*/self-hosting/*`).

**Evidencia**
- [Gartner, jun-2025](https://www.gartner.com/en/newsroom/press-releases/2025-06-25-gartner-sales-survey-finds-61-percent-of-b2b-buyers-prefer-a-rep-free-buying-experience) [oficial]: 61 % de compradores B2B prefieren comprar sin vendedor.
- [Gartner, mar-2026](https://www.gartner.com/en/newsroom/press-releases/2026-03-09-gartner-sales-survey-finds-67-percent-of-b2b-buyers-prefer-a-rep-free-experience) [oficial]: sube al 67 %.
- [Forrester, cuotas de mantenimiento](https://www.forrester.com/blogs/10-06-29-software_maintenance_fees_may_not_be_invulnerable_to_change_after_all/) [tercero]: banda tipica 18-22 % anual del precio de licencia; [Computerworld](https://www.computerworld.com/article/2829686/buried-in-software-licensing.html) [tercero]: SAP 19-22 %, Oracle 22 %.
- [BID, El poder de los datos en pymes LatAm](https://www.iadb.org/es/blog/ciencia-tecnologia-e-innovacion/el-poder-de-los-datos-impulsando-la-transformacion-digital-de-las-pymes-de-america-latina) [oficial, cifra tomada del extracto del buscador; la pagina no cargo]: 70 % en etapa inicial de datos, 3 % con modelos propios.

**Por que esta mal**
Un dueno de pyme en Mexico o Costa Rica que llega a mymlflow.com ve un unico precio de 20.000 USD (mas que el gasto anual en software de casi cualquier pyme), un boton "Contactar ventas" y la promesa de que "no se nos envia nada", que es falsa para el servicio alojado. No sabe que existe un plan gratis ni uno de 99 USD: se va. El que si entra por "Probar la demo" despues ve en la app planes y precios que contradicen la web. Para la licencia, el que la compre recibe un producto sin mantenimiento definido y, segun la memoria del proyecto, antes de que el codigo este limpio de la licencia FSL.

**Cambio propuesto**
- Sitio (`apps/site/lib/home-copy.ts`, `app/(home)/sections/Pricing.tsx`, `Hero.tsx`, `lib/app-url.ts`): seccion de precios con Free / Pro / Team leyendo las mismas cifras que la app (exportar los precios desde una sola constante o un JSON generado desde `billing.env`), CTA principal "Empieza gratis" -> `/signup`, CTA secundario "Probar la demo". La licencia autoalojada pasa a una cuarta tarjeta pequena "Empresas: en tus servidores, desde ... + mantenimiento anual", y solo se muestra cuando el dueno confirme que puede venderse (bandera de build).
- Reescribir la FAQ ("¿Cuanto cuesta?", "¿Como obtengo una cuenta?", "¿Donde se guardan mis datos?" con dos respuestas: alojado / autoalojado) en `content/docs/{en,es}/resources/faq.mdx`.
- Cambiar la regla en `apps/site/AGENTS.md` (hoy obliga a decir "no self-serve sign-up").
- `SALES_EMAIL` a `ventas@mymlflow.com` (o el buzon que el dueno cree).
- Licencia: venderla como suscripcion anual (licencia + actualizaciones + soporte) o como perpetua con mantenimiento obligatorio el primer ano; reflejarlo en el texto del catalogo ONVO "License one-time 20,000" (`progress.md:735`).
- Coherencia: no toca modelo de datos ni migraciones. Es copy y una constante compartida. Esfuerzo S.

---

## GTM-2. Se cobra sin datos fiscales del cliente y sin comprobante fiscal valido
**Severidad:** alta. **Area:** facturacion e impuestos.

**Que asumimos**
- `services/api/pycaret_server/db/models.py:342` `BillingPayment`: solo `provider`, `plan`, `status`, `amount_minor`, `currency`, `paid_at`, `period_end`. No hay razon social, identificacion fiscal, pais, direccion, tipo de cliente (empresa o persona), impuesto, numero de comprobante ni enlace a factura.
- `services/api/pycaret_server/billing/onvo.py:143` `payment_email`: un correo "Payment received ... Amount: 99.00 USD (charged by ONVO Pay)" como unico comprobante; `_billing_recipients` (linea 125) lo manda solo a los admins del workspace.
- `apps/web/src/pages/UsagePlan.tsx` lista "Pagos" con fecha, plan, monto y proveedor. No hay "Datos de facturacion" ni descarga de factura.
- El precio es 99 / 399 USD sin indicar si incluye impuestos.
- `progress.md:740`: "ONVO stays test (no company yet)".

**Como funciona en el sector**
- **Costa Rica (vendedor):** la version 4.4 de comprobantes electronicos rige desde el 1-sep-2025 para unos 450.000 contribuyentes. Incluye la factura electronica de exportacion (tipo 09) para servicios prestados fuera del pais. Y obliga al comprador costarricense del regimen tradicional a emitir una "factura electronica de compra" cuando compra software o licencias a proveedores del exterior. Un cliente de Costa Rica espera, entonces, una factura electronica de un vendedor local, con el IVA del 13 %, emitida a su cedula.
- **Mexico (comprador):** para deducir una factura de un extranjero, la regla 2.7.1.14 de la RMF exige que tenga el RFC del receptor, su razon social, la descripcion y el impuesto. La regla 12.1.4 exige a las plataformas digitales extranjeras emitir un comprobante con IVA desglosado y el RFC del receptor. Ademas el proveedor debe inscribirse en el RFC si presta servicios digitales a personas en Mexico.
- **Chile:** la Ley 21.713 aplica IVA del 19 % a los servicios remotos de proveedores extranjeros a no contribuyentes (B2C, regimen simplificado). Al contribuyente de IVA (B2B) le aplica cambio de sujeto.
- **Colombia:** la DIAN tiene un sistema de retencion del IVA por las emisoras de tarjeta para prestadores de servicios digitales del exterior (Resolucion 17 de 2020), que solo aplica a los proveedores nombrados por resolucion.
- Conclusion de sector: el tratamiento depende del pais y de si el cliente es empresa o persona. Sin esos dos datos no se puede ni calcular el impuesto ni emitir nada deducible.

**Evidencia**
- [La Republica CR](https://www.larepublica.net/noticia/mejor-control-tributario-y-trazabilidad-de-operaciones-son-objetivos-de-facturacion-4-4-que-arranca-el-lunes) [tercero]: 4.4 y la factura de compra por software o licencias de proveedores del exterior.
- [crhoy](https://crhoy.com/es-contribuyente-desde-ayer-lunes-rige-la-version-4-4-de-comprobantes-electronicos/) [tercero]: vigencia de la 4.4.
- [EDICOM, factura electronica en CR](https://edicomgroup.com/es/blog/como-es-la-factura-electronica-en-costa-rica) [tercero]: tipos de comprobante, incluido el de exportacion.
- [El Contribuyente MX](https://www.elcontribuyente.mx/2024/05/cuales-son-los-requisitos-para-deducir-facturas-emitidas-por-extranjeros/) [tercero]: requisitos de las reglas 2.7.1.14 y 12.1.4 (RFC del receptor, IVA desglosado).
- [SAT, disposiciones sobre plataformas digitales](https://www.sat.gob.mx/minisitio/PlataformasTecnologicas/PlataformasTecnologicas_ServiciosDigitales/documentos/DisposicionesFiscales_sobre_plataformastecnologicas.pdf) [oficial]: marco del IVA a servicios digitales de extranjeros.
- [SII, FAQ regimen simplificado](https://www.sii.cl/vat/faq1_esp.html) [oficial] y [presentacion SII 2026](https://www.sii.cl/noticias/2026/PPTIVASD08062026_2.pdf) [oficial]: 19 % B2C, cambio de sujeto B2B.
- [DIAN, Resolucion 17 de 2020](https://normograma.dian.gov.co/dian/compilacion/docs/resolucion_dian_0017_2020.htm) [oficial]: retencion via emisoras de tarjeta para prestadores del exterior.
- [ONVO, suscripciones](https://docs.onvopay.com/en/payments/subscriptions) [oficial]: genera "invoices" de cobro, sin mencion de factura electronica.

**Por que esta mal**
El primer cliente real que pague le pedira la factura al contador, y el contador la rechazara: un correo de "Payment received" sin su identificacion fiscal no sirve para deducir el gasto ni para el IVA acreditable en ningun pais de la region. En Costa Rica, cobrar a un contribuyente sin emitir factura electronica es un incumplimiento del vendedor. Una pyme que no puede deducir el gasto paga en la practica un 13-30 % mas, y muchas directamente no pueden pagar con tarjeta personal sin comprobante. Ademas, sin pais ni tipo de cliente no se sabe si hay que sumar impuesto al precio de 99 USD, asi que el margen real es desconocido.

**Cambio propuesto**
- Datos: tabla nueva `billing_profiles` (1 por workspace): `country` (ISO), `customer_type` (`business` | `individual`), `legal_name`, `tax_id_type` (cedula fisica / juridica, RFC, NIT, RUT, CUIT, RUC...), `tax_id`, `address`, `billing_email` (puede no ser usuario, p. ej. el contador), `tax_regime` opcional. En `billing_payments`: `tax_amount_minor`, `tax_rate`, `invoice_number`, `invoice_status`, `invoice_url`. Migracion aditiva y nullable; los pagos de prueba quedan con nulos.
- Flujo: el checkout (`api/billing.py:start_onvo_checkout`) exige el perfil completo antes de abrir el iframe; muestra "99 USD + IVA (13 %)" o "IVA no aplicable / cambio de sujeto" segun pais y tipo. Tabla de reglas por pais en `billing/tax_rules.py`, revisada por un contador.
- Emision: integrar un emisor de comprobantes electronicos de Costa Rica por API (el dueno elige proveedor con su contador) disparado desde `_apply` cuando se crea el `BillingPayment`; el PDF/XML se guarda y se envia a `billing_email` ademas de a los admins.
- Interfaz: en Uso y plan, tarjeta "Datos de facturacion" editable por admins y columna "Factura" (descargar) en Pagos. Copy: "Tus facturas se emiten a nombre de {legal_name} ({tax_id})".
- Bloqueo de salida a produccion: `onvo_mode=live` debe negarse a arrancar sin el emisor configurado (mismo patron que `onvo_problems` en `config.py:1302`). Hasta que exista una entidad legal del dueno, no pasar a live.
- Esfuerzo M-L (la parte de codigo es M; la decision fiscal y el proveedor son del dueno).

---

## GTM-3. Cobro solo con tarjeta, solo mensual, sin subir de plan a mitad de ciclo y con baja rapida a Free
**Severidad:** alta. **Area:** pagos y ciclo de suscripcion.

**Que asumimos**
- Un unico medio: tarjeta en el iframe de ONVO (`config.py:1124-1145`, `usagePlan.payWith.onvo = "Pagar con tarjeta"`).
- Solo dos precios mensuales (`onvo_price_id_pro`, `onvo_price_id_team`); no hay anual.
- Para cambiar de plan: "cancela al final del periodo y suscribete al nuevo plan cuando termine" (`usagePlan.switchOnvo`). Una pyme en Pro que llega al limite el dia 3 espera hasta 27 dias para pasar a Team.
- Sin prueba gratuita del plan de pago (aunque ONVO la soporta).
- `billing/onvo.py:200-206`: cualquier estado que no sea `active`, `trialing` o `past_due` devuelve el workspace a `free` de inmediato. ONVO pasa a `unpaid` tras tres intentos en unos tres dias. Free tiene 3 programaciones, 30 dias de retencion de registros, sin modo agencia y 300 predicciones de formulario al mes (`config.py:DEFAULT_PLAN_LIMITS`), y el diseno de agencia dice que con el plan bajado los enlaces de clientes dejan de responder (`design-agency.md`, decision 4).

**Como funciona en el sector**
- Las tarjetas transfronterizas en LatAm se rechazan mucho mas que las locales (15-25 % de rechazos en ecommerce segun Rapyd; procesar localmente mejora la aprobacion). Muchas pymes pagan por transferencia (SPEI en Mexico, PSE en Colombia, Pix en Brasil, SINPE en CR).
- Las suscripciones de ONVO aceptan solo tarjeta: "A subscription does not accept a SINPE Movil number". Su API no permite cambiar los items de una suscripcion; para cambios de precio hay que usar "subscription schedules". Reintenta tres veces en unos tres dias.
- El estandar de SaaS (Stripe) es subir de plan al instante con prorrateo y cobrar la diferencia ya.
- En B2B es comun el pago anual por adelantado contra factura y transferencia: el comprador lo prefiere porque se aprueba una vez al ano.

**Evidencia**
- [ONVO, suscripciones](https://docs.onvopay.com/en/payments/subscriptions) [oficial]: solo tarjeta, sin SINPE; la actualizacion no cambia items; tres reintentos; `unpaid` tras el tercero; `trialPeriodDays` disponible.
- [ONVO, SINPE Movil](https://docs.onvopay.com/en/payments/sinpe-mobile) [oficial]: SINPE Movil solo en CRC.
- [Rapyd, rechazos en LatAm](https://rapyd.net/?p=38538) [tercero]: 15-25 % de rechazos bancarios en ecommerce en la region.
- [dLocal, aprobacion de suscripciones en LatAm](https://www.dlocal.com/blog/guides/subscription-approval-latin-america-local-payment-methods/) [tercero]: depender solo de tarjetas internacionales sube los rechazos en renovaciones.
- [Stripe, prorrateos](https://docs.stripe.com/billing/subscriptions/prorations) [oficial]: cambio de plan a mitad de ciclo con prorrateo por defecto, factura inmediata opcional.

**Por que esta mal**
- Una agencia en Team con un rechazo de tarjeta un viernes (frecuente con tarjetas emitidas fuera de CR) queda en Free el lunes: sus clientes abren el enlace de resultados y reciben un 404, y las programaciones por encima de 3 dejan de correr. Es el peor momento para perder un cliente.
- La pyme que crece dentro del mes no puede pagar mas aunque quiera: el producto le impide comprar.
- La empresa que solo paga por transferencia (muchas medianas, y cualquier compra con orden de compra) no tiene como pagar.

**Cambio propuesto**
- Subir de plan al instante: en `api/billing.py` un `POST /billing/onvo/upgrade` que cancela la suscripcion Pro y abre la Team el mismo dia, cobrando la diferencia prorrateada como cargo unico (o con un "schedule" de ONVO). Bajar de plan si puede quedar al final del periodo. Copy: "Pasas a Team ahora. Hoy pagas {diferencia}; desde el {fecha}, 399 USD al mes".
- Periodo de gracia: en `_apply`, `unpaid` pasa a un estado interno `grace` de 14 dias (cuotas del plan pagado, aviso fijo en la app y correos el dia 0, 7 y 13) antes de `free`. Columna nueva `workspaces.plan_grace_until` (migracion aditiva). Los enlaces de cliente siguen respondiendo durante la gracia.
- Anual: precios anuales en ONVO (con 2 meses de descuento) y selector mensual/anual en `UsagePlan.tsx`.
- Transferencia: camino "Pagar por transferencia (anual)" que genera una solicitud a ventas; un admin de plataforma marca el plan con `period_end` desde el panel de administracion (ya se hizo a mano en prod, `progress.md:740`), y el sistema emite la factura de GTM-2.
- Prueba: 14 dias de Pro con `trialPeriodDays` para cuentas verificadas, una vez por persona.
- Esfuerzo M.

---

## GTM-4. El producto supone un operador con perfil de datos; la pyme LatAm casi nunca lo tiene
**Severidad:** alta. **Area:** persona, onboarding y tiempo hasta el valor.

**Que asumimos**
- Landing (`home-copy.ts`): "decide como se transforma cada columna, entrena el algoritmo que quieras"; la imagen principal es el paso Algoritmos con hiperparametros ("Numero de arboles · 10-300"); la lista de funciones es tecnica (PCA, imputacion, ONNX).
- `content/docs/es/getting-started/what-is-mlflow.mdx`: "Esta hecha para ... analistas, cientificos de datos, ingenieros ... y equipos que deben revisar y gobernar modelos".
- El alta (`api/auth.py:signup`) crea un workspace personal vacio; nada pregunta quien es el usuario ni que quiere resolver. Las plantillas por caso de uso y el paquete de clientes existen (`use_case_templates.py`, Olas 1-6) pero no son la entrada.
- La pagina publica de un enlace compartido promete lo contrario: "Crea, compara y publica modelos ... sin ser cientifico de datos" (`sharing/page.py:134`).

**Como funciona en el sector**
- En la pyme LatAm no hay equipo de datos: el BID ve al 70 % de las empresas en etapa inicial de datos y solo un 3 % con modelos propios. La contabilidad suele estar externalizada en un contador o despacho (el mercado de contadores freelance para pymes en Mexico cuesta 1.500-15.000 MXN al mes), y los proyectos de datos, cuando existen, los hace un consultor o agencia.
- Los competidores que venden a ese negocio (Pecan, Graphite Note) entran por el caso de uso ("LTV", "churn") y esconden el modelo (`market-research-2026-12-07.md`, fila 1).

**Evidencia**
- [BID, El poder de los datos](https://www.iadb.org/es/blog/ciencia-tecnologia-e-innovacion/el-poder-de-los-datos-impulsando-la-transformacion-digital-de-las-pymes-de-america-latina) [oficial, cifra del extracto]: 70 % en etapa inicial, 3 % con modelos propios.
- [Alegra, contadores para pymes en Mexico](https://blog.alegra.com/mexico/contadores-para-pymes-mexico/) [tercero, blog comercial]: costes de contador externo y despacho.
- [Pecan, LTV](https://www.pecan.ai/solution/customer-lifetime-value-ltv/) [oficial]: venta por caso de negocio, no por algoritmo.

**Por que esta mal**
El dueno o gerente que se registra cae en un workspace vacio con un editor de pipelines y le preguntan que transformacion aplicar por columna. No tiene a quien delegarlo dentro de la empresa. El valor del producto (lista de clientes en riesgo, prevision de ventas) existe pero esta a cinco pantallas. El que si sabe de datos (el dev o el consultor) no es el que paga. Resultado esperado: altas que no vuelven y un mensaje de marketing que atrae al perfil equivocado.

**Cambio propuesto**
- Una pregunta en el alta o en el primer inicio de sesion: "¿Como vas a usar mymlflow?" con cuatro opciones: "Tengo un negocio y quiero respuestas", "Analizo datos", "Soy desarrollador", "Trabajo para clientes (agencia o consultor)". Columna `users.persona` (nullable, migracion aditiva).
- Ruteo: negocio -> pantalla de casos de uso (clientes, ventas, inventario) con datos de ejemplo y "Sube tu archivo de pedidos"; las transformaciones y algoritmos quedan en "Automatico" y plegados. Desarrollador -> API keys, MCP y endpoint. Agencia -> GTM-6. Analista -> flujo actual.
- Landing: la seccion de funciones pasa a resultados ("Quien va a dejar de comprarte", "Cuanto vas a vender el mes que viene"), y la vista previa del paso Algoritmos baja a una seccion "Para equipos tecnicos".
- Docs: `what-is-mlflow.mdx` nombra tambien al dueno de pyme y al consultor que trabaja para el.
- Coherencia: no se quita nada; cambia el orden y los valores por defecto. Esfuerzo M.

---

## GTM-5. La cuenta de la empresa es el espacio personal de un empleado; invitar exige que el otro ya tenga cuenta
**Severidad:** media. **Area:** modelo de workspace, roles y propiedad de la cuenta.

**Que asumimos**
- El alta crea "<nombre>'s workspace" (`api/auth.py:111-141`) con el usuario como admin. El plan y la suscripcion viven en ese workspace; el almacenamiento gratuito y `max_owned_workspaces` se calculan por `Workspace.created_by` (`billing/plans.py:storage_pool`, `config.py:PlanLimits.max_owned_workspaces`).
- Invitar: "invite an existing user (by email) ... Returns 404 if no such user exists ... email invites arrive in V2" (`api/members.py:6-13, 136-157`); la doc lo repite: "they must already have an account" (`concepts/roles-and-permissions.mdx`).
- Ocho roles de workspace, de los que el API de miembros solo acepta `admin` y `member`; ML engineer, Data scientist y Member tienen los mismos permisos (misma pagina).
- Correos de cobro solo a admins (`billing/onvo.py:_billing_recipients`); no hay contacto de facturacion que no sea usuario.

**Como funciona en el sector**
- En una pyme la cuenta pertenece a la empresa, la paga el dueno (o su tarjeta), la opera un empleado o un consultor externo y la factura la recibe el contador. Los empleados rotan; el consultor se va al terminar el proyecto.
- Las plataformas que sirven a pymes separan esas figuras y tienen traspaso de propiedad. Shopify, por ejemplo, permite transferir la propiedad de una tienda y obliga a que el nuevo dueno acepte; el colaborador conserva acceso de colaborador.
- Las invitaciones por correo a personas sin cuenta son lo normal; el invitado se registra desde el enlace y entra directo al workspace.

**Evidencia**
- [Shopify, transferir la propiedad de la tienda](https://help.shopify.com/en/partners/building-stores-for-merchants/transferring-store-ownership) [oficial]: traspaso al cliente con aceptacion; el partner queda como colaborador.
- [Shopify, client transfer stores](https://help.shopify.com/en/partners/manage-clients-stores/client-transfer-stores) [oficial]: la tienda se crea pensando en entregarla al cliente.

**Por que esta mal**
- El analista que abrio la cuenta "Ana's workspace", pago Pro con la tarjeta de la empresa y despues se fue, sigue siendo el `created_by`: la cuota gratuita, el limite de workspaces y la identidad de la cuenta siguen atados a ella. No hay forma de pasar "la cuenta de la empresa" a otra persona salvo nombrar otro admin a mano.
- El dueno quiere sumar al gerente comercial para que vea la lista de clientes: el gerente recibe un 404 porque no tiene cuenta, tiene que registrarse, verificar el correo (y con eso se le crea su propio workspace vacio que lo confunde) y volver a pedir la invitacion.
- El contador no puede recibir las facturas sin ocupar un asiento de admin.

**Cambio propuesto**
- Invitacion por correo con enlace firmado y caducidad (tabla `workspace_invites`: email, rol, token_hash, expires_at, invited_by). Al registrarse desde el enlace no se crea workspace personal.
- Al crear el primer workspace de pago, pedir "Nombre de la empresa" y renombrar el workspace (no "<nombre>'s workspace").
- Accion "Transferir propiedad" (solo admins, la otra persona acepta), que cambia `created_by` y el contacto de facturacion. Auditar en `AuditLog`.
- `billing_email` del perfil de GTM-2 como destinatario adicional de cobros, sin cuenta.
- Roles: mostrar solo Admin, Editor, Lector en la UI hasta que los demas tengan permisos distintos; los nombres de oficio pueden ser una etiqueta libre del miembro.
- Esfuerzo M. Migracion aditiva.

---

## GTM-6. Modo agencia: todos los clientes dentro del workspace de la agencia, sin traspaso y con precio fijo de Team
**Severidad:** media. **Area:** economia de agencias y marca blanca.

**Que asumimos**
- `design-agency.md`, decision 1: "A client is a light entity inside a workspace, not a new tenancy level". Datos, cuotas y facturacion de todos los clientes viven en el workspace de la agencia.
- Vista del cliente = enlace de solo lectura que caduca (maximo 365 dias), sin inicio de sesion (decision 2).
- Requiere Team, 399 USD al mes, sin importar cuantos clientes (`config.py`: `agency` solo en team; `agency.teamOnlyBody`).
- "No payment processing. The agency bills outside the product" (decision 5).
- La marca blanca cambia logo y color, pero el dominio sigue siendo `app.mymlflow.com` (`/c/{token}`, `/s/{token}`).
- Certificacion de la academia: una certificacion de "usuario" por persona (`academy/courses/foundations/course.yaml`, `academy/mail.py`), sin relacion con la agencia.

**Como funciona en el sector**
- Las agencias trabajan con datos del cliente como encargado del tratamiento: la ley mexicana de 2025 define a la "persona encargada" y los contratos deben delimitar los roles. Al terminar el contrato, el cliente espera llevarse sus datos y modelos, no una copia en CSV.
- Las herramientas para agencias cobran por cliente y dan portal con inicio de sesion propio y dominio propio: AgencyAnalytics desde unos 20 USD por cliente al mes (anual), con portal de cliente de marca blanca, dominio y correo personalizados.
- Shopify modela la entrega: la agencia crea la tienda como "client transfer store" y al final se la traspasa al cliente.
- Los programas de partners de proveedores SaaS (HubSpot) usan las certificaciones del equipo de la agencia para subir de nivel y aparecer en un directorio de partners: la certificacion vale para la agencia, no para la persona sola.

**Evidencia**
- [AgencyAnalytics, precios](https://agencyanalytics.com/pricing) [oficial] y [Coupler, precios 2026](https://blog.coupler.io/agencyanalytics-pricing/) [tercero]: precio por cliente, portal de marca blanca con dominio propio.
- [Shopify, client transfer stores](https://shopify.dev/docs/apps/build/stores/client-transfer-stores) [oficial]: crear para entregar.
- [LFPDPPP 2025, texto vigente](https://www.diputados.gob.mx/LeyesBiblio/pdf/LFPDPPP.pdf) [oficial]: definicion de persona encargada; [Hogan Lovells](https://www.hoganlovells.com/es/publications/mexicos-new-federal-data-protection-law-what-it-means-for-companies) [tercero]: revisar contratos para delimitar responsable y encargado.
- [HubSpot, niveles de partner](https://www.hubspot.com/solutions-partners-tiers-and-benefits-2026) [oficial]: niveles con requisitos de formacion y certificacion, y directorio de partners.

**Por que esta mal**
- Un consultor con dos clientes paga 399 USD al mes por la funcion de agencia: con precios de pyme LatAm no le sale la cuenta, y el competidor de referencia cobra por cliente.
- Al terminar el proyecto, el cliente no puede quedarse con su workspace: sus datos estan mezclados con los de otros clientes en la cuenta de la agencia, el enlace caduca y si la agencia deja de pagar (GTM-3) desaparece todo. Un cliente medianamente serio no acepta eso, y la agencia no puede dar a cada cliente garantias de separacion de datos.
- La certificacion no ayuda a vender: ni la agencia la puede mostrar como nivel ni el cliente encuentra agencias certificadas.

**Cambio propuesto**
- Opcion "Cliente con su propio workspace": la agencia crea un workspace por cliente, queda como colaboradora (rol admin) y el plan lo paga la agencia o el cliente. Reusar `Workspace`; anadir `workspaces.managed_by_agency_id` (nullable) y la accion "Transferir al cliente" de GTM-5. El modelo actual (cliente como etiqueta) sigue para agencias pequenas.
- Precio: modo agencia como complemento por cliente gestionado (p. ej. un precio por workspace de cliente) en vez de exigir Team.
- Vista del cliente: ademas del enlace, invitar al cliente como Lector de su propio workspace (ya existe el rol).
- Academia: anadir al certificado el campo "agencia" y una pagina publica "Partners certificados" con las agencias que tengan N personas certificadas. No es un producto nuevo: reusa certificados y perfiles de agencia.
- Esfuerzo M-L.

---

## GTM-7. Demo: una por IP durante 365 dias, de 24 horas y sin poder ensenarla
**Severidad:** media. **Area:** prueba antes de comprar.

**Que asumimos**
- `services/api/pycaret_server/demo.py`: "One demo per network" por IP (IPv6 agrupado por /64) durante `demo_ip_window_days = 365` (`config.py:997`), cuenta de 24 h (`demo_ttl_hours = 24`), maximo 20 por hora en todo el servidor, e invitaciones bloqueadas (`RESTRICTED_ROUTES`). Decision del dueno del 2026-11-22: "same IP asking again -> refuse" (`progress.md:583`).

**Como funciona en el sector**
- En LatAm el IPv4 publico se agoto en 2020 y los proveedores, sobre todo moviles, usan CGNAT: muchos clientes comparten una misma IP publica. LACNIC lo describe como la forma en que la region convive con el agotamiento.
- En la pyme, la compra la miran dos o tres personas (dueno, socio, contador o consultor). Todas desde la oficina, con la misma IP.

**Evidencia**
- [LACNIC, agotamiento de IPv4](https://www.lacnic.net/4848/2/lacnic/ipv4-exhaustion:-lacnic-has-assigned-the-last-remaining-address-block) [oficial]: ultimo bloque asignado en agosto de 2020.
- [LACNIC blog, "new normal"](https://blog.lacnic.net/en//the-new-normal-for-ipv4-exhaustion) [oficial]: las organizaciones conviven con NAT, CGNAT y transferencias.
- [btw.media, banda ancha movil y CGNAT en LAC](https://btw.media/en/lacnic-and-the-economics-of-mobile-broadband-and-cgnat) [tercero]: la movil es el primer acceso a internet en la region.

**Por que esta mal**
El segundo interesado de la misma empresa (o cualquier desconocido detras del mismo CGNAT de un operador movil) recibe "demo ya usada" durante un ano. El que la uso no puede mostrarsela a su socio, y en 24 horas una pyme no decide nada. La regla protege el VPS pero bloquea justo al comprador en grupo, que es el normal.

**Cambio propuesto**
- En `demo.py`: la IP pasa a ser solo limite de frecuencia (p. ej. 3 demos por IP por dia); la restriccion de "una vez" se ata a un correo verificado o a la cuenta de Google. Ventana de 7 dias.
- Permitir en la demo crear un enlace compartido de solo lectura de sus resultados (ya existe la maquina de enlaces) para ensenarlo.
- El mensaje de rechazo lleva a "Crea una cuenta gratis" (el registro ya esta abierto), no a "Contactar ventas".
- Ajustar `demo_ttl_hours` (maximo actual 168) y `demo_ip_window_days`. Sin migracion. Esfuerzo S.

---

## GTM-8. Los planes prometen lo que la infraestructura no da y no miden lo que cuesta
**Severidad:** media. **Area:** diseno de planes y cuotas.

**Que asumimos**
- `config.py:DEFAULT_PLAN_LIMITS`: Pro y Team con `gpu: True`, Team con 400 pruebas simultaneas, 100 miembros y 250 GB. La UI lo muestra como "Entrenamiento con GPU: Incluido" (`UsagePlan.tsx:186, 515`). (Verificar si `billing.env` en prod lo sobreescribe; el codigo por defecto lo promete.)
- El servicio corre en un VPS de 4 CPU compartido con otro producto, sin GPU; las pruebas de mymlflow ya ralentizaron 15x los entrenamientos del vecino (memoria del proyecto, 2026-12-07; `market-research-2026-11-30.md`: "Un VPS pequeno y sin GPU").
- Lo que se mide: bytes, numero de datasets, pruebas en curso, miembros, ejecuciones por dia. Lo que no se mide por mes: minutos de CPU de entrenamiento y predicciones por endpoint (solo las de formularios, `max_form_predictions_per_month`).

**Como funciona en el sector**
- Los proveedores de ML y de vision con precio para pymes cobran por la unidad que les cuesta y que el cliente entiende: horas de computo (SageMaker Canvas, Vertex), lotes de predicciones (Pecan) o creditos (Roboflow) (`market-research-2026-11-30.md`, secc. 5).
- Un plan que incluye "GPU" sin tenerla es publicidad enganosa en cualquier ley de consumo, y el comprador tecnico lo detecta en la primera ejecucion.

**Evidencia**
- [SageMaker Canvas, precios](https://aws.amazon.com/sagemaker/canvas/pricing/) [oficial]: cobro por hora de sesion y de entrenamiento.
- [Vertex, tabular workflows](https://cloud.google.com/vertex-ai/tabular-workflows-pricing) [oficial]: cobro por hora de nodo.
- Interna: `config.py:DEFAULT_PLAN_LIMITS`, `UsagePlan.tsx`, memoria `prod-mlflow-es.md` (4 CPU compartidas).

**Por que esta mal**
Una pyme que paga Team para "400 pruebas simultaneas con GPU" recibe colas de horas cuando otro cliente entrena (un solo worker, 4 CPU). El limite que de verdad la frena no aparece en la pagina del plan, y el que de verdad le cuesta al negocio (CPU y predicciones servidas) no tiene tope mensual: un cliente Pro con un endpoint muy usado puede consumir el VPS por 99 USD.

**Cambio propuesto**
- `gpu: False` en todos los planes alojados mientras no haya GPU; quitar la linea de la tarjeta del plan cuando ningun plan la tenga.
- Nuevas claves en `PlanLimits`: `max_training_cpu_minutes_per_month` y `max_endpoint_predictions_per_month`, contadas con lo que ya se registra (duracion de trials, `prediction_logs.n_rows`, igual que el resumen de uso de agencia). Mostrar ambos medidores en Uso y plan; dejar "pruebas simultaneas" como detalle tecnico.
- Recalibrar Team a lo que el hardware puede servir (p. ej. pruebas simultaneas en decenas, no cientos).
- Esfuerzo S-M; sin migracion si se calcula sobre tablas existentes.

---

## GTM-9. Cumplimiento y DPA escritos para la UE; el comprador LatAm revisa otras leyes
**Severidad:** media. **Area:** confianza en la compra.

**Que asumimos**
- `compliance/questionnaire.py`: autoevaluacion "alineada con el Reglamento de IA de la UE", notas sobre el art. 22 del RGPD; `card_pdf.py`: "AI risk self-assessment (EU AI Act)".
- `content/docs/es/security/trust.mdx`: "Si eres responsable ... segun el RGPD ... necesitas un contrato ... (articulo 28)". La ubicacion de los datos y los subencargados estan como "[A COMPLETAR POR EL TITULAR]".
- La investigacion previa empujo EUR, IVA espanol y Holded/Factusol (mercado espanol), mientras el objetivo declarado es LatAm.

**Como funciona en el sector**
- Mexico tiene nueva LFPDPPP desde el 21-mar-2025, con la figura de "persona encargada"; Chile aprobo la Ley 21.719 cuya entrada en vigencia se postergo al 15-oct-2027; Brasil tiene la LGPD y Colombia la Ley 1581. El revisor de una mediana empresa de la region pregunta por esas leyes y por donde estan los datos (transferencia internacional), no por el AI Act.

**Evidencia**
- [LFPDPPP 2025](https://www.diputados.gob.mx/LeyesBiblio/pdf/LFPDPPP.pdf) [oficial]: definicion de persona encargada.
- [Baker McKenzie, nueva LFPDPPP](https://insightplus.bakermckenzie.com/bm/data-technology/mexico-from-2010-to-2025-evolution-of-the-new-federal-law-on-the-protection-of-personal-data-held-by-private-parties) [tercero]: vigencia desde el 21-mar-2025.
- [Diario Constitucional, Ley 21.855](https://www.diarioconstitucional.cl/estudios-juridicos/se-publica-ley-que-posterga-la-entrada-en-vigencia-de-la-ley-de-proteccion-de-datos-personales-al-15) [tercero]: posterga la Ley 21.719 al 15-oct-2027.

**Por que esta mal**
El cliente latinoamericano que pide un contrato de encargado recibe una plantilla del RGPD y una pagina de confianza con los campos en blanco ("Proveedor de alojamiento: ____"). Para una pyme no es bloqueante, pero para una mediana empresa, una agencia (GTM-6) o la licencia, si: no hay con que responder el cuestionario de proveedor.

**Cambio propuesto**
- Completar `trust.mdx` (proveedor, pais del VPS, copias, ONVO como subencargado de pagos, el servicio de correo). Es S y depende solo del dueno.
- Selector de jurisdiccion en la autoevaluacion y en la plantilla de DPA: UE / Mexico / Brasil / Colombia / Chile / generico, con las referencias legales de cada uno (`compliance/questionnaire.py` ya tiene la estructura de notas por id). El nombre de la funcion en la UI pasa de "EU" a "Cumplimiento".
- Esfuerzo M (redaccion legal revisada por abogado; el codigo es poco).

---

## GTM-10. Ningun canal de soporte ni compromiso de respuesta
**Severidad:** baja-media. **Area:** soporte y SLA.

**Que asumimos**
- No hay correo de soporte, chat, WhatsApp ni tiempos de respuesta en la app, el sitio ni la doc (busqueda de "support", "soporte", "SLA", "whatsapp" sin resultados en `apps/site/content/docs/es`, `apps/site/lib`, `apps/web/src/i18n/locales/es`). El unico contacto es ventas ("responde en un dia habil").
- A la vez se venden endpoints REST para produccion, programaciones, acciones que escriben en CRM y una licencia de 20.000 USD.

**Como funciona en el sector**
- En LatAm la mensajeria es el canal de atencion por defecto: el 57 % de los adultos de Argentina, Brasil, Chile, Colombia y Mexico ya hablo con marcas por cuentas oficiales de WhatsApp (Mobile Time, 2025).
- Quien pone una prediccion en un proceso de su negocio necesita saber a quien escribir cuando falla y en cuanto tiempo le responden. La regla del sitio dice "No invented SLAs": correcto, pero la solucion es definir uno cumplible, no ninguno.

**Evidencia**
- [Mobile Time, atencion por WhatsApp en LatAm](https://mobiletime.la/noticias/14/11/2025/servicio-al-cliente-via-whatsapp/) [tercero]: 5.059 entrevistas, 57 % ya conversaron con empresas por WhatsApp.
- [DataRobot status](https://status.datarobot.com) [oficial]: referencia de comunicacion de incidentes (ya citada en `market-research-2026-12-07.md`).

**Por que esta mal**
El primer incidente de un endpoint de un cliente Team (o la caida del VPS compartido) se convierte en un correo a ventas sin respuesta definida. Para la licencia, el comprador no sabe que soporte compra (enlaza con GTM-1).

**Cambio propuesto**
- Definir soporte por plan, cumplible por un equipo de una persona: Free = documentacion; Pro = correo, respuesta en 2 dias habiles; Team = correo y WhatsApp Business en horario laboral de CR, respuesta en 1 dia habil; licencia = segun contrato. Publicarlo en la tarjeta de cada plan (`UsagePlan.tsx`, sitio) y en la FAQ.
- Enlace "Ayuda" en la barra de la app con el canal que corresponde al plan del workspace.
- Esfuerzo S. Sin migracion.

---

## Resumen (10 lineas)

1. GTM-1: la web vende solo una licencia autoalojada de 20.000 USD con "Contactar ventas" y "sin registro", mientras la app es un SaaS Free/Pro/Team con registro abierto; la pyme LatAm se va antes de ver el plan de 99 USD.
2. GTM-2: se cobra sin pais, tipo de cliente ni identificacion fiscal y sin factura electronica; ningun pago es deducible (MX, CO, CL, CR) y en CR es un incumplimiento del vendedor. No pasar ONVO a live sin esto.
3. GTM-3: solo tarjeta y mensual, sin subir de plan a mitad de ciclo, y baja a Free unos 3 dias despues de un rechazo, que en LatAm es frecuente; las agencias pierden sus enlaces de cliente.
4. GTM-4: la entrada del producto supone un operador con perfil de datos; la pyme LatAm no lo tiene (BID: 3 % con modelos propios). Preguntar quien es y rutear a casos de uso.
5. GTM-5: la cuenta de la empresa es el workspace personal de un empleado, invitar exige cuenta previa y no hay traspaso de propiedad ni contacto de facturacion.
6. GTM-6: agencia = clientes dentro del workspace de la agencia, 399 USD fijos, sin traspaso al cliente; el mercado cobra por cliente y entrega la cuenta al final.
7. GTM-7: una demo por IP durante un ano choca con el CGNAT de LatAm y con la compra en grupo.
8. GTM-8: los planes prometen GPU y 400 pruebas simultaneas en un VPS de 4 CPU sin GPU, y no limitan CPU ni predicciones al mes.
9. GTM-9: cumplimiento y DPA son de la UE y la pagina de confianza esta en blanco; el revisor LatAm pregunta por LFPDPPP, LGPD, Ley 1581 o 21.719.
10. GTM-10: no hay canal de soporte ni tiempos definidos; en la region el canal esperado incluye WhatsApp. Orden sugerido: GTM-1 y GTM-7 (dias), GTM-2 antes de cobrar en real, luego GTM-3, GTM-4 y GTM-5.
