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
            "who stayed or left, which ones look like they are about to go, so you can call "
            "them or offer a deal before it happens.",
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
            "para que puedas llamarles u ofrecerles algo antes de que ocurra.",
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
}


def case_text(template_id: str, lang: str) -> dict[str, Any]:
    """Text of ``template_id`` in ``lang`` (English when the language is unknown)."""
    entry = TEXT[template_id]
    return entry.get(lang) or entry["en"]
