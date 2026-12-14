# mymlflow REST API

Everything the app does is available over HTTPS, so you can train and serve
models from your own code, CI or another service without opening the app.

- **Base URL:** `https://labs.mymlflow.com/api/v1` (self-hosted: `https://<your-host>/api/v1`)
- **Interactive reference:** `https://labs.mymlflow.com/api/docs` (ReDoc: `/api/redoc`)
- **OpenAPI 3.1 schema:** `https://labs.mymlflow.com/api/v1/openapi.json` (generate clients from it)

## Versioning and stability

All endpoints live under `/api/v1`. Inside `v1` changes are additive only: new
endpoints, new optional request fields and new response fields can appear at
any time, so clients must ignore fields they do not know. Removing or renaming
a field or endpoint, or changing what it means, ships as `/api/v2`; `v1` then
keeps running for at least 6 months after the announcement. Endpoints marked
*deprecated* in the reference keep working until the next major version.

## Authentication

1. Sign in to the app and open **Account > API keys** (`/account/api-keys`).
2. Create a key, pick its scopes and copy the token (`pck_...`). It is shown
   once; the app only keeps a hash.
3. Send it in the `X-API-Key` header on every request.

```bash
export MLFLOW_API_KEY=pck_...
export BASE=https://labs.mymlflow.com/api/v1
curl -s "$BASE/auth/me" -H "X-API-Key: $MLFLOW_API_KEY"
```

The older `X-PyCaret-Key` header is still accepted. A key acts as the user who
created it: it sees exactly the workspaces and projects that user can see,
with the same roles. Revoke a key in the app, or with
`DELETE /auth/api-keys/{id}`; it stops working immediately.

### Scopes

| Scope | Grants |
|---|---|
| `read` | every `GET` endpoint (plus `POST /runs/{id}/wait` and pipeline validation) |
| `write` | everything `read` and `predict` grant, plus every create / update / delete |
| `predict` | deployment inference only: real-time predict, alias predict, batch jobs, the deployment's input schema |
| `admin` | installation-admin endpoints (`/admin/*`); only platform administrators can create it |

A key created without scopes has `read` + `write` + `predict`. For a service
that only scores data, create a `predict` key. Creating API keys, changing the
password, exporting or deleting the account and billing checkout need an
interactive session and always refuse API keys (`403`). Keys of an account
whose email is not verified yet are refused with `403` and
`detail.code = "email_unverified"`.

## Errors

Errors are JSON with a `detail` field: a message string; for request
validation errors (`422`) a list of `{loc, msg, type}` objects. Errors raised
by the API itself also carry two sibling fields, so a client can branch on or
translate them without parsing English:

```json
{"detail": "run not found", "code": "run_not_found", "params": {}}
```

`code` is a stable snake_case identifier; `params` holds the values the message
interpolates (for example `{"combinations": 10002, "limit": 500}` for
`tuning_grid_too_large`). `email_unverified` and `plan_limit` keep their older
structured `detail` object as well.

| Status | Meaning |
|---|---|
| `400` | The request is well-formed but not acceptable (message explains) |
| `401` | Missing, invalid, expired or revoked credential |
| `403` | Valid credential, but the key lacks the scope or your role is too low |
| `404` | Not found, or not visible to you (other tenants' ids are never confirmed) |
| `409` | Conflict with the current state (e.g. deployment not active) |
| `422` | Validation error, or an `Idempotency-Key` reused with a different request |
| `429` | Rate limit exceeded; wait `Retry-After` seconds |

## Rate limits

Requests made with an API key are limited per key (600 per minute by
default; self-hosted operators set `PYCARET_RATE_LIMIT_API_KEY` and
`PYCARET_RATE_LIMIT_API_KEY_WINDOW_SECONDS`). Every API-key response carries:

- `X-RateLimit-Limit`: requests allowed per window
- `X-RateLimit-Remaining`: requests left in the window
- `X-RateLimit-Reset`: seconds until a slot frees up

A `429` also carries `Retry-After` (seconds).

## Idempotency

`POST /experiments/{id}/runs` and `POST /deployments/{ref}/batch` accept an
`Idempotency-Key` header (any unique string up to 255 characters; a UUID is
ideal). A retry with the same key within 24 hours returns the run or batch job
the first call created, with `Idempotent-Replayed: true`, instead of queuing
the work twice. Reusing a key with a different request is a `422` (for batch
jobs the request is the deployment, the file name and contents, and the
options); a retry while the first call is still in progress is a `409` with
`Retry-After`. If the first call died mid-way, its claim expires within two
minutes and the retry goes through. If the key store is unreachable the call
fails with `503` rather than risking a duplicate; retry it.

## Pagination

Most list endpoints return the whole collection as a JSON array. Endpoints
that can grow without bound (audit logs, drift alerts, prediction logs,
retrain decisions, comments) take `limit` and `offset`; those returning an
object report `total` next to `items`.

## Quickstart: from CSV to predictions

Uses `curl` and `jq`. Every id below comes from the previous response.

**1. Find your workspace and create a project**

```bash
WS=$(curl -s "$BASE/workspaces" -H "X-API-Key: $MLFLOW_API_KEY" | jq -r '.[0].id')
curl -s "$BASE/workspaces/$WS/projects" -H "X-API-Key: $MLFLOW_API_KEY"

PROJECT=$(curl -s -X POST "$BASE/workspaces/$WS/projects" \
  -H "X-API-Key: $MLFLOW_API_KEY" -H "Content-Type: application/json" \
  -d '{"name": "Churn"}' | jq -r .id)
```

**2. Upload a dataset**

```bash
DATA=$(curl -s -X POST "$BASE/workspaces/$WS/data-sources/upload" \
  -H "X-API-Key: $MLFLOW_API_KEY" \
  -F file=@churn.csv -F name="Churn 2026" | jq -r .id)
```

Excel and Parquet go to `/data-sources/upload-excel` and
`/data-sources/upload-parquet`.

**3. Create an experiment and train**

```bash
EXP=$(curl -s -X POST "$BASE/projects/$PROJECT/experiments" \
  -H "X-API-Key: $MLFLOW_API_KEY" -H "Content-Type: application/json" \
  -d "{\"name\": \"churn-v1\", \"task\": \"classification\", \"target\": \"churned\", \"data_source_id\": \"$DATA\"}" \
  | jq -r .id)

RUN=$(curl -s -X POST "$BASE/experiments/$EXP/runs" \
  -H "X-API-Key: $MLFLOW_API_KEY" -H "Content-Type: application/json" \
  -H "Idempotency-Key: $(uuidgen)" \
  -d "{\"plan\": \"compare\", \"data_source_id\": \"$DATA\", \"target\": \"churned\"}" \
  | jq -r .id)
```

`plan` is `compare` (train and rank many algorithms), `create` (one
algorithm, set `model_id`; list them with `GET /describe/models`) or `setup`
(prepare the data only). The run is queued (`202`).

**4. Wait for it and read the leaderboard**

```bash
# Blocks up to timeout_s; repeat until status is succeeded / failed / cancelled.
curl -s -X POST "$BASE/runs/$RUN/wait?timeout_s=60" -H "X-API-Key: $MLFLOW_API_KEY" | jq .status

curl -s "$BASE/runs/$RUN/trials" -H "X-API-Key: $MLFLOW_API_KEY" \
  | jq '.items[] | {rank, model_id, metrics}'
BEST=$(curl -s "$BASE/runs/$RUN/trials" -H "X-API-Key: $MLFLOW_API_KEY" \
  | jq -r '[.items[] | select(.is_best)][0].id')
```

**5. Deploy the best model**

```bash
PIPELINE=$(curl -s -X POST "$BASE/runs/$RUN/trials/$BEST/promote" \
  -H "X-API-Key: $MLFLOW_API_KEY" -H "Content-Type: application/json" \
  -d '{"name": "churn"}' | jq -r .id)

curl -s -X POST "$BASE/pipelines/$PIPELINE/deployments" \
  -H "X-API-Key: $MLFLOW_API_KEY" -H "Content-Type: application/json" \
  -d '{"endpoint_slug": "churn-prod", "auth_mode": "workspace"}'
```

**6. Predict**

```bash
curl -s -X POST "$BASE/deployments/churn-prod/predict" \
  -H "X-API-Key: $MLFLOW_API_KEY" -H "Content-Type: application/json" \
  -d '{"rows": [{"tenure": 12, "plan": "pro", "monthly_spend": 49.0}]}'
# {"deployment_id": "...", "endpoint_slug": "churn-prod",
#  "predictions": [{"index": 0, "prediction": 1, "probabilities": {"0": 0.17, "1": 0.83}}],
#  "latency_ms": 14.2, "request_id": "..."}
```

Whole files: `POST /deployments/churn-prod/batch` with `-F file=@new.csv`,
then poll `GET /batch-jobs/{id}` and fetch `GET /batch-jobs/{id}/download`.
A `predict`-scoped key is enough for steps 6 and the batch flow.

## Why did it change? (key drivers) and saved summaries

Compare two periods, or two groups, of a table and rank the parts of the data that moved a
number. It is plain arithmetic on the stored rows (no model, no LLM, CPU only), so the same
request always gives the same answer. The result shows where the change happened, not proof of
why it happened.

```bash
curl -s -X POST "$BASE/data-sources/$DS/drivers/analyze" \
  -H "X-API-Key: $MLFLOW_API_KEY" -H "Content-Type: application/json" \
  -d '{"config": {
        "metric": {"column": "amount", "agg": "sum", "label": "Sales"},
        "date_column": "date",
        "compare": {"mode": "last_period", "unit": "month"},
        "dimensions": ["region", "channel"], "max_depth": 2, "min_support": 0.01, "top": 10}}'
```

- `metric.agg` is `sum` (of a numeric column), `count` (rows) or `ratio`: `column` divided by
  `denominator` (both summed per period; margin %, conversion), or the average of `column` per row
  (average ticket) when there is no `denominator`. A ratio is never summed: each segment gets a
  `rate_effect` (its own value changed) and a `mix_effect` (its weight in the total changed), and
  the two add up to its `change`.
- `compare.basis` (with `last_period` or `trailing`): `previous` (the period before),
  `year_ago` (the same period one year earlier) or `auto` (default for `last_period`: year ago
  when the data holds 13 or more months and reaches back that far, else previous). The answer
  says which one was used in `basis.kind`; when a previous-period comparison repeats what happened
  a year earlier, `seasonality.repeats` is true and the warning `seasonal_repeat` is raised.
- `pvm: {"quantity": "units", "product": "sku"}` (with a `sum` metric of revenue) adds a
  price-volume-mix bridge to the answer: `price`, `volume`, `mix`, `new`, `lost` and a
  `residual` (revenue of products with no quantity) that add up to the change.
- `compare.mode` is `last_period` (`unit`: `week`, `month` or `quarter`: the last complete
  period against the previous one or the same one a year ago, see `basis`), `trailing` (`days`) or `custom` (a `baseline` and a `current`
  side, each with `date_from` / `date_to` and/or `equals: {"store": "A"}`; use `equals` to
  compare two groups).
- A part is a combination of up to `max_depth` (1 to 3) columns, shown only when it holds at
  least `min_support` of the rows of both sides. A deeper part that repeats its parent is dropped.
- The answer has `totals`, `segments` (baseline, current, change, `share_of_change`),
  a `waterfall` and a `narrative`: a few sentences, each with `refs` naming the table row
  (`totals` or `segment:<index>`) its numbers come from. `GET /data-sources/{id}/drivers/schema`
  lists the columns each role can use.

`POST /llm/data-sources/{id}/drivers/narrate` runs the same analysis and lets the workspace's own
LLM key write the text (editors only; it is advisory). The model sees only the computed numbers;
any answer containing a number that is not in the analysis is discarded and the template text is
returned with `llm_fallback` set to `numbers_unverified` (other values: `no_llm`, `llm_failed`).
Without an LLM the template text is always available.

Saved summaries refresh by themselves: `POST /workspaces/{id}/driver-digests` with `name`,
`data_source_id`, the same `config`, a `timetable` (`daily`, `weekly` or `monthly`, with `hour`
and `weekday` / `day`), `timezone`, `language` (`en` or `es`), `use_llm` and
`delivery: {"email": {"enabled": true, "user_ids": [...]}}`. Mail goes only to workspace members
with a verified address (see `GET /workspaces/{id}/prediction-recipients`), one message per
person. `GET /driver-digests/{id}` returns the latest result, `POST /driver-digests/{id}/run-now`
refreshes it, `PATCH` changes or pauses it and `DELETE` removes it. A summary that fails five times
in a row is paused and its owner is mailed once; it also pauses when its owner can no longer edit
the workspace (turn it back on to take it over).

Limits: sources over 1,000,000 rows are refused, the analysis stops after 20 seconds with what it
found (`warnings: ["time_limit"]`), 10 saved summaries per workspace, 30 analyses per minute and 10
"run now" per 10 minutes per user. Demo accounts can analyse but cannot save summaries or use the LLM.
