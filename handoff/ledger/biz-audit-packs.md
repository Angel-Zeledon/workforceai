# Auditoría de lógica de negocio: paquetes de negocio (AREA = packs)

Fecha: 2026-12-07. Autor: BIZ-AUDIT-PACKS. Solo lectura sobre el código; no se editó ni se hizo commit en ningún worktree.

Alcance: la lógica de dominio de los paquetes, comparada con cómo trabajan de verdad equipos de marketing, e-commerce, retail y ventas. Código leído:

- Paquete clientes: `sv2-custpack` (`services/api/pycaret_server/customers/*`, `api/customers.py`, guía `customers.mdx`, textos `apps/web/src/i18n/locales/es/data.json`)
- Uplift: `sv2-int19` (`uplift/engine.py`, `api/uplift.py`, guía `runs/uplift.mdx`) y plantilla de churn (`use_case_templates.py`, `use_case_text.py`)
- Recomendador: `sv2-recsys` (`recsys/engine.py`, `api/recommenders.py`, guía `deployments/recommender.mdx`)
- Conectores: `sv2-shopconn` (`datasources/shopify_driver.py`, `woocommerce_driver.py`, `hubspot_driver.py`, `store_common.py`, guía `data/connections.mdx`)
- "¿Por qué cambió?": `sv2-drivers` (`drivers/analysis.py`, `narrative.py`, `digest.py`)
- Paquete UE: `sv2-int19` (`compliance/questionnaire.py`, `records.py`, `security/trust.mdx`)
- IA: `sv2-llmextract` (`llm_extract/core.py`), `sv2-rag` (`rag/answer.py`), `sv2-int19` (`ask_data/*`)

Rutas abreviadas: `WT/<rama>/...` = `C:/Users/Jahir/Documents/mymlflow/pycaret/.worktrees/<rama>/...`

Orden: de mayor a menor impacto para un cliente real.

Nota (decisión del dueño, 2026-12-07): sin planes de suscripción (licencia única y cuenta de evaluación con todas las funciones y límites de uso claros); la facturación fiscal queda fuera de alcance. Ningún hallazgo de este documento trata planes, precios propios o facturación. Donde aparece "precio" o "facturación" se refiere a las ventas de la tienda del cliente (por ejemplo, el análisis precio/volumen/mezcla).

---

## BA-P1. "Importe" e "identidad de cliente" están mal definidos: el paquete clientes suma ingresos brutos, ignora cancelaciones y devoluciones y junta a los invitados

- Severidad: **alta**. Área: paquete clientes + conectores de tienda.

**Qué asumimos**
- `WT/sv2-custpack/services/api/pycaret_server/customers/mapping.py`: para el importe se busca primero `total_price`, `order_total` y `total`, y solo después `subtotal` o `net_sales`. En un export de Shopify eso elige `Total` (con impuestos, envío y propinas). En el conector elige `total_price`, no `current_total_price`.
- `customers/orders.py::clean_orders`: las filas con importe `<= 0` se tiran como "devoluciones" (`refunds_ignored`), en vez de restarlas de su pedido. No se lee ninguna columna de estado: los pedidos cancelados, anulados o reembolsados cuentan como venta.
- La identidad del cliente es el texto de la columna tal cual. La guía dice "un id, correo o nombre". No se normalizan correos (mayúsculas, espacios) y no se tratan los invitados.
- `WT/sv2-shopconn/.../store_common.py::to_frame`: las listas se convierten en recuentos. `line_items` pasa a `line_items_count` y `refunds` a `refunds_count`, y la guía lo dice ("las líneas de un pedido pasan a ser un recuento"). Desde el conector se pierden los productos y el importe devuelto.
- `woocommerce_driver.py` lee `orders` sin filtrar el estado y entrega `customer_id` tal cual.

**Cómo funciona en el sector**
- Klaviyo, la referencia de e-commerce para LTV y churn, solo cuenta pedidos "distintos de cero y no cancelados ni reembolsados".
- Shopify separa el total original (`total_price`: líneas, descuentos, envío, impuestos y propinas) del total vigente (`current_total_price`, que refleja ediciones, devoluciones y reembolsos).
- En WooCommerce, `customer_id = 0` significa compra como invitado. Todos los invitados comparten ese 0.
- En el CSV de pedidos de Shopify, un pedido con varias líneas ocupa varias filas y muchas columnas del pedido (por ejemplo `Total`) quedan vacías a partir de la segunda.

**Evidencia**
- https://help.klaviyo.com/hc/en-us/articles/360020919731 : requisitos de la analítica predictiva; los pedidos deben ser no nulos y no cancelados ni reembolsados.
- https://shopify.dev/api/admin-rest/latest/resources/order : `current_total_price` "refleja ediciones, devoluciones y reembolsos".
- https://learn.microsoft.com/en-us/connectors/shopifyip : `total_price` = suma de líneas, descuentos, envío, impuestos y propinas.
- https://developer.woocommerce.com/docs/apis/rest-api/v2/orders/ : `customer_id` vale 0 para invitados (es el valor por defecto).
- https://developers.apideck.com/apis/ecommerce/woocommerce/gotchas : en la práctica la API devuelve '0' en los pedidos sin registro.
- https://help.shopify.com/manual/orders/export-orders : las líneas extra van en filas aparte y muchos campos quedan en blanco.

**Por qué nuestra lógica falla**
- **Tienda WooCommerce con compra como invitado:** todos los invitados se convierten en un único cliente "0" con cientos de pedidos. Sale como "Mejores clientes" en RFM, encabeza el ABC, dispara `top10_share` ("el 10% aporta el X%") y entra en el entrenamiento de churn y valor como un cliente absurdo.
- **Shopify vía conector:** las compras de invitados (`customer` nulo) se descartan en silencio como "sin cliente".
- **Ingresos y LTV inflados:** llevan IVA (entre 16% y 21% en ES/LatAm) y envíos. Un pedido cancelado o reembolsado entero sigue sumando como compra y además rebaja la recencia: el cliente "compró hace poco".
- **ABC de productos y recomendador:** con datos del conector no se pueden usar, porque no hay producto por línea. Con el CSV de Shopify, el producto que queda es el de la primera línea.
- **Coherencia con el objetivo:** la aceptación de la ola 1 en `market-research-2026-12-07.md` es "de CSV de Shopify o WooCommerce a lista de clientes con LTV". Justo con esos dos orígenes los números salen mal.

**Cambio propuesto**
1. **Mapeo** (`mapping.py`): roles opcionales nuevos `status` (estado o `Financial Status`/`Cancelled at`), `refund_amount`, `tax`, `shipping`, `currency` y `email`.
   - Preferir importe neto: `subtotal`/`net_sales`/`current_subtotal_price` antes que `total*`. Si solo hay total y existen columnas de impuestos y envío, restarlas.
2. **Limpieza** (`orders.py`):
   - Excluir los estados cancelado, anulado, fallido, pendiente y de prueba.
   - Restar las devoluciones (filas negativas o `refund_amount`) del pedido por `order_id`, en vez de tirarlas.
   - Normalizar correos (`strip().lower()`).
   - Tratar `0`, vacío y `guest` como "sin id" y usar el correo como respaldo. Si no hay correo, dejar el pedido fuera de los análisis por cliente y contarlo en una nota nueva `guest_orders`.
   - Si `currency` tiene más de un valor, bloquear con un error codificado (o pedir elegir una moneda).
3. **Conector Shopify y WooCommerce** (`shopify_driver.py`, `woocommerce_driver.py`):
   - Nuevas tablas `order_lines` (una fila por línea: `order_id`, `customer_id`, `email`, `sku`/`product_id`, `quantity`, `price`, `created_at`, `financial_status`, `cancelled_at`) y `refunds`.
   - En `orders`, exponer `current_total_price`, `total_tax`, `total_shipping_price_set` y `currency`.
   - Con esto `to_frame` deja de perder información clave.
4. **Copy:** en la tarjeta de Resumen, "Ingresos netos (sin impuestos ni envío, sin cancelados ni devoluciones)". La guía `customers.mdx` debe explicar qué cuenta como venta y qué pasa con los invitados.

- Datos y migración: sin tablas nuevas. El análisis no se persiste. Los conectores añaden tablas lógicas, no esquema de BD.
- Coherencia: la misma definición de "venta neta" debe usarse en los drivers (BA-P7) y en "Pregunta a tus datos" (BA-P10).
- Esfuerzo: **M**.

---

## BA-P2. El conector de Shopify se apoya en un modelo de acceso que ya no existe y lee en silencio solo 60 días de pedidos

- Severidad: **alta**. Área: conectores.

**Qué asumimos**
- `WT/sv2-shopconn/.../shopify_driver.py` y la guía `connections.mdx` piden "un **token de acceso de la API Admin** de una app personalizada". El token se guarda como secreto estático y se usa en todas las lecturas y en la actualización programada.
- Se usa la REST Admin API (`/admin/api/2026-10/orders.json`).
- No se comprueba si el token tiene el permiso `read_all_orders`.

**Cómo funciona en el sector**
- **Desde el 1 de enero de 2026 ya no se pueden crear apps personalizadas en el admin de Shopify.** Hay que crearlas en el Dev Dashboard. Las ya creadas se migran al Dev Dashboard (changelog del 17-nov-2026) y sus tokens siguen funcionando.
- Para una app del Dev Dashboard en tu propia tienda, el camino documentado es el *client credentials grant*. Da tokens que **caducan a las 24 h** y solo funciona si la app y la tienda son de la **misma organización**. Con una tienda de otra organización devuelve `shop_not_permitted`. Para eso hace falta OAuth con código de autorización (token offline).
- **Con `read_orders`, una app solo ve los últimos 60 días de pedidos.** Para el histórico hace falta `read_all_orders`, que se solicita aparte. Si falta, los pedidos antiguos no aparecen y no hay error.
- La REST Admin API es "legacy" desde el 1-oct-2024. Las apps públicas nuevas deben usar GraphQL desde abril de 2025.

**Evidencia**
- https://changelog.shopify.com/posts/legacy-custom-apps-can-t-be-created-after-january-1-2026 : no se pueden crear apps personalizadas en el admin desde el 1-ene-2026.
- https://shopify.dev/changelog/admin-created-custom-apps-are-now-built-and-managed-in-the-dev-dashboard : migración al Dev Dashboard (16/17-nov-2026); los tokens existentes siguen funcionando.
- https://shopify.dev/docs/apps/build/authentication-authorization/access-tokens/client-credentials-grant : tokens de 24 h; solo tiendas de la misma organización; error `shop_not_permitted`.
- https://shopify.dev/docs/api/usage/access-scopes : por defecto solo los últimos 60 días de pedidos; `read_all_orders` requiere solicitud aparte.
- https://community.shopify.com/t/how-to-add-read-all-orders-option-to-custom-app/173347 : comerciantes que no encuentran cómo añadir `read_all_orders` a una app personalizada.
- https://shopify.dev/docs/api/admin-rest : REST Admin API legacy desde el 1-oct-2024.

**Por qué nuestra lógica falla**
- **Comerciante nuevo de 2026:** no puede seguir nuestra guía. El token que consiga por client credentials caduca en un día, así que la "actualización programada semanal" que promete la guía falla a la semana siguiente.
- **Agencia** (canal clave según `market-research-2026-11-30.md`, fila 11): no puede conectar la tienda de su cliente con client credentials, porque es otra organización.
- **Histórico de 60 días:** aunque consiga un token, sin `read_all_orders` el paquete clientes y el LTV se calculan sobre 60 días. Eso queda justo en el umbral de bloqueo `MIN_HISTORY_DAYS = 60` y muy por debajo de los 180 días que pide Klaviyo. Las cohortes y el churn salen vacíos o engañosos sin ningún aviso.

**Cambio propuesto**
1. **Credencial `client_id:client_secret`:** el driver obtiene y renueva el token de 24 h él mismo, con caché del token y su caducidad dentro del secreto cifrado. Los tokens heredados siguen funcionando.
   - Datos: el formato del secreto pasa a JSON. Sin migración de BD si el secreto ya es texto cifrado; hay que detectar el formato.
2. **Comprobar permisos** en "Probar conexión" con `GET /admin/oauth/access_scopes.json`. Si falta `read_all_orders`, avisar en rojo: "Solo verás los pedidos de los últimos 60 días. Añade el permiso Read all orders a tu app."
   - Además, tras leer, comparar el `created_at` más antiguo con la fecha de inicio pedida y avisar.
   - Error codificado nuevo `shopify_orders_limited_60d` (en+es).
3. **A medio plazo:** una app de Shopify con distribución personalizada u OAuth (token offline) para agencias, y migrar las lecturas de pedidos a GraphQL bulk operations antes de que REST tenga fecha de cierre.
4. **Copy:** reescribir la sección Shopify de `connections.mdx` con los pasos del Dev Dashboard, sin "app personalizada del admin".

- Esfuerzo: **M** (credenciales y aviso de permisos), **L** (OAuth y GraphQL).

---

## BA-P3. Decimos "contacta primero a los de mayor riesgo de abandono": es justo el error documentado de las campañas de retención

- Severidad: **alta**. Área: churn (plantilla y paquete clientes) y relación con uplift.

**Qué asumimos**
- `WT/sv2-int19/services/api/pycaret_server/use_case_text.py` (`churn-prediction.result_use`): "Llama primero a los clientes de lo alto de la lista, con una oferta de retención."
- La pestaña Atrasados de `customers.mdx` se describe como "una lista rápida para contactar", ordenada por gasto.
- En los segmentos RFM (`locales/es/data.json`, `at_risk.todo`): "Contáctalos personalmente con una oferta".
- El paquete clientes genera "Riesgo de abandono" para puntuar y actuar sobre los de mayor probabilidad.

**Cómo funciona en el sector**
- La evidencia experimental es clara: los clientes con más riesgo de irse no son los que mejor responden a una acción de retención.
- Ascarza combinó dos experimentos de campo con ML. Seleccionar por sensibilidad a la oferta (uplift) en lugar de por riesgo redujo mucho más el abandono. El trabajo ganó el premio Paul E. Green 2018 y el Weitz-Winer-O'Dell 2023.
- En la práctica: puntuar riesgo × valor para priorizar, pero decidir **a quién dar la oferta** con un grupo de control y medición incremental.
- Además, una oferta a quien iba a comprar igual regala margen. Es el caso de los "seguros" en la literatura de uplift.

**Evidencia**
- https://www.ama.org/2019/04/24/escarzas-retention-futility-targeting-high-risk-customers-might-be-ineffective-wins-2018-award/ : premio AMA al artículo; los de mayor riesgo no son necesariamente los mejores objetivos.
- https://knowledge.wharton.upenn.edu/article/why-retention-plans-dont-work/ : resumen divulgativo del mismo hallazgo.
- https://arxiv.org/abs/1911.08729 : Gubela et al.; maximizar conversiones incrementales y maximizar beneficio pueden divergir; el descuento a quien compraría igual reduce margen.

**Por qué nuestra lógica falla**
- Un e-commerce que sigue el consejo gasta el presupuesto de retención en clientes que no se pueden salvar (ya decidieron irse) o en los que iban a volver igual.
- Y no deja grupo de control. Ese grupo es justo el dato que nuestra pestaña "A quién le sirve" exige: `uplift_group_too_small`. El producto recomienda un proceso que impide usar nuestro propio paquete de uplift.

**Cambio propuesto**
1. **Copy (S):**
   - `use_case_text.py` churn: "Usa la lista para elegir a quién vigilar, no a quién regalar. Antes de una oferta, deja sin contactar a un grupo al azar (por ejemplo el 10-20%) y compara después."
   - Igual en `at_risk.todo`, `cant_lose.todo` y en la sección Atrasados de `customers.mdx`.
2. **Producto (M):** en la exportación CSV de puntuados (paquete clientes, predicciones por lotes y push a CRM), una opción "Reservar grupo de control (%)".
   - Añade una columna `grupo` = `contactar`/`control`, aleatoria y reproducible con semilla.
   - Con eso, la próxima campaña produce el conjunto que necesita `POST /runs/{id}/uplift`.
   - Para el push a HubSpot o Shopify, la etiqueta o propiedad del grupo de control no se envía como "contactar".
3. **Orden de la lista:** por defecto, "riesgo × valor esperado" en vez de solo riesgo, y un texto que lo explique.

- Datos: sin migración (columna en exportaciones).
- Coherencia: enlaza paquete clientes → campaña → uplift, en lugar de tres herramientas sueltas.
- Esfuerzo: **S** (copy) + **M** (grupo de control en exportaciones).

---

## BA-P4. El "abandono" en tiendas sin suscripción se define con 90 días fijos y mezcla a compradores únicos y a clientes ya perdidos

- Severidad: **alta**. Área: paquete clientes (churn).

**Qué asumimos**
- `customers/service.py`: `DEFAULT_CHURN_DAYS = 90`.
- `features.py::labels`: `churned = 1` si no hay pedido en los 90 días posteriores al corte.
- `features.py::customer_table`: entran **todos** los clientes con algún pedido antes del corte, incluidos los que compraron una vez hace tres años.
- Entrenamiento con un único corte (`plan_windows`). La métrica de orden es AUC (`api/customers.py:404-429`).

**Cómo funciona en el sector**
- En negocios no contractuales el abandono no se observa: nadie "da de baja" su relación con una tienda. Los modelos de referencia (BG/NBD, Pareto/NBD) estiman la probabilidad de que el cliente siga "vivo" a partir de su frecuencia y recencia, no con un umbral fijo.
- Klaviyo describe su riesgo de abandono en función del número de pedidos y de la frecuencia de cada cliente. Calcula la "fecha esperada del siguiente pedido" con el ritmo del propio cliente y, para compradores únicos, con el ritmo típico de la tienda ("la segunda compra suele llegar en 60 días").
- El ciclo de recompra cambia mucho entre categorías: café o alimento para mascotas frente a muebles o electrónica.

**Evidencia**
- https://help.klaviyo.com/hc/en-us/articles/360020919731 : el abandono depende del número y la frecuencia de pedidos; fecha esperada del siguiente pedido por cliente; compradores únicos con datos de toda la tienda.
- https://pymc-marketing.readthedocs.io/en/stable/notebooks/clv/bg_nbd.html : BG/NBD es el modelo de compra para el escenario no contractual (Fader, Hardie y Lee 2005).
- https://www.klaviyo.com/products/ai/what-are-predictive-analytics : ejemplo de compradores únicos con referencia de negocio (segunda compra en 60 días).

**Por qué nuestra lógica falla**
- **Tienda de muebles (recompra media de 9 a 12 meses):** el 90% de sus clientes sanos sale "abandonado". En una de café, 90 días es demasiado tarde.
- **Compradores únicos:** suelen ser la mayoría en e-commerce. El modelo aprende sobre todo "quien compró una vez no vuelve en 90 días", que ya es la tasa base.
- **Clientes ya perdidos:** son ejemplos fáciles e inflan el AUC, que puede salir de 0,85 o más sin que el modelo sepa ordenar a los clientes activos, que son los que importan.
- **Puntuación:** el "clientes hoy" también puntúa a los muertos, que llenan la parte alta de la lista.

**Cambio propuesto**
1. **Ventana derivada de los datos** (`features.py`, `service.py`): calcular la distribución de intervalos entre compras de los clientes recurrentes y proponer como ventana el percentil 80-90 (acotado 30-365).
   - Mostrarla: "En tu tienda, 8 de cada 10 clientes que vuelven lo hacen en 74 días: usamos 74." Los 90 fijos quedan como valor por defecto si no hay datos.
2. **Dos preguntas distintas:**
   - "¿Hará la segunda compra?" para compradores únicos (en un dataset aparte o con la columna `orders == 1` como estrato).
   - "¿Se está alejando?" para recurrentes.
3. **Población activa:** excluir del entrenamiento y del "clientes hoy" a quien lleve más de N ventanas sin comprar (por ejemplo 3×), y contarlos en una nota ("312 clientes ya inactivos no se puntúan").
4. **Varios cortes** (por ejemplo 3 trimestrales apilados), para que una temporada no defina el modelo.
5. **Copy:** en la guía, "abandono = no vuelve a comprar en tu ciclo habitual", explicando que es una definición elegida, no un hecho.

- Datos: los datasets generados cambian de forma. Los proyectos ya creados se quedan como están y no hace falta migración.
- Esfuerzo: **M**.

---

## BA-P5. El "valor" (LTV) es una regresión de ingresos brutos a 12 meses ordenada por MAE: predice casi 0 para todos y no sirve para decidir cuánto invertir

- Severidad: **alta**. Área: paquete clientes (LTV).

**Qué asumimos**
- `features.py::labels`: `value_next` = suma de importes (brutos, ver BA-P1) en los 365 días siguientes.
- `api/customers.py:406`: pipeline de regresión con `lr`, `rf` y `gbr`, ordenado por **MAE**.
- La guía dice que "los valores son estimaciones... no una promesa en dinero". El resultado se entrega por cliente, para puntuar y exportar.

**Cómo funciona en el sector**
- El valor futuro de clientes de una tienda tiene muchos ceros (muchos no vuelven) y una cola larga.
- El artículo de Google sobre LTV lo explica: el error cuadrático maneja mal esos ceros. Proponen una distribución log-normal con inflación de ceros (ZILN) y evaluar con Gini normalizado y gráficos por deciles.
- El enfoque clásico es BG/NBD (cuántas compras) más Gamma-Gamma (cuánto por compra).
- Klaviyo advierte que sus predicciones de CLV son fiables por grupos de clientes, no por individuo.
- Las decisiones con LTV (cuánto pagar por captar o retener a un cliente) se toman sobre margen, no sobre facturación.

**Evidencia**
- https://arxiv.org/abs/1912.07753 : Wang, Liu y Miao (Google), ZILN; los ceros hacen inadecuado el error cuadrático; evaluar con Gini y deciles.
- https://pymc-marketing.readthedocs.io/en/latest/notebooks/clv/gamma_gamma.html : Gamma-Gamma para el gasto por transacción junto a BG/NBD.
- https://help.klaviyo.com/hc/en-us/articles/360020919731 : CLV a 1 año; fiable por grupos, no por individuos; 500 compradores, 180 días de historial y clientes con 3 o más pedidos.

**Por qué nuestra lógica falla**
- **El MAE favorece predecir cero:** el mejor predictor bajo MAE es la mediana. Si más de la mitad de los clientes gasta 0 en los 12 meses siguientes (lo normal en e-commerce), el modelo "ganador" predice cerca de 0 para casi todos y el ranking de valor se pierde.
- **Bruto, no margen:** el número incluye IVA y envíos y no descuenta coste. Un dueño que lo compara con su coste de captación cree que cada cliente vale de 2 a 4 veces más de lo que deja.
- **Contradicción en el umbral:** el paquete deja construir con 60 días y 50 clientes. Klaviyo pide 180 días y 500 compradores para lo mismo.

**Cambio propuesto**
1. **Métrica:** ordenar el pipeline de valor por una métrica de ranking (Gini normalizado o "captura del gasto en el decil superior"), o como mínimo por R²/RMSE en lugar de MAE.
   - Si las métricas disponibles no lo permiten, añadir un informe por deciles (gasto real frente a previsto) en la página del candidato.
2. **Modelo en dos partes:** P(compra en 12 meses) × gasto medio condicional (regresión solo sobre quienes compran), como plantilla del paquete.
   - O una referencia BG/NBD+Gamma-Gamma calculada sin ML en la pestaña de análisis, para comparar.
3. **Margen:** campo "Margen bruto medio (%)" en Avanzado (o columna de coste por producto) para mostrar "margen previsto". El nombre de la columna pasa a `gasto_previsto_12m` y "valor" se reserva para el margen.
4. **Mínimos:** subir el umbral de "crear modelos" a unos 180 días o al menos 200 clientes recurrentes, con mensaje explicativo. Las pestañas de análisis siguen sin mínimos.
5. **Copy:** presentar el resultado por segmentos o deciles ("el 10% de arriba gastará ~X de media") y no como euros por persona.

- Datos: sin migración.
- Esfuerzo: **M** (métrica, margen, mínimos y copy), **L** (modelo en dos partes o BTYD).

---

## BA-P6. El dinero del uplift está mal calculado y el umbral de "grupo de control" rechaza los diseños habituales en marketing

- Severidad: **alta**. Área: uplift.

**Qué asumimos**
- `WT/sv2-int19/services/api/pycaret_server/uplift/engine.py::economics`: `profit = qini * value - fraction * n * cost`.
  - La curva Qini en `k` es `Y_t(k) - Y_c(k)·N_t(k)/N_c(k)`, es decir, los resultados extra **solo entre los tratados** del top `k`.
  - El coste se aplica a las `k` personas.
- El modelo de coste es "dinero por persona a la que actúas" más "dinero por cada buen resultado extra" (`runs/uplift.mdx`), aplicado al ejemplo estrella: un descuento.
- `api/uplift.py`: `MIN_ARM_SHARE = 0.10` rechaza (`uplift_groups_unbalanced`) si el grupo menor es menos del 10%, sea cual sea su tamaño absoluto.
- El umbral de "persuadibles" es 0,02 absoluto para respuestas sí/no.

**Cómo funciona en el sector**
- Si mañana actúas sobre el top `k`, tratas a las `k` personas. Los resultados extra esperados son `k·(tasa_tratados − tasa_control)`, que es la curva de uplift que el propio motor ya calcula, no la Qini.
- **Descuentos:** el coste no es por contacto sino por **canje**. Se paga también a los "seguros" que habrían comprado igual, y por eso el beneficio por uplift difiere del de conversiones (Gubela et al.; Proença y Moraes estudian promociones con coste "solo cuando hay compra").
- **Grupos de control:** Klaviyo recomienda un grupo global de control de alrededor del **5%**. Braze permite entre el 1% y el 15% y recomienda al menos 1.000 usuarios.

**Evidencia**
- https://arxiv.org/abs/1911.08729 : uplift de ingresos y descomposición del beneficio de campaña.
- https://arxiv.org/abs/2306.13759 : costes que dependen de la respuesta (cupones que solo cuestan si hay compra).
- https://help.klaviyo.com/hc/en-us/articles/18138290642971 : grupo de control global de ~5% de los perfiles.
- https://www.braze.com/resources/articles/using-global-control-groups-to-measure-the-impact-of-customer-engagement : control del 1-15%, al menos 1.000 usuarios.

**Por qué nuestra lógica falla**
- **Ejemplo con un test 50/50:** 1.000 personas, compra del 6% tratados frente al 3% control, 40 € de margen por compra extra y 1 € por contacto.
  - Real: +30 compras extra → 1.200 € − 1.000 € = **+200 €**.
  - Nuestro cálculo: 15 × 40 − 1.000 = **−400 €**.
  - El sesgo es igual a la proporción de tratados.
- **Costes de descuento:** con un descuento de 10 € canjeado por todos los compradores del top `k`, ignorar el coste de los que compraban igual hace que veamos rentable una campaña que pierde dinero. La tienda regala margen.
- **Control del 5%:** el diseño habitual de 95/5 (por ejemplo 40.000 tratados y 2.000 de control) se rechaza aunque tiene muestra de sobra. La guía promete "usa tus datos de una prueba real" y la herramienta rechaza la prueba real más común.

**Cambio propuesto**
1. **Beneficio** (`engine.py::economics`): calcularlo con la curva de uplift (todos los `k` tratados): `incremental = (ut − uc)·k`.
2. **Dos costes en el formulario:** "coste por contacto" (correo, SMS, llamada) y "coste por canje" (descuento por compra de un tratado).
   - Beneficio = `k·[(ut − uc)·margen − ut·coste_canje − coste_contacto]`.
   - Renombrar "Dinero por cada buen resultado extra" a "Margen por compra" (para resultado numérico, "margen % sobre el importe").
3. **Control mínimo** (`api/uplift.py`): sustituir el 10% por un mínimo absoluto del grupo menor (por ejemplo 300 a 1.000 filas, con su número de eventos).
   - Avisar (no rechazar) cuando el grupo menor está por debajo del 5%. Mantener `MIN_EVENTS`.
4. **Persuadibles:** umbral relativo a la tasa base o al efecto medio, en vez de 0,02 absoluto.
5. **Pruebas:** un test con el caso 50/50 de arriba. Actualizar la tabla de códigos de `uplift.mdx`.

- Datos: sin migración. `value_per_outcome` se mantiene y se añade `cost_per_redemption` (opcional). Cambia el contrato de la API: hay que documentarlo.
- Esfuerzo: **S-M**.

---

## BA-P7. "¿Por qué cambió?" solo sabe sumas y compara con el mes anterior: no separa precio, volumen y mezcla ni quita la estacionalidad

- Severidad: **media-alta**. Área: drivers.

**Qué asumimos**
- `WT/sv2-drivers/services/api/pycaret_server/drivers/analysis.py`: `AGGS = ("sum", "count")`. La métrica es una suma o un conteo.
- `compare.mode` por defecto `last_period` con `unit = month`: el último mes completo frente al anterior (`resolve_sides`).
- Los segmentos se ordenan por cuánto del cambio absoluto acumulan.
- Los resúmenes programados (`digest.py`) reutilizan esa configuración.

**Cómo funciona en el sector**
- **Price-volume-mix (finanzas):**
  - Efecto precio = (precio real − precio base) × volumen real.
  - Efecto volumen = (volumen real − volumen base) × precio base.
  - Mezcla = cambio de peso de cada producto valorado a precio base.
  - FTI recomienda hacerlo a nivel SKU y con una unidad de medida coherente.
- **Métricas de tasa** (conversión, ticket medio, margen %): el cambio se separa en efecto **tasa** (cambia cada segmento) y efecto **mezcla** (cambia el peso de cada segmento). Si no, aparece la paradoja de Simpson: la tasa global cae aunque mejoren todos los segmentos.
- **Estacionalidad:** retail compara con el mismo periodo del año anterior. El calendario 4-5-4 de la NRF existe para que esas comparaciones sean semana a semana y día a día equivalentes. Tableau Pulse ofrece "periodo anterior" y "mismo periodo del año anterior".

**Evidencia**
- https://www.financialprofessionals.org/training-resources/resources/articles/Details/what-is-variance-analysis : fórmulas de variación de precio y volumen (AFP).
- https://www.fticonsulting.com/en/spain/insights/white-papers/quantifiable-approach-price-volume-mix-analysis : PVM a nivel SKU, unidad de medida coherente.
- https://us.fitgap.com/stack-guides/explaining-kpi-trends-with-mix-vs-rate-driver-decomposition : descomposición tasa/mezcla con término de interacción.
- https://nrf.com/resources/4-5-4-calendar : el calendario 4-5-4 existe para comparar periodos entre años.
- https://help.tableau.com/current/online/en-us/pulse_insights_platform_insight_types.htm : comparación con periodo anterior y con el año anterior.

**Por qué nuestra lógica falla**
- **Diciembre frente a noviembre:** en una tienda LatAm, enero frente a diciembre o diciembre frente a noviembre (Buen Fin, Black Friday, Navidad, Hot Sale) sale "cayó un 40%" en el resumen mensual, aunque el año sea bueno. El correo programado manda alarmas falsas cada enero.
- **Meses de distinta longitud:** febrero frente a enero da −10% solo por tener tres días menos. No se avisa del número de días ni de fines de semana.
- **Sin precio ni volumen:** "Norte bajó 12.000" no dice si vendió menos unidades o más barato. Es la primera pregunta de un controller, y la herramienta no puede responderla aunque la tabla tenga cantidad y precio.
- **Sin tasas:** "¿por qué bajó la conversión o el ticket medio?" no se puede preguntar. Contar filas de un segmento que creció en tráfico confunde mezcla con rendimiento.

**Cambio propuesto**
1. **Métricas de cociente:** `metric = {agg: "ratio", numerator, denominator}`. Por segmento, devolver efecto tasa, efecto mezcla e interacción. La cascada pasa a mostrar "mezcla" y "tasa".
2. **Modo "precio/volumen/mezcla":** opcional si se eligen columnas de cantidad e importe (o precio). Desglose PVM por producto o categoría.
3. **Comparar con "el mismo periodo del año anterior"** (`compare.mode = "same_period_last_year"`):
   - Por defecto en mes y trimestre cuando hay 13 meses o más de datos.
   - Cuando los periodos difieren en días, mostrar el ritmo diario y avisar (`period_length_differs`).
4. **Narrativa:** cuando el cambio total cae dentro de la variación estacional histórica, decirlo.
5. **Datos:** `VERSION = 2` de la configuración. Los resúmenes guardados se leen con los valores por defecto antiguos (sin migración de filas, solo lectura tolerante).

- Coherencia: la misma definición de "venta neta" que BA-P1.
- Esfuerzo: **M**.

---

## BA-P8. El recomendador ignora las reglas del negocio: sugiere productos agotados o descatalogados, no recomienda "volver a comprar" y no ve productos nuevos

- Severidad: **media**. Área: recomendador.

**Qué asumimos**
- `WT/sv2-recsys/services/api/pycaret_server/recsys/engine.py` y `api/recommenders.py:75`: la única regla en tiempo de petición es `exclude_seen` (por defecto `true`).
- No hay tabla de catálogo (stock, activo, categoría, margen).
- La guía: "Un recomendador no se actualiza solo: cuando tengas compras nuevas, crea uno nuevo." Un producto nuevo no existe en el modelo hasta reconstruir.
- La columna "Cantidad o valoración" se suma y se usa como confianza positiva (`log1p`): una valoración de 1 estrella cuenta como interés.
- La evaluación oculta lo último de cada cliente, pero la popularidad y el entrenamiento ven compras posteriores de otros clientes (sin línea temporal global).

**Cómo funciona en el sector**
- Los motores de recomendación comerciales incluyen reglas de merchandising como función básica:
  - Coveo: excluir si `ec_in_stock = false`.
  - Adobe Commerce: filtro de stock y de "poco stock".
  - Relewise: regla de "fuera de stock" con umbral.
- En consumibles (alimentación, cosmética, mascotas) la recompra es el patrón principal. La investigación lo trata como problema propio (ReCANet, SIGIR'22) y los estudios de comida a domicilio separan recompra de exploración.
- Evaluar sin respetar la línea temporal global filtra información del futuro y sobreestima resultados (Ji et al., ACM TOIS 2023).

**Evidencia**
- https://docs.coveo.com/en/o8rk0050/ : reglas de filtro, ejemplo con `ec_in_stock`.
- https://experienceleague.adobe.com/en/docs/commerce/product-recommendations/admin/filters : excluir agotados y con poco stock.
- https://docs.relewise.com/docs/howto/out-of-stock.html : regla de agotados configurable.
- https://staff.fnwi.uva.nl/m.derijke/wp-content/papercite-data/pdf/ariannezhad-2022-recanet.pdf : la recompra domina en supermercado y requiere modelarla.
- https://arxiv.org/abs/2402.14440 : recompra frente a exploración; distintos recomendadores para cada una.
- https://arxiv.org/abs/2010.11060 : fuga de datos en la evaluación offline por ignorar la línea temporal global.

**Por qué nuestra lógica falla**
- Una tienda que conecta el endpoint a su web o a sus correos muestra productos agotados o retirados (clics que no convierten y quejas), porque el modelo se construyó con ventas pasadas y no se puede filtrar por petición.
- **Tienda de café:** con `exclude_seen = true`, nunca sugiere volver a comprar la bolsa que el cliente compra cada mes, que es su recomendación más rentable.
- **Moda o catálogo estacional:** los productos nuevos no salen hasta que alguien reconstruye a mano.
- **Veredicto inflado:** "mejor que los más vendidos" puede estar sobreestimado por la fuga temporal.

**Cambio propuesto**
1. **Filtros por petición** en `POST /recommend` y `/similar`: `exclude_items` y `only_items` (listas acotadas).
2. **Catálogo opcional** adjunto al recomendador: un dataset con `item`, `activo`, `en_stock`, `categoria` y `margen`, releído con la actualización de datos existente.
   - Filtrado en el servidor y desempate opcional por margen.
   - Datos: columnas nuevas en la tabla de recomendadores (`catalog_source_id`, `rules` JSON). **Requiere migración alembic.**
3. **Modo "volver a comprar":** `exclude_seen` con valor por defecto según la recompra observada en los datos (si más de X% de los pares cliente-producto se repite, el valor por defecto es `false`), o un endpoint `buy_again` ordenado por intervalo de recompra.
4. **Reconstrucción programada** reutilizando el planificador. Los productos nuevos sin historial entran por "novedades o populares de su categoría".
5. **Valoraciones:** separar "cantidad" (implícita) de "valoración" (explícita, con umbral, por ejemplo 4 o más = positivo, y las bajas excluidas).
6. **Evaluación:** corte temporal global cuando hay fecha.

- Esfuerzo: **M**.

---

## BA-P9. RFM: la puntuación de frecuencia por percentiles se rompe con muchos compradores únicos, y el importe (M) se calcula pero no se usa, aunque los textos dicen "gastan mucho"

- Severidad: **media**. Área: paquete clientes (RFM).

**Qué asumimos**
- `customers/analysis.py::_score`: puntuación 1-5 por rango percentil con `rank(method="min")`.
- `segment_of(r, f)` usa solo R y F. `m_score` se calcula pero ningún segmento lo usa.
- Los textos (`locales/es/data.json`) dicen:
  - `champions`: "compran a menudo, hace poco y **gastan mucho**".
  - `cant_lose`: "**grandes compradores** del pasado".

**Cómo funciona en el sector**
- Con frecuencias muy sesgadas (la mayoría compra una vez), los quintiles no producen grupos útiles. La práctica es usar bandas fijas (1, 2, 3, 4-5, 6+) o percentiles más gruesos.
- Klaviyo usa los percentiles 33 y 66 de los datos y da la misma puntuación a valores iguales.
- Bloomreach propone bandas manuales para la frecuencia.

**Evidencia**
- https://help.klaviyo.com/hc/en-us/articles/17797937793179 : RFM de Klaviyo, umbrales por percentiles 33/66, empates con la misma puntuación.
- https://documentation.bloomreach.com/engagement/docs/rfm-segmentation-explained : bandas manuales de frecuencia.
- https://www.shopify.com/blog/rfm-analysis : guía práctica de RFM para tiendas.

**Por qué nuestra lógica falla**
- **Ejemplo:** con un 70% de compradores únicos, todos esos tienen F = 1. Quien hizo **2 pedidos** tiene percentil 0,70 y recibe **F = 4**. Un cliente reciente con 2 pedidos de 15 € es "Mejores clientes" y recibe el consejo de pedirle reseñas y acceso anticipado.
- **M ignorado:** un cliente B2B con 3 pedidos de 5.000 € y uno con 3 pedidos de 10 € caen en el mismo segmento, mientras el texto promete "gastan mucho". El dueño desconfía de la herramienta en cuanto revisa su propia lista.

**Cambio propuesto**
1. **Frecuencia:** bandas fijas para F (1, 2, 3, 4-5, 6+) cuando más del 50% tiene un solo pedido; si no, percentiles. Mostrar los cortes usados en la pestaña Segmentos.
2. **Importe:** usar M combinando F y M (media de F y M, como en las plantillas de 11 segmentos más extendidas), o corregir los textos para no hablar de gasto.
3. **Pruebas:** un caso con 70% de compradores únicos.

- Datos: sin migración.
- Esfuerzo: **S**.

---

## BA-P10. El paquete UE ignora el papel de quien lo usa y las fechas reales, y no cubre la obligación que sí afecta hoy a una pyme de marketing: el derecho a oponerse al perfilado

- Severidad: **media**. Área: cumplimiento (paquete UE).

**Qué asumimos**
- `WT/sv2-int19/services/api/pycaret_server/compliance/questionnaire.py`: clasifica en prohibido, alto, limitado o mínimo (`VERSION = "2026-12-06"`).
  - Lista obligaciones de alto riesgo sin fechas.
  - Afirma que "la alfabetización en IA sigue aplicándose" (art. 4).
  - El último punto trata al cliente como alguien que "solo usa un sistema creado por otra empresa". En mymlflow, el cliente entrena su propio modelo.
- El RGPD solo aparece como nota del art. 22 para decisiones sí/no.
- `security/trust.mdx` presenta el paquete como apoyo para "preparar tu documentación".

**Cómo funciona en el sector**
- **Ómnibus digital:** el Reglamento (UE) 2026/1744 (DO de 24-jul-2026) aplaza los sistemas de alto riesgo independientes (anexo III) al **2-dic-2027**, y los integrados en productos al 2-ago-2028.
  - El art. 50 (transparencia) se aplica desde el 2-ago-2026, con prórroga del marcado de contenido sintético hasta el 2-dic-2026 para sistemas ya en el mercado.
  - El art. 4 se suaviza: hay que "apoyar" la alfabetización del personal, no garantizar un nivel.
- **Papel del cliente:** quien desarrolla un sistema de IA y lo pone en servicio con su nombre es **proveedor**, no solo responsable del despliegue. Una pyme que entrena su modelo en mymlflow es ambas cosas.
- **RGPD y marketing:** para los usos reales del paquete (churn, RFM, LTV, uplift, push de puntuaciones a CRM), lo que obliga hoy es el RGPD. El art. 21(2)-(3) da un derecho **absoluto** a oponerse al marketing directo, "incluido el perfilado en la medida en que esté relacionado". Tras la oposición, esos datos no se pueden tratar para ese fin. Mantener una lista de supresión sí está permitido.
- **LatAm:** en Brasil, la LGPD (art. 20) da derecho a pedir la revisión de decisiones automatizadas, incluido el perfil de consumo. La reforma chilena (Ley 21.719) se aplazó al 15-oct-2027 según Garrigues (Ley 21.855).

**Evidencia**
- https://www.europarl.europa.eu/legislative-train/package-digital-package/file-digital-omnibus-on-ai : adoptado; Reglamento (UE) 2026/1744, DO de 24-7-2026; alto riesgo independiente el 2-12-2027.
- https://www.gibsondunn.com/eu-ai-act-omnibus-agreement-postponed-high-risk-deadlines-and-other-key-changes/ : nuevas fechas, art. 50 y art. 4 suavizado.
- https://artificialintelligenceact.eu/article/3/ : definición de proveedor y de responsable del despliegue.
- https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/individual-rights/individual-rights/right-to-object : oposición absoluta al marketing directo, incluido el perfilado; listas de supresión permitidas.
- https://dataprotection.ie/en/individuals/know-your-rights/right-object-processing-personal-data-article-21-gdpr : autoridad irlandesa sobre el art. 21.
- https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709compilado.htm : LGPD art. 20, revisión de decisiones automatizadas que definen el perfil de consumo.
- https://www.garrigues.com/es_ES/noticia/chile-aplaza-octubre-2027-entrada-vigencia-nueva-ley-proteccion-datos-personales-modifica : Chile aplaza la vigencia al 15-oct-2027.

**Por qué nuestra lógica falla**
- **Sin fechas ni papel:** una pyme que marca "empleo" o "solvencia" recibe una lista de diez obligaciones de alto riesgo sin fecha ni papel, y puede gastar en consultoría para 2026 algo que no aplica hasta diciembre de 2027.
- **Lo que sí aplica, sin cubrir:** una tienda que usa churn/RFM y empuja puntuaciones a HubSpot o etiquetas a Shopify sale "riesgo mínimo, sin obligaciones específicas". Pero si un cliente se opuso al marketing, seguimos perfilándolo y escribiendo su puntuación en el CRM. Ninguna exportación ni push respeta una lista de supresión. Es el incumplimiento más probable y más fácil de denunciar.
- **Mercado principal LatAm:** el paquete no menciona su ley de referencia más avanzada.

**Cambio propuesto**
1. **Cuestionario** (`questionnaire.py`):
   - Pregunta 0, "¿Quién creó el modelo?" (tú / otra empresa): decide proveedor o responsable del despliegue y filtra las obligaciones.
   - Columna "desde" en cada obligación: art. 5 y art. 4 desde el 2-2-2025; art. 50 desde el 2-8-2026; anexo III desde el 2-12-2027.
   - Reescribir el texto del art. 4 según el ómnibus. Subir `VERSION` (las evaluaciones guardadas conservan su versión).
2. **Bloque "Datos personales y marketing"** (siempre visible si el despliegue puntúa personas): base jurídica, aviso de privacidad que mencione el perfilado, derecho de oposición, evaluación de impacto (DPIA) si el perfilado es sistemático, y la nota LGPD art. 20 para Brasil.
3. **Lista de supresión por espacio de trabajo** (ids o correos de clientes que se opusieron), aplicada en: exportaciones del paquete clientes, lista de uplift, predicciones por lotes y programadas, y `connections/{id}/push`.
   - Con contador "N clientes excluidos por oposición".
   - Datos: tabla nueva `suppression_entries (workspace_id, key_hash, created_at)`. **Migración alembic.** Guardar hash, no el correo en claro.
4. **Copy** en `trust.mdx`: "El Reglamento de IA rara vez afecta a una tienda; el RGPD sí".

- Esfuerzo: **M**.

---

## Hallazgos menores (con evidencia, prioridad baja)

**BA-P11 (baja). La "confianza" de Etiquetar y extraer es la que la IA dice tener**
- Qué hacemos: `WT/sv2-llmextract/.../llm_extract/core.py` usa `DEFAULT_MIN_CONFIDENCE = 0.5` sobre la confianza que el modelo declara, y guarda `<col>_confidence` como si fuera una probabilidad. La comparación con respuestas correctas se hace sobre 20 filas.
- Evidencia: los LLM son sistemáticamente sobreconfiados cuando expresan su confianza en palabras (valores del 80-100%). Xiong et al., ICLR 2024: https://arxiv.org/abs/2306.13063
- Consecuencia: casi nada queda por debajo de 0,5, el filtro no protege, y 20 filas dan un margen de error de unos ±20 puntos.
- Cambio:
  - Renombrar a "autoevaluación de la IA" en la UI y la guía.
  - Pedir una muestra de revisión de 50-100 filas aleatorias y mostrar la coincidencia con su intervalo.
  - Cuando exista columna de verdad, calibrar el umbral con ella.
- Esfuerzo: **S**.

**BA-P12 (baja). "Pregunta a tus datos" no tiene definiciones de métricas compartidas**
- Qué hacemos: `ask_data/dsl.py` solo agrega una columna (`sum`, `mean`...). No hay cocientes (ticket medio = ventas / pedidos) ni definiciones guardadas ("ventas = neto sin cancelados").
- Evidencia: con una capa semántica, la exactitud de las respuestas de LLM sobre datos sube entre 17 y 23 puntos en un benchmark de 2026 con tres modelos: https://arxiv.org/abs/2604.25149. El benchmark del fabricante, dbt, va en la misma línea: https://docs.getdbt.com/blog/semantic-layer-vs-text-to-sql-2026
- Consecuencia: dos personas que preguntan "ventas de noviembre" reciben columnas distintas (`total` o `subtotal`), y "ticket medio" se calcula como media de una columna por fila.
- Cambio: "Métricas del espacio" (nombre, fórmula de cociente, filtros), usadas por Pregunta a tus datos, Drivers (BA-P7) y el paquete clientes (BA-P1).
- Esfuerzo: **M**.

## Descartado por falta de evidencia suficiente

- **Aprobaciones** (`sv2-approvals`): el flujo de cuatro ojos sigue la práctica habitual. La excepción de autoaprobación con un único aprobador es discutible, pero no encontré una fuente sectorial que la invalide para pymes.
- **RAG** (`sv2-rag`): no hay control de vigencia de documentos (versiones viejas y nuevas de una política se citan a la vez). Es plausible, pero no reuní evidencia externa.
- **Prioridad de Shopify, WooCommerce y HubSpot frente a Tiendanube, Mercado Libre o VTEX en LatAm:** Tiendanube declara más de 180.000 tiendas (https://tiendanube.com/mx/prensa/compania), pero no encontré una cuota fiable de Shopify en la región para compararla.
- **Cohortes por mes de adquisición** (`analysis.py::cohorts`): coinciden con la práctica estándar. No hay hallazgo.

---

## Resumen (10 líneas)

1. Lo más grave: el paquete clientes suma ingresos brutos (con IVA y envío), cuenta pedidos cancelados y reembolsados y junta a todos los invitados de WooCommerce en un cliente "0". El LTV, el RFM y el ABC salen inflados (BA-P1).
2. Desde el 1-ene-2026 no se pueden crear las "apps personalizadas del admin" que pide el conector de Shopify. El sustituto da tokens de 24 h y no sirve a agencias, y sin `read_all_orders` solo se leen 60 días sin aviso (BA-P2).
3. La plantilla de churn y los textos RFM mandan dar ofertas a los de mayor riesgo, lo que la evidencia de campo (Ascarza, JMR 2018) muestra que no funciona. Además impide reunir el grupo de control que pide nuestro uplift (BA-P3).
4. El churn usa 90 días fijos para cualquier negocio, mezcla compradores únicos y clientes ya perdidos e infla el AUC (BA-P4).
5. El "valor" se ordena por MAE sobre un objetivo lleno de ceros, así que predice ~0. Es ingreso bruto, no margen, y promete euros por persona (BA-P5).
6. El dinero del uplift infravalora el beneficio en proporción a los tratados (un 50% en un test 50/50) e ignora el coste del descuento a quien compraba igual. También rechaza el control del 5% que recomiendan Klaviyo y Braze (BA-P6).
7. "¿Por qué cambió?" solo suma, compara mes contra mes y no separa precio, volumen y mezcla ni tasas: habrá falsas alarmas cada enero (BA-P7).
8. El recomendador no filtra agotados ni descatalogados, excluye por defecto la recompra (clave en consumibles) y no ve productos nuevos sin reconstruir (BA-P8).
9. RFM: con muchos compradores únicos, 2 pedidos ya dan F = 4 ("Mejores clientes"), y M no se usa aunque los textos hablan de gasto (BA-P9).
10. Paquete UE: faltan el papel (proveedor o responsable del despliegue), las fechas del ómnibus (alto riesgo el 2-dic-2027) y lo que sí obliga hoy: la oposición absoluta al perfilado de marketing (RGPD art. 21), sin lista de supresión en exportaciones ni en el push (BA-P10).
