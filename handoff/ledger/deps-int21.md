# New dependencies in INT21 (b + c)

This file is the INT21 dependency ledger, kept out of `docs/revamp/` because that folder is the archive. The owner adds the ADR entries that CLAUDE.md asks for.

`uv.lock` was regenerated in Docker at INT21c with `ghcr.io/astral-sh/uv:python3.13-bookworm-slim uv lock`, and `uv lock --check` then passes: 328 packages resolved. Licenses come from the PyPI metadata of each locked version, read on 2026-12-09.

None of these packages is a required dependency of the API server. Each one sits behind an optional extra or a test group, or ships in an image or package outside the server. The API Docker image (`infra/docker/Dockerfile.api`) installs `--extra prod --extra scale` and does not install the integrations extras.

## Direct dependencies added in INT21c (merged branches)

| Package | Locked | License | Extra / group | Branch |
|---|---|---|---|---|
| duckdb | 2.0.1 | MIT | API `scale` (in the Docker image) | scale |
| dask[distributed] | 2026.11.0 | BSD-3-Clause | API `scale-distributed` | scale |
| ray | 2.61.0 | Apache-2.0 | API `scale-ray` | scale |
| pyspark[connect] | 4.3.0 | Apache-2.0 | API `spark` | scale / integrations |
| google-cloud-storage | 3.18.0 | Apache-2.0 | API `gcs` | integrations |
| azure-storage-blob | 12.31.1 | MIT | API `azure` | integrations |
| azure-identity (+ msal, msal-extensions) | 1.27.1 | MIT | API `azure` | integrations |
| databricks-sql-connector (+ thrift, lz4, pybreaker) | 4.11.0 | Apache-2.0 | API `databricks` | integrations |
| databricks-sdk | 0.174.0 | Apache-2.0 | API `databricks` | integrations |
| deltalake | 1.7.0 | Apache-2.0 | API `delta` | integrations |
| huggingface_hub | 1.16.1 | Apache-2.0 | API `huggingface` | integrations |
| datasets (+ dill, multiprocess, xxhash) | 5.0.1 | Apache-2.0 | API `huggingface` | integrations |
| wandb (+ sentry-sdk MIT) | 0.31.3 | MIT | API `wandb` | integrations |
| comet-ml | 3.59.0 | MIT | API `comet` | integrations |
| moto[s3] (+ responses, werkzeug, xmltodict, py-partiql-parser) | 5.2.7 | Apache-2.0 | API `test` group | integrations |

`confluent-kafka` 2.16.2 (Apache-2.0) now appears in the lock too. It was declared at INT21b for the serving `kafka` extra, but the lock was not regenerated then.

## Transitives worth a look

- **everett 3.1.0: MPL-2.0.** comet-ml pulls it in. MPL-2.0 is not on the allowed list (MIT, BSD, Apache-2.0, ISC, PSF). It sits only in the optional `comet` extra, which is not in the Docker image, and we would use it unmodified. **The owner decides** whether to accept it or drop the `comet` extra. Dropping the extra turns the Comet export and import into a coded "install comet-ml" error (`datasources/factory.py`, `interop/run_export.py`).
- **dulwich 1.2.22: Apache-2.0 OR GPL-2.0-or-later** (dual license, used under Apache-2.0). A wandb or comet transitive.
- **cwevals 0.0.1b3: Apache-2.0.** A comet-ml transitive, and a beta version.
- Every other new transitive is MIT, BSD or Apache-2.0:
  - isodate, oauthlib, requests-toolbelt, deprecated
  - semantic-version, python-box, wurlitzer
  - yarl, multidict, frozenlist, propcache
  - opentelemetry-sdk, -proto, -exporter-otlp-proto-common, -semantic-conventions
- **fsspec moved down from 2026.9.0 to 2026.6.0**, because the upper bound of `datasets` caps it. It is core for pandas and pyarrow file IO. Check the scale and Parquet paths on the campaign.

## INT21b list (unchanged, for completeness)

| Package | Version | License | Where |
|---|---|---|---|
| cmaes | >=0.11 | MIT | engine `tuning` extra (hpo) |
| confluent-kafka | >=2.3 | Apache-2.0 (librdkafka BSD-2) | API `kafka` extra (serving) |
| psutil | >=5.9 | BSD-3-Clause | SDK `system` extra (tracksrv) |
| httpx | >=0.27 | BSD-3-Clause | `airflow-provider-mymlflow`, `prefect-mymlflow` (pipedag) |
| apache-airflow / prefect | >=2.7 / any | Apache-2.0 | extras of those two packages |
| jupyterlab, jupyter-server, ipykernel, papermill, nbclient | image only | BSD-3 / MIT | notebook server image |
| torch, transformers, peft, trl, bitsandbytes, datasets | agent only | Apache-2.0 / MIT | finetune script on GPU agents |
| nvidia/cuda base image | operator-built | NVIDIA DL Container License | dltrain CUDA Dockerfile (not shipped) |

hpo follow-ups, genaiops follow-ups, automlplus and repro add no dependency. automlplus has its own SMOTE-style resampling, and repro uses only the standard library and `importlib.metadata`.

## INT22 (platform, wave 14, sitecontent, enterprise line)

No Python or npm manifest changed in any INT22 branch (`pyproject.toml`, `package.json`, `uv.lock`,
`package-lock.json` untouched), so nothing was regenerated.

| Item | License | Where | Branch |
|---|---|---|---|
| SAML / XML-DSig / XML-Enc / TOTP / WebAuthn / QR | own code (stdlib + existing `cryptography`, `PyJWT`) | API, web | platform |
| Terraform providers hashicorp/aws, google, azurerm, kubernetes, helm, random, tls, cloudinit | MPL-2.0 | operator tooling, downloaded at `terraform init`, not shipped (accepted) | platform |
| Kubernetes REST client | own code over existing `httpx` (BSD-3) | API | k8sexec |
| openssh-server | BSD | notebook-server image, optional build arg | devx |
| code-server | MIT | notebook-server image, optional build arg | devx |
| condaforge/miniforge3:24.9.2-0 | BSD-3 | agent conda base image (pinned) | devx |
| torch / torchvision / keras / transformers / Pillow | BSD-3 / Apache-2.0 / HPND | existing optional extras, GPU image `Dockerfile.gpu-neural` (agents only) | dlauto |
| official `mlflow` client | Apache-2.0 | throwaway conformance test image only (`handoff/testrig/conformance`), never in the lock or product | trackcompat |

featstore2, ragops, govern2, sitecontent, enterprise, ent-*, llmbase, leaderlock: no dependency.
Flag for the owner: torchvision *pretrained weights* terms are not verified (dlauto ships none).
