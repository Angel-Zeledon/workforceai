# Investigacion de mercado, producto y marca (2026-11-30)

Alcance: solo lectura sobre el repo; mercado verificado con busqueda web el 2026-11-30. Los precios de agregadores (Capterra, G2, toolradar, pricingsaas, costbench) cambian a menudo y a veces se contradicen: marco cada cifra como **[oficial]** o **[tercero]**. Donde no pude confirmar algo, lo digo. Esto no es asesoria legal.

Hallazgos que cambian el tablero (todos de 2026):
- **Obviously AI ya no es un ML sin codigo**: ahora es Zams, agentes de IA para equipos de ingresos ([CB Insights](https://www.cbinsights.com/company/obviously-ai), fuente de tercero). Un competidor directo menos.
- **Akkio** se reposiciono hacia agencias de medios, con precio solo bajo contacto ([akkio.com/pricing](https://www.akkio.com/pricing)) y alianzas con LiveRamp (abril 2026).
- **Google renombro Vertex AI** a "Gemini Enterprise Agent Platform" en Cloud Next, 22-abr-2026 ([The New Stack](https://thenewstack.io/google-finally-builds-the-ai-and-agent-platform-its-been-describing-for-years/)). El AutoML tabular sigue facturandose por hora de nodo.
- **W&B esta bajo CoreWeave**: wandb.ai/site/pricing redirige a CoreWeave Forge ([pricing](https://www.coreweave.com/forge-pricing)).
- **PyCaret 3.x esta congelado en 3.4.0**; la linea activa es 4.0 en alfa (4.0.0a8, mayo 2026) ([changelog](https://pycaret.org/changelog/)).
- **Databricks Free Edition** crece (Agent Bricks, Lakeflow Designer, GPUs serverless; junio 2026) pero no se puede usar comercialmente ([blog](https://www.databricks.com/blog/whats-coming-next-free-edition)).
- **Adopcion de IA en Espana (INE)**: 33,6 % de empresas de 10+ empleados en el 1T 2026 (21,1 % en 1T 2025); 29,1 % en 10-49 y 21,4 % en menos de 10 ([Bolsamania/INE](https://www.bolsamania.com/noticias_amp/empresas/economia--el-211-de-empresas-en-espana-de-10-o-mas-empleados-uso-la-ia-en-el-primer-trimestre-del-ano-segun-el-ine--21080387.html), [CaixaBank Research](https://www.caixabankresearch.com/es/economia-y-mercados/actividad-y-crecimiento/adopcion-ia-empresa-espanola-avanza-rapidez-sigue)). Mercado en crecimiento, pero esa "IA" es sobre todo chat/LLM, no modelos predictivos propios.

---

## 1. Matriz de competidores

| Competidor | Usuario objetivo | Enfoque / tecnologia | Precio publico | Amenaza (A) / oportunidad (O) para nosotros |
|---|---|---|---|---|
| Databricks + MLflow OSS | Equipos de datos de empresa; MLflow lo usan ingenieros ML | Lakehouse, Mosaic AI, Agent Bricks; MLflow 3 hacia GenAI/agentes | Free Edition no comercial; resto por consumo [oficial/blog] | A: es la marca que usamos. O: nadie de ahi sirve al dev sin ciencia de datos |
| AWS SageMaker (Canvas, Unified Studio) | Analistas en AWS | Canvas sin codigo, Autopilot, Unified Studio | Canvas 1,90 USD/h de workspace; entrenamiento tabular por hora de instancia (2,30-9,20 USD en <100 MB) [oficial](https://aws.amazon.com/sagemaker/canvas/pricing/) | A: si el cliente ya esta en AWS. O: precio por hora asusta a pymes |
| Azure ML (Designer, AutoML) | Empresas Microsoft | Designer visual, AutoML; recortando preview/SDK v1 en 2026 ([aviso](https://mc.merill.net/message/AZ486238)) | Solo computo | O: Microsoft empuja AutoML tras retirar Custom Vision (sept-2026) ([Roboflow](https://blog.roboflow.com/azure-custom-vision-deprecation/)) |
| Google Vertex / Gemini Enterprise Agent Platform | Empresas GCP | AutoML tabular, Agent Builder; foco total en agentes | Tabular entrenamiento ~21,25 USD/h [oficial](https://cloud.google.com/vertex-ai/tabular-workflows-pricing) | O: el AutoML clasico ya no es su prioridad |
| DataRobot | Gran empresa, ahora "Agent Workforce Platform" | AutoML + gobierno + agentes | Anual a medida; prueba de 30 dias reportada [tercero](https://www.capterra.com/p/179303/DataRobot/pricing/) | A baja (otro segmento). Su guia de perfil de coste/beneficio es referencia |
| H2O.ai (Driverless AI, H2O-3) | Empresa, banca | AutoML con GPU, H2O-3 OSS | A medida; un dato en AWS Marketplace de 720.000 USD/12 meses para H2O AI Enterprise (otro producto) [tercero](https://aws.amazon.com/marketplace/pp/prodview-v2gw27itukubw) | O: H2O-3 es una libreria, sin UX para devs |
| Dataiku | Gran empresa, equipos mixtos | Visual + codigo + gobierno | Free Edition autoalojada limitada; resto a medida [tercero](https://www.capterra.com/p/142192/Data-Science-Studio-DSS/pricing/) | A baja. Referencia en recetas visuales y gobierno |
| KNIME | Analistas, academia, industria | Flujos visuales de nodos, OSS desktop | Hub Team desde 99 EUR/mes, +49/asiento [oficial](https://hub.knime.com/site/pricing); Business Hub ~35.000 EUR/año [tercero](https://www.capterra.com/p/158739/KNIME-Analytics-Platform/pricing/) | A media: es el editor visual gratuito mas completo. Pero es escritorio y curva alta |
| Altair AI Studio (RapidMiner) | Analistas en empresas | Visual, AutoML; hoy parte de Siemens | A medida, version gratuita limitada [tercero](https://www.capterra.com/p/148220/RapidMiner/) | A baja |
| Alteryx | Analistas de negocio | Preparacion de datos + modulos ML, Agent Studio | Starter 250 USD/usuario/mes [oficial](https://www.alteryx.com/products/pricing) (base de cobro dudosa) | A baja; precio alto |
| ClearML | Equipos ML (MLOps) | Experimentos, orquestacion; OSS | Free 3 usuarios; Pro 15 USD/usuario + uso [tercero](https://toolradar.com/tools/clearml/pricing) | Otro publico (ML engineers) |
| ZenML | Ingenieros MLOps | Pipelines declarativos, OSS | Inconsistente: 39 / 399 / 999 USD segun fuente [tercero](https://www.zenml.io/pricing) | Otro publico |
| BentoML / BentoCloud | Ingenieros que sirven modelos | Empaquetado y serving, GPU | Pago por uso, 10 USD de credito [tercero](https://www.costbench.com/software/ai-model-hosting/bentoml/) | Otro publico; referencia del "deploy" |
| Akkio | Agencias de medios | Analitica con agentes, ya no ML generalista | Solo contacto [oficial](https://www.akkio.com/pricing) | O: dejo el hueco del "ML sin codigo barato" |
| Julius AI | Cualquiera con un CSV | Chat con datos, Python en segundo plano | Free 15 mensajes; Plus ~20, Pro ~45 USD/mes [tercero](https://coefficient.io/julius-ai-pricing) | A alta para el usuario no tecnico: "pregunta a tu dato". No entrena ni despliega modelos con endpoint |
| Orange Data Mining | Educacion, ciencia | Flujos visuales de escritorio, OSS (3.41, nov-2026) | Gratis | O: referencia pedagogica; sin cloud ni deploy |
| Weights & Biases (CoreWeave) | Investigacion ML | Tracking y evaluaciones de LLM | Free; Pro desde 60 USD/mes; academico gratis [oficial](https://www.coreweave.com/forge-pricing) | Otro publico |
| Obviously AI (hoy Zams) | Era: negocio sin codigo | Pivote a agentes de ingresos | Las tarifas antiguas no se publicaban | O: demuestra que "prediccion sin codigo" no financio una empresa sola |
| Graphite Note | Pymes/ecommerce con CRM | Prediccion guiada, plantillas por caso de uso | Por cotizacion, hay prueba [tercero](https://docs.graphite-note.com/graphite-note-documentation/account-and-team-setup/subscription-plans) | A media: su modelo "caso de uso en lenguaje de negocio" es el que debemos igualar |
| MindsDB | Devs que unen BBDD y LLM | IA en SQL, agentes; reorientado a router/BYO key | Reportado Starter 0 / Pro 9,95 USD [tercero](https://pricingsaas.com/companies/mindsdb) | A media: mismo publico dev, otra promesa |
| PyCaret | Cientifico de datos en Python | Libreria low-code, nuestro origen | Gratis; 3.4.0 congelado, 4.0 en alfa | O: la comunidad se queda sin hosted visual |
| Pecan | Marketing/CRM con datos de negocio | Prediccion por casos de uso (churn, LTV) | Starter 950 USD/mes [oficial/tercero](https://pricingsaas.com/companies/pecan) | O: precio de pyme imposible, hueco para nosotros |
| Hex | Equipos de datos | Notebooks + apps, agentes | Pro 36 / Team 75 USD por editor [tercero](https://www.withorb.com/pricing-atlas/hex) | Otro publico; referencia de apps compartibles |
| Deepnote | Equipos de datos | Notebooks colaborativos con agente | Team ~39 USD/editor/mes anual [tercero](https://toolradar.com/tools/deepnote/pricing) | Compite con nuestros notebooks |
| Roboflow | Devs de vision | Anotar, entrenar, desplegar | Core desde 0 / ~39 USD segun tracker, uso por creditos [tercero](https://pricingsaas.com/companies/roboflow) | A en vision, aunque nuestra fase 1 es solo clasificacion |
| Teachable Machine / Lobe | Educacion, aficionados | Clasificador de imagen en el navegador | Gratis (no encontre cambios de 2026) | O: nuestro ZIP-a-endpoint es mas completo |
| BigML | Pymes, ML clasico | Plataforma ML en la nube, sede europea en Valencia | Lite desde ~1.000 USD/mes [tercero, sin verificar](https://www.techbloat.com/software/bigml/) | Competidor historico mas cercano en espanol/Espana. Su blog sigue activo en 2026 [BigML](https://blog.bigml.com/) |
| Plexe (YC) | Empresas de viajes, banca | Modelos y agentes a medida con equipo de entrega | Sin precio | Otro segmento |
| Obligado a citar: Jupyter/Colab/Kaggle | Cualquiera | Notebooks gratis | Gratis | Sustituto real del "entrenar algo rapido" |

### Notas por competidor (2-4 lineas)

**Databricks / MLflow OSS.** Plataforma enorme; MLflow es el estandar de tracking y ahora de observabilidad GenAI. Fortaleza: ecosistema y marca. Debilidad: nada pensado para quien no es ingeniero de datos. Amenaza principal para nosotros es de marca, no de producto.

**SageMaker.** Canvas cubre sin codigo tabular, series y vision, pero cobra por hora de sesion (1,90 USD/h) y presupone una cuenta AWS. Su fortaleza es la integracion con S3 y Redshift. Debilidad: la factura impredecible; el cliente pyme no la entiende.

**Azure ML.** Designer arrastra y suelta, AutoML es solido. Debilidad: Microsoft retira cosas cada trimestre (SDK v1, etiquetado, importaciones externas) y la oferta cambia de nombre; poca simplicidad. Para la pyme espanola ya con Microsoft 365, es la alternativa "gratis de tapadillo".

**Google.** Vertex pasa a plataforma de agentes; el AutoML tabular queda como servicio clasico caro por hora (21,25 USD/h). Fortaleza: BigQuery ML. Debilidad: enfoque ya no esta en el modelo predictivo clasico.

**DataRobot / H2O / Dataiku / Alteryx / Altair.** Suite de empresa, ventas de seis cifras, gobierno. Hoy todas empujan "agentes". Su AutoML fue la referencia, pero el cliente objetivo nuestro no puede ni pedir precio. Oportunidad: lo que tienen (informe del modelo, calculo de impacto, gobierno ligero) bajado a 99 USD.

**KNIME / Orange.** Editor visual gratuito y maduro; sin cloud propio barato ni endpoints. KNIME Team Plan 99 EUR/mes es el competidor de precio mas directo en "visual + hosted". Nuestro editor "columna primero" y recetas por algoritmo son mas sencillos para un dev.

**Julius / Hex / Deepnote.** Atacan al usuario no tecnico con "habla con tus datos". Julius baja a 20 USD/mes. No entrenan modelos productivos con deploy, drift, reentrenamiento. Es la competencia de atencion mas fuerte: el usuario puede creer que "analizar con IA" ya resuelve su problema.

**ClearML / ZenML / BentoML / W&B.** MLOps para ingenieros ML. No compiten por el usuario objetivo, pero comparten el comprador dev. Su OSS gratuito marca el suelo de lo que un dev espera pagar por tracking/serving.

**Akkio / Obviously / Pecan / Graphite Note.** El nicho "prediccion sin codigo para negocio": dos de cuatro se fueron a otra cosa (Akkio a agencias, Obviously a agentes), Pecan cuesta 950 USD/mes, Graphite Note va por cotizacion. El nicho esta mas vacio que en 2023.

**MindsDB.** Mismo comprador dev pero otra promesa (IA sobre tus BBDD con SQL, ahora router de modelos). Su MCP y conectores son referencia.

**Roboflow / Teachable Machine / Lobe.** Roboflow gana en vision seria (anotar, detectar). Teachable Machine y Lobe son juguetes educativos. Nuestra clasificacion por ZIP en CPU con embeddings es util pero no compite en deteccion.

**PyCaret.** Nuestra base; el 3.x esta congelado y el 4.0 aun en alfa, asi que la comunidad que busca "PyCaret hosted" no tiene destino. (Hay un riesgo de licencia aparte en la memoria del proyecto; no lo trato aqui.)

**BigML.** Plataforma historica, con equipo en Valencia. No encontre noticias de producto de 2026. Su mensaje es "ML para todos", precio de partida alto. Lo vigilaria, porque es el unico con presencia real en el mundo hispano.

---

## 2. Donde ganamos, donde vamos por detras, lo minimo que nos falta

### Ya ganamos
| Area | Por que |
|---|---|
| Valor por 99 USD | Informes del modelo en lenguaje llano ES/EN en PDF, calculo de impacto, plantillas de caso de uso: lo que Pecan o DataRobot venden a miles |
| Todo el ciclo en un sitio | Editor visual, comparacion AutoML, series, anomalias, clustering, explicabilidad, endpoint REST con monitorizacion/drift/reentrenamiento, ONNX |
| Agentes | Servidor MCP y comparador LLM vs clasico: Julius/Hex no lo tienen; MindsDB si, pero sin deploy clasico |
| Bilingue real | en + es de serie; casi nadie lo hace |
| Sin lock-in | Exportar ONNX, notebooks en navegador (JupyterLite), pipelines con versiones/diff |
| Jugar sin datos propios | Galeria de ejemplos, importar por URL, copia sintetica |
| Formacion | Academy y certificacion: fuente de leads y SEO |

### Vamos por detras (con honestidad)
| Brecha | Detalle |
|---|---|
| Marca | Dependemos de un nombre que no es nuestro (seccion 4) |
| Confianza y cumplimiento | Sin SOC 2 ni ISO 27001 propios; los competidores empresariales los tienen (Plexe publica SOC 2 Tipo 2). Para pymes no es critico, para vender la licencia de 20.000 USD si |
| Escala | Un VPS pequeno y sin GPU: sin deep learning, sin LLM propios, vision solo con embeddings fijos |
| Integraciones | Sin conectores nativos a lo que usa una pyme espanola (Holded, Factusol, PrestaShop, WooCommerce, WhatsApp). DB connectors y entrega por email/Sheets estan en curso |
| Estado de lo ya hecho | Segun el ledger: notebooks en produccion con fallo en vivo (backend vuelto a `local`), MCP apagado en produccion, PNG de graficos de compartir omitido (sin kaleido), facturacion en modo test hasta donde indica el memo del 23-nov |
| Trabajo en equipo | Roles, SSO, auditoria: por verificar, probablemente por detras de KNIME Hub/Dataiku |
| Reconocimiento | Cero. Julius, Hex, KNIME ya salen en G2 y listas |
| Documentacion y casos publicos | Faltan casos de cliente y comparativas en espanol |

### Lo minimo que falta (table stakes)
1. SSO/OIDC y roles por proyecto para Team (KNIME, Dataiku, W&B Enterprise lo tienen).
2. Registro de auditoria exportable.
3. Ubicacion de datos/UE declarada y RGPD (encargado de tratamiento, subencargados, DPA descargable).
4. Estado publico del servicio y SLA para la licencia.
5. Claves de API ligadas a workspace (el memo de LLM lo marcaba como P3; verificar si ya esta).
6. Prueba de que los modelos en produccion no dependen de internet (tema de seguridad que la licencia de 20k tendra que demostrar).
7. Facturacion en EUR con IVA/factura espanola.

---

## 3. Las 12 oportunidades, ordenadas por impacto / esfuerzo

Esfuerzo: S = dias, M = 1-3 semanas, L = mas de un mes. Todo cabe en el VPS sin GPU.

| # | Que construir | Por que gana | Quien lo hace mejor | Esf. | Como reutiliza lo que tenemos |
|---|---|---|---|---|---|
| 1 | **Precio y presencia en EUR, nivel "Starter" 29-39, y hub SEO/academia en espanol** (pagina por caso de uso, comparativas "vs KNIME/Julius/Pecan") | El nicho pyme/dev hispano casi no tiene contenido; Julius cuesta 20-45 y nosotros partimos de 99 | Julius (precio), KNIME (comunidad) | S | Academy, plantillas, informes ES |
| 2 | **Plantillas de caso de uso locales** (churn de suscripcion, prevision de ventas con festivos ES/LatAm, morosidad, stock, absentismo, precio de vivienda) con datos de ejemplo y informe en lenguaje de negocio | El cliente pide "predecir mis ventas", no "entrenar un LightGBM" | Pecan, Graphite Note | S | Use-case templates, galeria de ejemplos, informes, impact calculator |
| 3 | **Optimizador de decision**: matriz de costes, curva de beneficio, umbral recomendado y "que pasa si" | Convierte el informe en dinero; DataRobot lo vende caro | DataRobot (profit curve) | S | Impact calculator, explicabilidad, endpoint |
| 4 | **Formulario de prediccion publico** (una pagina compartible donde un no tecnico escribe valores y recibe prediccion + por que) | El modelo llega a la gente que decide sin escribir codigo | Obviously/Akkio ("share") | S-M | Public share links, endpoint de deploy, explicabilidad |
| 5 | **Distribucion MCP/agentes**: activar MCP en produccion, publicar en directorios de MCP y de skills, tutorial "dale a Claude/Cursor un modelo" | Diferenciador unico frente a Julius/KNIME; el dev lo descubre ahi | MindsDB | S | MCP server (54 tests), gateway LLM, endpoints con nombre que identifica el modelo |
| 6 | **Doctor de datos**: auditoria automatica previa (fugas de informacion, columnas ID, desbalance, fechas mal formadas, nulos) con arreglos de un clic y lenguaje llano | Evita el 80 % de fracasos del novato; ahora la fuga se evita en CV pero no se le explica al usuario | DataRobot (data quality assessment) | S-M | Leak-free CV, perfil de datos, recetas, tabla de pasos de pipeline |
| 7 | **=PREDECIR() en Google Sheets y Excel** (add-on que llama al endpoint) | La pyme vive en Sheets/Excel; el pipeline de entrega por Sheets ya esta en curso | Obviously/Akkio (conectores), BigQuery ML | M | Predicciones programadas por email/Sheets, endpoint REST, API keys de scope `predict` |
| 8 | **Copiloto "describe tu problema"**: texto en espanol -> propuesta de plantilla, columnas objetivo y pipeline (con tu propia clave LLM) | Baja la barrera aun mas; Julius y Hex lo hacen para analisis, nadie para entrenar y desplegar con revision | Hex (Magic), Databricks (Genie Code), Plexe (prompt a modelo) | M | Gateway de LLM BYO, MCP, pipeline specs versionadas, comparador LLM vs clasico |
| 9 | **Acciones tras la prediccion**: webhooks, Zapier/n8n/Make, WhatsApp/Telegram, conectores a Holded/Shopify/WooCommerce | La prediccion sin accion no vende; Graphite Note lo hace con CRM | Pecan, Graphite Note | M | Scheduled predictions, DB connectors con refresco, monitorizacion de drift para alertas |
| 10 | **Clasificacion de texto en CPU** (tickets, resenas, emails) con embeddings multilingues en ONNX | Caso muy comun en pymes, en espanol; mismo truco que vision | Roboflow en vision; MonkeyLearn desaparecio | M | Patron de `image_embed`, tabla derivada `csv_upload`, ranking, endpoint |
| 11 | **Modo agencia/consultor**: varios clientes, informes con logo, enlace de cliente, facturacion por proyecto | Freelances y consultoras hispanas son un canal de venta natural y Team 399 encaja | Akkio (agencias) | M | Share links, informes PDF, workspaces, plantillas |
| 12 | **Paquete de cumplimiento UE**: ficha del modelo, registro de datos y decisiones, DPA, ubicacion UE declarada, lista de riesgos de IA | Cierra la licencia de 20.000 USD y vende confianza; DataRobot/Dataiku venden gobierno | Dataiku, DataRobot | M | Pipeline diff/versiones, informes, monitorizacion, notebooks, audit |

Orden: 1-6 son lo mas barato con mayor palanca; 7-9 siguen y refuerzan "prediccion que actua"; 10-12 abren segmento. **Evitar:** deep learning propio, entrenar LLMs, deteccion de objetos (Roboflow gana y no hay GPU), copiar un editor de nodos tipo KNIME completo.

---

## 4. Riesgo de marca: "MLflow"

### Hechos verificados
- MLflow es un proyecto de la Linux Foundation desde 2020 (creado por Databricks). El pie de la documentacion dice "(c) MLflow Project, a Series of LF Projects, LLC" ([docs](https://mlflow.org/docs/1.20.2/search.html), [nota de prensa](https://www.linuxfoundation.org/press/press-release/the-mlflow-project-joins-linux-foundation)).
- La politica de marcas de LF Projects ([lfprojects.org/policies/trademark-policy](https://lfprojects.org/policies/trademark-policy/)) dice literalmente que "una marca no debe usarse como tu dominio ni como parte de el", que "no debe usarse como parte del nombre de tu producto" y que el uso en contexto comercial o de marketing requiere permiso escrito. Permite el uso factual y "compatible con X", sin sugerir patrocinio. Una licencia de codigo abierto no concede derechos de marca. Contacto: trademarks@lfprojects.org. Texto equivalente en [linuxfoundation.org/legal/trademark-usage](https://www.linuxfoundation.org/legal/trademark-usage).
- Aplicado a nosotros: "mlflow.es" y "app.mlflow.es" contienen la marca en el dominio, y el producto se llama como ella. Es exactamente lo que esa politica prohibe sin permiso.

### Lo que NO pude comprobar
- **Registro de MLFLOW**: no aparece en los agregadores consultados (listados de LF Projects, LLC en Justia/Trea muestran Horovod, Milvus, vLLM, Valkey, etc., sin MLFLOW; ver [trea.com](https://trea.com/organization/lf-projects-llc/c9f8bf19-6489-412b-a0fb-d84499c0b1f4)), pero esos listados muestran solo las ultimas 30 marcas y no consulte USPTO/EUIPO/OEPM/TMview directamente (las bases oficiales no son accesibles desde aqui). **No** se puede concluir que no este registrada. Aun sin registro existen derechos de marca por uso (comun law) y, en la UE, riesgo por reputacion.
- No encontre una pagina de politica de marca propia de mlflow.org; aplica la politica general de LF Projects. Titular exacto en UE/Espana: sin confirmar. Hacer busqueda en [TMview](https://www.tmdn.org/tmview/) y OEPM (5 minutos, gratis) y, si algo sale, abogado.

### Valoracion
| Riesgo | Nivel | Razon |
|---|---|---|
| Legal / carta de cese | Medio | Dominio y nombre de producto prohibidos por politica; la LF suele ser tolerante con la comunidad, pero un SaaS de pago con el nombre es el caso tipico de denuncia. El riesgo sube al vender y al hacerse visible |
| Confusion | Alto | Un usuario puede pensar que somos MLflow gestionado u oficial; Databricks ya vende "Managed MLflow" |
| SEO | Alto | Buscar "mlflow" devuelve mlflow.org, Databricks, Azure, Red Hat y docs. Nunca vamos a posicionar la marca ahi; el trafico que llegue sera gente buscando otra cosa |
| Licencia de 20.000 USD | Alto | Un comprador serio hara diligencia debida sobre la marca; una licencia titulada "mlflow" es un obstaculo y el comprador pide indemnidad |
| mlflow.es como dominio | Medio-alto | Es un dominio que contiene la marca en el pais donde vendemos. Para `.es` hay arbitraje de Red.es; no se si aplicaria, pero es evitable |
| Pasar de "usar" a "compatible con" | Bajo | Frases como "compatible con MLflow" o "exporta a MLflow" (si lo hacemos) son nominativas y toleradas |

### Recomendacion: **renombrar, y cuanto antes**
- Ahora es el momento mas barato: hay pocos clientes de pago, el SEO es casi cero y la facturacion esta en pruebas.
- Plazo sugerido: decidir nombre en 2 semanas, migrar en 4-6, antes de lanzar publicamente o cerrar la primera licencia de pago.
- Mientras tanto: sacar "MLflow" de los titulares y logos, usar siempre "tu producto + compatible con MLflow" solo si es cierto, anadir aviso de marca, y no vender la licencia con el nombre actual.
- Que el nombre nuevo funcione en espanol e ingles, sea facil de pronunciar y tenga .com y .es libres.

### 8 nombres candidatos (idea de laboratorio, util al dev)
Conflictos: busquedas rapidas, **no es un estudio de marca**; el buscador es debil para marcas pequenas. Hay que confirmar en TMview/OEPM y dominios antes de decidir.

| Nombre | Idea | Conflictos encontrados |
|---|---|---|
| Crisol | Crisol donde se funden datos y modelos | Existe "Crisol AI" (NORA, modernizacion de sistemas, [startup-seeker](https://startup-seeker.com/company/crisolai~com)). Nombre comun en espanol |
| Fragua | Donde se forjan modelos | Nada encontrado como plataforma ML; el buscador devolvio solo Farrago AI, que es otro nombre |
| Probeta | Tubo de ensayo; laboratorio | Nada con ese nombre en ML; ojo con "Probabl/Probyto" |
| Atanor | El horno del alquimista | "Athanor AI" (Seattle, 2026, optimizacion de hardware, [PitchBook](https://pitchbook.com/profiles/company/1442724-94)); suena casi igual |
| Alambique | Destilar datos en prediccion | Nada encontrado; poco tecnico y largo |
| Tamiz | Filtrar senal del ruido | Nada encontrado; corto, pero no evoca prediccion |
| Ensayo | Experimento/prueba (y "essay") | Nada encontrado en ML; palabra muy comun, SEO dificil |
| Forja | Version corta de Fragua | No verificado; palabra muy comun, esperar colisiones |

Mi orden de preferencia para validar primero: **Fragua, Probeta, Crisol**. Descartar Atanor por cercania a Athanor AI.

### Como migrar
1. **Antes de tocar nada**: busqueda de marca (TMview/OEPM/USPTO) y comprar dominios nuevos (.com, .es, y el .ai/.dev si cuesta poco; lo compra el dueno).
2. Servicio en paralelo: nuevo dominio y subdominios (app., api., notebooks.) detras del mismo Caddy; `mlflow.es` redirige con **301** a la ruta equivalente (no solo a la portada).
3. Mantener `mlflow.es` y `api.mlflow.es` activos al menos 12 meses: los clientes actuales tienen URLs de endpoint, claves, **enlaces de compartir** y webhooks. El endpoint viejo debe seguir funcionando o redirigir; no romper integraciones.
4. Cabeceras y correo: SPF/DKIM/DMARC del dominio nuevo antes de enviar nada (predicciones por email).
5. SEO: Search Console con "cambio de direccion" (para dominio entero), sitemap nuevo, canonicals, no borrar paginas hasta que el trafico migre.
6. Pasarela de pago (ONVO), cuentas OAuth, nombre en la factura, dominio de JupyterLite (`notebooks.`) y dominios permitidos de CORS/CSP/cookies: actualizar a la vez.
7. Paquetes: renombrar cliente/CLI/MCP (`@...` o `mlflow-es`) con alias de transicion y aviso de deprecacion.
8. Comunicacion: aviso a usuarios, post de "nuevo nombre", pagina "formerly mlflow.es" durante un ano.

---

## 5. Observaciones de precio frente a la competencia

| Referencia | Precio | Lectura para nosotros |
|---|---|---|
| Julius AI | Plus ~20 / Pro ~45 USD/mes [tercero] | Ancla de "IA para datos" barata; nuestro Pro es 2-5x |
| Hex Pro / Deepnote Team | 36 / ~39 USD por editor | Los devs aceptan 30-40 USD por herramienta |
| W&B Pro | desde 60 USD/mes | Rango alto de dev-tool individual |
| KNIME Hub Team | 99 EUR/mes (3 miembros) | Igual a nuestro Pro; ellos incluyen asientos y comunidad enorme |
| ClearML Pro | 15 USD/usuario + uso | Muy barato para MLOps |
| Alteryx Starter | 250 USD/usuario/mes | Techo para analista de negocio |
| Pecan Starter | 950 USD/mes | Nuestro Team (399) es menos de la mitad |
| SageMaker Canvas | 1,90 USD/h de sesion; Vertex AutoML ~21 USD/h | Pago por uso: barato por tarea, impredecible; nuestro precio fijo es argumento |
| Roboflow Core | 0 a ~39 USD segun tracker | Vision barata |
| KNIME Business Hub | ~35.000 EUR/año [tercero] | Nuestra licencia de 20.000 USD pago unico es mas barata, pero sin mantenimiento recurrente no hay ingresos continuos |
| Databricks Free / Dataiku Free / Obviously Free (1.200 predicciones) | 0 | La "prueba" gratuita es esperada; la nuestra debe permitir un endpoint real |

Conclusiones:
1. **Pro 99 USD esta entre el dev-tool (20-60) y el producto de negocio (Pecan 950).** Para el dev sin ciencia de datos puede parecer caro; para la pyme parece barato frente a Pecan pero no sabe aun que gana. Sugerencia: anadir un Starter 29-39, mantener Pro 99 con mas valor (acciones, Sheets), y mostrar el ahorro frente a Pecan en la web.
2. **Precio en EUR y anual** (2 meses gratis) es norma entre los de pago en Espana; USD frena.
3. **Team 399** esta bien frente a Hex Team (75 x 5 editores = 375), pero hay que decir que incluye (asientos, roles, auditoria, SSO) o sentira caro; hoy puede no incluir SSO ni auditoria (verificar).
4. **Licencia 20.000 USD**: vender como suscripcion anual (actualizaciones y soporte, p. ej. 20-25 % anual) o dejar clara la politica de actualizaciones; el pago unico sin mantenimiento deja dinero en la mesa y el comprador empresarial espera SLA.
5. **Cuota de uso en vez de asientos** para el motor de predicciones (endpoints, predicciones/mes) alinea coste y valor, igual que Pecan (lotes) y Roboflow (creditos), y protege al VPS de usos abusivos.
6. Free: mantener un endpoint real limitado; es lo que Obviously ofrecia y Databricks prohibe comercialmente (hueco para nosotros).

---

## Fuentes principales
[LF Projects trademark policy](https://lfprojects.org/policies/trademark-policy/) · [LF trademark usage](https://www.linuxfoundation.org/legal/trademark-usage) · [MLflow joins LF](https://www.linuxfoundation.org/press/press-release/the-mlflow-project-joins-linux-foundation) · [LF Projects marks (trea)](https://trea.com/organization/lf-projects-llc/c9f8bf19-6489-412b-a0fb-d84499c0b1f4) · [SageMaker Canvas pricing](https://aws.amazon.com/sagemaker/canvas/pricing/) · [Vertex tabular pricing](https://cloud.google.com/vertex-ai/tabular-workflows-pricing) · [Gemini Enterprise Agent Platform](https://thenewstack.io/google-finally-builds-the-ai-and-agent-platform-its-been-describing-for-years/) · [CoreWeave/W&B pricing](https://www.coreweave.com/forge-pricing) · [KNIME Hub pricing](https://hub.knime.com/site/pricing) · [Alteryx pricing](https://www.alteryx.com/products/pricing) · [Akkio](https://www.akkio.com/pricing) · [Julius pricing (tercero)](https://coefficient.io/julius-ai-pricing) · [Pecan (tercero)](https://pricingsaas.com/companies/pecan) · [PyCaret changelog](https://pycaret.org/changelog/) · [Databricks Free Edition](https://www.databricks.com/blog/whats-coming-next-free-edition) · [INE via Bolsamania](https://www.bolsamania.com/noticias_amp/empresas/economia--el-211-de-empresas-en-espana-de-10-o-mas-empleados-uso-la-ia-en-el-primer-trimestre-del-ano-segun-el-ine--21080387.html)
