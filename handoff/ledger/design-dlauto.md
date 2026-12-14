# Design: dlauto (WAVE14 model breadth)

* Custom metrics: workspace definitions (`model_metrics`), frozen into `Run.snapshot` at dispatch, registered on the
  engine experiment with `add_metric` after every fit (server and agent path share `_fit_experiment_from_payload`).
  Expressions use an AST allow-list evaluator (`modelmetrics/expr.py`); Python metrics are imported only on an agent
  (`breadth.prepare_experiment(on_agent=True)`), checked through dltrain check jobs (`agentcheck.py`, `@@CHK`).
  Tuning/HPO: `Experiment._custom_metric` feeds scorer + direction. Monitoring: `{metric_id}` entries evaluated over
  labelled window rows in `monitor2/engine.py`.
* Neural nets: `neural/status.py` probes extras without importing them; `plan_params.neural` adds `torch_mlp`/`keras_mlp`
  to the compare list or returns 409 `neural_unavailable`. GPU: `infra/docker/Dockerfile.gpu-neural`.
* BYO estimator: `Experiment.add_estimator` + `byoest/` (agent only).
* Vision fine-tune: `visionft/` dltrain job (`@@VF`), package manifest in `../output`. Catalogue records licence evidence.
* Mitigation: `fairness/mitigation.py` (numpy) + `mitigation_service.py`; new trial kind `mitigated`.
* Seams: log/finish listeners in `seams.install`; routers mounted in `app.py`; migration `d4a7c2e9b1f6`.
