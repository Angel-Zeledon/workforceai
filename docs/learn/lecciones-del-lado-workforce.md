# Lecciones pendientes para learning.mymlflow.com (funciones del lado WorkforceAI)

Decisión del dueño (2026-12-14): workforceai y mymlflow son un solo producto, marca **mymlflow**. Lo que se construye en
este repo se enseña en learning.mymlflow.com (`apps/learn` del repo mlflow) por profesión: data engineer, data
scientist y data analyst, con «si vienes de…» (similitudes con programas que ya usan).

**Coordinación:** los tres trayectos por profesión los construye la sesión de mymlflow en la rama
`feat/learn-professions` del repo mlflow (formato de los cursos `foundations`/`dsmle`, con `tracks-coverage.md`).
Estas lecciones se escriben **después** de que esa rama se integre, como lecciones nuevas con ids propios, en una rama
aparte, sin tocar los tres trayectos ni `curriculum.json` en paralelo. Este documento es la lista a escribir.

| Función (dónde está en el código) | Data engineer | Data scientist | Data analyst | «Si vienes de…» |
|---|---|---|---|---|
| Catálogo de conexiones y MCP de la empresa (`internal/capkits`, `/catalogo`) | conectar Snowflake, BigQuery, Databricks y la base propia con riesgo por herramienta | leer datos de entrenamiento con permisos de la persona | consultar datos sin pedir accesos | Fivetran/Airbyte (conectores), dbt (fuentes) |
| MCP del sistema completo (`internal/mcpserver`, en construcción) | automatizar la plataforma desde sus pipelines | operar experimentos y agentes desde Claude/Cursor | preguntar desde ChatGPT/Copilot con sus permisos | MLflow client, API de Airflow |
| Agentes por departamento y enrutado (`/asistente`, «Mi departamento») | agente de calidad de datos y de incidencias de pipelines | agente que prepara análisis y documenta modelos | agente que arma informes recurrentes | Copilot, ChatGPT Enterprise, Gemini |
| Constructor de agentes e importador (`internal/agentbuilder`, `agentimport`) | agentes para tareas de datos sin código | migrar GPTs personalizados | migrar prompts y Gems | Copilot Studio, GPTs personalizados |
| Aprobaciones, riesgo de herramientas y trazas (`internal/gateway`, `/trazas`) | escrituras en el warehouse con aprobación | trazabilidad de qué dato usó cada respuesta | citar la fuente de cada cifra | linaje de datos, auditoría de dbt |
| Evaluaciones, entornos y pruebas de seguridad (`internal/evalcenter`, `internal/redteam`) | promoción draft → staging → producción | evaluar agentes como se evalúa un modelo | — | MLflow model registry, pruebas de regresión |
| Modelos: claves propias o modelo local (`docs/onprem/`, proveedores del runtime) | servir vLLM/Ollama on-prem | elegir modelo por coste y complejidad | — | Azure OpenAI, Bedrock |
| Protección de datos (DLP, retención cero, residencia) | reglas por departamento | no enviar datos personales al modelo | qué se enmascara y por qué | DLP de Purview |
| Modo voz y control por voz (en construcción) | — | — | consultas rápidas por voz desde el móvil | Siri, modo voz de ChatGPT |
| Plantillas propias, glosario y calendario (`Mi plantilla`) | — | — | entregables en el Excel de su equipo | Power BI, plantillas de Excel |

Cada lección: qué problema resuelve en su día a día, pasos en la app con enlace a la pantalla (`appLink`), cómo se
parece y en qué se diferencia de lo que ya usa, y un checkpoint (sin quiz), siguiendo `apps/learn/AGENTS.md`
(marca «mymlflow», en como fuente + es).

## Estado (2026-12-14)

Escritas en el repo mlflow, rama `feat/learn-workforce-lessons` (commit 8e18bebe3, sobre `feat/studio-v2-int22`): curso
`ai-agents-for-data-teams`, 10 pasos en/es, `kind: concept` sin bloque `app` hasta que la app unida tenga rutas para
estas pantallas. La sesión de mymlflow lo integra.

Huecos de producto que salieron al escribirlas (las lecciones los cuentan tal cual, sin prometer nada):
- Snowflake, BigQuery y Databricks no están en el catálogo; MySQL está «próximamente»; SharePoint/OneDrive/Drive y
  los perfiles del catálogo están probados solo con simulación.
- Volver a una versión anterior de un agente existe en el servidor (`almApi.rollback`) pero no tiene botón.
- Las trazas (`/trazas`) no muestran la versión del agente que respondió.
- No hay kit de capacidades para perfiles de datos (data engineer / scientist / analyst).
- El ruteo de modelos por niveles y el orden de alternativas solo se configuran por instalación, no en pantalla.
- La confirmación de herramientas MCP destructivas no tiene pantalla propia (solo el código en la respuesta).
