# Modelos de IA

La empresa elige: **modelos propios** (dentro de su red) y/o un **proveedor externo con sus propias claves**. Ambos se configuran en
Ajustes › Modelos (el administrador) o con variables de entorno / `models.*` de Helm. Elegir un departamento o un nivel de modelo
(pequeño/grande) por proveedor también es posible.

## Servidores propios (compatibles con OpenAI)

| Proveedor | Variables | Notas |
|---|---|---|
| vLLM | `VLLM_BASE_URL`, `VLLM_MODEL` | recomendado para GPU en producción |
| Ollama | `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | simple; bueno para modelos pequeños |
| LM Studio | `LMSTUDIO_BASE_URL`, `LMSTUDIO_MODEL` | escritorio/pruebas |
| Hugging Face TGI | `TGI_BASE_URL`, `TGI_MODEL` | |
| Azure OpenAI (endpoint privado) | `AZURE_OPENAI_BASE_URL`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_MODEL`, `AZURE_OPENAI_PRIVATE=true` | `PRIVATE=true` declara que el nombre resuelve a una IP privada (Private Link) |
| Cualquier otro | proveedor `custom` | OpenAI-compatible con URL base |

No necesitan clave (opcional si su servidor la exige). Se permite `http://` solo a direcciones privadas.

## Reglas de datos (retención cero y residencia)

* **Retención cero**: un proveedor local la cumple (`ZDR_LOCAL`, activo por defecto): los datos no salen de su infraestructura.
* **Residencia**: un modelo local hereda la región `PROVIDER_REGION_<ID>` o `ON_PREM_REGION` (p. ej. `mx`). Si la regla de la
  organización exige una lista cerrada de regiones y usted no declaró la región, el modelo local **no se considera conforme**
  (falla cerrado). Un endpoint público nunca hereda la región del centro de datos.
* Coste de un modelo local: 0 en el presupuesto de IA (su coste es infraestructura).

## Enrutamiento por organización (desde la pantalla)

La administración de la plataforma (TI) puede fijar por organización, en **Administración › Políticas › Enrutamiento de modelos**:

* qué modelo usa cada nivel (pequeño, estándar, grande), a elegir entre los proveedores ya configurados (claves de la plataforma, claves propias de la organización o un modelo local);
* el enrutamiento adaptativo (activado, desactivado o el de la instalación) y el largo máximo de un pedido corto;
* el orden de respaldo de los proveedores;
* opcionalmente, un **tope de nivel por departamento**: baja por el árbol (departamento › subdepartamento) y gana el más estricto; un subdepartamento puede bajarlo, no subirlo.

**Precedencia:** el valor de la organización sustituye al de la instalación; sin valor se usa el de la instalación (`MODEL_TIER_<NIVEL>_<PROVEEDOR>`, `MODEL_PROVIDER_ORDER`, `ADAPTIVE_ROUTING` y `ADAPTIVE_SMALL_TOKENS`, todas del runtime; los modelos por nivel de la instalación solo sirven a las claves de la plataforma, no al endpoint propio de una organización). El nivel estándar es el modelo normal del proveedor salvo que la organización elija otro. Solo TI escribe (`PUT /settings/model-routing`, función de plataforma); dirección de negocio lo lee. Cada cambio queda en la auditoría (`settings.model_routing_updated`, `settings.model_tier_cap`). Los topes están en la tabla `dept_model_tier_caps` (migración 1660, con aislamiento por empresa). El backend manda al runtime la política efectiva en cada llamada (`model_tiers`, `gateway.adaptive`, `preferred_providers` y, según el departamento de quien pregunta, `gateway.max_tier`).

## Niveles y orden

* `MODEL_TIER_SMALL_OLLAMA=llama3.2:3b`, `MODEL_TIER_LARGE_VLLM=llama-3.3-70b` (patrón `MODEL_TIER_<NIVEL>_<PROVEEDOR>`) o los
  niveles de la organización.
* `MODEL_PROVIDER_ORDER=vllm,azure_openai` (conmutación por fallo), `PREFER_LOCAL_MODELS=true`, `ALLOWED_PROVIDERS=vllm,ollama`
  (techo: nada más puede usarse).
* Topes diarios por proveedor externo: `PROVIDER_DAILY_USD_CAP_OPENAI=50` (por réplica del runtime; al llegar, la conmutación
  pasa al siguiente proveedor). Los topes por departamento y globales los fija la plataforma de presupuestos.

## Proveedores externos con sus claves

`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY` (o BYOK por organización, cifradas con
`CONNECTIONS_KEK`). Detrás de proxy corporativo: `HTTPS_PROXY` + `NO_PROXY` (el tráfico a la red privada no pasa por el proxy).

## Embeddings locales (búsqueda y memoria)

`EMBEDDINGS_PROVIDER=ollama|vllm|lmstudio|tgi`, `EMBEDDINGS_BASE_URL`, `EMBEDDINGS_MODEL` (por defecto `nomic-embed-text`).
Sin clave. La política de datos solo lo trata como local si la dirección es privada.
