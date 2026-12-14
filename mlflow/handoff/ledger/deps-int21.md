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

## w1-connectors (2026-12-13)

`uv.lock` regenerated in Docker (`uv lock`, exit 0). Licenses read from the installed package metadata in the test image on 2026-12-13. Every new package is an optional extra of `pycaret-server`; none is imported at start-up (each client is imported inside the driver method that needs it). Elasticsearch, OpenSearch, the REST connector and Google Sheets use `httpx` (core); SQLite uses the standard library; ODS and XML are read with `zipfile` + `ElementTree`; ORC uses `pyarrow` (core).

| Package | Locked | License | Extra | Source it serves |
|---|---|---|---|---|
| pymongo | 4.20.3 | Apache-2.0 | `mongodb` | MongoDB |
| cassandra-driver | 3.30.1 | Apache-2.0 | `cassandra` | Cassandra |
| clickhouse-connect | 1.14.0 | Apache-2.0 | `clickhouse` | ClickHouse |
| trino | 0.341.0 | Apache-2.0 | `trino` | Trino |
| presto-python-client | 0.8.4 | Apache-2.0 | `presto` | Presto |
| pyathena | 3.40.0 | MIT | `athena` | Athena |
| azure-cosmos | 4.17.1 | MIT | `cosmos` | Cosmos DB |
| cloud-sql-python-connector | 1.24.2 | Apache-2.0 | `cloudsql` | Cloud SQL connector mode |
| pg8000 (+ scramp MIT-0) | 1.31.8 | BSD-3-Clause | `cloudsql` | Cloud SQL PostgreSQL |
| python-tds | 1.17.1 | MIT | `cloudsql` | Cloud SQL SQL Server |
| google-cloud-spanner (+ sqlparse BSD) | 3.72.3 | Apache-2.0 | `spanner` | Spanner |
| google-cloud-firestore | 2.34.3 | Apache-2.0 | `firestore` | Firestore |
| google-cloud-bigtable | 2.52.0 | Apache-2.0 | `bigtable` | Bigtable |
| fastavro | 1.14.0 | MIT | `avro` | Avro files |
| xlrd | 2.0.2 | BSD-3-Clause | `excel-legacy` | legacy .xls |
| google-auth | 2.56.0 | Apache-2.0 | `sheets` | Google Sheets |
| duckdb | 2.0.1 | MIT | `duckdb` (already in `scale`) | DuckDB files |
| pymysql, pyodbc, boto3, redis | existing | MIT / MIT / Apache-2.0 / MIT | `mariadb`, `odbc`, `aws`, `redis` | MariaDB, ODBC, DynamoDB + IAM, Redis |

Bundles: `connectors-all` pulls every connector extra. The existing `connectors` bundle is unchanged.

Not shipped because of license (documented as gaps in the product and the docs):
- **SFTP**: paramiko is LGPL-2.1, asyncssh EPL-2.0 / GPL, ssh2-python LGPL. Use a bucket, an HTTPS link or an upload.
- **IBM Db2 (native)**: `ibm_db` is Apache-2.0 but installs IBM's proprietary CLI driver. Reach Db2 through the generic ODBC connector with the driver the operator installed.

Pre-existing, flagged again for the owner: `psycopg` (PostgreSQL, Redshift, RDS/Azure/Cloud SQL PostgreSQL in IP mode) is LGPL-3.0. It is not new, and the new connectors reuse it.

## INT22c (connectors, deploytargets, wave 2, wave 3)

`uv.lock` regenerated in Docker (`uv lock` in the mymlflow-pytest image, commit `9db22010d`): deploytargets' extras had never been locked on their branch, science's were. `apps/web/package-lock.json` comes from w3-collab-notebooks (generated in Docker on that branch). Every Python package below is an optional extra of `pycaret-server`, imported lazily.

| Package | Locked | License | Extra / where | Branch |
|---|---|---|---|---|
| connector drivers (pymongo, cassandra-driver, clickhouse-connect, trino, ...) | see "w1-connectors" above | Apache-2.0 / MIT / BSD | `mongodb`, `cassandra`, ... | w1-connectors |
| kubernetes (+ durationpy MIT, websocket-client Apache-2.0, requests-oauthlib ISC) | 36.0.3 | Apache-2.0 | `deploy-k8s` | deploytargets |
| boto3 | existing | Apache-2.0 | `deploy-aws` | deploytargets |
| azure-ai-ml (+ azure-mgmt-core, azure-common, msrest, marshmallow, pydash, strictyaml, azure-monitor-opentelemetry and OpenTelemetry instrumentation) | 1.35.2 | MIT (transitives MIT / Apache-2.0 / BSD) | `deploy-azure` | deploytargets |
| azure-mgmt-monitor | 7.0.0 | MIT | `deploy-azure` | deploytargets |
| google-cloud-aiplatform (+ google-genai Apache-2.0, google-cloud-resource-manager) | 2.12.0 | Apache-2.0 | `deploy-gcp` | deploytargets |
| google-cloud-run | 0.16.3 | Apache-2.0 | `deploy-gcp` | deploytargets |
| rdkit | 2026.9.3 | BSD-3-Clause | `science` | w3-science-tools |
| pint (+ flexcache, flexparser BSD) | 0.25.3 | BSD-3-Clause | `science` | w3-science-tools |
| scipy / statsmodels / sympy | existing / 0.14.6 / 1.14.0 | BSD | `science` | w3-science-tools |
| yjs | 13.6.33 | MIT | web (notebook co-editing) | w3-collab-notebooks |
| lib0 | 0.2.121 | MIT | web, via yjs | w3-collab-notebooks |
| isomorphic.js | 0.2.5 | MIT | web, via lib0 | w3-collab-notebooks |

Resolution side effect: tenacity 9.2.1 -> 9.1.4 (Apache-2.0).
Google Sheets: one kind. The bi-depth driver (`datasources/gsheets_driver.py`, `httpx` only) is canonical; the `sheets` extra (google-auth) stays declared but nothing requires it now.
catalog, api-ui-rest, bi-depth, onboarding-personas, ui-review, pwa-mobile, rag-connectors: no new dependency.
