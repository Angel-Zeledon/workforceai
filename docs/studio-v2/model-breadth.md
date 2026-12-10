# Model breadth

Custom metrics, neural networks in AutoML, your own estimators, fine-tuned image models and bias mitigation.

## Custom metrics

Define a metric once per workspace (Settings > Metrics, or `POST /workspaces/{ws}/model-metrics`).

* **Expression**: evaluated by an allow-listed parser (never `eval`), on the server or on an agent.
  Names: `y_true`, `y_pred`, `y_score`. Functions: `mean sum min max median std count abs sqrt log exp clip where`,
  and confusion counts `tp() fp() fn() tn() n()`. Example: `fp() * 5 + fn()` with "lower is better".
* **Python**: `package.module:function(y_true, y_pred) -> float` from a training environment. It runs only on a
  compute agent. Run its check (`POST /model-metrics/{id}/check`) before using it.

Use it by id in a run: `plan_params={"custom_metrics": [id]}`; it appears as a leaderboard column, can be the
sort metric, is a valid HPO objective, and can be a monitor metric (`{"name": ..., "metric_id": id}`).
A run freezes the definition (version) so results stay reproducible. Limits: 50 per workspace, 5 per run.

## Neural networks in AutoML

`plan_params={"neural": true}` adds the engine's PyTorch / Keras MLPs to a comparison. They need the
`deep-torch` / `deep-keras` extras: `GET /workspaces/{ws}/neural-networks` says whether they are present, and the
web app hides the option when not (a request anyway gets `neural_unavailable`). GPU path: build
`infra/docker/Dockerfile.gpu-neural` on top of the CUDA agent image (sets `PYCARET_NEURAL_GPU=1`).

The GPU image is optional and operator-built (not published by us): `docker build -f infra/docker/Dockerfile.agent-cuda -t <registry>/agent-cuda .` then `docker build -f infra/docker/Dockerfile.gpu-neural --build-arg BASE=<registry>/agent-cuda -t <registry>/agent-cuda-neural .`

## Your own estimators

A scikit-learn compatible class (`fit`, `predict`, `get_params`) from a training environment, registered with
`POST /workspaces/{ws}/custom-estimators` and used by `plan_params={"custom_estimators": [id]}`. It trains on a
compute agent only. Models trained from it need the class importable to predict, so they are served on agents.

## Fine-tuned image models

`POST /workspaces/{ws}/vision-finetunes`: classification or detection on a compute agent (dltrain job). The
dataset is an uploaded archive (`train/<class>/*.jpg`, or `images/` + COCO `annotations.json`). The result is a
model package, optionally registered.

Licences (checked 2026-12-09): Hugging Face models offered are Apache-2.0 (ResNet-50, DINOv2 small, YOLOS tiny,
DETR). torchvision's code is BSD-3-Clause but it states that pre-trained weights may carry terms derived from their
training data, so we do not offer them; only torchvision architectures with random weights are listed.

## Bias mitigation

On the fairness report of a trial: `POST /runs/{r}/trials/{t}/fairness/mitigation` with `method`:

* `reweighing`: Kamiran-Calders row weights, the model is refitted with them (needs `sample_weight`).
* `threshold_optimizer`: a cut-off per group reaching demographic parity or equal opportunity. It uses the
  protected attribute at decision time; the response carries a warning to review that legally.

The result is a new trial (kind `mitigated`) with before/after group tables. Own implementation, no fairlearn.
