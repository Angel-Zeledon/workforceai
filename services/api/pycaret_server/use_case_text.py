"""Plain-language, bilingual (en / es) explanations for each use case.

Kept apart from the registry so the pipeline data stays short. For every case
id and language the entry holds: ``title``, ``description``, ``problem``,
``who``, ``metric_why``, ``models_why``, ``columns`` (a meaning for every
column of the dataset), ``steps`` (why each recommended step is there, by step
id) and ``own_data`` (one tip for people bringing their own file). The tests
check that no column or step is left without text in either language.
"""

from __future__ import annotations

from typing import Any

LANGS: tuple[str, ...] = ("en", "es")

TEXT: dict[str, dict[str, dict[str, Any]]] = {
    "churn-prediction": {
        "en": {
            "title": "Customer churn",
            "description": "Find the customers most likely to cancel, in time to keep them.",
            "problem": "Some customers cancel without warning. This case learns, from customers "
            "who stayed or left, which ones look like they are about to go, so you can watch "
            "them and learn what is wrong while there is still time.",
            "who": "Customer success, retention and marketing teams of subscription or service businesses.",
            "metric_why": "AUC says how well the model puts the customers who left above those "
            "who stayed (1.0 is perfect, 0.5 is a coin toss). It does not depend on a cut-off "
            "and is not fooled by the fact that most customers stay.",
            "models_why": "Logistic regression is a simple baseline you can explain; random forest "
            "and gradient boosting capture combinations such as a monthly contract with many "
            "support calls.",
            "columns": {
                "id_cliente": "Customer code. Only identifies the row, so it is dropped.",
                "fecha_alta": "Day the customer joined. Redundant with tenure, so it is dropped.",
                "antiguedad_meses": "Months as a customer.",
                "edad": "Customer age in years.",
                "tipo_contrato": "Contract type: monthly, annual or two-year.",
                "plan": "Plan tier: basic, standard or premium.",
                "metodo_pago": "How the customer pays: card, direct debit, transfer or cash.",
                "canal_alta": "Channel through which the customer signed up (some are unknown).",
                "cuota_mensual": "Monthly fee in euros.",
                "uso_mensual_gb": "Average monthly usage in GB (some are missing).",
                "llamadas_soporte_3m": "Support calls in the last 3 months.",
                "retrasos_pago_12m": "Late payments in the last 12 months.",
                "abandono": "Target: 1 if the customer cancelled, 0 if still active.",
            },
            "steps": {
                "drop-ids": "The code and the join date do not help predict and could mislead.",
                "fill-num": "Fills missing usage with the median so no customer is lost.",
                "fill-cat": "Fills the unknown sign-up channel with the most common one.",
                "one-hot": "Turns text categories into 0/1 columns the models can read.",
                "scale": "Puts numbers on the same scale; it matters for logistic regression.",
            },
            "own_data": "One row per customer, with the outcome (1 cancelled / 0 stayed) measured "
            "over a fixed period after the other columns were recorded.",
        },
        "es": {
            "title": "Abandono de clientes",
            "description": "Detecta qué clientes tienen más probabilidad de irse, a tiempo de retenerlos.",
            "problem": "Algunos clientes se dan de baja sin avisar. Este caso aprende, de clientes "
            "que se quedaron o se fueron, cuáles se parecen a los que están a punto de irse, "
            "para que puedas vigilarlos y saber qué falla mientras aún hay tiempo.",
            "who": "Equipos de atención al cliente, retención y marketing de negocios de suscripción o servicios.",
            "metric_why": "El AUC mide qué tan bien el modelo pone por encima a los clientes que se "
            "fueron respecto a los que se quedaron (1,0 es perfecto, 0,5 es lanzar una moneda). "
            "No depende de un umbral y no se engaña porque la mayoría de clientes se quede.",
            "models_why": "La regresión logística es una base sencilla y explicable; random forest y "
            "gradient boosting captan combinaciones como contrato mensual con muchas llamadas "
            "a soporte.",
            "columns": {
                "id_cliente": "Código del cliente. Solo identifica la fila, por eso se descarta.",
                "fecha_alta": "Día en que el cliente se dio de alta. Repite la antigüedad, se descarta.",
                "antiguedad_meses": "Meses como cliente.",
                "edad": "Edad del cliente en años.",
                "tipo_contrato": "Tipo de contrato: mensual, anual o bienal.",
                "plan": "Nivel del plan: básico, estándar o premium.",
                "metodo_pago": "Cómo paga: tarjeta, domiciliación, transferencia o efectivo.",
                "canal_alta": "Canal por el que se dio de alta (algunos se desconocen).",
                "cuota_mensual": "Cuota mensual en euros.",
                "uso_mensual_gb": "Uso mensual medio en GB (faltan algunos valores).",
                "llamadas_soporte_3m": "Llamadas a soporte en los últimos 3 meses.",
                "retrasos_pago_12m": "Pagos con retraso en los últimos 12 meses.",
                "abandono": "Objetivo: 1 si el cliente se dio de baja, 0 si sigue activo.",
            },
            "steps": {
                "drop-ids": "El código y la fecha de alta no ayudan a predecir y pueden confundir.",
                "fill-num": "Rellena el uso que falta con la mediana para no perder clientes.",
                "fill-cat": "Rellena el canal de alta desconocido con el más habitual.",
                "one-hot": "Convierte las categorías de texto en columnas 0/1 que los modelos entienden.",
                "scale": "Pone los números en la misma escala; importa para la regresión logística.",
            },
            "own_data": "Una fila por cliente, con el resultado (1 se fue / 0 se quedó) medido en un "
            "periodo fijo posterior al registro de las demás columnas.",
        },
    },
    "sales-forecast": {
        "en": {
            "title": "Sales forecast",
            "description": "Forecast the next months of sales from your monthly history.",
            "problem": "You need to know how much you will sell in the coming months to plan "
            "stock, staff and cash. This case learns the trend and the yearly pattern of your "
            "monthly sales and projects them forward, testing itself on past months first.",
            "who": "Finance, sales and operations managers of shops, distributors and small manufacturers.",
            "metric_why": "MASE compares the model's error with the simplest forecast possible "
            "(repeating the last value). Below 1.0 the model beats it; 0.5 means half the "
            "error. It works for any size of sales and is not distorted by months close to zero.",
            "models_why": "Naive and seasonal naive are honest yardsticks; exponential smoothing "
            "(ETS) and Theta follow trend and seasons and are strong on monthly data.",
            "columns": {
                "mes": "First day of the month. Orders the series; it is the date column.",
                "ventas": "Target: sales of the month, in euros.",
                "promocion": "1 if there was a promotion that month, 0 otherwise.",
                "gasto_publicidad_miles": "Advertising spend in thousands of euros (some months are missing).",
                "temperatura_media": "Average temperature of the month in degrees Celsius.",
            },
            "steps": {
                "log-target": "Sales grow in percentages; the log scale makes seasons easier to learn.",
                "fill-ads": "Fills missing advertising months with the median.",
                "scale": "Puts the extra columns on a comparable scale.",
            },
            "own_data": "One row per month (or per week), oldest first, with no repeated dates. "
            "At least 36 months are recommended.",
        },
        "es": {
            "title": "Previsión de ventas",
            "description": "Pronostica los próximos meses de ventas a partir de tu histórico mensual.",
            "problem": "Necesitas saber cuánto vas a vender en los próximos meses para planificar "
            "stock, personal y tesorería. Este caso aprende la tendencia y el patrón anual de "
            "tus ventas mensuales y las proyecta hacia delante, probándose antes con meses pasados.",
            "who": "Responsables de finanzas, ventas y operaciones de tiendas, distribuidores y pequeñas fábricas.",
            "metric_why": "El MASE compara el error del modelo con el pronóstico más simple posible "
            "(repetir el último valor). Por debajo de 1,0 el modelo lo supera; 0,5 es la mitad "
            "del error. Sirve para cualquier volumen de ventas y no se distorsiona con meses "
            "cercanos a cero.",
            "models_why": "Naive y naive estacional son referencias honestas; el suavizado "
            "exponencial (ETS) y Theta siguen tendencia y estaciones y rinden bien con datos mensuales.",
            "columns": {
                "mes": "Primer día del mes. Ordena la serie; es la columna de fecha.",
                "ventas": "Objetivo: ventas del mes, en euros.",
                "promocion": "1 si hubo promoción ese mes, 0 si no.",
                "gasto_publicidad_miles": "Inversión en publicidad en miles de euros (faltan algunos meses).",
                "temperatura_media": "Temperatura media del mes en grados Celsius.",
            },
            "steps": {
                "log-target": "Las ventas crecen en porcentajes; la escala logarítmica facilita aprender las estaciones.",
                "fill-ads": "Rellena los meses sin dato de publicidad con la mediana.",
                "scale": "Pone las columnas adicionales en una escala comparable.",
            },
            "own_data": "Una fila por mes (o semana), de la más antigua a la más reciente y sin "
            "fechas repetidas. Se recomiendan al menos 36 meses.",
        },
    },
    "credit-default": {
        "en": {
            "title": "Payment and credit risk",
            "description": "Estimate which loan applicants are likely to miss payments.",
            "problem": "Before approving a loan or a deferred payment you want to know how likely "
            "the person is to fail to pay. This case learns from past applications and "
            "gives each new one a risk score.",
            "who": "Credit analysts, risk teams and finance managers of lenders, retailers with "
            "instalment plans and subscription businesses.",
            "metric_why": "AUC measures how well risky applicants are ranked above safe ones, "
            "whatever cut-off you later choose. Defaults are rare, so accuracy would look great "
            "even for a model that approves everyone.",
            "models_why": "Logistic regression is the classic, explainable scorecard; random forest "
            "and gradient boosting find non-linear risk patterns.",
            "columns": {
                "id_solicitud": "Application code. Only identifies the row, so it is dropped.",
                "edad": "Applicant age in years.",
                "ingresos_anuales": "Yearly income in euros (some are missing).",
                "antiguedad_laboral_anios": "Years in the current job.",
                "situacion_vivienda": "Housing: rent, own, mortgage or family.",
                "finalidad": "What the loan is for: consumer, car, home improvement, studies or other.",
                "importe_prestamo": "Amount requested in euros.",
                "plazo_meses": "Loan term in months.",
                "ratio_deuda_ingresos": "Yearly debt payments divided by yearly income.",
                "creditos_activos": "Number of credits currently open.",
                "impagos_previos": "Number of missed payments in the past.",
                "historial_crediticio_anios": "Years of credit history (some are missing).",
                "impago": "Target: 1 if the loan went unpaid, 0 if it was repaid.",
            },
            "steps": {
                "drop-ids": "The application code carries no information.",
                "fill-num": "Fills missing income and history with the median.",
                "one-hot": "Turns housing and purpose into 0/1 columns.",
                "clip": "Caps extreme amounts and ratios so a few huge values do not dominate.",
                "scale": "Puts numbers on the same scale for the logistic model.",
            },
            "own_data": "One row per closed loan, with 1 if it ended unpaid. Use only information "
            "known at the time of the application.",
        },
        "es": {
            "title": "Riesgo de impago",
            "description": "Estima qué solicitantes de crédito tienen más probabilidad de dejar de pagar.",
            "problem": "Antes de aprobar un préstamo o un pago aplazado quieres saber qué probabilidad "
            "hay de que la persona no pague. Este caso aprende de solicitudes pasadas y da a "
            "cada nueva una puntuación de riesgo.",
            "who": "Analistas de crédito, equipos de riesgos y responsables financieros de "
            "prestamistas, comercios con pago a plazos y negocios de suscripción.",
            "metric_why": "El AUC mide qué tan bien se ordenan los solicitantes arriesgados por "
            "encima de los seguros, sea cual sea el umbral que elijas luego. Los impagos son "
            "poco frecuentes, así que la exactitud saldría alta incluso con un modelo que aprueba a todos.",
            "models_why": "La regresión logística es el clásico scorecard explicable; random forest "
            "y gradient boosting encuentran patrones de riesgo no lineales.",
            "columns": {
                "id_solicitud": "Código de la solicitud. Solo identifica la fila, se descarta.",
                "edad": "Edad del solicitante en años.",
                "ingresos_anuales": "Ingresos anuales en euros (faltan algunos).",
                "antiguedad_laboral_anios": "Años en el empleo actual.",
                "situacion_vivienda": "Vivienda: alquiler, propiedad, hipoteca o familiar.",
                "finalidad": "Para qué es el préstamo: consumo, coche, reforma, estudios u otros.",
                "importe_prestamo": "Importe solicitado en euros.",
                "plazo_meses": "Plazo del préstamo en meses.",
                "ratio_deuda_ingresos": "Pagos anuales de deuda divididos entre ingresos anuales.",
                "creditos_activos": "Número de créditos abiertos ahora.",
                "impagos_previos": "Número de impagos en el pasado.",
                "historial_crediticio_anios": "Años de historial crediticio (faltan algunos).",
                "impago": "Objetivo: 1 si el préstamo quedó impagado, 0 si se devolvió.",
            },
            "steps": {
                "drop-ids": "El código de solicitud no aporta información.",
                "fill-num": "Rellena ingresos e historial que faltan con la mediana.",
                "one-hot": "Convierte vivienda y finalidad en columnas 0/1.",
                "clip": "Limita importes y ratios extremos para que unos pocos valores enormes no dominen.",
                "scale": "Pone los números en la misma escala para el modelo logístico.",
            },
            "own_data": "Una fila por préstamo cerrado, con 1 si terminó impagado. Usa solo datos "
            "conocidos en el momento de la solicitud.",
        },
    },
    "price-regression": {
        "en": {
            "title": "Price estimation",
            "description": "Estimate a property's asking price from its features.",
            "problem": "You want a fair price for something described by its features, here a flat "
            "or house listing. This case learns how size, area, condition and extras move the "
            "price and then estimates new listings.",
            "who": "Estate agents, valuers, marketplaces and anyone pricing products that vary by features.",
            "metric_why": "MAE is the average miss in euros, easy to read: 'we are off by "
            "about this much'. It is less swayed by a few luxury outliers than RMSE.",
            "models_why": "Linear regression shows the plain effect of each feature; random forest "
            "and gradient boosting capture that a metre in the centre costs more than in the outskirts.",
            "columns": {
                "id_anuncio": "Listing code. Only identifies the row, so it is dropped.",
                "tipo_inmueble": "Flat, penthouse, house or duplex.",
                "zona": "Area of the city: centre, north, south, east or outskirts.",
                "superficie_m2": "Built area in square metres (a few were typed in the wrong unit).",
                "habitaciones": "Number of bedrooms.",
                "banios": "Number of bathrooms.",
                "antiguedad_anios": "Age of the building in years (some are missing).",
                "estado": "Condition: new, good or needs renovation (some are missing).",
                "planta": "Floor; empty for houses.",
                "ascensor": "Whether the building has a lift (si / no).",
                "garaje": "1 if it includes parking.",
                "distancia_centro_km": "Distance to the city centre in km.",
                "precio_eur": "Target: asking price in euros.",
            },
            "steps": {
                "drop-ids": "The code carries no information.",
                "fill-cat": "Fills the missing condition with the most common one.",
                "fill-num": "Fills missing building age with the median.",
                "fill-floor": "A house has no floor: it is filled with 0 (ground).",
                "clip": "Caps absurd surfaces (typing mistakes) to a sensible range.",
                "one-hot": "Turns type, area, condition and lift into 0/1 columns.",
                "scale": "Puts numbers on the same scale for the linear model.",
            },
            "own_data": "One row per item with its final or asking price. Keep the unit and "
            "currency consistent across rows.",
        },
        "es": {
            "title": "Estimación de precios",
            "description": "Estima el precio de un inmueble a partir de sus características.",
            "problem": "Quieres un precio justo para algo descrito por sus características; aquí, "
            "un anuncio de piso o casa. Este caso aprende cómo tamaño, zona, estado y extras "
            "mueven el precio y luego estima anuncios nuevos.",
            "who": "Agencias inmobiliarias, tasadores, marketplaces y quien ponga precio a productos que varían por sus características.",
            "metric_why": "El MAE es el error medio en euros, fácil de leer: 'nos equivocamos de media "
            "en tanto'. Le afectan menos que al RMSE unos pocos casos de lujo.",
            "models_why": "La regresión lineal muestra el efecto directo de cada característica; "
            "random forest y gradient boosting captan que un metro en el centro cuesta más que en la periferia.",
            "columns": {
                "id_anuncio": "Código del anuncio. Solo identifica la fila, se descarta.",
                "tipo_inmueble": "Piso, ático, casa o dúplex.",
                "zona": "Zona de la ciudad: centro, norte, sur, este o periferia.",
                "superficie_m2": "Superficie construida en metros cuadrados (algunas se escribieron en otra unidad).",
                "habitaciones": "Número de habitaciones.",
                "banios": "Número de baños.",
                "antiguedad_anios": "Antigüedad del edificio en años (faltan algunos).",
                "estado": "Estado: nuevo, bueno o a reformar (faltan algunos).",
                "planta": "Planta; vacía en las casas.",
                "ascensor": "Si el edificio tiene ascensor (si / no).",
                "garaje": "1 si incluye plaza de garaje.",
                "distancia_centro_km": "Distancia al centro de la ciudad en km.",
                "precio_eur": "Objetivo: precio de venta anunciado en euros.",
            },
            "steps": {
                "drop-ids": "El código no aporta información.",
                "fill-cat": "Rellena el estado que falta con el más habitual.",
                "fill-num": "Rellena la antigüedad que falta con la mediana.",
                "fill-floor": "Una casa no tiene planta: se rellena con 0 (planta baja).",
                "clip": "Limita superficies absurdas (errores de tecleo) a un rango razonable.",
                "one-hot": "Convierte tipo, zona, estado y ascensor en columnas 0/1.",
                "scale": "Pone los números en la misma escala para el modelo lineal.",
            },
            "own_data": "Una fila por artículo con su precio final o de venta. Mantén la misma "
            "unidad y moneda en todas las filas.",
        },
    },
    "lead-scoring": {
        "en": {
            "title": "Lead scoring",
            "description": "Rank sales leads by how likely they are to become customers.",
            "problem": "Your sales team cannot call everyone. This case learns which leads ended "
            "up buying and scores new ones, so the team starts with the most promising.",
            "who": "Sales and marketing teams of B2B companies, agencies and software businesses.",
            "metric_why": "AUC measures how well leads that bought are ranked above those that "
            "did not. That is what a team needs: a good order to work through the list, "
            "without fixing a cut-off first.",
            "models_why": "Logistic regression gives an explainable score; random forest and "
            "gradient boosting catch combinations such as a referral who requested a demo.",
            "columns": {
                "id_lead": "Lead code. Only identifies the row, so it is dropped.",
                "fecha_primer_contacto": "Day of the first contact. Redundant with days since, it is dropped.",
                "origen": "Where the lead came from: organic web, ads, referral, event or cold call.",
                "sector": "Industry of the company (some are missing).",
                "tamano_empresa": "Employees: 1-10, 11-50, 51-200 or more than 200.",
                "cargo": "Role of the contact (some are missing).",
                "visitas_web_30d": "Website visits in the last 30 days.",
                "descargas_contenido": "Guides or papers downloaded.",
                "emails_abiertos": "Marketing emails opened.",
                "demo_solicitada": "1 if they requested a demo.",
                "dias_desde_primer_contacto": "Days since the first contact.",
                "convertido": "Target: 1 if the lead became a customer, 0 if not.",
            },
            "steps": {
                "drop-ids": "Code and first-contact date add nothing beyond the other columns.",
                "fill-cat": "Fills missing role and industry with the most common value.",
                "one-hot": "Turns origin, industry, size and role into 0/1 columns.",
                "scale": "Puts activity counts on the same scale.",
            },
            "own_data": "One row per lead that has had enough time to convert, with 1 if it became "
            "a customer. Export it from your CRM.",
        },
        "es": {
            "title": "Calificación de leads",
            "description": "Ordena tus contactos comerciales según su probabilidad de convertirse en clientes.",
            "problem": "Tu equipo comercial no puede llamar a todos. Este caso aprende qué leads "
            "acabaron comprando y puntúa los nuevos, para empezar por los más prometedores.",
            "who": "Equipos comerciales y de marketing de empresas B2B, agencias y negocios de software.",
            "metric_why": "El AUC mide qué tan bien los leads que compraron quedan por encima de "
            "los que no. Es lo que necesita un equipo: un buen orden para recorrer la lista, "
            "sin fijar antes un umbral.",
            "models_why": "La regresión logística da una puntuación explicable; random forest y "
            "gradient boosting captan combinaciones como un referido que pidió una demo.",
            "columns": {
                "id_lead": "Código del lead. Solo identifica la fila, se descarta.",
                "fecha_primer_contacto": "Día del primer contacto. Repite los días transcurridos, se descarta.",
                "origen": "De dónde viene el lead: web orgánica, publicidad, referido, evento o llamada en frío.",
                "sector": "Sector de la empresa (faltan algunos).",
                "tamano_empresa": "Empleados: 1-10, 11-50, 51-200 o más de 200.",
                "cargo": "Cargo del contacto (faltan algunos).",
                "visitas_web_30d": "Visitas a la web en los últimos 30 días.",
                "descargas_contenido": "Guías o documentos descargados.",
                "emails_abiertos": "Emails de marketing abiertos.",
                "demo_solicitada": "1 si pidió una demo.",
                "dias_desde_primer_contacto": "Días desde el primer contacto.",
                "convertido": "Objetivo: 1 si el lead se convirtió en cliente, 0 si no.",
            },
            "steps": {
                "drop-ids": "El código y la fecha de primer contacto no aportan más que el resto.",
                "fill-cat": "Rellena el cargo y el sector que faltan con el valor más habitual.",
                "one-hot": "Convierte origen, sector, tamaño y cargo en columnas 0/1.",
                "scale": "Pone los contadores de actividad en la misma escala.",
            },
            "own_data": "Una fila por lead con tiempo suficiente para haber convertido, con 1 si se "
            "hizo cliente. Expórtalo de tu CRM.",
        },
    },
    "customer-segmentation": {
        "en": {
            "title": "Customer segmentation",
            "description": "Group customers into segments with similar buying behaviour.",
            "problem": "You suspect your customers are not all alike but do not know how they "
            "split. This case groups them by age, income and buying habits so you can treat "
            "each group differently, with no label to predict.",
            "who": "Marketing, CRM and commercial teams of retailers and consumer services.",
            "metric_why": "Silhouette says how well separated the groups are, from -1 to 1. "
            "Above 0.5 the groups are clear; near 0 they overlap. It needs no known answer, "
            "which is the point of segmentation.",
            "models_why": "K-means is fast and gives round, easy-to-describe groups; hierarchical "
            "clustering is a second opinion that does not assume the shape.",
            "columns": {
                "id_cliente": "Customer code. Only identifies the row, so it is dropped.",
                "edad": "Age in years.",
                "ingresos_anuales": "Yearly income in euros (some are missing).",
                "gasto_anual": "Yearly spend with you, in euros.",
                "compras_al_anio": "Number of purchases per year.",
                "ticket_medio": "Average amount per purchase, in euros.",
                "pct_compras_online": "Share of purchases made online (0 to 1).",
                "canal_preferido": "Channel the customer prefers: online, shop or app.",
            },
            "steps": {
                "drop-ids": "A code must not take part in the grouping.",
                "fill-num": "Fills missing income with the median.",
                "one-hot": "Turns the preferred channel into 0/1 columns.",
                "scale": "Essential here: without it, income in thousands would drown out age.",
            },
            "own_data": "One row per customer with numbers that describe behaviour. No target "
            "column is needed.",
        },
        "es": {
            "title": "Segmentación de clientes",
            "description": "Agrupa a tus clientes en segmentos con comportamientos de compra parecidos.",
            "problem": "Sospechas que tus clientes no son todos iguales pero no sabes cómo se "
            "dividen. Este caso los agrupa por edad, ingresos y hábitos de compra para tratar "
            "a cada grupo de forma distinta, sin ninguna etiqueta que predecir.",
            "who": "Equipos de marketing, CRM y comercial de comercios y servicios al consumidor.",
            "metric_why": "La silueta indica qué tan separados están los grupos, de -1 a 1. Por "
            "encima de 0,5 los grupos son claros; cerca de 0 se solapan. No necesita una "
            "respuesta conocida, que es justo el sentido de segmentar.",
            "models_why": "K-means es rápido y da grupos redondeados fáciles de describir; el "
            "agrupamiento jerárquico es una segunda opinión que no supone una forma concreta.",
            "columns": {
                "id_cliente": "Código del cliente. Solo identifica la fila, se descarta.",
                "edad": "Edad en años.",
                "ingresos_anuales": "Ingresos anuales en euros (faltan algunos).",
                "gasto_anual": "Gasto anual contigo, en euros.",
                "compras_al_anio": "Número de compras al año.",
                "ticket_medio": "Importe medio por compra, en euros.",
                "pct_compras_online": "Proporción de compras hechas online (de 0 a 1).",
                "canal_preferido": "Canal preferido del cliente: online, tienda o app.",
            },
            "steps": {
                "drop-ids": "Un código no debe participar en la agrupación.",
                "fill-num": "Rellena los ingresos que faltan con la mediana.",
                "one-hot": "Convierte el canal preferido en columnas 0/1.",
                "scale": "Imprescindible aquí: sin ella, los ingresos (en miles) taparían la edad.",
            },
            "own_data": "Una fila por cliente con números que describan su comportamiento. No hace "
            "falta columna objetivo.",
        },
    },
    "transaction-anomaly": {
        "en": {
            "title": "Anomalies in transactions",
            "description": "Spot unusual card transactions that deserve a second look.",
            "problem": "Among thousands of card payments a few do not look like the rest: a huge "
            "amount, a foreign shop at 3 a.m., ten purchases in a day. No one has labelled them "
            "as fraud. This case learns what normal looks like and flags what departs from it.",
            "who": "Fraud, finance control and audit teams; shops and payment providers.",
            "metric_why": "There is no right answer to score against, so the useful number is "
            "how many transactions get flagged: the share of rows the model marks as unusual. "
            "Check that list by hand and tune how strict it is. On our sample, where we know "
            "which rows we planted as anomalies, the top flagged rows catch most of them.",
            "models_why": "Isolation forest is fast and strong on mixed numbers; k-nearest "
            "neighbours flags points far from any crowd; PCA flags rows that break the usual "
            "relations between columns.",
            "columns": {
                "id_transaccion": "Transaction code. Only identifies the row, so it is dropped.",
                "fecha_hora": "Date and time of the payment. The hour and weekday are extracted.",
                "importe": "Amount in euros.",
                "categoria_comercio": "Kind of shop: food, leisure, transport, clothes, health or home.",
                "canal": "Point of sale (tpv), online or cash machine.",
                "pais_comercio": "Country of the shop (ISO code).",
                "distancia_domicilio_km": "Distance between the shop and the cardholder's home.",
                "operaciones_24h": "Payments with the same card in the last 24 hours.",
                "importe_medio_30d": "The cardholder's average payment in the last 30 days.",
                "antiguedad_tarjeta_meses": "Months since the card was issued (some are missing).",
            },
            "steps": {
                "drop-ids": "A code must not influence what looks normal.",
                "hour": "Night-time payments are a classic signal: extracts hour and weekday.",
                "fill-num": "Fills a missing card age with the median.",
                "one-hot": "Turns category, channel and country into 0/1 columns; a rare country stands out.",
                "scale": "Puts numbers on the same scale so distance does not outweigh the rest.",
            },
            "own_data": "One row per transaction, with no label. Include a timestamp, an amount and "
            "the context of each payment.",
        },
        "es": {
            "title": "Anomalías en transacciones",
            "description": "Detecta pagos con tarjeta inusuales que merecen una segunda mirada.",
            "problem": "Entre miles de pagos con tarjeta, unos pocos no se parecen al resto: un "
            "importe enorme, un comercio extranjero a las 3 de la madrugada, diez compras en un "
            "día. Nadie los ha etiquetado como fraude. Este caso aprende cómo es lo normal y "
            "marca lo que se aparta.",
            "who": "Equipos de fraude, control financiero y auditoría; comercios y proveedores de pago.",
            "metric_why": "No hay respuesta correcta contra la que puntuar, así que el número útil "
            "es cuántas transacciones se marcan: la proporción de filas que el modelo señala "
            "como inusuales. Revisa esa lista a mano y ajusta lo estricto que es. En nuestra "
            "muestra, donde sabemos qué filas plantamos como anomalías, las más señaladas "
            "recogen la mayoría.",
            "models_why": "Isolation forest es rápido y fuerte con números mezclados; k vecinos "
            "señala puntos lejos de cualquier grupo; PCA marca filas que rompen las relaciones "
            "habituales entre columnas.",
            "columns": {
                "id_transaccion": "Código de la transacción. Solo identifica la fila, se descarta.",
                "fecha_hora": "Fecha y hora del pago. Se extraen la hora y el día de la semana.",
                "importe": "Importe en euros.",
                "categoria_comercio": "Tipo de comercio: alimentación, ocio, transporte, ropa, salud u hogar.",
                "canal": "Punto de venta (tpv), online o cajero.",
                "pais_comercio": "País del comercio (código ISO).",
                "distancia_domicilio_km": "Distancia entre el comercio y el domicilio del titular.",
                "operaciones_24h": "Pagos con la misma tarjeta en las últimas 24 horas.",
                "importe_medio_30d": "Pago medio del titular en los últimos 30 días.",
                "antiguedad_tarjeta_meses": "Meses desde que se emitió la tarjeta (faltan algunos).",
            },
            "steps": {
                "drop-ids": "Un código no debe influir en lo que parece normal.",
                "hour": "Los pagos de madrugada son una señal clásica: extrae hora y día de la semana.",
                "fill-num": "Rellena la antigüedad de tarjeta que falta con la mediana.",
                "one-hot": "Convierte categoría, canal y país en columnas 0/1; un país raro destaca.",
                "scale": "Pone los números en la misma escala para que la distancia no pese más que el resto.",
            },
            "own_data": "Una fila por transacción, sin etiqueta. Incluye fecha y hora, importe y "
            "el contexto de cada pago.",
        },
    },
    "product-demand": {
        "en": {
            "title": "Demand by product",
            "description": "Predict weekly units sold per product to plan stock and purchases.",
            "problem": "You need to know how many units of each product will sell next week, "
            "given price, discounts, holidays and weather, so you neither run out nor overstock. "
            "This case learns from past weeks and predicts any product-week.",
            "who": "Buyers, supply-chain and category managers of retailers and distributors.",
            "metric_why": "MAE is the average miss in units per product and week, the same unit "
            "you order in, so a planner can judge it at once. Compare it with the average "
            "weekly sales of a product.",
            "models_why": "Linear regression gives the baseline effect of price and promotion; "
            "random forest and gradient boosting learn that each product reacts differently.",
            "columns": {
                "semana": "Monday of the week. Month and quarter are extracted from it.",
                "id_producto": "Product code. It is a feature here, since each product behaves differently.",
                "categoria": "Product family: drinks, cleaning, snacks or hygiene.",
                "precio_unitario": "Selling price per unit in euros, after any discount.",
                "promocion": "1 if the product was on promotion that week.",
                "descuento_pct": "Percentage discount applied (0 if none).",
                "semana_festiva": "1 if the week has a holiday.",
                "temperatura_media": "Average temperature of the week in Celsius (some are missing).",
                "unidades_vendidas": "Target: units sold in the week. Weeks without sales are missing rows.",
            },
            "steps": {
                "dates": "Month and quarter let the model learn seasons from the week date.",
                "fill-num": "Fills missing temperature with the median.",
                "one-hot": "Turns product and family into 0/1 columns.",
                "scale": "Puts price, discount and temperature on the same scale.",
            },
            "own_data": "One row per product and week (or day) with the units sold and what you "
            "controlled that week (price, promotion). Weeks without any sale may be missing rows.",
        },
        "es": {
            "title": "Demanda por producto",
            "description": "Predice las unidades semanales vendidas por producto para planificar stock y compras.",
            "problem": "Necesitas saber cuántas unidades de cada producto se venderán la semana "
            "próxima, según precio, descuentos, festivos y clima, para no quedarte sin stock "
            "ni acumular de más. Este caso aprende de semanas pasadas y predice cualquier producto-semana.",
            "who": "Compradores, responsables de cadena de suministro y de categoría de comercios y distribuidores.",
            "metric_why": "El MAE es el error medio en unidades por producto y semana, la misma "
            "unidad en la que pides, así que quien planifica lo juzga de un vistazo. Compáralo "
            "con la venta semanal media de un producto.",
            "models_why": "La regresión lineal da el efecto base de precio y promoción; random "
            "forest y gradient boosting aprenden que cada producto reacciona distinto.",
            "columns": {
                "semana": "Lunes de la semana. De ella se extraen mes y trimestre.",
                "id_producto": "Código del producto. Aquí es una variable, porque cada producto se comporta distinto.",
                "categoria": "Familia del producto: bebidas, limpieza, snacks o higiene.",
                "precio_unitario": "Precio de venta por unidad en euros, ya con el descuento.",
                "promocion": "1 si el producto estuvo en promoción esa semana.",
                "descuento_pct": "Porcentaje de descuento aplicado (0 si no hay).",
                "semana_festiva": "1 si la semana incluye un festivo.",
                "temperatura_media": "Temperatura media de la semana en Celsius (faltan algunas).",
                "unidades_vendidas": "Objetivo: unidades vendidas en la semana. Las semanas sin ventas son filas ausentes.",
            },
            "steps": {
                "dates": "Mes y trimestre permiten al modelo aprender las estaciones a partir de la fecha.",
                "fill-num": "Rellena la temperatura que falta con la mediana.",
                "one-hot": "Convierte producto y familia en columnas 0/1.",
                "scale": "Pone precio, descuento y temperatura en la misma escala.",
            },
            "own_data": "Una fila por producto y semana (o día) con las unidades vendidas y lo que "
            "controlaste esa semana (precio, promoción). Las semanas sin ventas pueden faltar.",
        },
    },
    "store-daily-forecast": {
        "en": {
            "title": "Daily store sales",
            "description": "Forecast the next two weeks of daily sales, with holidays and weekends.",
            "problem": "You need to know how much the shop will sell in the coming days to plan "
            "staff, stock and deliveries. Holidays in Spain or Mexico, weekends and promotions "
            "move sales a lot, so this case learns those days and projects the next two weeks.",
            "who": "Shop managers, retail chains and franchises that sell in Spain and Mexico.",
            "metric_why": "MASE compares the error with the simplest forecast (repeating the last "
            "value). Below 1.0 the model beats it. It works at any sales level and is not "
            "distorted by quiet days.",
            "models_why": "ARIMA and the regression-based forecasters read the holiday, weekend "
            "and promotion columns, so a holiday or a promotion changes their forecast; simpler "
            "models such as naive, ETS or Theta would ignore those columns.",
            "columns": {
                "fecha": "Day of sale. Orders the series; it is the date column.",
                "ventas": "Target: sales of the day, in euros.",
                "festivo_espana": "1 if the day is a public holiday in Spain, 0 otherwise.",
                "festivo_mexico": "1 if the day is a public holiday in Mexico, 0 otherwise.",
                "fin_de_semana": "1 for Saturdays and Sundays, 0 otherwise.",
                "promocion": "1 if the shop ran a promotion that day, 0 otherwise.",
                "temperatura_media": "Average temperature of the day in degrees Celsius (some days are missing).",
            },
            "steps": {
                "log-target": "Sales move in percentages; the log scale makes the weekly pattern easier to learn.",
                "fill-temp": "Fills missing temperatures with the median.",
                "scale": "Puts the temperature on a comparable scale.",
            },
            "own_data": "One row per day, oldest first, with no repeated dates. Two years of daily "
            "history are recommended. Holiday and weekend flags are 0/1 columns.",
            "result_use": "Use the two-week forecast to plan the week ahead: staff on the busy days "
            "the model flags, and orders that arrive before them. If the error is large, check "
            "for a missing holiday or promotion in your columns.",
        },
        "es": {
            "title": "Ventas diarias de la tienda",
            "description": "Pronostica las ventas diarias de las próximas dos semanas, con festivos y fines de semana.",
            "problem": "Necesitas saber cuánto va a vender la tienda en los próximos días para planificar "
            "personal, stock y pedidos. Los festivos de España o México, los fines de semana y las "
            "promociones mueven mucho las ventas, así que este caso aprende esos días y proyecta "
            "las dos semanas siguientes.",
            "who": "Responsables de tienda, cadenas y franquicias que venden en España y México.",
            "metric_why": "El MASE compara el error con el pronóstico más simple (repetir el último "
            "valor). Por debajo de 1,0 el modelo lo supera. Sirve para cualquier nivel de ventas y "
            "no se distorsiona con días flojos.",
            "models_why": "ARIMA y los pronosticadores basados en regresión leen las columnas de "
            "festivo, fin de semana y promoción, así que un festivo o una promoción cambian su "
            "pronóstico; modelos más simples como naive, ETS o Theta ignorarían esas columnas.",
            "columns": {
                "fecha": "Día de venta. Ordena la serie; es la columna de fecha.",
                "ventas": "Objetivo: ventas del día, en euros.",
                "festivo_espana": "1 si el día es festivo en España, 0 si no.",
                "festivo_mexico": "1 si el día es festivo en México, 0 si no.",
                "fin_de_semana": "1 para sábados y domingos, 0 si no.",
                "promocion": "1 si la tienda hizo promoción ese día, 0 si no.",
                "temperatura_media": "Temperatura media del día en grados Celsius (faltan algunos días).",
            },
            "steps": {
                "log-target": "Las ventas crecen en porcentajes; la escala logarítmica facilita aprender el ritmo semanal.",
                "fill-temp": "Rellena las temperaturas que faltan con la mediana.",
                "scale": "Pone la temperatura en una escala comparable.",
            },
            "own_data": "Una fila por día, de la más antigua a la más reciente y sin fechas repetidas. "
            "Se recomiendan dos años de historial diario. Las columnas de festivo y fin de semana son 0/1.",
            "result_use": "Usa la previsión de dos semanas para planificar la semana: personal en los días "
            "de más carga que marque el modelo y pedidos que lleguen antes. Si el error es grande, "
            "revisa si falta algún festivo o promoción en tus columnas.",
        },
    },
    "invoice-late-payment": {
        "en": {
            "title": "Late B2B invoices",
            "description": "Spot the invoices likely to be paid more than 30 days late.",
            "problem": "Late payments tie up cash and make planning hard. Before you send an invoice, "
            "this case estimates whether it will be paid more than 30 days late, using the customer, "
            "the amount and the payment terms, so you can ask for a deposit or chase it earlier.",
            "who": "Finance, credit control and administration teams of suppliers that invoice other businesses.",
            "metric_why": "AUC says how well the model ranks the invoices that will be late above the "
            "ones that will be paid on time (1.0 is perfect, 0.5 is a coin toss). It does not depend "
            "on a cut-off.",
            "models_why": "Logistic regression is a simple, explainable baseline; random forest and "
            "gradient boosting catch combinations such as long terms with a history of late payments.",
            "columns": {
                "id_factura": "Invoice code. Only identifies the row, so it is dropped.",
                "fecha_emision": "Date the invoice was issued. Only used to order the data, so it is dropped.",
                "importe_eur": "Invoice amount in euros.",
                "plazo_pago_dias": "Payment term agreed with the customer, in days: 30, 60 or 90.",
                "antiguedad_cliente_anios": "Years the customer has been buying from you.",
                "tamano_cliente": "Customer size: micro, small, medium or large.",
                "sector_cliente": "Customer sector (some are unknown).",
                "pais_cliente": "Country where the customer is registered.",
                "medio_pago": "Payment method agreed: transfer, promissory note, cheque or confirming.",
                "impagos_12m": "Unpaid invoices from this customer in the last 12 months.",
                "dias_medios_retraso_historico": "Average days late of this customer's past invoices (blank for new customers).",
                "limite_credito_eur": "Credit limit you gave this customer, in euros.",
                "retraso_mas_30d": "Target: 1 if the invoice was paid more than 30 days late, 0 otherwise.",
            },
            "steps": {
                "drop-ids": "The invoice code and issue date do not predict payment and could mislead.",
                "fill-num": "Fills the missing late-payment history with the median.",
                "fill-cat": "Fills the unknown sector with the most common one.",
                "one-hot": "Turns text categories into 0/1 columns the models can read.",
                "clip": "Caps extreme invoice amounts so a few large ones do not dominate.",
                "scale": "Puts numbers on the same scale; it matters for logistic regression.",
            },
            "own_data": "One row per invoice, with the outcome (1 paid more than 30 days late, 0 otherwise) "
            "measured after the other columns were recorded. Several thousand invoices give stable results.",
            "result_use": "Sort open and new invoices by score. For the top of the list, ask for a deposit, "
            "shorten the term or send a reminder before the due date. Check the score against the real "
            "outcomes each quarter.",
        },
        "es": {
            "title": "Facturas B2B con retraso",
            "description": "Detecta las facturas que probablemente se paguen con más de 30 días de retraso.",
            "problem": "Los pagos tardíos inmovilizan caja y dificultan planificar. Antes de emitir una "
            "factura, este caso estima si se pagará con más de 30 días de retraso, usando el cliente, "
            "el importe y las condiciones de pago, para pedir una señal o reclamar antes.",
            "who": "Equipos de finanzas, cobros y administración de proveedores que facturan a otras empresas.",
            "metric_why": "El AUC mide qué tan bien el modelo pone por encima las facturas que se pagarán "
            "tarde respecto a las que se pagarán a tiempo (1,0 es perfecto, 0,5 es lanzar una moneda). "
            "No depende de un umbral.",
            "models_why": "La regresión logística es una base sencilla y explicable; random forest y gradient "
            "boosting captan combinaciones como plazos largos con historial de retrasos.",
            "columns": {
                "id_factura": "Código de factura. Solo identifica la fila, por eso se descarta.",
                "fecha_emision": "Fecha de emisión. Solo sirve para ordenar los datos, por eso se descarta.",
                "importe_eur": "Importe de la factura en euros.",
                "plazo_pago_dias": "Plazo de pago pactado con el cliente, en días: 30, 60 o 90.",
                "antiguedad_cliente_anios": "Años que el cliente lleva comprándote.",
                "tamano_cliente": "Tamaño del cliente: micro, pequeño, mediano o grande.",
                "sector_cliente": "Sector del cliente (algunos se desconocen).",
                "pais_cliente": "País en el que está registrado el cliente.",
                "medio_pago": "Medio de pago acordado: transferencia, pagaré, cheque o confirming.",
                "impagos_12m": "Facturas impagadas de este cliente en los últimos 12 meses.",
                "dias_medios_retraso_historico": "Días de retraso medios de las facturas anteriores de este cliente (vacío en clientes nuevos).",
                "limite_credito_eur": "Límite de crédito que le diste a este cliente, en euros.",
                "retraso_mas_30d": "Objetivo: 1 si la factura se pagó con más de 30 días de retraso, 0 si no.",
            },
            "steps": {
                "drop-ids": "El código y la fecha de emisión no predicen el pago y podrían confundir.",
                "fill-num": "Rellena el historial de retrasos que falta con la mediana.",
                "fill-cat": "Rellena el sector desconocido con el más habitual.",
                "one-hot": "Convierte las categorías de texto en columnas 0/1 que los modelos entienden.",
                "clip": "Limita los importes extremos para que unas pocas facturas grandes no dominen.",
                "scale": "Pone los números en la misma escala; importa para la regresión logística.",
            },
            "own_data": "Una fila por factura, con el resultado (1 pagada con más de 30 días de retraso, 0 si no) "
            "medido después de registrar las demás columnas. Con varios miles de facturas los resultados son estables.",
            "result_use": "Ordena las facturas abiertas y nuevas por puntuación. Para las primeras de la lista, "
            "pide una señal, acorta el plazo o envía un recordatorio antes del vencimiento. Compara cada "
            "trimestre la puntuación con los pagos reales.",
        },
    },
    "absence-forecast": {
        "en": {
            "title": "Absence forecast",
            "description": "Estimate how many days each employee will be absent next month.",
            "problem": "Absences leave gaps in shifts and cost overtime and cover. This case estimates, "
            "from work-related records only (role, shifts, workload, recent absences), how many days "
            "each employee is likely to be absent next month, so you can plan cover in advance.",
            "who": "HR, operations and team managers who plan shifts and cover for their teams.",
            "metric_why": "MAE is the average number of days the estimate is off. If it says 1.0, the "
            "estimate is typically one day away from the real count. It is easy to read in days.",
            "models_why": "Linear regression is a plain baseline; random forest and gradient boosting "
            "catch combinations such as night shifts with a high workload.",
            "columns": {
                "id_empleado": "Employee code. Only identifies the row, so it is dropped.",
                "departamento": "Department of the employee.",
                "tipo_contrato": "Contract type: permanent, temporary or internship.",
                "antiguedad_meses": "Months in the company.",
                "turno": "Usual shift: morning, afternoon, night or split.",
                "horas_extra_mes": "Overtime hours worked last month (some are missing).",
                "carga_trabajo_indice": "Workload index from 1 to 10, from the planning tool (some are missing).",
                "ausencias_ultimos_3m": "Number of absence episodes in the last 3 months.",
                "dias_ausencia_mes_actual": "Days absent so far this month.",
                "vacaciones_pendientes_dias": "Holiday days not yet taken.",
                "formacion_horas_anio": "Training hours completed this year.",
                "dias_ausencia_proximo_mes": "Target: days absent next month.",
            },
            "steps": {
                "drop-ids": "The employee code only identifies the row and must not be used to predict.",
                "fill-hours": "Fills missing overtime with the median.",
                "fill-load": "Fills missing workload scores with the median.",
                "one-hot": "Turns department, contract and shift into 0/1 columns the models can read.",
                "scale": "Puts the numbers on the same scale; it matters for linear regression.",
            },
            "own_data": "Only work-related columns, one row per employee per month, with the number of days "
            "absent the following month. Do not include health, family, origin or other personal data.",
            "result_use": "Use the estimates to plan cover before the month starts, not to judge people. "
            "Review the employees with the highest estimates with HR and the manager, and check the "
            "workload and overtime behind them.",
        },
        "es": {
            "title": "Previsión de absentismo",
            "description": "Estima cuántos días faltará cada empleado el próximo mes.",
            "problem": "Las ausencias dejan huecos en los turnos y cuestan horas extra y cobertura. Este caso "
            "estima, solo con datos laborales (puesto, turno, carga de trabajo, ausencias recientes), "
            "cuántos días es probable que falte cada empleado el mes siguiente, para planificar la "
            "cobertura con antelación.",
            "who": "RRHH, operaciones y responsables de equipo que planifican turnos y coberturas.",
            "metric_why": "El MAE es el número medio de días en que se equivoca la estimación. Si da 1,0, "
            "la estimación suele estar a un día del número real. Es fácil de leer en días.",
            "models_why": "La regresión lineal es una base sencilla; random forest y gradient boosting captan "
            "combinaciones como el turno de noche con mucha carga de trabajo.",
            "columns": {
                "id_empleado": "Código del empleado. Solo identifica la fila, por eso se descarta.",
                "departamento": "Departamento del empleado.",
                "tipo_contrato": "Tipo de contrato: indefinido, temporal o prácticas.",
                "antiguedad_meses": "Meses en la empresa.",
                "turno": "Turno habitual: mañana, tarde, noche o partido.",
                "horas_extra_mes": "Horas extra del mes anterior (faltan algunas).",
                "carga_trabajo_indice": "Índice de carga de trabajo de 1 a 10, de la herramienta de planificación (faltan algunos).",
                "ausencias_ultimos_3m": "Número de episodios de ausencia en los últimos 3 meses.",
                "dias_ausencia_mes_actual": "Días de ausencia hasta ahora este mes.",
                "vacaciones_pendientes_dias": "Días de vacaciones aún no disfrutados.",
                "formacion_horas_anio": "Horas de formación completadas este año.",
                "dias_ausencia_proximo_mes": "Objetivo: días de ausencia el mes siguiente.",
            },
            "steps": {
                "drop-ids": "El código de empleado solo identifica la fila y no debe usarse para predecir.",
                "fill-hours": "Rellena las horas extra que faltan con la mediana.",
                "fill-load": "Rellena los índices de carga que faltan con la mediana.",
                "one-hot": "Convierte departamento, contrato y turno en columnas 0/1 que los modelos entienden.",
                "scale": "Pone los números en la misma escala; importa para la regresión lineal.",
            },
            "own_data": "Solo columnas laborales, una fila por empleado y mes, con los días de ausencia del mes "
            "siguiente. No incluyas datos de salud, familia, origen u otros datos personales.",
            "result_use": "Usa las estimaciones para planificar coberturas antes de que empiece el mes, no para "
            "juzgar a personas. Revisa con RRHH y el responsable a los empleados con estimaciones más altas "
            "y mira la carga de trabajo y las horas extra que hay detrás.",
        },
    },
    "restock-units": {
        "en": {
            "title": "Restock units",
            "description": "Work out how many units of each product to reorder for next week.",
            "problem": "Order too little and shelves empty; order too much and cash sits in stock. This case "
            "estimates, for each product, how many units to reorder for next week, from what is on the "
            "shelf, what is already on order, recent sales and supplier lead times.",
            "who": "Buyers, purchasing and inventory teams of shops, distributors and warehouses.",
            "metric_why": "MAE is the average number of units the estimate is off. It is easy to compare with "
            "your order sizes: an MAE of 5 units means typical orders are right within five units.",
            "models_why": "Linear regression is a plain baseline; random forest and gradient boosting capture "
            "the effect of promotions, lead times and stock levels together.",
            "columns": {
                "semana": "Week the counts were taken. Used to extract month and quarter.",
                "codigo_producto": "Product code.",
                "categoria": "Product category: drinks, cleaning, snacks or hygiene.",
                "stock_actual_uds": "Units on the shelf or in the warehouse at the start of the week.",
                "pedidos_pendientes_uds": "Units already ordered but not yet received.",
                "ventas_semana_anterior_uds": "Units sold last week (blank for the first week).",
                "ventas_media_4s_uds": "Average units sold over the previous four weeks (blank for the first week).",
                "dias_entrega_proveedor": "Supplier lead time in days (some are missing).",
                "precio_coste_eur": "Unit cost paid to the supplier, in euros.",
                "promocion_proxima_semana": "1 if a promotion is planned for next week, 0 otherwise.",
                "unidades_a_reponer_proxima_semana": "Target: units to reorder for next week.",
            },
            "steps": {
                "dates": "Takes the month and quarter from the week, so seasons can be learned.",
                "fill-num": "Fills missing lead times and first-week sales with the median.",
                "one-hot": "Turns product code and category into 0/1 columns the models can read.",
                "scale": "Puts the stock and sales numbers on a comparable scale.",
            },
            "own_data": "One row per product and week, with the stock, the open orders, the sales history, "
            "the lead time and the units you reordered for the following week. Weeks without sales may be missing.",
            "result_use": "Use the estimates as the starting point for the weekly order. Check the products "
            "with large suggestions first, especially if a promotion is planned, and adjust for what you "
            "know that the model does not (a supplier delay, a new listing).",
        },
        "es": {
            "title": "Reposición de stock",
            "description": "Calcula cuántas unidades de cada producto conviene reponer para la próxima semana.",
            "problem": "Si pides poco, las estanterías se vacían; si pides mucho, el dinero se queda en el "
            "almacén. Este caso estima, para cada producto, cuántas unidades reponer para la próxima semana, "
            "a partir de lo que hay en stock, lo ya pedido, las ventas recientes y los plazos del proveedor.",
            "who": "Compradores, compras y equipos de inventario de tiendas, distribuidores y almacenes.",
            "metric_why": "El MAE es el número medio de unidades en que se equivoca la estimación. Es fácil de "
            "comparar con tus tamaños de pedido: un MAE de 5 unidades significa que los pedidos típicos "
            "quedan acertados con cinco unidades de margen.",
            "models_why": "La regresión lineal es una base sencilla; random forest y gradient boosting captan a la "
            "vez el efecto de las promociones, los plazos y los niveles de stock.",
            "columns": {
                "semana": "Semana en la que se tomaron los datos. Sirve para extraer mes y trimestre.",
                "codigo_producto": "Código del producto.",
                "categoria": "Categoría del producto: bebidas, limpieza, snacks o higiene.",
                "stock_actual_uds": "Unidades en estantería o almacén al inicio de la semana.",
                "pedidos_pendientes_uds": "Unidades ya pedidas que aún no han llegado.",
                "ventas_semana_anterior_uds": "Unidades vendidas la semana anterior (vacío en la primera semana).",
                "ventas_media_4s_uds": "Media de unidades vendidas en las cuatro semanas anteriores (vacío en la primera semana).",
                "dias_entrega_proveedor": "Plazo de entrega del proveedor en días (faltan algunos).",
                "precio_coste_eur": "Coste unitario pagado al proveedor, en euros.",
                "promocion_proxima_semana": "1 si hay promoción prevista para la próxima semana, 0 si no.",
                "unidades_a_reponer_proxima_semana": "Objetivo: unidades a reponer para la próxima semana.",
            },
            "steps": {
                "dates": "Toma el mes y el trimestre de la semana, para aprender las temporadas.",
                "fill-num": "Rellena con la mediana los plazos y las ventas de la primera semana que faltan.",
                "one-hot": "Convierte el código de producto y la categoría en columnas 0/1 que los modelos entienden.",
                "scale": "Pone los números de stock y ventas en una escala comparable.",
            },
            "own_data": "Una fila por producto y semana, con el stock, los pedidos abiertos, el historial de ventas, "
            "el plazo y las unidades que repusiste para la semana siguiente. Las semanas sin ventas pueden faltar.",
            "result_use": "Usa las estimaciones como punto de partida del pedido semanal. Revisa primero los productos "
            "con sugerencias grandes, sobre todo si hay promoción prevista, y ajusta por lo que el modelo no sabe "
            "(un retraso del proveedor, un producto nuevo).",
        },
    },
    "survey-recommendation": {
        "en": {
            "title": "Would recommend us",
            "description": "Predict which customers would recommend you, from their survey answers.",
            "problem": "A satisfaction survey tells you the scores, but not which customers will spread the word. "
            "This case learns from past answers which customers said they would recommend you, so you can see "
            "what drives recommendations and where to act first.",
            "who": "Customer experience, product and service teams that run satisfaction or feedback surveys.",
            "metric_why": "AUC says how well the model ranks customers who would recommend you above those who "
            "would not (1.0 is perfect, 0.5 is a coin toss). It does not depend on a cut-off.",
            "models_why": "Logistic regression shows which answers push the score up or down; random forest and "
            "gradient boosting catch combinations, such as a good product with poor support.",
            "columns": {
                "id_encuesta": "Survey response code. Only identifies the row, so it is dropped.",
                "fecha_respuesta": "Date of the answer. Not a predictor here, so it is dropped.",
                "valoracion_producto": "Product rating from 1 to 5.",
                "valoracion_precio": "Price rating from 1 to 5.",
                "valoracion_atencion": "Customer service rating from 1 to 5.",
                "valoracion_entrega": "Delivery rating from 1 to 5 (blank when the customer did not buy online).",
                "facilidad_web": "Ease-of-use rating for the website or app from 1 to 5 (some are blank).",
                "veces_contacto_soporte": "Times the customer contacted support in the last months.",
                "meses_como_cliente": "Months the customer has been with you.",
                "recomendaria": "Target: 1 if the customer would recommend you, 0 otherwise.",
            },
            "steps": {
                "drop-ids": "The response code and date only identify the row and must not be used to predict.",
                "fill-num": "Fills the missing delivery and website ratings with the median.",
                "scale": "Puts the ratings and counts on a comparable scale.",
            },
            "own_data": "One row per respondent, with the numeric answers and the yes/no answer to the "
            "recommendation question (1 yes, 0 no). Use a 1 to 5 scale for the ratings.",
            "result_use": "Rank the customers the model is unsure about and call them to learn what would make them "
            "recommend you. Use the ratings with the largest effect to decide what to fix first.",
        },
        "es": {
            "title": "Nos recomendaría",
            "description": "Predice qué clientes te recomendarían, a partir de sus respuestas a la encuesta.",
            "problem": "Una encuesta de satisfacción te da las puntuaciones, pero no te dice qué clientes van a "
            "recomendarte. Este caso aprende de respuestas anteriores quién dijo que te recomendaría, para ver "
            "qué impulsa las recomendaciones y dónde actuar primero.",
            "who": "Equipos de experiencia de cliente, producto y servicio que hacen encuestas de satisfacción.",
            "metric_why": "El AUC mide qué tan bien el modelo pone por encima a los clientes que te recomendarían "
            "respecto a los que no (1,0 es perfecto, 0,5 es lanzar una moneda). No depende de un umbral.",
            "models_why": "La regresión logística muestra qué respuestas suben o bajan la puntuación; random forest "
            "y gradient boosting captan combinaciones, como un buen producto con mala atención.",
            "columns": {
                "id_encuesta": "Código de la respuesta. Solo identifica la fila, por eso se descarta.",
                "fecha_respuesta": "Fecha de la respuesta. Aquí no predice nada, por eso se descarta.",
                "valoracion_producto": "Valoración del producto de 1 a 5.",
                "valoracion_precio": "Valoración del precio de 1 a 5.",
                "valoracion_atencion": "Valoración de la atención al cliente de 1 a 5.",
                "valoracion_entrega": "Valoración de la entrega de 1 a 5 (vacía si el cliente no compró online).",
                "facilidad_web": "Valoración de la facilidad de uso de la web o app de 1 a 5 (faltan algunas).",
                "veces_contacto_soporte": "Veces que el cliente contactó con soporte en los últimos meses.",
                "meses_como_cliente": "Meses que el cliente lleva contigo.",
                "recomendaria": "Objetivo: 1 si el cliente te recomendaría, 0 si no.",
            },
            "steps": {
                "drop-ids": "El código y la fecha de la respuesta solo identifican la fila y no deben usarse para predecir.",
                "fill-num": "Rellena con la mediana las valoraciones de entrega y web que faltan.",
                "scale": "Pone las valoraciones y los recuentos en una escala comparable.",
            },
            "own_data": "Una fila por encuestado, con las respuestas numéricas y la respuesta sí/no a la pregunta de "
            "recomendación (1 sí, 0 no). Usa una escala de 1 a 5 para las valoraciones.",
            "result_use": "Ordena a los clientes en los que el modelo tiene dudas y llámalos para saber qué les haría "
            "recomendarte. Usa las valoraciones con más peso para decidir qué arreglar primero.",
        },
    },

}

# "What to do with the result" for the first eight cases, merged below.
_RESULT_USE: dict[str, dict[str, str]] = {
    "churn-prediction": {
        "en": "Use the list to choose whom to watch and ask, not whom to give a discount: the customers most likely to leave are not the ones an offer moves most. Before any offer, leave a random 10-20% of the list uncontacted as a control group and compare afterwards with an uplift analysis. Check the columns behind the highest scores to see what drives cancellations.",
        "es": "Usa la lista para elegir a quién vigilar y preguntar, no a quién regalar un descuento: los clientes con más probabilidad de irse no son los que más responden a una oferta. Antes de cualquier oferta, deja sin contactar a un 10-20% al azar como grupo de control y compara después con un análisis de uplift. Revisa las columnas detrás de las puntuaciones más altas para ver qué impulsa las bajas.",
    },
    "sales-forecast": {
        "en": "Use the forecast to set stock and staff for the coming months. Compare its error with the naive baseline before you rely on it.",
        "es": "Usa la previsión para fijar stock y personal de los próximos meses. Compara su error con la referencia naive antes de fiarte de ella.",
    },
    "credit-default": {
        "en": "Use the score to decide which applications need a closer review or a smaller loan, not as an automatic yes or no.",
        "es": "Usa la puntuación para decidir qué solicitudes necesitan una revisión más detallada o un préstamo menor, no como un sí o no automático.",
    },
    "price-regression": {
        "en": "Compare the estimate with similar listings. Large gaps point to an unusual property or a price that deserves a second look.",
        "es": "Compara la estimación con anuncios similares. Las diferencias grandes indican un inmueble inusual o un precio que merece una segunda revisión.",
    },
    "lead-scoring": {
        "en": "Call the top-scored leads first. Score the rest again when new information arrives, such as a web visit or a reply to an email.",
        "es": "Llama primero a los leads con mejor puntuación. Vuelve a puntuar el resto cuando llegue nueva información, como una visita web o una respuesta a un correo.",
    },
    "customer-segmentation": {
        "en": "Name each segment by its typical customer, check its size and value, and choose one message or offer for each segment.",
        "es": "Pon a cada segmento el nombre de su cliente típico, mira su tamaño y su valor, y elige un mensaje u oferta para cada uno.",
    },
    "transaction-anomaly": {
        "en": "Review the flagged transactions with the customer first: confirm or unblock them. Adjust how many to flag, based on how many you can review.",
        "es": "Revisa primero con el cliente las transacciones marcadas: confírmalas o desbloquéalas. Ajusta cuántas marcar según cuántas puedas revisar.",
    },
    "product-demand": {
        "en": "Use the weekly units forecast to plan purchases for each product, with extra stock around promotions and holidays.",
        "es": "Usa la previsión semanal de unidades para planificar las compras de cada producto, con stock extra alrededor de promociones y festivos.",
    },
}
for _case, _langs in _RESULT_USE.items():
    for _lang, _text in _langs.items():
        TEXT[_case][_lang]["result_use"] = _text



def case_text(template_id: str, lang: str) -> dict[str, Any]:
    """Text of ``template_id`` in ``lang`` (English when the language is unknown)."""
    entry = TEXT[template_id]
    return entry.get(lang) or entry["en"]
