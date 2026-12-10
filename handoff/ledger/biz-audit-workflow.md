# Auditoria de logica de negocio: flujo principal (BIZ-AUDIT-WORKFLOW, 2026-12-07)

Area: el camino datos -> preparar -> entrenar -> elegir modelo -> desplegar -> predecir -> monitorizar -> reentrenar, juzgado por como una pyme (y su analista) usa de verdad una prediccion.

Alcance y fuentes. Solo lectura. Codigo de `sv2-int19` (integracion actual). Los paquetes de negocio que aun **no estan en int19** los lei en sus ramas y en sus disenos del ledger, y lo digo en cada hallazgo: paquete clientes (`sv2-custpack`, `design-custpack.md`), conectores de tienda/CRM (`sv2-shopconn`, `design-shopconn.md`), "por que cambio" (`sv2-drivers`, `design-drivers.md`), aprobaciones y lotes guardados (`design-approvals.md`). Data Doctor tampoco esta en int19 (`design-datadoctor.md`). Investigacion web del 2026-12-07; marco cada fuente como oficial (docs del proveedor o del proyecto), academica o de terceros.

Lo que **no** es un hallazgo (lo revise y esta bien pensado): las instantaneas versionadas con deteccion de cambios de esquema y "retener" (`data_refresh.py`), el corte por fecha sin fuga en las tablas del paquete clientes (`customers/features.py`), los avisos de fuga de la preparacion de datos (`dataprep/engine.py`: `leak_time_unaware_join`, `leak_future_as_of`), el reentreno que crea version nueva y permite volver atras, y la palabra "donde, no por que" en los drivers. Descarte un hallazgo sobre aprobaciones (quien firma en una pyme) porque no encontre pruebas solidas de como lo hacen; solo menciono un detalle tecnico en H6.

Orden: por dano esperado a un cliente real que usa el producto tal como esta.

Decision del dueno (2026-12-07), tomada como cierta: no hay planes de suscripcion. mymlflow se vende con una licencia de precio unico; la app alojada da cuentas de evaluacion con todas las funciones y limites de uso claros. La facturacion fiscal queda fuera de alcance. Por eso ningun hallazgo trata de niveles, precios de plan ni facturas. Donde importa quien usa el producto, asumo evaluadores (cuenta alojada) y compradores de licencia (autoalojado), incluidas agencias y consultoras que lo usan con datos de sus clientes pyme. Los hallazgos van sobre la logica del flujo, y valen igual en los dos modos de uso.

---

## H1. Toda la evaluacion supervisada usa un reparto aleatorio aunque los datos sean de negocio con fecha

- **Severidad:** alta. **Area:** preparar / entrenar / elegir modelo.
- **Lo que suponemos.** El motor parte 70/30 al azar (estratificado en clasificacion) y valida con `stratifiedkfold` (`packages/engine/pycaret/core/experiment.py:329-331`, `613-627`). Para clasificacion y regresion solo se ofrecen `stratifiedkfold`, `kfold`, `groupkfold`, `stratifiedgroupkfold` (`services/api/pycaret_server/api/cv_settings.py:37-40`). `"timeseries"` se rechaza (`tests/test_fold_groups_api.py:115`), aunque el SDK y el MCP lo siguen listando (`packages/sdk-python/.../resources.py:50`, `packages/mcp-server/.../server.py:694`). Tener una columna de fecha no cambia nada. El propio diseno de Data Doctor lo reconoce: el chequeo `time_order` "no tiene arreglo: la validacion no tiene estrategia ordenada en el tiempo" (`design-datadoctor.md`). Sobre ese mismo reparto aleatorio se calculan el optimizador de decision y el calculo de impacto en dinero (`runs/decision.py`, `api/impact.py`), y la comparacion del reentreno (H5).
- **Como funciona en el sector.** Morosidad, abandono, leads, stock: los datos de una pyme son eventos con fecha, y el modelo siempre se usa sobre el mes siguiente. Banca y riesgo validan "fuera de tiempo" (out-of-time): entrenar con un periodo y medir con el siguiente. Con datos que cambian, el reparto aleatorio da cifras optimistas.
- **Evidencia.**
  - [Experian, validation samples](https://www.experian.com/blogs/insights/understanding-validation-samples/) (tercero, bureau de credito): distingue la muestra aleatoria "in-time" de la "out-of-time" de otro periodo y recomienda esta ultima para medir el rendimiento real.
  - [TabReD, arXiv 2406.19380](https://arxiv.org/pdf/2406.19380) (academica): con datos industriales que cambian en el tiempo, el reparto aleatorio da estimaciones "demasiado optimistas" frente al uso real.
  - [Evaluating ML models in non-standard settings, arXiv 2310.15108](https://arxiv.org/pdf/2310.15108) (academica): la CV aleatoria tiene sesgo optimista fuerte con dependencia temporal; la validacion fuera de muestra tiene menos sesgo.
  - [Multigrid, churn end-to-end](https://dev.to/multigrid/churn-prediction-end-to-end-fme) (tercero, practica): repartir por fecha de prediccion, no al azar.
- **Por que nuestra logica falla.** Una distribuidora entrena "facturas que se pagan tarde" con 2025 y 2026 mezclados. El holdout tiene filas de los mismos meses y clientes que el entrenamiento, asi que el AUC y el "beneficio esperado" del optimizador salen inflados. El dueno decide a cuantos llamar con esa cifra; en enero el modelo rinde menos y la herramienta pierde credibilidad. Ademas, el mismo cliente aparece en train y test (salvo que el usuario elija `groupkfold` a mano), con lo que el modelo "recuerda" clientes.
- **Cambio propuesto.**
  - Nueva estrategia `time_holdout` para clasificacion y regresion: elegir columna de fecha; el holdout es el ultimo X % del tiempo (o desde una fecha); la CV interna usa `TimeSeriesSplit` sobre filas ordenadas (opcional: agrupada por cliente). Archivos: `engine/core/experiment.py` (split), `api/cv_settings.py` (anadir a `ALLOWED` y validar fecha), `runs/run_preflight.py` (fecha sin huecos, minimo de filas por bloque), web: tarjeta de validacion.
  - **Por defecto** cuando hay una columna de fecha reconocida y la tarea es clasificacion/regresion: proponerla (no imponerla) desde la etapa de datos y desde Data Doctor (`time_order` pasa a tener arreglo de un clic `set_split time_holdout`). Las plantillas de caso de uso con fecha (morosidad, leads, abandono) la traen activada.
  - El informe PDF y el optimizador dicen sobre que periodo se midio ("probado con marzo-mayo 2026, datos que el modelo no vio").
  - Modelo de datos: `setup_params.validation = {strategy, date_column, holdout_from|holdout_share, group_column?}` dentro de `RunConfig` (mismo contrato para UI, API, MCP; arregla la incoherencia del SDK/MCP). Sin migracion (JSON). Quitar `"timeseries"` del SDK/MCP o mapearlo a la nueva estrategia.
  - Texto UI (es): "Tus datos tienen fechas. Para saber como funcionara el mes que viene, probamos el modelo con los meses mas recientes, que no ve al aprender."
  - Esfuerzo: **M**.

---

## H2. El paquete clientes define mal a quien se predice y que cuenta como compra

- **Severidad:** alta. **Area:** preparar (paquete clientes, rama `sv2-custpack`, no en int19).
- **Lo que suponemos.**
  - Poblacion: `customer_table(orders, cutoff)` toma **todo cliente que haya comprado alguna vez** antes del corte (`customers/features.py:32-34`), incluidos los que llevan anos sin volver.
  - Etiqueta: "abandono = no compra en los `churn_days` (90) siguientes al corte", igual para todos (`features.py:80-89`), aunque el mismo paquete calcula el intervalo propio de cada cliente para la lista de "atrasados" (2 x su intervalo medio).
  - Un solo corte: `cutoff = ultima_fecha - max(churn_days, value_days)`, es decir **un ano antes** con los valores por defecto (`customers/service.py:158-161`). El modelo de abandono aprende del comportamiento de hace un ano y no usa los ultimos 9 meses.
  - Devoluciones: las filas con importe <= 0 se **descartan** (`customers/orders.py:89-91`) en vez de restarse del pedido; los pedidos cancelados o de prueba se cuentan como compras.
- **Como funciona en el sector.** El abandono no contractual (tienda, distribuidor) se mide sobre clientes **activos** en el corte y respecto a su ciclo de compra; un cliente que no compra desde 2023 ya se perdio y no es un caso a predecir. Las herramientas de ecommerce excluyen pedidos cancelados, devueltos y de importe 0. Shopify mismo advierte que la exportacion incluye pedidos de prueba y muestra el total actual del pedido, no las ventas netas.
- **Evidencia.**
  - [Klaviyo, requisitos de analitica predictiva](https://help.klaviyo.com/hc/en-us/articles/360020919731) (oficial): cuenta solo clientes con pedidos "no cancelados, no devueltos y de importe mayor que 0", y exige 180 dias de historia, pedidos en los ultimos 30 dias y algunos clientes con 3+ pedidos.
  - [Shopify, diferencias de ventas](https://help.shopify.com/en/manual/reports-and-analytics/discrepancies/sales-discrepancies) (oficial): los pedidos de prueba estan en la exportacion de pedidos pero no en los informes de ventas; la exportacion muestra el total actual de cada pedido.
  - [arXiv 2608.18174, falsas alarmas estacionales en churn](https://arxiv.org/pdf/2608.18174) (academica): las etiquetas por ventanas adyacentes confunden estacionalidad con abandono.
  - [arXiv 2607.00473, ventanas de observacion](https://arxiv.org/pdf/2607.00473) (academica): elegir corte y ventanas cambia la cohorte y el resultado; hay que declararlos.
  - [Multigrid](https://dev.to/multigrid/churn-prediction-end-to-end-fme) (tercero): varios cortes, ventana fija y descartar filas cuya ventana no esta completa.
- **Por que nuestra logica falla.**
  - Con clientes perdidos hace anos dentro, la mitad de los "abandonos" son obvios (recencia 700 dias). El AUC sale alto, pero el modelo no distingue entre los clientes activos, que son los que importan. La lista de "alto riesgo" se llena de clientes ya perdidos que no vale la pena contactar.
  - Una ferreteria B2B cuyos clientes compran cada 4 meses tiene casi todos marcados como "abandono" a 90 dias. Una tienda de cafe con compra cada 3 semanas detecta tarde.
  - Las devoluciones descartadas suben el gasto total y el valor a 12 meses: el LTV queda inflado justo en las categorias con mas devoluciones (moda, que es la categoria lider en el Buen Fin segun AMVO, ver H7).
  - Con 18 meses de historia, el corte queda en el mes 6: solo se aprende de los clientes captados al principio.
- **Cambio propuesto.**
  - Poblacion: solo clientes activos en el corte (compra en los ultimos `active_days`, por defecto 365, o 3 x mediana del intervalo del negocio), con un aviso que diga cuantos quedan fuera.
  - Etiqueta: opcion "segun el ritmo de cada cliente" (no compra en `k` x su intervalo, minimo 30 dias) como predeterminada para negocios con recompra; la ventana fija queda como opcion avanzada.
  - Varios cortes apilados (por ejemplo, cada mes de los ultimos 6-12) con columna `snapshot_date`, validacion **agrupada por cliente y ordenada en el tiempo** (enlaza con H1). Da mas filas a pymes con pocos clientes.
  - Devoluciones: si hay `order_id`, restar las filas negativas del pedido original; mapeo opcional de columnas `status`/`cancelled`/`test`; Data Doctor avisa si el porcentaje de devoluciones supera el 5 %.
  - Archivos: `customers/features.py`, `customers/orders.py`, `customers/service.py`, `customers/mapping.py` (detectar `estado`, `cancelado`, `test`), textos `help/data` es/en. Sin migracion (las tablas son datasets). Coherencia: los mismos nombres de ventana que usa la lista de atrasados.
  - Texto UI (es): "Solo predecimos sobre tus clientes activos (compraron en el ultimo ano). Los demas ya se fueron: estan en la pestana Recuperar."
  - Esfuerzo: **M**.

---

## H3. El ciclo semanal (datos nuevos -> reentreno -> lista) no se mueve: las tablas del paquete clientes quedan congeladas

- **Severidad:** alta. **Area:** datos / predecir / reentrenar.
- **Lo que suponemos.** La investigacion de mercado pone como aceptacion "reentreno automatico semanal con pedidos nuevos y score escrito de vuelta" (`market-research-2026-12-07.md`, Ola 2), y el diseno de conectores dice que el refresco "ya da" ese camino (`design-shopconn.md`). Pero:
  - El paquete clientes solo acepta fuentes `csv_upload` (`sv2-custpack/.../api/customers.py:104`); una fuente Shopify, WooCommerce o base de datos hay que "importarla como fichero primero" (`design-custpack.md`).
  - El constructor escribe tres datasets nuevos tipo fichero: "churn training", "value training" y "customers now" (`design-custpack.md`, `customers/service.py:158-185`). Son copias estaticas. Un fichero no se puede refrescar (`data_refresh.py:252-261`, `upload_not_refreshable`).
  - El reentreno vuelve a leer "la ultima version del dataset de la receta" (`retraining.py:226`), que es la misma copia; las predicciones programadas releen la fuente en cada ejecucion (`design-schedpred.md`), que es la misma tabla "customers now" con el corte del dia en que se construyo.
- **Como funciona en el sector.** Los datos de una pyme viven en la tienda, el ERP o el CRM y cambian a diario. Los productos que venden prediccion de clientes recalculan solos: Klaviyo reentrena el modelo de CLV al menos cada semana y actualiza el perfil; Pecan describe puntuar todos los leads cada manana y enviarlos al CRM.
- **Evidencia.**
  - [Klaviyo](https://help.klaviyo.com/hc/en-us/articles/360020919731) (oficial): el modelo de CLV se reentrena al menos una vez por semana con los pedidos de la integracion.
  - [Pecan, lead scoring](https://pecan.ai/solution/lead-scoring-with-predictive-analytics/) (oficial, pagina de marketing): puntuacion diaria de cada lead enviada al CRM como lista priorizada.
  - [Google Cloud, batch inference](https://cloud.google.com/discover/what-is-batch-inference) (oficial): la inferencia por lotes es el metodo preferido para muchos procesos de negocio que no necesitan tiempo real.
- **Por que nuestra logica falla.** El dueno configura "cada lunes, los clientes en riesgo a mi correo". Cada lunes recibe **la misma lista**, con la recencia calculada el dia que pulso "Construir". El cliente que volvio a comprar sigue en la lista; el que dejo de comprar no aparece. El reentreno semanal compara el modelo con los mismos datos y nunca promueve nada. No se ve ningun error: simplemente la lista deja de tener sentido y el cliente deja de abrir el correo.
- **Cambio propuesto.**
  - Convertir el paquete clientes en una **receta derivada** (fuente `derived`, como `dataprep`), no en copias: `orders -> customer_table(cutoff = hoy)` para la tabla de puntuar y `cutoffs apilados` para las de entrenar. Al refrescar la fuente de pedidos, la receta se recalcula (usar el mismo `run_after_refresh` de `data_refresh.py:793-826`).
  - Aceptar como entrada cualquier fuente con instantanea (Shopify, WooCommerce, SQL, enlace), leyendo `active_snapshot_path`.
  - En predicciones programadas: si la fuente es derivada, reconstruirla antes de puntuar; poner en el correo "datos hasta el <fecha>" y avisar si la fuente no cambio desde la ultima ejecucion.
  - Archivos: `customers/service.py` (dejar de escribir csv, registrar `derived`), `data_refresh.py` (recalcular derivadas), `pred_schedules/runner.py` (`read_fresh_source`), web Customers (texto "se actualiza solo"). Migracion: no de esquema; si de los proyectos ya construidos (marcar sus datasets como "copia fija" con aviso y boton "Convertir en automatico").
  - Texto UI (es): "Esta lista se recalcula con tus pedidos nuevos cada vez que se actualizan. Ultimos datos: 6 dic 2026."
  - Esfuerzo: **M**.

---

## H4. La decision de negocio no llega a donde se usan las predicciones (listas, hojas, CRM)

- **Severidad:** alta. **Area:** desplegar / predecir.
- **Lo que suponemos.** El optimizador de decision calcula el umbral rentable con capacidad (`runs/decision.py`, `api/decision.py`), pero:
  - Solo se aplica en el endpoint REST y solo si se activa por despliegue (`api/decision.py:299-315`, `api/deployments.py:1343,1356`). Lotes, predicciones programadas y `=PREDECIR()` en Sheets/Excel devuelven `prediction` (etiqueta a 0,5) y `probability_*` (`serving.py:122-128`, `batch_predictions.py:346-350`, `Code.gs:263`). El diseno lo dice: "batch predictions have no decision" (`design-decision.md`).
  - La regla **se apaga sola** cuando cambia el `trial_id`, y eso ocurre en cada promocion de reentreno o de challenger (`decision.py:306`, `retraining.py` ~794, `challengers.py:645`): tras el primer reentreno automatico desaparece la columna `decision`, sin aviso.
  - La escritura al CRM (`POST /connections/{id}/push`, rama `sv2-shopconn`) es un endpoint manual de 200 registros, sin UI y sin enlace con las predicciones ("Push UI and write after a prediction automation are not in this task", `design-shopconn.md`).
  - No hay motivo por fila en lotes ni en listas; los "motivos" solo existen en What-if interactivo (`whatif/engine.py:331-357`).
- **Como funciona en el sector.** La pyme consume predicciones en una lista: hoja de calculo, segmento del CRM o del email marketing, lista de llamadas o de WhatsApp. El vendedor no ve un endpoint: ve "llama a estos 40 hoy, y por que". La capacidad (cuantas llamadas caben) es lo que fija el corte.
- **Evidencia.**
  - [Klaviyo](https://help.klaviyo.com/hc/en-us/articles/360020919731) (oficial): las predicciones viven en el perfil del cliente y se usan en segmentos y flujos.
  - [Pecan, lead scoring](https://pecan.ai/solution/lead-scoring-with-predictive-analytics/) (oficial): los scores se escriben en el CRM como lista ordenada.
  - [Notre Dame, lift charts](https://www3.nd.edu/~busiforc/handouts/DataMining/Lift%20Charts.html) (academica) y [Select Statistics, gains](https://select-statistics.co.uk/?p=3967) (tercero): en marketing directo se decide "hasta que decil contactar"; el corte es una profundidad de lista, no 0,5.
  - [scikit-learn, umbral sensible al coste](https://scikit-learn.org/stable/auto_examples/model_selection/plot_cost_sensitive_learning.html) (oficial): el umbral 0,5 no es el de negocio cuando los errores cuestan distinto.
  - [Meta/WhatsApp Business Summit Mexico](https://whatsappbusiness.com/es-la/resources/resource-library/whatsapp-business-summit-mexico-24/) y [Forbes Mexico](https://forbes.com.mx/whatsapp-y-startup-mexico-entrenaran-emprendedores-para-usar-la-aplicacion-en-sus-negocios/) (terceros): WhatsApp es canal de venta habitual de la pyme mexicana; no encontre una cifra regional fiable de 2025, asi que no la uso como dato.
- **Por que nuestra logica falla.** El dueno calcula en la pestana Impacto que lo rentable es contactar a los 60 con mas riesgo. Programa la lista semanal y recibe la tabla completa con `prediction = 0/1` a 0,5: 9 clientes "si" (muy pocos) o 400 (demasiados), segun el modelo. Tiene que repetir a mano el filtro (`top_n`) y adivinar el numero. Tras el reentreno de la semana, ni siquiera el endpoint lleva ya la decision. El trabajo del optimizador no llega a ninguna parte.
- **Cambio propuesto.**
  - Un unico **"criterio de accion"** por despliegue (umbral o "top N por capacidad" desde el optimizador) aplicado en todas las salidas: endpoint, lotes, programadas, Sheets (`=PREDECIR_DECISION()`), formulario publico. Columnas fijas de salida: ids, `score`, `rank`, `decision`, `motivo_1..3`.
  - El criterio sobrevive a reentrenos y challengers: se recalcula el umbral sobre el holdout del modelo nuevo manteniendo la misma regla de negocio (misma capacidad o mismo coste), y se registra en el log de decision; nunca se borra en silencio.
  - Programadas con destino "CRM/tienda": tras puntuar, `push` automatico del campo `mymlflow_*` (dry run la primera vez, resumen en el correo).
  - Motivos por fila baratos: los 3 rasgos con mas contribucion (reusar el motor de What-if por lotes con limite de filas, o SHAP lineal/arboles cuando exista).
  - Archivos: `batch_predictions.py`, `pred_schedules/runner.py` y `output.py`, `serving.py`, `api/decision.py` (no apagar en `trial_id` nuevo: recalcular), `retraining.py`/`challengers.py` (hook), `integrations` (Code.gs). Modelo: `deployments.decision_rule` pasa a `{mode: threshold|top_n|top_pct, cost_rule, recalibrated_at}`; migracion pequena para convertir el JSON actual.
  - Texto UI (es): "Esta regla decide a quien actuar en todas tus salidas: API, listas programadas, hojas de calculo. Si el modelo cambia, recalculamos el corte con la misma regla."
  - Esfuerzo: **M**.

---

## H5. El modelo se juzga con metricas que no son las del negocio, y el reentreno compara cosas distintas

- **Severidad:** alta. **Area:** elegir modelo / reentrenar.
- **Lo que suponemos.**
  - Clasificacion se ordena por **Accuracy** y regresion por **R2** si el usuario no elige otra (`runs/ranking.py:19-24`, `engine/pycaret/api/catalogue.py:184-189`). Las plantillas usan AUC, pero los pipelines que crea el paquete clientes y los creados a mano no.
  - El reentreno elige la metrica en el orden Accuracy, AUC, F1, R2... (`retraining.py`, `PREFERRED_METRICS`; docs `monitoring/retraining.mdx`), con margen por defecto 0, y **promueve solo** (`retraining.py:92,700-704`).
  - Compara la metrica **guardada del modelo actual** (de su entrenamiento original, `current_model_metrics`, `retraining.py:174-196`) con la del **mejor de N candidatos** entrenados sobre los datos nuevos, cada uno con su propio holdout. No hay un conjunto de prueba comun.
  - Data Doctor arregla el desbalance con `class_weight=balanced` (`design-datadoctor.md`), y no hay calibracion de probabilidades en ningun lado (solo una grafica, `api/plots.py:59,619`). Tampoco hay curva de ganancia/lift.
- **Como funciona en el sector.** En abandono, morosidad o leads la clase positiva es rara (5-15 %). Un modelo que dice "nadie se va" tiene 90 % de accuracy. El marketing directo juzga con ganancia por decil ("el 10 % de arriba trae el 30 % de los que responden") y con el beneficio a un umbral. Para comparar dos modelos hay que medirlos sobre los mismos datos recientes. Las probabilidades se muestran como "70 % de riesgo" y se usan en dinero: deben estar calibradas, y la reponderacion de clases las descalibra.
- **Evidencia.**
  - [scikit-learn, umbral sensible al coste](https://scikit-learn.org/stable/auto_examples/model_selection/plot_cost_sensitive_learning.html) (oficial): la metrica de negocio debe cuantificar el valor de cada acierto y error; con modelo calibrado el umbral sale del ratio de costes.
  - [Lista de scikit-learn, 2020](https://mail.python.org/pipermail/scikit-learn/2020-November/003920.html) (proyecto): `class_weight='balanced'` quita la calibracion a cambio de que se predigan clases raras.
  - [arXiv 2603.00208](https://arxiv.org/pdf/2603.00208) (academica, 2026): las correcciones de desbalance no mejoraron la discriminacion y empeoraron la calibracion; [arXiv 2606.29720](https://arxiv.org/pdf/2606.29720): recalibrar con Platt/isotonica en un split aparte lo arregla sin cambiar el orden.
  - [Notre Dame, lift charts](https://www3.nd.edu/~busiforc/handouts/DataMining/Lift%20Charts.html) y [Alteryx Lift Chart tool](https://help.alteryx.com/designer/current/en/tools/predictive/lift-chart-tool.html) (academica / oficial): lift y ganancia acumulada son la forma estandar de juzgar un modelo de campana.
  - [DataRobot, accuracy settings](https://docs.datarobot.com/en/docs/workbench/nxt-console/nxt-settings/nxt-accuracy-settings.html.md) (oficial): el rendimiento real se mide uniendo predicciones con resultados por ID, en los mismos casos.
- **Por que nuestra logica falla.**
  - El paquete clientes construye "Riesgo de abandono" y la tabla ordena por Accuracy: puede ganar el modelo que casi nunca dice "se va".
  - El reentreno semanal: en diciembre (Buen Fin, Navidad) los datos nuevos son mas faciles o mas dificiles; el candidato "gana" o "pierde" por el periodo, no por el modelo. Con margen 0 y el maximo de N candidatos, el sistema tiende a cambiar de modelo por ruido, y cada cambio apaga la regla de decision (H4) y reinicia la referencia de deriva.
  - Con `class_weight=balanced`, el informe dice "este cliente tiene un 70 % de probabilidad de irse" cuando la real es 25 %; el calculo de ingresos en riesgo se multiplica.
- **Cambio propuesto.**
  - Metrica por defecto en clasificacion binaria: **AUC-PR o AUC** para ordenar; si hay decision guardada, **beneficio esperado** (ya calculado en `runs/decision.py`). Regresion de importes: MAE (ya en plantillas). Cambiar `TASK_DEFAULT_METRIC` y `PREFERRED_METRICS`; el texto de la tabla dice por que.
  - Reentreno: puntuar **campeon y candidato sobre el mismo holdout reciente** (las ultimas semanas de la nueva version del dataset, que ningun modelo vio; enlaza con H1). Margen por defecto relativo 1 % (ya lo recomiendan los docs) y, si la decision esta activa, comparar en dinero.
  - Calibracion: paso final opcional `calibrate` (isotonica/Platt en un pliegue aparte) activado cuando se uso `class_weight`, resampling o cuando el modelo alimenta el optimizador; mostrar Brier y la curva.
  - Curva de ganancia acumulada y lift por decil en Resultados y en el PDF, en lenguaje llano ("si llamas al 10 % de arriba, encuentras al 31 % de los que se iran").
  - Archivos: `runs/ranking.py`, `retraining.py` (`_decide`), `engine` (paso de calibracion y metricas), `api/plots.py`, `model_report`, Data Doctor (`set_class_weight` anade `calibrate`). Sin migracion (metricas en JSON).
  - Texto UI (es): "Comparamos el modelo nuevo y el actual con las mismas semanas recientes. Solo cambiamos si el nuevo gana por mas de 1 %."
  - Esfuerzo: **M**.

---

## H6. La monitorizacion mira solo trafico REST y deriva de entradas; nunca si el modelo acierta, y el reentreno se contamina con nuestras propias acciones

- **Severidad:** alta. **Area:** monitorizar / reentrenar.
- **Lo que suponemos.**
  - La deriva se calcula solo con predicciones del endpoint (`PredictionLog`); "los archivos por lotes no" se registran (`docs/es/monitoring/drift-and-alerts.mdx`; `batch_predictions.py` no escribe `PredictionLog`). Referencia: las primeras 500 predicciones; minimo 500 valores por lado; comprobacion cada hora por defecto.
  - Los resultados reales (actuals) solo se pueden mandar por `request_id` de llamadas online (`api/challengers.py:396-466`) y solo alimentan champion/challenger; para modelos externos "se guardan, no se puntuan" (`monitoring/external-models.mdx`). El propio monitor dice "no prediction-distribution drift yet (needs ground truth)".
  - El reentreno usa todas las filas nuevas como verdad, incluidas las de clientes que la pyme contacto por la lista del modelo.
  - Detalle de gobierno: el reentreno automatico promueve sin aprobacion salvo en la rama `sv2-approvals`; y en un espacio con un solo admin, ese admin se aprueba a si mismo (`governance.py:108-149`).
- **Como funciona en el sector.** La pyme puntua por lotes (lista semanal de 200-2.000 clientes), no 500 llamadas REST. Lo que el dueno quiere saber es "de los 50 que me marcaste en octubre, cuantos se fueron de verdad". El resultado llega semanas o meses despues (abandono, morosidad); las plataformas serias unen predicciones con resultados por un ID y miden el acierto real. Y si actuas sobre la lista, los clientes retenidos parecen "falsos positivos": hay que guardar un grupo de control sin contactar.
- **Evidencia.**
  - [DataRobot, accuracy settings](https://docs.datarobot.com/en/docs/workbench/nxt-console/nxt-settings/nxt-accuracy-settings.html.md) (oficial): ID de asociacion obligatorio para seguir la precision con resultados que llegan tarde.
  - [Amazon SageMaker, merge ground truth](https://docs.aws.amazon.com/sagemaker/latest/dg/model-monitor-model-quality-merge.html) (oficial): calidad del modelo uniendo etiquetas reales con predicciones capturadas por un identificador.
  - [Evidently, batch monitoring architecture](https://evidentlyai.com/blog/batch-ml-monitoring-architecture) (oficial del proveedor): la monitorizacion por lotes compara cada lote con la referencia en un trabajo programado.
  - [TDS, churn interventions and retraining](https://towardsdatascience.com/evolving-churn-predictions-navigating-interventions-and-retraining-d0fcb2619f83) y [BigData Republic, preventing churn like a bandit](https://medium.com/bigdatarepublic/preventing-churn-like-a-bandit-49b7c51b4929) (terceros): tras actuar, las etiquetas se contaminan y el modelo reentrenado aprende lo contrario; solucion, grupo de control.
  - [Bloomreach, churn prediction](https://documentation.bloomreach.com/engagement/docs/churn-prediction) (oficial): mantener un grupo de control en cada programa de retencion.
  - [arXiv 2607.17336, falsas alarmas de deriva](https://arxiv.org/pdf/2607.17336) (academica): los detectores de deriva en monitorizacion continua dan muchas falsas alarmas.
- **Por que nuestra logica falla.**
  - Un cliente que solo usa la lista programada semanal **nunca tiene monitorizacion**: la pestana muestra "pocas predicciones registradas" para siempre.
  - Aunque la tuviera, la deriva de entradas no dice si el modelo acierta; quien evalua el producto o lo usa con licencia no tiene forma de comprobar que las listas aportan valor.
  - Tras 3 meses llamando a los de alto riesgo, los que se quedaron gracias a la llamada entran al reentreno como "no se fue": el modelo nuevo baja su riesgo y la siguiente lista los deja fuera. El rendimiento cae justo porque la herramienta funciono.
- **Cambio propuesto.**
  - Registrar lotes y programadas como **ventanas de monitorizacion por ejecucion** (muestra de hasta N filas por ejecucion, no por llamada); la deriva compara ejecucion contra referencia de entrenamiento con minimos adaptados al tamano (por ejemplo, 100 filas y prueba de significacion, no PSI fijo con 500).
  - **Resultados reales por ID de negocio**, no por `request_id`: cada fila puntuada guarda `id_columns` (ya existen en programadas). Para el paquete clientes el resultado se calcula solo con los pedidos nuevos tras el refresco ("compro en los 90 dias siguientes"). Vista "Como le fue a la lista del 6 oct": precision en el top N, ingresos de los marcados, frente a la tasa base.
  - **Grupo de control** en programadas y en push al CRM: opcion (activada por defecto en plantillas de retencion) de apartar al azar un 10 % de la lista, marcado `control=1`, que no se contacta; el reentreno excluye a los contactados del entrenamiento o usa solo control, y la vista de resultados da el efecto real de la accion (enlaza con el paquete de uplift, que necesita justo esos datos).
  - Reentreno: cuando las aprobaciones esten activas, nunca promover solo (ya en `design-approvals.md`); sin ellas, al menos correo al dueno con "que cambio y por que".
  - Archivos: `pred_schedules/runner.py` (muestra + ids), `drift_monitor.py` (fuente por ejecucion), nuevo `outcomes.py` (union diferida por id y ventana), `retraining.py` (excluir tratados), web pestana Monitorear. Modelo: tabla `scored_rows(run_id, business_id, score, decision, control, scored_at)` y `outcomes(business_id, deployment_id, observed_at, value)`; migracion nueva.
  - Texto UI (es): "De los 50 clientes que te marcamos el 6 de octubre, 31 no volvieron a comprar (62 %); de tus clientes sin marcar, el 9 %. Al grupo de control no le escribiste: ahi se fueron 7 de 10."
  - Esfuerzo: **L**.

---

## H7. El pronostico supone una sola serie limpia, sin calendario local ni demanda intermitente

- **Severidad:** media-alta. **Area:** forecasting.
- **Lo que suponemos.**
  - Una serie por dataset: fechas repetidas se rechazan o se agregan (media/suma/ultimo) (`runs/time_series.py:339-391`); no hay multiserie ni jerarquia. La lista de datasets de series solo muestra fuentes CSV (`docs/en/tasks/time-series.mdx`, linea 25).
  - Huecos de fecha se rellenan **interpolando linealmente el objetivo** (`runs/time_series.py:247-260,359-375`): un dia sin venta (sin fila en la exportacion del TPV) se convierte en venta inventada.
  - Festivos: no hay calendarios por pais; solo columnas 0/1 que trae el usuario. La plantilla "Ventas diarias de tienda" promete "con festivos y fines de semana" (`use_case_templates.py:470-497`) pero usa `naive`, `snaive`, `ets`, `theta`, que en sktime ignoran las variables exogenas; y su generador solo marca festivos de fecha fija, dejando fuera Semana Santa y los moviles "a proposito" (`use_case_data.py:46-54`).
  - La plantilla "demanda por producto" es una regresion con el producto en one-hot (`use_case_templates.py:440-468`), no un pronostico por SKU.
  - Sin deflactar: el objetivo se pronostica en moneda nominal.
- **Como funciona en el sector.** Una pyme pronostica **muchos** productos o tiendas a la vez (decide compras por SKU). Muchos SKU tienen dias o semanas en cero, y la exportacion del TPV no trae fila para el dia sin venta. Los picos de LatAm son festivos moviles y eventos comerciales: en Colombia la Ley Emiliani traslada festivos al lunes y crea puentes que cambian cada ano; en Mexico Hot Sale (25 may-2 jun 2026) y Buen Fin (13-17 nov 2026) mueven fechas y una parte grande de la venta digital. En Argentina las ventas nominales suben mientras las reales caen.
- **Evidencia.**
  - [El Colombiano, festivos 2026](https://www.elcolombiano.com/colombia/calendario-puentes-festivos-colombia-2026-NA37373097) y [Vanguardia](https://www.vanguardia.com/colombia/2025/09/12/calendario-colombia-2026-asi-quedaron-los-puentes-festivos-con-18-dias-de-descanso/) (prensa): 18-19 festivos, la mayoria trasladados a lunes por Ley 51 de 1983.
  - [La Cronica, Hot Sale 2026](https://www.cronica.com.mx/destino-c/2026/05/20/fechas-del-hot-sale-cuando-empieza-y-cuanto-dura-la-campana/) y [Marketing4ecommerce, Buen Fin 2026](https://marketing4ecommerce.mx/buen-fin-2026-preparar-tienda-online/) (prensa): fechas cambiantes; Buen Fin 2025 = 219.200 M MXN, 45.900 M digitales (SE/AMVO, citado).
  - [Microsoft Dynamics 365, metodo Croston](https://learn.microsoft.com/en-nz/dynamics365/supply-chain/demand-planning/croston-method) (oficial): usa Croston cuando mas del 80 % de los valores son cero.
  - [arXiv 2504.05894, why do zeroes happen](https://arxiv.org/html/2504.05894v1) (academica): clasificar la demanda por patron de ceros antes de elegir metodo; un cero puede ser rotura de stock.
  - sktime instalado en el `.venv` del repo (codigo oficial del proyecto): `ThetaForecaster` (`sktime/forecasting/theta.py:110`), `AutoETS` (`ets.py:185`) y `NaiveForecaster` (`naive/_naive.py:138`) declaran `"capability:exogenous": False`, es decir, ignoran las columnas extra. ARIMA de statsmodels si las usa (`arima/_statsmodels.py:170`).
  - [UN Stats, inflacion en cuentas nacionales de Argentina](https://unstats.un.org/Unsd/nationalaccount/workshops/2024/Vienna/02_Inflation_in_NA_Argentina.pdf) (oficial): reexpresar valores con el IPC y en subperiodos cortos con inflacion alta.
- **Por que nuestra logica falla.**
  - La tienda con 300 SKU sube su exportacion "fecha, producto, unidades": o se rechaza, o se suma todo en una serie que no sirve para comprar.
  - Un SKU que vende 3 dias de cada 10 recibe ventas interpoladas en los 7 dias vacios: el pronostico sobreestima y la pyme compra de mas.
  - El usuario sigue la plantilla "con festivos", ve un buen MASE y cree que el modelo usa los festivos: no los usa. En Colombia o Mexico los picos de puente y Buen Fin no se anticipan.
  - Una tienda argentina pronostica en pesos corrientes y confunde inflacion con crecimiento.
- **Cambio propuesto.**
  - **Multiserie**: columna `serie` (SKU, tienda); entrenar el mismo pipeline por serie con un limite de uso configurable por instalacion (y uno fijo, claro, en la cuenta de evaluacion) o un modelo global de regresion con retardos (ya existe `*CdsDt`); salida una tabla `serie, fecha, pronostico, intervalo`.
  - **Huecos**: por defecto rellenar con **0** cuando el objetivo es "ventas/unidades" (preguntar: "un dia sin fila significa que no se vendio"), interpolar solo si el usuario dice "faltan datos"; Data Doctor mide el % de ceros por serie y recomienda Croston/TSB por encima de un umbral.
  - **Calendario**: paso `holiday_features(country, region?)` con calendario de festivos (libreria `holidays`, ADR de dependencia) para ES, MX, CO, AR, CL, PE, CR, y eventos comerciales editables (Hot Sale, Buen Fin, CyberDay, Black Friday) como tabla del workspace que el usuario mantiene; marca tambien "puente". Genera tambien las filas **futuras** que el pronostico necesita.
  - Plantillas que prometen exogenas solo con algoritmos que las usan (ARIMA con X, Prophet, `*CdsDt`); validacion que avise "este algoritmo ignora tus columnas extra".
  - Opcion "pronosticar en valores reales" con un indice de precios subido por el usuario (ARS).
  - Archivos: `runs/time_series.py`, `engine/tasks/time_series.py`, `use_case_templates.py`, `use_case_data.py`, nuevo paso en `steps/`, Data Doctor. Modelo: `forecast.series_column`, `forecast.gap_fill`, `forecast.calendar`. Sin migracion de tablas.
  - Esfuerzo: **L** (multiserie) + **S** (huecos y aviso de exogenas).

---

## H8. "Por que cambio" explica sumas contra el periodo anterior, pero los gerentes explican tasas, precio-volumen-mezcla y contra el mismo periodo del ano pasado

- **Severidad:** media. **Area:** explicar KPIs (rama `sv2-drivers`, no en int19).
- **Lo que suponemos.** Solo metricas aditivas: "sum" y "count"; "rates/means need a ratio decomposition: not done" (`design-drivers.md`). El modo por defecto compara "el ultimo periodo completo contra el anterior" (semana, mes, trimestre). Los segmentos se rankean por cambio absoluto; no hay separacion entre efecto precio, volumen y mezcla, ni ajuste de calendario (dias habiles, festivos).
- **Como funciona en el sector.** El gerente explica las ventas como pedidos x ticket medio, o precio x volumen + mezcla, y compara con el mismo mes del ano anterior (o con presupuesto) porque noviembre contra octubre siempre "sube" por el Buen Fin o la temporada. Margen %, ticket medio y tasa de conversion son KPIs de tasa, no sumas. FP&A usa price-volume-mix a nivel de SKU y trata aparte productos nuevos y descatalogados.
- **Evidencia.**
  - [FTI Consulting, price volume mix](https://www.fticonsulting.com/en/spain/insights/white-papers/quantifiable-approach-price-volume-mix-analysis) (tercero, consultora): PVM a nivel SKU, separar nuevos/descatalogados y devoluciones.
  - [AFP, variance analysis](https://www.financialprofessionals.org/training-resources/resources/articles/Details/what-is-variance-analysis) (asociacion profesional): varianzas de precio y volumen contra presupuesto.
  - [BigQuery contribution analysis](https://docs.cloud.google.com/bigquery/docs/contribution-analysis) (oficial): tres tipos de metrica, "summable", "summable ratio" (cociente de dos sumas por segmento) y "summable by category".
  - [arXiv 2608.18174](https://arxiv.org/pdf/2608.18174) (academica): comparar ventanas adyacentes confunde estacionalidad con caida; proponen correccion interanual.
- **Por que nuestra logica falla.** El dueno pregunta "por que bajaron las ventas en enero". La herramienta compara con diciembre y dice que "Madrid, categoria Juguetes" explica el 60 % de la caida: es la estacionalidad, no un problema. Si pregunta por el ticket medio o el margen, no puede. Si las ventas suben un 10 % pero por precio (inflacion) mientras las unidades caen, la tabla de segmentos no lo muestra: el informe narrado semanal transmite una conclusion falsa con mucha confianza.
- **Cambio propuesto.**
  - Modo por defecto **"mismo periodo del ano anterior"** cuando hay 13+ meses; "periodo anterior" queda como opcion, con aviso de estacionalidad si el mismo cambio se repite el ano anterior.
  - Metricas de **ratio** (media, `suma A / suma B`): descomponer en efecto tasa (dentro del segmento) y efecto mezcla (peso del segmento).
  - Si hay columnas de precio/unidades (o importe y cantidad): puente **precio-volumen-mezcla** como primera vista, con nuevos/perdidos aparte (ya existen `kind new/gone`).
  - Normalizar por dias habiles/festivos del pais (reusar el calendario de H7) y decirlo ("enero 2026 tuvo 2 dias habiles menos").
  - Archivos: `drivers/analysis.py`, `drivers/narrative.py` (frases de efecto), web pestana "Por que cambio". Sin migracion (config JSON del digest).
  - Texto UI (es): "Comparado con enero de 2025: las ventas bajan 4 %. Pedidos -9 %, ticket medio +5 %. La mitad de la caida esta en clientes nuevos (menos altas)."
  - Esfuerzo: **M**.

---

## H9. Los datos de tienda llegan con la semantica de "API" y no con la de "ventas"

- **Severidad:** media. **Area:** datos (rama `sv2-shopconn`, no en int19).
- **Lo que suponemos.** El conector de Shopify pide `status=any` (`shopify_driver.py:97`), sin filtrar pedidos de prueba, cancelados ni devueltos; las listas anidadas (lineas de pedido, devoluciones) se convierten en columnas `<col>_count` (`design-shopconn.md`, `_flatten` linea 180-187), asi que se pierde el producto y el importe devuelto. No se normalizan moneda ni zona horaria. La opcion `since` usa `updated_at_min`. No se dice nada del limite de 60 dias de pedidos de Shopify.
- **Como funciona en el sector.** Las ventas que el dueno reconoce son las netas (sin pruebas, sin cancelados, menos devoluciones) en la zona horaria de la tienda. Shopify da por defecto solo los ultimos 60 dias de pedidos salvo con `read_all_orders`; la exportacion incluye pruebas; el informe de ventas y la exportacion no cuadran y Shopify explica por que.
- **Evidencia.**
  - [Shopify, access scopes](https://shopify.dev/docs/api/usage/access-scopes) (oficial): por defecto, ultimos 60 dias de pedidos; para todos hace falta `read_all_orders`. [Comunidad Shopify](https://community.shopify.dev/t/read-all-orders-scope-in-custom-apps-created-in-admin/4361) (tercero): en apps creadas desde el admin el comportamiento no esta claro; hay que comprobarlo.
  - [Shopify, diferencias de ventas](https://help.shopify.com/en/manual/reports-and-analytics/discrepancies/sales-discrepancies) (oficial): pruebas en la exportacion y no en ventas; total actual vs bienes intercambiados.
  - [Klaviyo](https://help.klaviyo.com/hc/en-us/articles/360020919731) (oficial): excluye cancelados, devueltos e importe 0.
  - [Comunidad Shopify, partial refunds](https://community.shopify.com/t/help-interpreting-orders-csv-export-fields/580682.md) (tercero): el CSV no reparte bien devoluciones parciales por SKU; usar la API.
- **Por que nuestra logica falla.** El paquete clientes y el "por que cambio" reciben pedidos de prueba y cancelados como ventas; un comercio que acaba de conectar ve 60 dias de historia y el paquete clientes le dice "historia demasiado corta" sin explicar por que. Las cifras no cuadran con el panel de Shopify que el dueno mira cada dia: pierde la confianza en todo lo demas.
- **Cambio propuesto.**
  - Tabla `orders` "de negocio": filtro por defecto `test=false`, `cancelled_at is null`, importe neto = `current_total_price` menos impuestos/envio segun opcion, columna `refunded_amount` sumada desde `refunds`; tabla nueva `order_lines` (pedido, producto/SKU, cantidad, importe) para ABC de productos, recomendador y PVM (H8).
  - Fechas en la zona horaria de la tienda (`shop.iana_timezone`), moneda de la tienda y `presentment_currency` aparte.
  - Comprobar al conectar cuantos dias de pedidos devuelve la API y avisar: "Shopify solo nos deja ver 60 dias: activa read_all_orders".
  - Mismo criterio para WooCommerce (`status` in completed/processing, devoluciones) y CSV (H2: mapeo de estado).
  - Archivos: `datasources/shopify_driver.py`, `woocommerce_driver.py`, `store_common.py`, docs de conexiones. Sin migracion.
  - Texto UI (es): "Ventas netas: sin pedidos de prueba ni cancelados y descontando devoluciones, como en tu panel de Shopify."
  - Esfuerzo: **S-M**.

---

## Coherencia entre hallazgos (orden de trabajo sugerido)

1. **H1 + H5** primero: validacion temporal y metrica de negocio son la base de todo lo que se muestra en dinero.
2. **H2 + H9 + H3**: paquete clientes con poblacion y ventas correctas, y como receta que se recalcula; sin esto el ciclo semanal no funciona.
3. **H4 + H6**: el criterio de accion en todas las salidas, resultados reales por ID y grupo de control. Esto ademas da los datos que necesita uplift.
4. **H7, H8**: pronostico y "por que cambio" con calendario local (comparten el paso de festivos).

## Resumen (10 lineas)

1. H1 (alta): clasificacion y regresion se evaluan con reparto aleatorio aunque haya fechas; las cifras en dinero salen optimistas. Anadir validacion fuera de tiempo, por defecto si hay fecha.
2. H2 (alta): el paquete clientes predice sobre todos los clientes historicos, con ventana fija de 90 dias, un corte de hace un ano y devoluciones descartadas. Usar clientes activos, ritmo propio y varios cortes.
3. H3 (alta): las tablas del paquete son copias fijas; el refresco, el reentreno y la lista semanal repiten los mismos datos. Convertirlas en receta derivada.
4. H4 (alta): el umbral rentable solo vive en el endpoint, se apaga tras cada reentreno y no llega a lotes, hojas ni CRM. Un unico criterio de accion en todas las salidas.
5. H5 (alta): por defecto se elige por Accuracy/R2, sin calibracion ni curva de ganancia; el reentreno compara metricas de datos distintos. Mismo holdout reciente y metrica de negocio.
6. H6 (alta): sin monitorizacion de lotes, sin acierto real y sin grupo de control; el reentreno aprende de nuestras propias acciones. Resultados por ID de negocio y control del 10 %.
7. H7 (media-alta): forecasting de una sola serie, huecos interpolados, festivos ignorados por los modelos de la plantilla, sin calendario LatAm. Multiserie, ceros y calendario por pais.
8. H8 (media): "por que cambio" solo suma contra el periodo anterior; los gerentes usan interanual, tasas y precio-volumen-mezcla.
9. H9 (media): Shopify trae pruebas, cancelados, devoluciones como conteo y quizas solo 60 dias. Tabla de ventas netas y lineas de pedido.
10. Orden: H1+H5, luego H2+H9+H3, luego H4+H6, por ultimo H7+H8.
