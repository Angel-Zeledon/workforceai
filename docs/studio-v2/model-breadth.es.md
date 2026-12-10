# Amplitud de modelos

Métricas personalizadas, redes neuronales en AutoML, tus propios estimadores, modelos de imagen ajustados y mitigación de sesgo.

## Métricas personalizadas

Define una métrica una vez por espacio de trabajo (Ajustes > Métricas, o `POST /workspaces/{ws}/model-metrics`).

* **Expresión**: la evalúa un analizador con lista de permitidos (nunca `eval`). Nombres: `y_true`, `y_pred`,
  `y_score`. Funciones: `mean sum min max median std count abs sqrt log exp clip where` y conteos `tp() fp() fn() tn() n()`.
  Ejemplo: `fp() * 5 + fn()` con "más bajo es mejor".
* **Python**: `paquete.modulo:funcion(y_true, y_pred) -> float` de un entorno de entrenamiento. Solo se ejecuta en un
  agente de cómputo. Lanza su comprobación (`POST /model-metrics/{id}/check`) antes de usarla.

Se usa por id en una ejecución: `plan_params={"custom_metrics": [id]}`; aparece como columna de la clasificación,
puede ser la métrica de orden, es un objetivo válido de HPO y puede ser métrica de un monitor (`{"name": ..., "metric_id": id}`).
La ejecución congela la definición (versión) para que sea reproducible. Límites: 50 por espacio, 5 por ejecución.

## Redes neuronales en AutoML

`plan_params={"neural": true}` añade los MLP de PyTorch / Keras del motor a una comparación. Requieren los extras
`deep-torch` / `deep-keras`: `GET /workspaces/{ws}/neural-networks` indica si están, y la app oculta la opción si no
(una petición igualmente recibe `neural_unavailable`). Ruta con GPU: construye `infra/docker/Dockerfile.gpu-neural`
sobre la imagen CUDA del agente (fija `PYCARET_NEURAL_GPU=1`).

La imagen con GPU es opcional y la construye el operador (no la publicamos): `docker build -f infra/docker/Dockerfile.agent-cuda -t <registry>/agent-cuda .` y luego `docker build -f infra/docker/Dockerfile.gpu-neural --build-arg BASE=<registry>/agent-cuda -t <registry>/agent-cuda-neural .`

## Tus propios estimadores

Una clase compatible con scikit-learn (`fit`, `predict`, `get_params`) de un entorno de entrenamiento, registrada con
`POST /workspaces/{ws}/custom-estimators` y usada con `plan_params={"custom_estimators": [id]}`. Solo se entrena en un
agente de cómputo. Los modelos resultantes necesitan la clase importable para predecir, así que se sirven en agentes.

## Modelos de imagen ajustados

`POST /workspaces/{ws}/vision-finetunes`: clasificación o detección en un agente (trabajo dltrain). El conjunto de
datos es un archivo subido (`train/<clase>/*.jpg`, o `images/` + `annotations.json` COCO). El resultado es un paquete
de modelo, opcionalmente registrado.

Licencias (revisadas el 2026-12-09): los modelos de Hugging Face ofrecidos son Apache-2.0 (ResNet-50, DINOv2 small,
YOLOS tiny, DETR). El código de torchvision es BSD-3-Clause, pero indica que los pesos preentrenados pueden tener
términos derivados de sus datos de entrenamiento; por eso no los ofrecemos: solo hay arquitecturas de torchvision
con pesos aleatorios.

## Mitigación de sesgo

Sobre el informe de equidad de un trial: `POST /runs/{r}/trials/{t}/fairness/mitigation` con `method`:

* `reweighing`: pesos de Kamiran-Calders; el modelo se reentrena con ellos (necesita `sample_weight`).
* `threshold_optimizer`: un umbral por grupo que logra paridad demográfica o igualdad de oportunidad. Usa el atributo
  protegido al decidir; la respuesta incluye una advertencia para revisarlo legalmente.

El resultado es un trial nuevo (tipo `mitigated`) con tablas por grupo antes y después. Implementación propia, sin fairlearn.
