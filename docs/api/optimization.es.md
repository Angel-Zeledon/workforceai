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
