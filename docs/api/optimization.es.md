# Estudios de optimización (búsqueda de hiperparámetros)

Un estudio busca los mejores ajustes de un modelo. Eliges un método de búsqueda (aleatorio, cuadrícula, bayesiano, CMA-ES), una parada temprana opcional, un objetivo (una métrica, o hasta tres para un frente de Pareto), límites (tiempo de predicción, tamaño del modelo, tiempo de ajuste) y un presupuesto (ensayos, minutos, ensayos a la vez).

## Optimizar un modelo entrenado

```python
from mlflow_es import Client

c = Client()
study = c.optimization.create(
    project_id, source_trial_id=trial_id, sampler="tpe", pruner="asha",
    max_trials=30, parallelism=2,
)
```

Sin `space` parte de los rangos por defecto del modelo (`c.optimization.defaults(run_id, trial_id)`); también puedes dar los tuyos: `{"name": "C", "type": "float", "low": 0.01, "high": 10, "log": True}`. Un parámetro que solo importa para algunas opciones lleva `"when": {"param": "kernel", "in": ["rbf"]}`.

`c.optimization.best(study.id)`, `.importance(study.id)` y `.analysis(study.id)` leen los resultados; `.train_best(study.id)` entrena los mejores ajustes como un modelo nuevo de la ejecución, listo para registrar.

## Dónde iniciar una búsqueda en la aplicación

- **Ajustar** (página del modelo, menú Mejorar): objetivo, número de ensayos, método de búsqueda y parada temprana, con los rangos por defecto del modelo. Crea un estudio y abre su página. Los modelos que el motor no cubre (otros tipos de tarea) conservan una búsqueda aleatoria simple.
- **Optimizar parámetros** (mismo menú): el formulario completo, con rangos editables, parámetros condicionales, límites y varios objetivos.
- **Paso Algoritmos** de un pipeline: elige **Búsqueda inteligente** en un algoritmo; guarda `tuning: {"method": "hpo", "sampler": "tpe", "pruner": "asha", "n_trials": 20, "timeout": 600, "folds": 5}` y se ejecuta en el mismo motor. Los pipelines guardados con `method: "optuna"` siguen funcionando y se muestran como bayesianos.

## Gráficos de la página de un estudio

- **Progreso**: el resultado de cada ensayo y el mejor hasta ahora.
- **Qué importa más**: cuánta de la variación del resultado explica cada parámetro.
- **Curvas de aprendizaje**: los puntajes que un ensayo fue informando pliegue a pliegue o paso a paso; los ensayos detenidos pronto van punteados.
- **Parámetros frente a resultado** (coordenadas paralelas): una línea por ensayo que cruza un eje por parámetro y el resultado; naranja es bueno, verde el mejor. En pantallas estrechas se desplaza hacia los lados.
- **Mejores compromisos** (frente de Pareto, dos o tres objetivos): el frente frente a los demás ensayos; con tres objetivos el tercero colorea los puntos.

Cada gráfico tiene un resumen en texto para lectores de pantalla y sigue el tema claro u oscuro.

## Tu propio código o trabajos de entrenamiento

Sin `source_trial_id` el estudio solo reparte candidatos. Cualquier script, agente de cómputo o trabajo de entrenamiento propio los ejecuta e informa del resultado:

```python
def train(params, report):
    for epoch in range(20):
        loss = fit_one_epoch(params["lr"])
        if report(epoch, loss):      # True: el estudio quiere parar este ensayo
            raise mlflow_es.TrialPruned
    return loss

c.optimization.optimize(study.id, train)   # ejecútalo en tantas máquinas como quieras
```

REST: `POST /optimization-studies/{id}/ask`, `POST /optimization-trials/{id}/report`, `POST /optimization-trials/{id}/tell`.

## Límites

Cuentas de evaluación: 50 ensayos por estudio, 2 ensayos a la vez, 2 estudios en marcha, 20 guardados. Pide una licencia a sales@mlflow.es para quitar los límites de la cuenta.
