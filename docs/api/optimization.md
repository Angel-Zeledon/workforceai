# Optimization studies (hyperparameter search)

A study searches the best settings of a model. Choose a search method (random, grid, Bayesian, CMA-ES), optional early stopping, a goal (one metric, or up to three for a Pareto front), limits (prediction time, model size, fit time) and a budget (trials, minutes, trials at once).

## Tune a trained model

```python
from mlflow_es import Client

c = Client()
study = c.optimization.create(
    project_id, source_trial_id=trial_id, sampler="tpe", pruner="asha",
    max_trials=30, parallelism=2,
)
```

Leave `space` out to start from the model's default ranges (`c.optimization.defaults(run_id, trial_id)`), or give your own: `{"name": "C", "type": "float", "low": 0.01, "high": 10, "log": True}`. A parameter that only matters for some choices carries `"when": {"param": "kernel", "in": ["rbf"]}`.

`c.optimization.best(study.id)`, `.importance(study.id)`, `.analysis(study.id)` read the results; `.train_best(study.id)` trains the best settings as a new model of the run, ready to register.

## Where you start a search in the app

- **Tune** (model page, Improve menu): goal, number of trials, search method and early stopping, using the model's default ranges. It creates a study and opens its page. Models the engine does not cover (other task types) keep a plain random search.
- **Optimize settings** (same menu): the full form, with editable ranges, conditional settings, limits and several goals.
- **Algorithms step** of a pipeline: choose **Smart search** on an algorithm; it saves `tuning: {"method": "hpo", "sampler": "tpe", "pruner": "asha", "n_trials": 20, "timeout": 600, "folds": 5}` and runs on the same engine. Pipelines saved with `method: "optuna"` keep working and show as Bayesian.

## Charts on a study page

- **Progress**: the result of every trial and the best so far.
- **What matters most**: how much of the variation in the result each setting explains.
- **Learning curves**: the scores a trial reported fold by fold or step by step; stopped-early trials are dotted.
- **Settings against result** (parallel coordinates): one line per trial across an axis per setting and the result; orange is good, green the best. It scrolls sideways on a narrow screen.
- **Best trade-offs** (Pareto front, two or three goals): the front against the other trials; with three goals the third colours the dots.

Every chart has a text summary for screen readers and follows the light or dark theme.

## Your own code or training jobs

Without `source_trial_id` the study only hands out candidates. Any script, compute agent or custom training job runs them and reports back:

```python
study = c.optimization.create(project_id, space=[{"name": "lr", "type": "float", "low": 1e-5, "high": 1e-1, "log": True}],
                              objectives=[{"metric": "val_loss", "direction": "minimize"}], max_trials=40, parallelism=4)

def train(params, report):
    for epoch in range(20):
        loss = fit_one_epoch(params["lr"])
        if report(epoch, loss):      # True: the study wants this trial stopped
            raise mlflow_es.TrialPruned
    return loss

c.optimization.optimize(study.id, train)   # run this on as many machines as you like
```

REST: `POST /optimization-studies/{id}/ask`, `POST /optimization-trials/{id}/report`, `POST /optimization-trials/{id}/tell`.

## Limits

Evaluation accounts: 50 trials per study, 2 trials at once, 2 studies running, 20 stored. Ask sales@mlflow.es for a license to remove the account limits.
