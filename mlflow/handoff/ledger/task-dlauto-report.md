# Task report: dlauto (WAVE14 model breadth)

Branch feat/studio-v2-dlauto, worktree .worktrees/sv2-dlauto. Migration `d4a7c2e9b1f6` (down `n1b3d5f7a9c2`), single head.

## Built
* Custom metrics: safe expression evaluator (AST allow-list, no eval) or Python metric on a compute agent only; frozen into the run snapshot; used in AutoML leaderboard (column + sort direction), tuning/HPO objectives, monitor metrics (`metric_id`). Check jobs via dltrain (`@@CHK`).
* Neural networks in AutoML: `plan_params.neural`; status endpoint; hidden in UI and 409 `neural_unavailable` when extras absent; `infra/docker/Dockerfile.gpu-neural` (GPU path, `PYCARET_NEURAL_GPU=1`).
* BYO estimator: engine `add_estimator`, `custom-estimators` API, agent-only training.
* Vision fine-tuning (classification, detection) as dltrain jobs (`@@VF`), model package output, optional registry; licence-checked catalogue.
* Bias mitigation: reweighing and threshold optimizer (own numpy code), new trial kind `mitigated`, before/after tables.
* UI en+es (Settings > Metrics panel), errors en+es, docs en+es (`docs/studio-v2/model-breadth*.md`), SDK, 4 MCP read tools, tests.

## Not done
* No UI for run-form toggles (custom metric / neural / estimators in the new-run form), the vision fine-tune wizard, or the mitigation panel on the fairness page; REST/SDK cover them.
* BYO-estimator models cannot be served/predicted server-side (class must be importable): agents only.
* Agents do not build the dltrain environment for AutoML trials: the agent interpreter needs the user's package.
* Tests only partly run (see below); engine `add_estimator`/dispatch/mitigation-service integration tests not written.

## Licence finding
torchvision code is BSD-3-Clause, but its docs say pretrained weights may carry terms from their training data, so "weights BSD" is NOT verified: those entries are `conditions` and need `accept_weights_terms`. HF models (resnet-50, dinov2-small, detr-resnet-50, yolos-tiny) are Apache-2.0 per model cards (2026-12-09).

## Dependencies
None added. Optional extras already in the engine: PyTorch (BSD-3), Keras/TensorFlow (Apache-2.0), torchvision (BSD-3), transformers (Apache-2.0), Pillow (HPND), only on agents/GPU image.

## Env vars
`PYCARET_NEURAL_GPU` (1 when the image has CUDA torch).

## Seams
Listeners in `seams.install` (`agentcheck.log_listener`, `visionft.service.log_listener/finish_listener`); routers mounted in `app.py`; `breadth.prepare/prepare_experiment` hooks in dispatch/orchestrator.

## Owner questions
Accept torchvision pretrained weights under an acknowledgement, or offer only scratch/HF? Should the GPU image be published?
