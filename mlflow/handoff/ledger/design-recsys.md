# Design: product recommender (RECSYS, 2026-12-07)

Branch `feat/studio-v2-recsys` (worktree `sv2-recsys`) from main `2b5700de`. Market Ola 3 / row 3.

## What the user sees
Page "Recommender" in the workspace (nav next to Deployments). Pick an uploaded table of orders / interactions, say which column is the **customer**, which is the **product**, optionally a **quantity or rating** and a **date** (guessed from the column names), press "Build recommender". In seconds: a result card with precision@k and recall@k of the model against the "most popular" baseline, coverage of the catalogue, and a plain verdict ("better than recommending the best sellers" / "no better than best sellers: your data may have too little repeat behaviour"). A "Try it" box: type a customer -> suggestions; type a product -> "customers who bought this also bought". An endpoint card with curl / JS snippets. en + es, HelpTips on "precision@k", "recall@k", "coverage", "cold start", "implicit feedback".

## Model (no new dependency)
numpy + scipy only (already in the image). Implicit-feedback matrix `users x items` (value = count or sum of the quantity column, `log1p` damped, or 1 when no value column).
- `als`: weighted implicit ALS (Hu, Koren, Volinsky 2008), confidence `1 + alpha*r`, factors 24 (8..64), 8 iterations, lambda 0.1*..., per-row normal equations with the `YtY` trick, written in numpy. Wall-clock budget checked per half-iteration.
- `svd`: truncated SVD (`scipy.sparse.linalg.svds`) of the IDF-damped matrix.
- `auto` (default): train both, pick the one with the best precision@k on the validation split, ties to ALS.
Item-to-item ("also bought") = cosine of item factors. Popularity = number of distinct customers per product.

## Offline evaluation
Split per customer: with a date column the **last 20 %** of each customer's interactions (at least 1, customers with >= 3 interactions) are held out; without one, a seeded random 20 %. Rank unseen items; metrics over up to 2,000 sampled test customers: precision@k, recall@k (k = 10 by default, 1..50), hit rate, catalogue coverage. The same metrics for the popularity baseline on the same customers. `beats_popularity` = model precision@k > baseline. After evaluation the final model is retrained on ALL data (stated in the UI).

## Endpoint
`POST /recommenders/{id}/recommend {"user": "C123", "k": 10, "exclude_seen": true}` -> `{"user","known":bool,"source":"model"|"popular","items":[{"item","score"}]}`. Unknown customer or a customer with no interactions -> **cold start fallback**: most popular items (`source: "popular"`, `known: false`). `POST /recommenders/{id}/similar {"item","k"}` (404 `recsys_item_unknown`). Role: workspace member; API key scopes `read` or `predict` (override in `auth/scopes.py`). Rate limited per user (600/min, demo 120). Loaded model is kept in a small LRU (8). Target: < 200 ms (pure dot product of one user vector with <= 20k item vectors, typically < 5 ms).

## API and data model
`recommenders` table (migration on top of head `c5f1a8d3e7b9`): id, workspace_id (cascade), data_source_id (set null), name (unique per workspace), user_column, item_column, value_column, time_column, method, k, params JSON, metrics JSON (offline eval + notes + sampling), counts, `model_b64` Text deferred (base64 of an npz, `allow_pickle=False`, <= 16 MB raw; text so the JSON backup round-trips it), created_by, timestamps.
Routes (tag `recommenders`): `GET /workspaces/{ws}/recommenders`, `POST /workspaces/{ws}/recommenders` (train, synchronous in the threadpool, editor+), `GET /recommenders/{id}`, `DELETE /recommenders/{id}` (editor+), `POST /recommenders/{id}/recommend`, `POST /recommenders/{id}/similar`, `GET /data-sources/{id}/recommender-columns` is not needed: the UI uses the existing profile columns.
Errors (en+es): `recsys_columns_invalid` 422, `recsys_same_column` 422, `recsys_source_unreadable` 422, `recsys_too_few_interactions` 422, `recsys_time_budget` 408, `recsys_not_found` 404, `recsys_item_unknown` 404, `recsys_name_taken` 409, `recsys_limit` 409.

## Limits (settings `recsys_*`)
Interactions 300,000 (demo 50,000), customers 30,000, products 20,000, factors <= 64, training wall clock 60 s (measured 27 s ALS x8 sweeps at the cap on a laptop; above 100k pairs: 5 sweeps and `auto` tries ALS only), <= 10 recommenders per workspace (demo 2), create 6/min (demo 2), min 50 interactions, >= 5 customers and >= 5 products. Over the caps: sampling that is told to the user (`notes`): keep the most frequent products, then a seeded random subset of the most active customers; counts before/after are in `metrics.sampling`.

## Not in this round
Public form "type your customer" (needs a public-link design, can ride the existing form machinery later), ONNX export, actions to Klaviyo / email, scheduled retraining on data refresh, side features (content-based), MCP tool.

## Open questions
Is a synchronous train (<= 60 s) acceptable on the VPS lane, or should it queue as a worker job? Chosen sync for simplicity and the small caps; revisit if the worker has idle capacity.
