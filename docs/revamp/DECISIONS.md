# PyCaret 4.0 — Decision Log

ADR-style. Newest at top. Each entry: **date | decision | alternatives considered | why**.

---

## 2026-12-09 · Hyperparameter studies: optuna as the search backend, `cmaes` for CMA-ES

- **Decision:** `pycaret.core.hpo` runs studies (random, grid, TPE, CMA-ES; median / percentile / ASHA / Hyperband / threshold pruning; constraints; Pareto front) with its own orchestration. optuna (MIT, already in the `tuning` extra) is only the TPE sampler and the importance evaluator; each `ask` rebuilds an in-memory optuna study from the rows the database keeps, so nothing optuna-specific is persisted. The `tuning` extra adds `cmaes>=0.11` (MIT, pure numpy) for the CMA-ES sampler, driven directly (optuna's CMA-ES keeps its state in trial attributes, which a stateless replay would lose). Pruners are our own small pure-python code (no optuna coupling).
- **Alternatives considered:** optuna storage in our database (rejected: ties our schema to optuna's), Ray Tune / HyperOpt / Ax (rejected: heavy, or a second backend), `optuna-integration` pruners (rejected: need live optuna trials).
- **Why:** studies must survive restarts, run on several workers and expose the same ask / report / tell protocol over REST to scripts, compute agents and custom jobs.

---

## 2026-12-07 · pypdf for knowledge-base PDF text extraction

- **Decision:** `pypdf>=5` (locked at 7.3.0) extracts text from PDFs uploaded to "Ask your documents". It is imported only in `services/api/.../rag/parse_child.py`, which runs in a bounded child process with size and page caps, so a malformed or hostile PDF can only stall or kill that child, not the API process.
- **Licence and footprint:** pypdf is pure Python and BSD-licensed, so it adds no compiled code to the image and no copyleft obligation.
- **Alternatives considered:**
  - `pdfminer.six` (considered; not chosen).
  - `pymupdf` (rejected: AGPL, a copyleft obligation we do not want for a hosted service).
- **Why:** a permissive-licensed pure-Python parser. Untrusted PDF input is contained by the bounded parse child (size and page caps), not by the choice of library.

---

## 2026-11-29 · Vision phase 1: image classification on CPU with a pinned ONNX embedding model (DINOv2 ViT-S/14, Apache-2.0)

- **Decision:** developers upload a ZIP of photos (one folder per class, or a CSV + ZIP) and get a classifier on the existing flow. The server has no GPU, so phase 1 is **frozen pretrained embeddings + classic models**: an image source (`DataSource.kind="images"`) is embedded by a worker job with **ONNX Runtime on CPU** (no torch at runtime) into a feature table (`label`, `image_sha256`, `emb_0..emb_383`), registered as a normal `csv_upload` source; ranking, charts, report, deploy and MCP are unchanged. Prediction embeds the uploaded photo in the API process (bounded thread pool) and calls the same pipeline. Design: `docs/superpowers/specs/2026-11-29-vision-design.md`.
- **Model (chosen by licence first):** DINOv2 ViT-S/14, `facebook/dinov2-small`, **Apache-2.0** for code and weights (model card `license: apache-2.0`; Meta re-licensed DINOv2 from CC-BY-NC to Apache-2.0 in 2023). Shipped as the ONNX published at `Xenova/dinov2-small` commit `c2bb04a51fab207c420665f1946016107bffc701` (`onnx/model.onnx`, 88,459,888 bytes), **sha256 `83141175ec78b4ff9a2bb58a4c7c264ba0054d1c2e122e5a8114b79a8d4179ea`**. `infra/docker/Dockerfile.api` stage `models` downloads it with `ADD --checksum` (the build fails on any other bytes) to `/opt/models/dinov2-small.onnx`; `infra/models/manifest.json` records source, licence and hash; the server re-hashes the file at first load and refuses a mismatch. Output is the CLS token of `last_hidden_state` (384 floats), L2 normalised.
- **Alternatives considered and rejected:**
  - **OpenCLIP ViT-B/32 LAION-2B** (weights MIT): its model card says "Any deployed use case of the model - whether commercial or not - is currently out of scope" and the data is the uncurated LAION-5B English subset. Serving it in a paid product is exactly a deployed use. Also 350 MB fp32 and 2-3x slower on CPU.
  - **torchvision / timm ImageNet models** (MobileNet, EfficientNet, ResNet): code is BSD/Apache but the weights are trained on ImageNet-1k, whose terms are non-commercial research, and torchvision grants no weights licence.
  - **MobileCLIP** (Apple sample-code licence, not OSI), **Ultralytics/YOLO** (AGPL; excluded by the brief).
  - **Export in a Docker stage with torch** (rejected: pulls torch into a build stage and an unpinned conversion; a published ONNX with a pinned hash is simpler to audit).
- **Residual risk (owner decision):** the model card names no training set. The DINOv2 paper describes LVD-142M, curated from a web crawl by retrieval against public datasets (some with research-only terms). Meta licenses the weights under Apache-2.0; whether upstream data terms bind a downstream user is a legal question the licence file does not answer. The ONNX is a third-party conversion (a Hugging Face staff mirror); its hash is pinned, and the conversion can be re-done from the upstream weights if provenance must be tighter.
- **Dependencies:** none added. `onnxruntime` and `onnx` already come with the `export` extra the API image installs, and Pillow with matplotlib; both are imported lazily and the feature answers a coded 503 (`image_model_unavailable`) when the model file is absent, so a self-hosted install without it still works.
- **Safety:** ZIPs are never extracted with `extract`; every entry is read through a size-capped reader and rewritten under a name we mint; traversal, absolute paths, links, encryption, ratio bombs, entry-count bombs and pixel bombs are refused; format is decided by magic bytes; every image is decoded once and re-encoded (metadata stripped, orientation applied, long side capped at 1024 px); thumbnails are served only through an authorised route that checks the manifest. Limits are env-configurable and plan-aware (`PlanLimits.max_images`, `max_image_zip_bytes`, `max_embed_seconds`).
- **Cost:** +88 MB in the API image; embedding is CPU-bound (measured speed in the vision report); the feature table is ~384 float columns per image, so the free plan's image cap (5,000) keeps it inside the dataset size cap.
- **Not in phase 1:** fine-tuning, detection, GPU, ONNX export of the whole image pipeline (the export button says so), per-image label editing.

---

## 2026-11-23 · Browser notebooks: JupyterLite + Pyodide on a separate origin

- **Decision:** notebooks run in the visitor's browser. A static image (`Dockerfile.notebooks`: `jupyterlite-core` + `jupyterlite-pyodide-kernel`, Pyodide self-hosted and pruned to numpy/pandas/scikit-learn/matplotlib) is served on its own origin. The app embeds it in a sandboxed iframe; the only channel is a postMessage bridge that checks `event.source` and `event.origin` both ways. The app, not the notebook, fetches and saves the .ipynb and fetches datasets with the user's session.
- **Why a separate origin:** a shared notebook is untrusted code; on the app's origin it could read the session. On its own origin with no cookies it can only reach what the bridge hands it. CSP: `frame-ancestors` the app origin only, `connect-src 'self'`.
- **Alternatives considered:** a server-side Jupyter container per user (rejected: code execution on our hosts, cost, abuse surface); JupyterLite on the app origin (rejected: session theft); Pyodide from a CDN (rejected: widens `connect-src`, availability and supply-chain exposure).
- **Cost:** two build-time Python dependencies (pinned in the Dockerfile) and a heavy first load (Pyodide download, then browser cache). `%pip install` of packages outside the image does not work by design.
- **What the isolation gives, and what it does not:** the notebook origin holds no session and `connect-src 'self'` stops the page calling the API, so the account and the API are not reachable from a notebook. It is not an egress block: code in a notebook can still send out anything it can read (a script can navigate the frame, use WebRTC or DNS prefetch; headers cannot close those), and a cell output run in the live session is trusted by JupyterLab. Anything added to a notebook with "Add data" is therefore readable by that notebook's code and can leave the browser. Measures: the sandbox has no `allow-popups` and no `allow-modals`; the privacy note and help text say this plainly (en and es); "Add data" asks for an inline confirmation when the notebook was created or last edited by somebody else in the workspace (the API returns `created_by` and `last_modified_by`; migration `a7d3c9e1b5f2`). Only add data to notebooks you wrote or trust.
- **Limits:** a save is capped at 7 MiB of UTF-8 (`PYCARET_NOTEBOOK_MAX_BYTES`, refused above that) so the request, with its JSON envelope, always fits the 8m body limit of the web proxy; a larger notebook gets 413 `notebook_too_large` (a proxy 413 without a code is shown as the same message). The notebook site is capped at 220 MB at build time (`NOTEBOOK_MAX_SITE_MB`). Not done: base images and Python build inputs are pinned by version, not by digest or hash.

---

## 2026-11-21 · MDX docs on mlflow.es and a separate static learning site with build-time KaTeX

- **Decision:** product docs live in `apps/site` under `/docs` (MDX in `content/docs/<locale>/`, compiled at build time with `next-mdx-remote-client`, `remark-gfm`, `rehype-slug`, Shiki); ML theory lessons are a new static Next.js app `apps/learn` for `learning.mlflow.es`, with the same MDX kit plus `katex` (rendered to HTML at build time through `<M tex>` / `<MathBlock tex>`, so no math JavaScript ships). Both are static exports served by nginx.
- **Locales:** English is the source; Spanish is one MDX file per locale with the same slug and frontmatter keys (`/es/...` routes). Missing translations render the English page with a notice and `noindex`. Spanish files carry `sourceHash` so `scripts/i18n.mjs` can list missing and stale pages. Slugs stay English in both locales.
- **Shared code:** the MDX kit (`components/mdx`) and the long-form CSS are identical copies in both apps, checked by `apps/learn/scripts/check-shared.mjs`. Each Docker build only sees its own app, and the repo has no npm workspace.
- **Alternatives considered:**
  - Docs inside `apps/web` (rejected: needs login, not crawlable, couples doc releases to app releases).
  - A hosted docs product or a docs framework (Nextra, Docusaurus, Mintlify) (rejected: another dependency tree or vendor for features the 12-file kit covers; the landing already is Next.js).
  - Lessons as a section of `apps/site` (rejected by the owner: own subdomain; also keeps math CSS and fonts off the landing).
  - MathJax, or `remark-math` + `rehype-katex` (rejected: MathJax is heavier; the remark/rehype pair adds two packages and `$...$` syntax that collides with prices and shell snippets in prose). Client-side KaTeX (rejected: layout shift and extra JS).
  - Algolia / Pagefind search (rejected for now: a 65-page static JSON index is a few hundred KB uncompressed and needs no service or post-build step).
- **Cost:** `apps/site` adds 6 direct dependencies (all build-time; client JS limited to search, tabs, TOC and copy buttons). `apps/learn` adds `katex` (MIT, no runtime dependencies besides `commander` for its CLI) and its CSS/fonts (~300 KB of woff2, loaded only on the learning site).

---

## 2026-11-21 · Public Python SDK `mlflow-es` (httpx) and MCP server `mlflow-es-mcp` (official `mcp` SDK)

- **Decision:** two new workspace members. `packages/sdk-python` is renamed from the stale `pycaret-client` (requests-based) to the distribution **`mlflow-es`**, import name **`mlflow_es`**. Its only runtime dependency is `httpx>=0.27` (already locked at 0.28.1 for `pycaret-server` and `pycaret-monitor`); `respx` and `pytest` are its `test` extra. `packages/mcp-server` is the new distribution **`mlflow-es-mcp`** (import `mlflow_es_mcp`, console script `mlflow-es-mcp`), depending on `mlflow-es` and **`mcp>=2.3`** (locked at 2.3.0). The lock adds `mcp`, `mcp-types`, `httpx2`, `httpcore2`, `sse-starlette`, `opentelemetry-api`, `truststore`, `pywin32` (Windows only) and `httpx2-jsfetch` (emscripten only), and moves `idna` 3.13 -> 3.20 (`httpx2` requires `idna>=3.18`). Neither package is a dependency of `pycaret-server`; the API image is unchanged unless an operator installs `mlflow-es-mcp` to use the optional `/mcp` mount (`PYCARET_MCP_ENABLED`, default off). (Owner goal: expose our own APIs and MCP for customers who want the code without the app.)
- **Why these names:** `mlflow` on PyPI is the open-source MLflow project, which customers may already have installed; shipping an importable `mlflow` would shadow it. `mlflow-es` / `mlflow_es` matches the product domain and installs side by side.
- **Why httpx:** one client with sync API, timeouts, an injectable transport (respx in unit tests, a Starlette `TestClient` for in-process end-to-end tests against the real FastAPI app), and the same library the server and `pycaret-monitor` already use. `requests` would need a second mocking library and cannot talk to an ASGI app in process.
- **Why the official `mcp` SDK (2.x, `MCPServer`, formerly `FastMCP`):** it generates JSON schemas from type hints, carries tool annotations (`readOnlyHint` etc.), runs sync tools in worker threads, and provides both stdio and a stateless Streamable HTTP ASGI app. The MCP server is built on the SDK, so every tool call is an ordinary REST call with the caller's credential and the API's authorization (roles, key scopes, quotas) applies unchanged.
- **Alternatives considered:**
  - **Generate the SDK from `/openapi.json`** (`openapi-python-client`; rejected for now: most routes return untyped `dict`s, so generated models would be empty; revisit once the versioned public API publishes response models).
  - **Keep `pycaret-client` / `requests`** (rejected: pre-v2 surface, no retries, no typed models, a second HTTP stack).
  - **Third-party `fastmcp` 2.x package** (rejected: the official SDK covers what we need with fewer dependencies and is the reference implementation clients test against).
  - **`mcp` 1.x** (rejected: 2.x is the current major; new code should not start on the previous one).
- **`confirm=true` is a usability guard, not a security boundary.** Training, registering and deploying return a preview unless called with `confirm=true`, so the human sees the consequence before approving. It is an ordinary argument a model or client can send on the first call. Authorization stays where it is for every REST caller: API key scopes (`read` keys cannot write), workspace roles (only admins create `public` endpoints) and plan quotas. No delete tools are exposed.
- **Embedded `/mcp` dispatches in process, not over loopback.** Over loopback every MCP user would reach the API as `127.0.0.1`, merging all callers in per-IP rate limits and erasing them from the audit log. The embedded server instead hands each REST request to the API's ASGI app with the outer request's socket peer as `scope["client"]` and the edge proxy's `X-Forwarded-For` / `X-Real-IP` / `Forwarded` copied over, so the API's existing client-IP logic (`PYCARET_TRUST_FORWARDED_FOR`) applies unchanged and no new header has to be trusted. Rejected: a private "real client IP" header (another trust path to get wrong) and loopback HTTP with exemptions (loses per-caller limits). The standalone container remains the option when MCP should scale or be limited separately; there the API sees the container's address and limits belong at the proxy.
- **URL fetches are pinned to the vetted IP.** Each hop is resolved once, every answer must be public, and the connection goes to that IP with the original name in `Host` and TLS SNI, so DNS rebinding cannot substitute an internal address between check and connect; `trust_env=False` keeps proxies from resolving the name themselves.
- **Cost:** `mlflow-es` adds nothing beyond httpx. `mlflow-es-mcp` pulls `mcp` and its transitive set above (pydantic, starlette, uvicorn, anyio and httpx were already present). `pycaret_client` is kept only as a deprecated import shim inside `mlflow-es`.

---

## 2026-11-13 · Optional `boosting` extra: XGBoost, LightGBM, CatBoost

- **Decision:** `packages/engine/pyproject.toml` adds the `boosting` extra (`xgboost>=2.0`, `lightgbm>=4.0`, `catboost>=1.2`) and includes it in `full`. It is part of the `--all-extras` syncs in CI and in the dev environment. Platform markers limit it to platforms with wheels (Linux x86_64/aarch64, Windows x64, macOS; XGBoost also Windows ARM64), so `uv sync --all-extras` cannot fail on a platform without wheels. XGBoost is installed CPU-only, like torch in `deep-torch`: the extra requires `xgboost-cpu` (same `xgboost` module, no `nvidia-nccl-cu*`) on Linux and Windows, and plain `xgboost` only on macOS, where `xgboost-cpu` has no wheel. The lock adds `xgboost-cpu`, `xgboost`, `lightgbm`, `catboost` and `graphviz` and moves nothing else. (Owner decision.)
- **Why:** no install option included these libraries, so the engine's boosting containers never activated. `test_list_models_classification_is_populated` and `test_api_introspection_surface` failed, and the models were missing from the Studio catalogue.
- **Alternatives considered:**
  - Core dependencies (rejected: large wheels, and the engine keeps heavy libraries optional).
  - Leave the extra out of `--all-extras` in CI (rejected: the tests above need it).
- **Cost:** CPU-only XGBoost avoids the `nvidia-nccl-cu*` download (hundreds of MB) that the `xgboost` wheel pulls on Linux; GPU users install `xgboost` themselves. Without the extra the models stay absent from the catalogue and nothing in `import pycaret` changes.

---

## 2026-11-13 (recorded; decided 2026-11-11, commit `7686eaf8`) · Self-hosted Geist fonts on the public site (`apps/site`)

- **Decision:** `apps/site` adds `@fontsource-variable/geist` and `@fontsource-variable/geist-mono` (`^5.3.0`, locked at 5.3.0). Both are OFL-licensed font files distributed through npm, imported in `app/layout.tsx`. The Google Fonts links for Inter and JetBrains Mono are removed, and Tailwind's `fontFamily` becomes Geist Variable / Geist Mono Variable. `apps/web` already uses the same packages (ADR 2026-11-11 · Self-hosted Geist fonts and lucide-react icons), so the site and the app share one font source. (Studio v2, Task 10.)
- **Alternatives considered:**
  - None were recorded for the site beyond the setup this replaces: Inter and JetBrains Mono loaded from Google Fonts at runtime.
- **Why (from the Task 10 report):**
  - Studio v2 uses Geist / Geist Mono across the product.
  - Self-hosting means no third-party font requests. That helps privacy, suits the static export, and works offline.
  - The cost is a few hundred KB of woff2 in the export, plus two small dependencies with no transitive dependencies (`apps/site/package-lock.json` grew by these two packages only).

## 2026-11-13 (recorded; decided 2026-11-11, commit `0faf56ad`) · `httpx` becomes a `pycaret-server` runtime dependency; `respx` joins the `test` extra

- **Decision:** `services/api/pyproject.toml` adds `httpx>=0.27` (locked at 0.28.1) to the core `dependencies`. Before this it was listed only in the `test` extra, as the FastAPI test client. The HTTP data-source driver (`pycaret_server/datasources/http_driver.py`) now uses `httpx` instead of `requests`, and imports it lazily inside the fetch. `respx>=0.21` (locked at 0.23.1) is added to the `test` extra only, to mock the driver's transport in `tests/test_datasource_driver_http.py`. (Studio v2, Task 21: real pagination for the HTTP connector.)
- **Scope:** this does not make httpx the server's single HTTP client. `pycaret_server/webhooks.py` still uses `requests`.
- **Operational note:** httpx does not honour `REQUESTS_CA_BUNDLE` / `CURL_CA_BUNDLE`. A deployment with a private CA must set `SSL_CERT_FILE` / `SSL_CERT_DIR` for the HTTP connector.
- **Alternatives considered:**
  - **`responses` to mock `requests`** (rejected: the product gap analysis specifies respx).
- **Why (from the Task 21 report):** the driver was switched to httpx so that respx can mock its transport. The commit that adds both also adds the driver's pagination and its respx tests.

## 2026-11-13 (recorded; decided 2026-11-11, commit `198ba6b4`) · `onnxruntime` in the `pycaret-server` `export` extra

- **Decision:** the optional `export` extra becomes `["skl2onnx>=1.16", "onnx>=1.16", "onnxruntime>=1.19"]` (onnxruntime locked at 1.28.0). It is not a core dependency, and nothing in `pycaret_server` imports it at runtime; only the test suite does. (Studio v2, Task 12: the portable model bundle and ONNX parity tests.)
- **Alternatives considered:**
  - None recorded at the time.
- **Why (from the Task 12 report and the comment above the extra in `services/api/pyproject.toml`):**
  - `onnx.checker.check_model` only proves that a graph is well-formed, and a numerically wrong conversion is also well-formed.
  - The export test asserts `np.allclose(onnxruntime_output, pipeline.predict(...))`. An operator who installs `export` to use the ONNX format therefore also gets the runtime that shows the format matches the sklearn pipeline.
  - The core dependency surface is unchanged.

---

## 2026-11-13 · Interface languages with react-i18next (English + Spanish)

- **Decision:** `apps/web` adds `i18next` 26.5.11, `react-i18next` 17.1.9 and `i18next-browser-languagedetector` 8.2.3 (exact pins; the lockfile keeps the transitive `@babel/runtime` at 7.29.10). Catalogues are bundled JSON, one file per namespace and language under `apps/web/src/i18n/locales/<lang>/<ns>.json`, registered up front in `src/i18n/resources.ts`. English is the source of truth and types the `t()` keys (`src/i18n/i18next.d.ts`), so an unknown key fails `npm run typecheck`. Language resolution: an explicit pick saved in `localStorage` (`pycaret-lang`), else the browser language with the region stripped, else English. Dates and numbers go through `src/i18n/format.ts` (`Intl`, browser region when it matches the language, otherwise `en-US` / `es-419`). Legal pages stay English-only; non-English readers see a translated note. A pseudo-locale test harness (`src/i18n/testing.tsx`) fails when a covered screen renders text that did not come through `t()`.
- **Alternatives considered:**
  - **FormatJS / react-intl** (rejected: ICU messages are heavier to write and review for two languages, and it has no language detector; its formatting helpers duplicate what `Intl` already gives us).
  - **LinguiJS** (rejected: needs a Babel/SWC macro and an extraction step in the Vite build).
  - **A hand-rolled `t()` over JSON** (rejected: plurals, interpolation inside JSX (`<Trans>`), language detection and typed keys would all be re-implemented).
  - **Lazy-loaded catalogues over HTTP** (rejected for now: two languages of UI strings are small, and synchronous init means no loading flash and no `await` in tests).
  - **A per-user language field on the server** (deferred: `User` has no preferences field; a browser-level choice needs no migration. Server-sent email stays English).
- **Why:**
  - react-i18next is the most used React i18n stack, works with plain JSON catalogues that translators can edit, and its `<Trans>` handles links inside sentences.
  - Typed keys and the no-raw-literal harness make missing or untranslated strings a test failure instead of a review comment.
  - Legal text must not be machine-translated without legal review, so it stays English and says so.

---

## 2026-11-12 · Stripe billing as an optional `billing` extra; self-hosted stays unlimited

- **Decision:** `services/api` adds an optional extra `billing = ["stripe>=11"]` (locked at 16.1.0; pure Python, so no platform markers). The SDK is imported only in `pycaret_server/billing/stripe_gateway.py`, lazily. Hosted billing is on exactly when both `PYCARET_STRIPE_SECRET_KEY` and `PYCARET_STRIPE_WEBHOOK_SECRET` are set; otherwise every workspace reports the unlimited `self_hosted` plan and no quota is enforced. With billing on, workspaces are `free`, `pro` or `team`, with limits from `PYCARET_PLAN_LIMITS` (placeholder defaults, merged key by key) and display prices from `PYCARET_PLAN_PRICE_LABEL_*`; no real price is in the code. Upgrades go through Stripe Checkout, management through the Customer Portal, and the plan changes only when a webhook verified with `stripe.Webhook.construct_event` reports a subscription whose Price id maps to a configured plan. Processed event ids are stored in `billing_events` so redeliveries are no-ops. Quota refusals are HTTP 402 with `{code: "plan_limit", limit, current, max, plan, message}`.
- **Alternatives considered:**
  - **Verify the webhook signature with hand-written HMAC code** (rejected: Stripe's scheme has a timestamp tolerance and multiple-signature rules the SDK already implements and maintains; the tests still sign payloads themselves, so verification is exercised for real).
  - **Make `stripe` a core dependency** (rejected: self-hosted installs never bill; the default install stays free of a payment SDK, as with `redis` and the warehouse drivers).
  - **Trust the plan name from checkout metadata** (rejected: metadata is copied from the request that started checkout; the Price id on the paid subscription is the only fact Stripe vouches for).
  - **Enforce quotas on self-hosted installs too** (rejected: an operator who runs their own server owns its capacity; limits there would be friction with no purpose).
- **Why:**
  - Hosted deployments get plans without forking the codebase, and self-hosted deployments see no change: no new required config, no new dependency, no limits.
  - The secret key is held as `SecretStr`, passed per call (`api_key=`), never set on the module, logged or returned; the webhook path is excluded from audit-log body capture.
  - `PYCARET_ENVIRONMENT=prod` refuses to boot with only one of the two Stripe secrets, because half-configured billing would silently fall back to unlimited plans.
- **Operator setup (webhook contract):**
  - The Stripe webhook endpoint (`POST /api/v1/billing/stripe/webhook`) must send `checkout.session.completed`, `customer.subscription.created`, `customer.subscription.updated` and `customer.subscription.deleted`. A subscription only becomes the workspace's current one through `checkout.session.completed`; an endpoint without that event never upgrades anyone.
  - Subscription events are not applied from their payload: the server re-fetches the subscription (`stripe.Subscription.retrieve`) and applies its live state, ignores events for any subscription other than the current one, and skips events older than the last one applied (`workspaces.billing_event_created`).
  - A restricted secret key needs write access to Customers, Checkout Sessions and Customer Portal sessions, and read access to Subscriptions (for the re-fetch).

## 2026-11-12 · Optional `tuning` extra (optuna) for Bayesian tuning

- **Decision:** `packages/engine` adds `tuning = ["optuna>=4.0; python_version >= '3.11'"]` (also pulled by `full`) and `services/api` adds `tuning = ["pycaret[tuning]"]`. `tune_model(search_algorithm="optuna")` drives optuna's ask-and-tell API with a seeded `TPESampler` and scores each candidate with sklearn's `cross_validate`; the engine imports optuna lazily, and the server only offers / accepts the method when `importlib.util.find_spec("optuna")` finds it (422 naming the extra otherwise). The relock added only `optuna` 5.0.0 and `colorlog`; its other dependencies (alembic, sqlalchemy, numpy, packaging, pyyaml, tqdm) were already locked.
- **Alternatives considered:**
  - **`optuna-integration`'s `OptunaSearchCV`** (rejected: a second package for one class, and its search loop hides per-trial timing and the stop reason the Trial page shows).
  - **A core dependency** (rejected: the engine's core list is kept minimal; random and grid search cover the default path).
  - **scikit-optimize or hyperopt** (rejected: both were removed with the old `tuners` extra; KILL_LIST keeps optuna as the one Bayesian backend).
- **Why:**
  - optuna is pure Python and its dependencies ship wheels or pure-Python sdists on every supported platform, so `uv sync --all-extras` resolves identically everywhere; the marker only restates the Python floor.
  - Ask-and-tell keeps the CV loop in sklearn and lets the trial budget and the timeout be enforced and reported exactly (the first trial always runs; the timeout is checked before each later one).
  - Known limitation: the timeout is soft. It is checked only between trials, so a trial in progress (one full cross-validation of the sampled model) always finishes and can run past the limit; the timeout is not a hard wall-clock bound for the worker.

## 2026-11-12 · Neural-network estimators behind optional extras

- **Decision:** `pycaret` gains PyTorch and Keras multi-layer perceptrons (`torch_mlp`, `keras_mlp`, classification and regression) in `pycaret.deep`, behind three optional extras: `deep-torch` (`torch>=2.2`, `skorch>=1.0`), `deep-keras` (`keras>=3.4`, `scikeras>=0.13`, `tensorflow-cpu>=2.16`, or `tensorflow` on macOS) and `deep` (both). `deep` is not part of `full`. The workspace pins `torch` to the explicit `https://download.pytorch.org/whl/cpu` index through `[tool.uv.sources]`. The models appear in the catalogue (family "Neural networks") only when the framework and its sklearn bridge are importable. Availability is probed with `importlib.util.find_spec`, so the catalogue never imports a framework, and the containers deactivate themselves otherwise.
- **Platform and Python markers (so the extras never fail an install):** torch, TensorFlow and tensorflow-cpu publish no source distribution, so every deep requirement carries an environment marker listing only the platforms that have a wheel. `torch`/`skorch`: Linux x86_64 and aarch64, Windows AMD64, Windows ARM64 below Python 3.14, macOS arm64 (torch dropped macOS Intel). `tensorflow-cpu`: Linux x86_64 and Windows AMD64; `tensorflow`: macOS arm64; both below Python 3.14. `keras`/`scikeras` carry the union of the TensorFlow markers, because Keras 3 cannot import without its backend. Where a marker is false the extra installs nothing and the models report unavailable (Keras is therefore unavailable on Linux aarch64, Windows ARM64, macOS Intel and Python 3.14+), so `--all-extras` never fails because of them. Lift the Python bound when TensorFlow ships 3.14 wheels; Linux aarch64 `tensorflow` can be added once its wheel is checked.
- **CPU-only torch index:** the PyPI `torch` wheel is CPU-only on Windows and macOS but bundles about 2.5 GB of CUDA runtime on Linux. The workspace resolves `torch` from the explicit PyTorch CPU index so `uv sync --extra deep` is the same size everywhere; `pip` users get the `--extra-index-url` instruction in the `deep-torch` comment of `packages/engine/pyproject.toml`. CI and the documented dev sync leave the deep extras out (`--no-extra deep --no-extra deep-torch --no-extra deep-keras`); real-training tests are opt-in via `PYCARET_RUN_DEEP_TESTS=1`.
- **Alternatives considered:**
  - **Core dependency** (rejected: CPU torch takes about 500 MB installed, measured on Windows with torch 2.13+cpu. TensorFlow adds more, and the CUDA build of torch on Linux is several GB. Most users never train a network on tabular data).
  - **Only scikit-learn's `MLPClassifier`** (kept, but not enough: no dropout, no modern optimizers, no GPU, no export to a framework-native format).
  - **Register `skorch.NeuralNet` / SciKeras directly** (rejected: their nested `module__…` / `optimizer__…` parameter names would leak into the tuning grid and the Studio form. Thin wrappers give a flat namespace shared by both backends, and keep the framework imports inside `fit`).
  - **One backend only** (rejected: the WIP already shipped both behind separate extras, so a user can install either one. The tuning grids are shared, so the two compare like for like).
  - **Hide the models with a flag instead of deactivating the containers** (rejected: the catalogue already treats "container inactive" as "not trainable here" for XGBoost, LightGBM and CatBoost).
  - **Unmarked requirements, or `[tool.uv] required-environments`** (rejected: unmarked, `--all-extras` failed outright on Linux aarch64, Windows ARM64, macOS Intel and Python 3.14+; `required-environments` only moves the failure from install to lock).
- **Why:**
  - Users can rank a neural net on the same folds and metrics as the classical models, while the default install stays the same size.
  - CPU-only by default keeps the extra at a few hundred MB on every platform. Users who want CUDA install torch themselves.
  - `torch_mlp` and `keras_mlp` are left out of turbo `compare_models()`, because training N epochs on every fold would dominate the runtime. Pass them with `include=[...]`.
  - `weight_decay` shares one name across backends but not one meaning for non-AdamW optimizers: torch Adam/SGD/RMSprop apply coupled L2, Keras 3 applies decoupled decay. Left unset it resolves to 0.01 for `adamw` and 0 otherwise on both.

## 2026-11-12 · Real sentence embeddings behind an optional `text` extra; the old "Embeddings" step renamed to `svd_text_features`

- **Decision:** The Pipeline Studio step registered as `embeddings` ("Embeddings (lite)") computed TF-IDF followed by TruncatedSVD, i.e. latent semantic analysis, not a learned embedding. It is renamed to `svd_text_features` ("SVD text features (LSA)"), and `embeddings` becomes a permanent alias (`pycaret.steps.base.STEP_ALIASES`) resolved by `get_step`. The API rewrites the retired id to the new one on every pipeline spec and template request and response. A new `sentence_embeddings` step encodes text with a pretrained sentence-transformer, behind a new optional engine extra `text` (`sentence-transformers>=3.0` plus a direct `torch>=2.2`, so the workspace's CPU-only torch index applies; both carry the same platform markers as `deep-torch`). The default model is `sentence-transformers/all-MiniLM-L6-v2` (about 90 MB, 384 dimensions), run on CPU. `model_name` is limited to an allowlist (default: `all-MiniLM-L6-v2` and `paraphrase-multilingual-MiniLM-L12-v2`; `PYCARET_TEXT_MODEL_ALLOWLIST` overrides it, `*` allows any) so a pipeline spec cannot trigger arbitrary downloads. The Hub revision is resolved at fit and pinned on the fitted step, and `transform` refuses a model whose width changed. Weights download once into `PYCARET_TEXT_MODEL_CACHE` or `~/.cache/pycaret/sentence-transformers`, and the model loads once per process. Pickled pipelines never carry the weights. The step is always registered. Without the extra, its catalogue card reports `available: false` with `requires_extra: "text"`, validation fails with the install command, and `build()` raises `MissingStepExtraError`, a `ModuleNotFoundError`. `text` is deliberately not part of `full`, and CI plus the documented dev sync leave it out (`--no-extra text`); real-model tests are opt-in via `PYCARET_RUN_TEXT_MODEL_TESTS=1`.
- **Lock note:** the newest `huggingface-hub` (2.4) requires `click>=8.4.2`, and uv resolves one version across every extra, so the opt-in `text` extra would have moved the whole environment from click 8.3.3 to 8.5. The root `pyproject.toml` sets `[tool.uv] constraint-dependencies = ["click<8.4"]` (lock-only; published metadata is unaffected), which resolves `huggingface-hub` 1.16 and `transformers` 5.17 in the workspace lock. Drop the cap when click is bumped on purpose.
- **Alternatives considered:**
  - **Only rename, no real embeddings** (the gap analysis §6.4 recommendation; superseded because the Studio v2 plan, Task 33, asks for an opt-in real step). The extra keeps the default install free of torch, which was the gap analysis's actual objection.
  - **A data migration that rewrites stored `steps_json`** (rejected: run snapshots, exported notebooks and SDK users also hold the old id, so an engine alias is needed anyway. Once it exists, a migration only adds an Alembic head that conflicts with parallel branches.)
  - **Register the step only when the extra is installed**, as the deep-learning models are (rejected: a saved spec that uses it would then fail with "unknown step type" on a server without the extra, instead of an install hint).
  - **Raw `transformers` + mean pooling** (rejected: more code to own for the same torch dependency; sentence-transformers handles pooling, normalisation and the model cache).
  - **Hosted embedding APIs** (rejected: send user data off the box and need a key; the platform is self-hosted).
  - **A larger default model** (rejected: the default has to be usable on a laptop CPU).
- **Why:**
  - Step names have to say what the step computes. TF-IDF + SVD captures word co-occurrence, not meaning, and the old name implied otherwise.
  - Semantic text features are a real gain for free-text columns such as reviews and tickets, and users who want them accept the torch download.
  - The core install and the Docker image are unchanged unless someone opts in.

---

## 2026-11-11 · Self-hosted Geist fonts and lucide-react icons

- **Decision:** `apps/web` adds three dependencies: `@fontsource-variable/geist`, `@fontsource-variable/geist-mono` (self-hosted variable fonts, imported once in `src/main.tsx`) and `lucide-react` (icons). Tailwind `fontFamily.sans` / `mono` become Geist Variable / Geist Mono Variable, and the `accent` and `ink` colour scales are remapped to Tailwind `blue` and `zinc` so every existing page restyles without per-page edits.
- **Alternatives considered:**
  - **Google Fonts `<link>`** (rejected: a third-party request on every page load, which conflicts with the privacy policy of a self-hosted product).
  - **Keep Inter / JetBrains Mono and inline SVG icons** (rejected: the owner approved the Geist look in the Studio v2 mockup, and hand-maintained SVGs and text glyphs do not scale).
  - **A larger icon or component library** (rejected: lucide is tree-shaken per icon and the primitives are small enough to own).
- **Why:**
  - Self-hosting means fonts ship in the build output; no request leaves the deployment.
  - `lucide-react` is ISC-licensed and only the imported icons reach the bundle.
  - The three packages are the only new runtime surface; fontsource packages are CSS and font files, with no JavaScript.

---

## 2026-08-10 · Declare `redis>=5.0` as an optional dependency, and add a `prod` bundle extra

- **Decision:** Add `redis = ["redis>=5.0"]` to `services/api/pyproject.toml`'s `[project.optional-dependencies]`, and a self-referential bundle `prod = ["pycaret-server[postgres,s3,redis]"]`. `infra/docker/Dockerfile.api` installs the bundle with `uv sync --package pycaret-server --extra prod`.
  - `redis` was imported by shipped code (`pycaret_server/runs/queue_redis.py`, reached whenever `PYCARET_RUNS_BACKEND=redis`, and by `pycaret-server worker`) and **declared in no `pyproject.toml` anywhere in the workspace** — the same class of defect as the `cloudpickle` entry below, found the same way.
  - It is an *extra*, not a core dependency, because the import is deliberately late (inside `_client()`), and the default runs backend is the in-process executor over SQLite. A notebook user installing `pycaret-server` to poke at the API should not pay for a queue they never start.
  - The image needs an extra at all because it previously installed none. `docker-compose.prod.yml` selects Postgres, MinIO and Redis; the image it builds from had `psycopg`, `boto3` and `redis` all absent. Three of the stack's four backends could not have run.
- **Alternatives considered:**
  - **Make `redis` a core dependency of `pycaret-server`** (rejected — it is genuinely optional. The zero-dependency default path stays zero-dependency, and the extra is exactly the mechanism this repo already uses for `postgres`, `s3`, `bigquery`, and the rest).
  - **List the three extras directly in `Dockerfile.api`** (`--extra postgres --extra s3 --extra redis`, rejected — the Dockerfile would then own a copy of the deployment's dependency set, and the compose file that actually chooses those backends sits in the same directory with no link between them. The bundle puts the list in the packaging metadata, where `pip install 'pycaret-server[prod]'` gets the same answer as the image. It also mirrors the existing `connectors` and `llm` bundles rather than inventing a second idiom).
  - **`--all-extras` in the image** (rejected — that drags in `oracledb`, `pyodbc`, ONNX, the LLM SDKs and every warehouse client for a stack that uses none of them; the image is already 855 MB).
- **Why:**
  - A dependency imported unconditionally on a supported code path is a dependency you declare. Nothing here adds a capability — it declares what was already required, which is why the fix is invisible in behaviour and total in effect.
  - Naming the bundle `prod` gives self-hosters a single documented install (`pip install 'pycaret-server[prod]'`) that matches what the reference deployment runs, instead of asking them to reverse-engineer it from a compose file.

---

## 2026-08-10 · Presign object-store URLs only against an endpoint a browser can reach

- **Decision:** `S3ObjectStore.presigned_url()` returns `None` — declining to sign — whenever a custom `PYCARET_STORAGE_ENDPOINT_URL` is configured and `PYCARET_STORAGE_PUBLIC_ENDPOINT_URL` (new setting) is not. `api/runs.py` treats `None` as "stream the object through the API" rather than as an error. The rule lives in a standalone `resolve_signing_endpoint(*, public_endpoint_url, endpoint_url) -> tuple[bool, str | None]` so it is testable without boto3, and when a public endpoint *is* configured the presign is issued from a second boto3 client bound to it (SigV4 signs the Host header, so one client cannot sign for two hosts).

  | `storage_endpoint_url` | `storage_public_endpoint_url` | behaviour |
  |---|---|---|
  | unset (real AWS S3) | unset | presign against AWS — always browser-reachable |
  | set (MinIO, internal) | unset | **do not presign; stream through the API** |
  | set (MinIO, internal) | set | presign against the public endpoint |

- **Alternatives considered:**
  - **Key the rule off the backend name (`s3` vs `minio`)** (rejected — `storage/factory.py` resolves both through the same branch, so the driver never learns which word the operator wrote. And the name is the wrong signal anyway: a MinIO deployment published on a public hostname should presign, and an S3-compatible service on a private VPC endpoint should not. The presence of a custom endpoint is the fact that actually predicts reachability).
  - **Always presign and let the browser fail** (rejected — that is the pre-existing behaviour and it is a dead redirect to `http://minio:9000`, a hostname only the compose network resolves. The user sees a connection error with no indication that the artifact exists and is fine).
  - **Always stream, drop presigning entirely** (rejected — on real S3 the redirect is the whole point: the bytes never touch the API process. Throwing that away to fix MinIO would be a regression for the deployment that scales).
  - **Default the public endpoint to the private one** (rejected — it makes the broken case silent again. Refusing to sign is the safe direction to be wrong in: the fallback is a slower download, not a failed one).
- **Why:**
  - The failure it removes was total and silent: with MinIO behind the compose network, `GET /runs/{id}/trials/{id}/download` produced **HTTP 410 Gone** for an artifact that existed, because the `s3://` URI fell through to a `Path("s3://…")` existence check. Verified fixed end to end — the same request now returns `200` with a body whose sha256 matches the `trials` row byte for byte.
  - Streaming has real costs and they are recorded rather than hidden: the artifact transits the API process (a bandwidth bottleneck under MinIO), and `StreamingResponse` sends no `Content-Length`, so browser progress bars are indeterminate. `PYCARET_STORAGE_PUBLIC_ENDPOINT_URL` is the documented escape hatch for anyone who cares.

---

## 2026-08-10 · `PYCARET_SECRETS_KEY` is mandatory under `PYCARET_ENVIRONMENT=prod`

- **Decision:** `Settings` grows a `model_validator` that refuses to construct when `environment == "prod"` and either (a) `jwt_secret` is still the shipped dev default, or (b) `secrets_key` is unset. The error names the offending variable and includes the exact command to generate a value. A `field_validator` strips and lower-cases `environment` first, so `PROD` and `" prod"` are guarded too. The production compose file hard-codes `PYCARET_ENVIRONMENT: prod` and declares both secrets as `${VAR:?...}`, so the failure surfaces at `docker compose config` time rather than at boot.
- **Alternatives considered:**
  - **Auto-generate the Fernet key in prod as well, on a `/data` volume shared by `api` and `worker`** (rejected, and this is the alternative worth writing down because it looks obvious. Two problems. First, `api` and `worker` are separate containers that start concurrently — both would run the entrypoint's "generate if absent" branch and race to create the file, and the loser encrypts with a key the winner will overwrite. Second, and worse even if the race is fixed: the key would live in a Docker volume that no database backup covers. Restore the Postgres dump onto a fresh host and every encrypted LLM key and data-source password in it is permanently unreadable. A required environment variable is a secret an operator has to put in their secret store, which is precisely where it belongs. The dev stack keeps auto-generation — one container, one volume, and losing a dev key costs nothing).
  - **Warn instead of refusing** (rejected — both failures are silent in production. The dev JWT secret is in the published source, so anyone can mint a token for any user; an ephemeral Fernet key means the server can decrypt its own writes until it restarts, at which point every stored credential becomes garbage. A warning in a log nobody reads does not stop either).
  - **Match `environment` exactly, no normalization** (rejected after review — a guard that `PROD` silently skips is worse than no guard, because it produces a deploy that looks configured. Considered and deferred: making `environment` a `Literal["dev", "staging", "prod"]`, which would also catch `producton`. Still open).
- **Why:**
  - It converts two unbounded, silent, security-relevant failures into one loud startup error with the fix in the message.
  - It costs the dev path nothing: the guard is inert unless `environment == "prod"`, and `staging` is deliberately not guarded.

---

## 2026-08-10 · The worker healthcheck asserts Redis + DB directly — not `pgrep`, and not `pycaret-server doctor`

- **Decision:** The `worker` service's healthcheck is an inline `python -c` that does two things and nothing else: `redis.Redis.from_url(PYCARET_REDIS_URL, socket_timeout=3).ping()` and `create_engine(PYCARET_DATABASE_URL).connect().execute(text("SELECT 1"))`. It reads the same environment variables the worker process reads, so the probe cannot drift from the service's real configuration. It deliberately says nothing about MinIO.
- **Alternatives considered:**
  - **`pgrep -f 'pycaret-server worker'`** (what shipped first; removed. `pgrep` lives in `procps`, which `python:3.13-slim` does not install — the check exited **127 every 30 s forever** and the worker sat permanently `unhealthy` while executing jobs correctly. That is worse than no healthcheck: `unhealthy` is the one signal an operator pages on, and a genuinely dead worker looked identical to a healthy one. It also asserted only that a process existed, not that it could reach anything).
  - **`pycaret-server doctor`** (rejected, and the compose file carries a comment saying so, because it is the obvious "simplification" of the line above and asserts exactly the same two things. `doctor` reaches `queue_redis` through the `pycaret_server.runs` package, whose `__init__` imports the orchestrator and with it the whole engine — sklearn included. Measured **~17 s per invocation** in this image against **~2.7 s** for the direct probe. On a 30 s interval that is a ~57 % duty cycle per worker, permanently, for no extra assertion. Importing the submodule directly does not help: Python still executes the package `__init__`. The durable fix is slimming `pycaret_server/runs/__init__.py` so `doctor` is cheap for every caller; it is not done).
  - **An HTTP readiness endpoint on the worker** (rejected as out of scope — the worker exposes no HTTP surface, and adding one to satisfy a healthcheck is a larger change than the problem justifies. Noted as the shape a real readiness probe would take).
- **Why:**
  - A healthcheck should assert the dependencies whose absence stops the service. The worker pops job ids from Redis and claims `Job` rows in Postgres; without either it cannot work, and with both it can. MinIO is excluded on purpose — a healthy worker is not evidence that object storage is reachable, and pretending otherwise would repeat the mistake `pycaret-server doctor` already makes (it reports `storage OK` by stat-ing the local filesystem regardless of `storage_backend`, and would say the same with MinIO down).
  - A probe built from the service's own environment variables cannot silently test a different Redis than the one the worker uses.

---

## 2026-08-09 · Declare `cloudpickle` + `pyyaml` as `pycaret-server` core dependencies

- **Decision:** Add `cloudpickle>=3.0` and `pyyaml>=6.0` to `services/api/pyproject.toml`'s core `dependencies`. Both were already imported unconditionally by shipped server code and neither was declared by *any* package in the workspace:
  - `cloudpickle` — `pycaret_server/exports/mlflow_export.py:render()` imports it unguarded and calls `cloudpickle.dumps(ctx.pipeline)`; `pycaret_server/runs/orchestrator.py` imports it in three places to serialize and reload every fitted pipeline artifact.
  - `pyyaml` — `pycaret_server/git/service.py` imports `yaml` at module top level (not lazily), and `mlflow_export.py` uses it to emit `MLmodel` / `conda.yaml` / `python_env.yaml`.
  This is a **bug fix, not a new capability**: no import was added, only the declaration that was already required. The two comments that asserted otherwise (`orchestrator.py`'s "cloudpickle is a PyCaret core dep" and the `export` extra's "nbformat/joblib/cloudpickle are already core deps") were corrected in the same change.
- **Alternatives considered:**
  - **Put `cloudpickle` back on the engine (`pycaret`) instead** (rejected — the engine imports it nowhere; `packages/engine/` mentions it only in a docstring. `STATUS.md`'s "Core (30 → 19)" table still lists it, but that table records a historical prune, and the engine's `pyproject.toml` is the live contract. Re-adding it to the engine would push a dependency onto every `pip install pycaret` user for code that only `pycaret-server` runs).
  - **Keep relying on the transitive resolution that happened to work** (rejected — `pyyaml` only arrives via `uvicorn[standard]`'s extras, and `cloudpickle` arrived via nothing at all in a clean `pycaret-server` install, which is precisely why `test_export_mlflow` failed on a fresh checkout. A dependency you import unconditionally is a dependency you declare).
  - **Make `mlflow_export.py` fall back to stdlib `pickle`, like `orchestrator.py` does** (rejected — the emitted `MLmodel` manifest advertises `serialization_format: cloudpickle`, so a silent fallback would ship a manifest that lies about its own payload. The existing fallback in `orchestrator.py` has the same latent problem and is left in place only as an unreachable safety net now that the dependency is declared).
  - **Add `mlflow`** (never on the table — it is kill-listed, and `test_export_mlflow` exists specifically to prove the export works without it. The test's `import cloudpickle` is reading back a bundle the *server* wrote; it is not an MLflow runtime).
- **Why:**
  - Both are small, pure-Python, ubiquitous, and already present in every environment that ran this code — declaring them changes install size by ~nothing and makes a green backend suite reproducible from a clean checkout.
  - It removes the last non-optional `ModuleNotFoundError` from `services/api/tests/`. Everything still failing on a minimal install is a genuinely optional extra, and those now `pytest.importorskip` instead.

---

## 2026-08-09 · Resolve the recommendation target from `Experiment`, don't store it on `DataSource`

- **Decision:** `GET /data-sources/{id}/recommendations` resolves the supervised label server-side by reading `Experiment.target` across the Experiments whose `Experiment.data_source_id` points at that DataSource. **No new column on `DataSource`, no Alembic migration.** Resolution is deterministic and conservative: a name is returned only when every supervised Experiment bound to the DataSource agrees on one; zero recorded targets, or two or more distinct ones, leaves it unresolved. An explicitly-passed `target_column` query param always takes precedence, and an unresolved target reproduces the pre-change behavior exactly.
- **Alternatives considered:**
  - **Add `DataSource.target_column` (new column + migration)** (rejected — the target is already recorded on `Experiment`, and `Experiment.data_source_id` already links the two. A second home for the same fact invites the two copies to disagree, and this repo's conventions are emphatic about reusing existing structures over adding parallel ones. It is also the wrong cardinality: one dataset legitimately backs several experiments with different labels, which a single column on the DataSource cannot express).
  - **Stash the target inside the existing `DataSource.config` JSON** (rejected for the same duplication reason — `config` is *driver* configuration (path, sha256, bucket, DSN), not modelling intent. Overloading it would make "which target applies" depend on which of two places was written last).
  - **Pick a target when experiments disagree — e.g. most recent, or most frequent** (rejected — a tie-break is a guess dressed as a rule. Silently holding out the wrong column is worse than the status quo, because the caller cannot see it happened. Unresolved is the honest answer, and the caller can always pass `target_column` explicitly).
  - **Infer the target from column names** (rejected outright — PORPUSE.md §6 requires the recommendation engine to be deterministic and rule-based; name-sniffing is heuristic guessing and is exactly what that section forbids).
- **Why:**
  - Zero schema change, zero migration, zero new state to keep in sync — the fix is entirely "read what we already wrote down".
  - It closes a real footgun: before this, omitting `target_column` meant the label got scaled/encoded/imputed like a feature, and nothing in the response revealed it.
  - The response now carries `target_column` (the target actually applied), so the behavior is visible rather than implicit — consistent with the UI's "no mystery meat" rule.
  - Conservative resolution means the change can only ever *improve* on the old behavior or exactly reproduce it; it can never surprise a caller by holding out a column nobody recorded.

---

## 2026-07-18 · New optional dependencies for additional export formats (sub-project E, PORPUSE.md §12)

- **Decision:** Add `skl2onnx>=1.16` and `onnx>=1.16` as a new `pycaret-server[export]` optional extra, lazy-imported inside `services/api/pycaret_server/exports/onnx_export.py` only. `mlflow` is deliberately **NOT** added as a dependency, despite PORPUSE.md asking for an "MLflow" export format — `mlflow` is already kill-listed (see `KILL_LIST.md`, "No re-litigation"). The MLflow export instead hand-builds MLflow's documented model-directory file contract (`MLmodel` YAML + pickled model + `conda.yaml`/`python_env.yaml`/`requirements.txt`, zipped) using only `yaml`/`cloudpickle` (both already available), with zero import of the `mlflow` package anywhere, including tests. Verified against a real, current MLflow (3.14.0) install: the generated bundle loads correctly via both `mlflow.pyfunc.load_model()` and `mlflow.sklearn.load_model()` and produces correct predictions.
- **Alternatives considered:**
  - **Add `mlflow` as a dependency and re-litigate the kill-list** (rejected for this change — the kill-list's "no re-litigation" clause reserves that call for the maintainer; the hand-built format achieves the same PORPUSE.md requirement — a loadable MLflow-shaped artifact — without adding the dependency this repo already decided against).
  - **Skip MLflow export entirely** (rejected — PORPUSE.md explicitly lists it as a required export format, and the hand-built approach delivers real, verified interoperability at zero dependency cost).
  - **`onnxmltools`/model-specific converters for XGBoost/LightGBM/CatBoost** (deferred, not rejected — out of scope for this cut; the ONNX export detects these families up front by module path and returns a clean 422 instead of attempting an unsupported conversion).
- **Why:**
  - `skl2onnx`/`onnx` are lightweight, narrowly-scoped, optional (lazy-imported), and not on the kill list — a reasonable dependency addition for a single, opt-in export format.
  - The MLflow decision honors the letter of the kill-list (zero `mlflow` import, zero runtime dependency, zero tracking/logging system running inside the server) while still meeting the PORPUSE.md requirement. This is flagged here for the maintainer's awareness per the kill-list's own review expectations, not as a unilateral override.

---

## 2026-07-18 · New optional dependencies for additional data source connectors (sub-project D, PORPUSE.md §1)

- **Decision:** Add six new optional dependency extras to `services/api/pyproject.toml`, each lazy-imported inside the driver file that needs it (never at module top level):
  - `openpyxl>=3.1` (`excel` extra) — `pandas.read_excel` engine for `.xlsx`.
  - `pyarrow>=17` (`parquet` extra) — `pandas.read_parquet` engine.
  - `pyodbc>=5.1` (`sqlserver` extra) — SQLAlchemy `mssql+pyodbc` dialect. Requires a system ODBC driver manager + "ODBC Driver 18 for SQL Server" at deploy time (not `pip install`-able — an operational note for self-hosters, not a Python packaging concern).
  - `oracledb>=2.4` (`oracle` extra) — SQLAlchemy `oracle+oracledb` dialect, chosen over legacy `cx_Oracle` for its thin mode (no Oracle Instant Client install required).
  - `google-cloud-bigquery>=3.25` + `db-dtypes>=1.3` (`bigquery` extra) — official BigQuery client; `db-dtypes` needed for `.to_dataframe()`.
  - `snowflake-connector-python[pandas]>=3.12` (`snowflake` extra) — official Snowflake client; the `[pandas]` extra pulls in `pyarrow` for `cursor.fetch_pandas_all()`.
  - No new dependency needed for `redshift` (wire-compatible with Postgres; `RedshiftDriver` subclasses `PostgresDriver` and reuses its `psycopg` dependency) or the generic `http` connector (reuses `requests`, already transitively available via `pycaret`).
- **Alternatives considered:**
  - **A single mega-extra with every DB client always installed** (rejected — violates this repo's lazy-optional-dependency convention; a deployment that never configures a Snowflake connection shouldn't need `snowflake-connector-python` installed to start the server).
  - **Defer non-Postgres SQL connectors to a future phase** (rejected — PORPUSE.md §1 explicitly lists MySQL/SQL Server/Oracle/BigQuery/Snowflake/Redshift as required data sources, and the existing `Connection`/`Secret` model + generic driver-dispatch architecture (Phase 4) was already built anticipating exactly these kinds — implementing the drivers is completing an already-committed design, not new scope).
- **Why:**
  - Each dependency is scoped to exactly one connector kind and lazy-imported, so installed footprint matches configured usage.
  - The existing `Connection` → test → list-tables → register-as-DataSource flow already dispatched generically by `kind` (built in Phase 4 but only ever exercised against Postgres) — these drivers complete that design rather than introducing a new one; zero new API routes were needed for any of the six credentialed connector kinds.

---

## 2026-05-15 (session 56 · decision 1) · One promote, two writes — unify Pipeline + RegisteredModelVersion

- **Decision:** A single endpoint, `POST /runs/{run_id}/trials/{trial_id}/promote`, writes BOTH a `Pipeline` row AND a `RegisteredModelVersion` in one atomic transaction. The `RegisteredModel` parent is found-or-created by `(workspace_id, name)`. `Pipeline.version` and `RegisteredModelVersion.version` are kept in lock-step. The standalone `POST /registered-models/{model_id}/versions` endpoint is removed; the FE's "Promote (legacy)" / "Promote to registry" duo collapses to one "Promote" button.
- **Alternatives considered:**
  - **Keep the two paths, just relabel the buttons** (rejected — the registry handler was reading non-existent attributes off `Run` and would `AttributeError` the first time a real trial was promoted; no test coverage existed to catch it. The two-tables-no-cross-references UX was the actual problem, not the labels).
  - **Make Registry the only path, deprecate Pipeline** (rejected — the predict path at `deployments.py:621` hard-depends on `Pipeline.id` to load the .pkl; switching it requires reworking serving, which is out of scope here. Keeping Pipeline as the artifact pointer + Registry as the governance layer is the cleanest separation of concerns).
  - **Lazy-register on first deploy** (rejected — bifurcates state: a promoted-but-undeployed trial would have no governance row, leaving the Registry page misleading. The user explicitly wants every promote to be governable from minute zero).
- **Why:**
  - The Phase-7 registry split was incremental and leaky. The audit (session 56) found the registry handler was *always broken* against the actual schema (read `Run.stored_path` etc., which only exist on `Trial`). Zero tests pinned the broken handler. Removing it is forward-only: nothing in production has ever called it successfully.
  - Conceptually the user expects "promote = create a governable artifact." Having two buttons that produce two disjoint catalogs is a leaky abstraction.
  - The lock-step `version` field makes the Pipelines page and the Model Registry page agree on the same number for the same artifact. No mental mapping required.
  - Predict path stays on `Pipeline.pipeline_id` (never null for new deploys), so the serving codepath gets zero churn. Old `Deployment` rows from pre-unified-promote stay servable.
- **Migration:** Forward-only. Old Pipeline rows without a matching RegisteredModelVersion stay on the Pipelines page but won't appear on Model Registry — which is the correct historical fact (they were never governance-registered). Old Deployments keep their existing `pipeline_id`, just don't carry registry IDs. No SQL migration needed.

---

## 2026-05-08 (session 54 · decision 5) · Schedules use APScheduler in-process, not Celery / RQ / Arq

- **Decision:** The platform's scheduled-job layer (`drift_monitor` + `retrain` kinds) is backed by `APScheduler`'s `BackgroundScheduler` running inside the FastAPI process. Hydrated from the `scheduled_jobs` table at startup; new schedules are added/removed via REST and propagated to the scheduler immediately. **No Redis, no separate worker process, no `Job` queue table.** Add `apscheduler>=3.10` to the server's core deps.
- **Alternatives:**
  - **Celery + Redis** (rejected — drags Redis into the dependency surface for self-hosters; the user's stated goal is "drop a `pip install` and go," not "configure 3 services"). Adds operational complexity (broker monitoring, dead-letter queues) that the actual workload — a handful of cron-style jobs per workspace — does not need.
  - **RQ + Redis** (rejected — same Redis drag).
  - **Arq + Redis** (rejected — same Redis drag, plus async-only API).
  - **Defer scheduling entirely until V2** (rejected — drift detection is a V1 feature per spec § 11.2; a half-working "configure cron yourself" experience is worse than an in-process scheduler).
- **Why:**
  - The realistic v1 workload is < 100 scheduled jobs per platform instance. APScheduler in-process handles this comfortably without a separate worker.
  - The pluggability point we *do* care about is the orchestrator's `submit()` boundary, not the scheduler. If a user later needs multi-worker concurrency for runs themselves, swap `RunOrchestrator` to a queue-backed implementation; schedule definitions stay unchanged.
  - Self-hosters get one more reason to pick PyCaret over Databricks/DataRobot: zero infra dependencies for the V1 install.
  - Owner direction: "no infra for now."

---

## 2026-05-08 (session 22 · decision 4) · Pipeline rollback uses a `family_id`, not parent links

- **Decision:** Pipelines that share `(workspace_id, name)` are revisions of the same logical model and share a `family_id` (UUID minted on the first promotion). The `version` column auto-increments within a family on each subsequent promote. Deployment rollback via `POST /deployments/{id}/rollback` requires the target pipeline to share the deployment's current `family_id`.
- **Alternatives:**
  - **`parent_pipeline_id` (linked-list)** (rejected — walking the chain to "list all versions" is N queries; finding `family_id == X` is one query).
  - **No versioning; new promotes mint independent rows** (rejected — leaves users with no way to roll back; forcing them to re-promote-and-redeploy on every revert defeats the purpose).
  - **Repurpose existing `Run.snapshot.previous_pipeline_id`** (rejected — couples versioning to the run-snapshot blob; querying it requires JSON-path syntax that varies by DB engine).
- **Why:**
  - One indexed column lets every "show me the history of this pipeline" query be `WHERE workspace_id = X AND family_id = Y ORDER BY version DESC`.
  - The first promotion creates the family; that's the only nuance the API has to surface.
  - Falls back gracefully to `name`-matching for legacy rows from before this column existed.

---

## 2026-05-08 (session 22 · decision 3) · Secrets encryption: Fernet first, KMS later

- **Decision:** All at-rest secrets (LLM API keys today, future cloud creds + webhook signing keys) are encrypted with `cryptography.fernet.Fernet` (AES-128-CBC + HMAC-SHA256). Key rides in env var `PYCARET_SECRETS_KEY`. Stored values are prefixed with `ENC:v1:` so reads can transparently fall back to plaintext for rows written before this module existed. KMS / Vault wrapping is V2.
- **Alternatives:**
  - **AWS KMS / GCP KMS / Vault from day one** (rejected — drags a cloud-provider SDK into self-host installs that don't have one; gates V1 features on infra many users can't provide).
  - **Plaintext for now, encryption "later"** (rejected — once a column ships unencrypted, every existing deployment's data is exposed; encryption-on-write must come before any production user lands secrets).
  - **Per-row encryption keys (envelope encryption)** (rejected — overkill for V1; saves no real attacker work without KMS-managed root keys, which is itself V2).
- **Why:**
  - Fernet has been a stable PyCA primitive for a decade. The `cryptography` package is already pulled in by `[mysql]`; adding it to core costs nothing operationally.
  - The `ENC:v1:` prefix gives a clean migration path: V2 KMS-wrapped storage gets `ENC:v2:`, the read path branches on prefix, no schema churn.
  - Ephemeral-key dev mode + loud warning means dev iteration stays painless; prod deploys must explicitly set the env var.

---

## 2026-05-08 (session 24 · decision 2) · UI surfaces V2 features on dedicated pages, not in a giant Settings tab

- **Decision:** Each V2 platform feature gets its own top-level workspace screen and sidebar entry: **Schedules** (`/workspaces/:id/schedules`), **Templates** (`/workspaces/:id/templates`), **Webhooks** (`/workspaces/:id/webhooks`), plus an **Admin hub** (`/workspaces/:id/admin`) that aggregates members + LLM + audit + model library. The Admin hub is a navigation index (3 link cards + ModelLibrarySection inline), not a single mega-page.
- **Alternatives:**
  - **Single "Settings" tab with internal sub-tabs** (rejected — every modern dev tool has moved away from settings drawers; deep-linkable pages are easier to bookmark, share, and instrument).
  - **Configure-from-detail-page pattern** (e.g. set up a drift monitor from `/deployments/:id`, schedule retraining from `/experiments/:id`) (rejected — fine for one-off use, but means there's no "show me all schedules in this workspace" view; users can't audit configuration in aggregate).
- **Why:**
  - Linear / Vercel / Stripe all do dedicated pages. Familiar mental model.
  - Each page has a clean URL → makes Admin's job easier (deep-link to the specific config they want a teammate to check).
  - The detail-page convenience is preserved by adding a "Configure schedule" / "Configure webhook" button on the relevant detail pages that deep-links into the dedicated page with pre-filled state. Not yet implemented — V2.1 polish.
  - Owner direction: "modern SaaS look, like Linear / GitHub / OpenAI."

---

## 2026-05-08 (session 54 · decision 1) · Trials table > leaderboard JSON

- **Decision:** Every successful `compare_models` / `automl` / `search` run persists one **`Trial` row per leaderboard entry** at orchestrator commit time, in addition to the legacy JSON `Run.leaderboard` column. The UI's `<TrialsCard>` reads from the `trials` table, not from `Run.leaderboard`. Run.leaderboard JSON stays for backwards-compatibility callers but is no longer the source of truth in the UI.
- **Alternatives:**
  - **Keep JSON-only** (rejected — UI features like sort/filter/cross-run-compare/link-to-fitted-pipeline all require either query-side JSON parsing or a denormalised view; making the row first-class once is cheaper than re-deriving it on every read).
  - **Replace `Run.leaderboard` entirely** (rejected — breaks SDK consumers who already read it; cheap to keep both during a deprecation window).
- **Why:**
  - First-class rows let the UI build a proper Trials view: full model name resolution from `describeApi.models`, per-metric horizontal-bar chart, link-out to the promoted pipeline, sort/filter without parsing JSON client-side.
  - The orchestrator's `_persist_trials` helper is idempotent (deletes existing trials for the run id before inserting), so a retry/resume flow doesn't double-write.
  - Owner direction: "table is closer to what i want… let's use ur brain and have options like if i toggle to visualization view."

---

## 2026-04-27 (post-shipping · decision 2) · Engine moves from MIT to FSL-1.1-MIT

- **Decision:** Relicense the `pycaret` engine (`packages/engine/`) and the public `apps/site/` from **MIT** to **FSL-1.1-MIT** (Functional Source License with MIT Future grant) starting with **PyCaret 4.0**. The 3.x line on PyPI (`pycaret <= 3.4.0`) stays MIT — the relicense applies prospectively to 4.0+ only. Each released 4.0+ version auto-converts to plain MIT on the second anniversary of its release date. The platform packages (`services/api/`, `apps/web/`) stay dual-licensed under FSL-1.1-MIT OR BUSL-1.1.
- **Alternatives:**
  - **Stay on MIT** (rejected — gives the maintainer no commercial recourse if a competitor builds a hosted PyCaret-as-a-Service).
  - **Apache 2.0 + Commons Clause** (rejected — Commons Clause is widely seen as deceptive "open-source-but-not-actually" branding; FSL is more honest about the restriction).
  - **AGPLv3** (rejected — many enterprise legal teams blanket-block AGPL imports; for a `pip install` library, this would tank corporate adoption hard).
  - **Elastic License v2** (rejected — its "no offering as a service" trigger doesn't fire usefully for a library people import; FSL's "Competing Use" definition is the right shape for this product).
  - **PolyForm Small Business / Noncommercial** (rejected — too restrictive for a library; would block legitimate internal corporate use that we want to encourage).
- **Why:**
  - PyCaret is a Python *library* people `pip install`, not an application people deploy. The license has to be permissive enough that enterprise legal review doesn't blanket-block it. FSL passes most filters because it explicitly permits internal commercial use; what it forbids is *competing* commercial use. That's a narrow restriction in practice.
  - The two-year auto-MIT clause is the trust mechanism: every release becomes truly open-source eventually, so the ecosystem doesn't permanently fork. A user who's nervous about the FSL terms can pin to a 2+ year-old version, which is plain MIT.
  - The maintainer is the long-term steward and has stated commercial intent. FSL-1.1-MIT is the most-mainstream, least-adoption-hostile way to retain commercial leverage on the engine.
  - Aligns the engine's posture with the platform. Previously engine was MIT (any use) while platform was MIT-or-BSL — the asymmetry was confusing. Now both prevent direct competing-product hosting; both auto-convert to permissive eventually.
  - Owner answer: "MIT is too free, lets make it more restrictive so if there is commercial angle in this, i as a creator and maintainer benefit from it. ... FSL on engine."

---

## 2026-04-27 (post-shipping · decision 1) · Repo is Claude-Code-first; no CI bot auto-fixes issues

- **Decision:** Add `CLAUDE.md` at the repo root + per-major-directory, plus `.claude/{settings.json, commands/, agents/}`, to make the repo first-class for Claude Code. Contributors clone the repo, run Claude Code in their own checkout (using their own subscription / API key), pick a maintainer-`Approved` issue, and have the agent open a PR. **There is no `ANTHROPIC_API_KEY` in repo secrets and no GitHub Action that auto-fixes issues.** Compute is community-funded by whoever runs the agent.
- **Alternatives:**
  - **GitHub Action with maintainer-paid Anthropic API key, triggered on `Approved` label** (rejected — cost concentrates on the maintainer; opens API-abuse vectors via crafted issue payloads; the maintainer explicitly opted out: "i dont wanna put my own api key for any runners").
  - **Hybrid: action for trusted contributors + local for everyone else** (rejected — the trust gate adds operational complexity for marginal benefit; user explicitly chose pure-local).
- **Why:**
  - Distributes the compute cost across whoever wants to actually fix issues, instead of concentrating on the maintainer.
  - Fixes happen with the contributor's own context window, identity, and judgment — they own the PR they open.
  - The maintainer retains the merge gate. The bottleneck is intentional and is *human review*, not *agent execution*.
  - Owner answer: "everybody woudl do locally and use their own claude. when i m working i m using my own claude code windows. i dont wanna put my own api key for any runners. ... agent should be allowed to touch anything. eventually the right to approve merge to main branch is with me."

---

## 2026-04-24 (session 13 · restructure decision 4) · Product name is "PyCaret"; UI brand is "PyCaret Control Plane"

- **Decision:** The product — library + platform together — is branded **PyCaret**. The web UI's top-level title and marketing surface is **PyCaret Control Plane** (to communicate "this is not just the library, it's the managed platform"). Package names on registries stay simple: `pycaret` on PyPI (engine), `pycaret-server` on PyPI (backend), `@pycaret/ui` on npm (web app). OpenAPI `info.title` = "PyCaret Control Plane" so `/docs` looks like the right product.
- **Alternatives:** Rename the product entirely (`pycaret-platform`, `pycaret-cp`, etc.) — rejected, bad for brand continuity; silo the platform as a sub-brand — rejected, fragments community attention.
- **Why:** Keeps 10 years of PyCaret brand equity while distinguishing the new platform story. Package-name stability matters for PyPI import paths that are scattered across a decade of notebooks; product-name polish matters for the "open-source Databricks/DataRobot" positioning. Owner answer: "PyCaret Control Plane is fine for UI. The name itself is PyCaret only."

## 2026-04-24 (session 13 · restructure decision 3) · LLM router, not a single provider

- **Decision:** Build an `LLMRouter` abstraction in `services/api/pycaret_server/llm/` from day one. Implement **Anthropic (Claude)** and **OpenAI** as the two first-class backends. Every LLM consultation call flows through the router: provider selection driven by `LLMProviderSetting` rows; request shape normalised to chat-completion + tool-use; responses coerced into the `LLMConsultation` schema. Additional providers (Google / Azure / Ollama / custom OpenAI-compatible) are added by implementing one `LLMProvider` subclass.
- **Alternatives:** Ship Claude-only first and "add OpenAI in session 14" (rejected — architectural entrenchment tends to stick; cheaper to do the abstraction up front); pass a raw OpenAI client through (rejected — leaks the provider's quirks into every call site).
- **Why:** The platform is meant to be the open-source choice in an agentic-ML world; not supporting the two dominant LLM providers out of the box is a credibility problem. The abstraction cost is small (one dispatcher class, one `LLMProvider` Protocol, two implementations) and it keeps the LLM layer swappable as provider APIs evolve. Owner answer: "we should have a router that works with claude as well as openai api."

## 2026-04-24 (session 13 · restructure decision 2) · Electron desktop app is V2, not MVP

- **Decision:** Ship the desktop distribution in V2, after: (a) `services/api` is stable, (b) `apps/web` covers all 8 screens, (c) the engine has 4.0.0 on PyPI (not an alpha). The `apps/desktop/` directory is scaffolded now with a README stub explaining the scope, so the structure is locked in but no code is written yet.
- **Alternatives:** Ship Electron in the MVP (rejected — adds signed-installer tooling, per-OS CI, bundled-Python packaging, auto-update infra, all before the core web flow is polished); skip Electron entirely (rejected — a desktop installer is the cleanest "try it in 5 minutes" onboarding for analysts without Docker).
- **Why:** Local dev already works via `uv run pycaret-server serve` + `npm run dev`. Electron is a polish item, not a gating one; doing it in V2 lets the core product stabilise before we spend a session per OS on installers. Owner answer: "Lets roadmap Electron and we will do once our backend, frontend everything is stable, pycaret engine is mature and 4.0 released on pip."

## 2026-04-24 (session 13 · restructure decision 1) · Monorepo restructure — apps / services / packages / infra

- **Decision:** Adopt the canonical monorepo layout from `CONTROL_PLANE_SPEC.md § 19`:
  ```
  apps/            web, desktop (stub)
  services/        api, worker (stub), deployment-runtime (stub)
  packages/        engine, sdk-python (stub), shared-schemas (stub)
  infra/           docker, helm (stub), terraform/{aws,gcp,azure} (stubs)
  docs/            unchanged
  ```
  Concretely: `pycaret/` → `packages/engine/pycaret/`, `pycaret-server/` → `services/api/`, `pycaret-ui/` → `apps/web/`, `docker/` → `infra/docker/`. Root `pyproject.toml` becomes a pure workspace manifest (no package metadata); engine pyproject moves alongside the engine source at `packages/engine/pyproject.toml`.
- **Alternatives:** Keep flat (`pycaret-server`, `pycaret-ui` at root) and add missing pieces as top-level dirs as they arrive (rejected — drifts progressively from spec, every new piece forces a rename discussion); delay restructure until V2 (rejected — restructuring later = more churn, every session adds call sites to update).
- **Why:** "Wash away all the old sins" — the flat layout was an incremental artefact; the canonical structure is what the spec describes and what operators expect when they clone the repo. Python package names are unchanged (`import pycaret` / `import pycaret_server` still work exactly the same), so users + PyPI are unaffected. Notebook users are unaffected. Only the source-tree paths change, and that pain is paid once now instead of distributed across every future session. Owner answer: "Restructure now. … setup a solid foundation for structure now and wash away all the old sins."

---

## 2026-04-23 (session 6 · platform-plan decision 6) · Metrics storage = summary AND per-fold (both, comprehensive)

- **Decision:** Every Run stores two metric representations: (a) `runs.metrics_summary` — leaderboard-shape aggregates (one row per model, `mean_*` / `std_*` columns), (b) `fold_metrics` — per-fold × per-model × per-metric rows (`roughly n_models × n_folds × n_metrics` per Run).
- **Alternatives:** Summary only (smaller DB, but kills variance/stability analysis); per-fold only (forces every leaderboard query to aggregate at read time).
- **Why:** The summary drives the leaderboard screen; the per-fold table unlocks variance-across-folds plots, time-to-train analysis, stability checks, and "is this model truly better than the runner-up within CV noise?" comparisons. Storage cost is trivial relative to the fitted-pipeline pickles. Owner answer: "Both. very comprehensive so value can be realized."

## 2026-04-23 (session 6 · platform-plan decision 5) · Dual-licensed platform packages

- **Decision:** Engine `pycaret` stays MIT. Platform packages (`pycaret-server`, `pycaret-cli`, `pycaret-ui`) are dual-licensed: MIT for self-hosted and internal-enterprise use; Business Source License (BSL 1.1) for offering the platform as a multi-tenant hosted service to third parties. BSL auto-converts to MIT/Apache-2.0 after 3 years. A CLA is added to `CONTRIBUTING.md` for platform-package PRs.
- **Alternatives:** Everything MIT (no commercial-use gate for a future hosted SaaS); AGPL (too aggressive for enterprise adoption); everything BSL (hurts self-hosters' comfort).
- **Why:** Mirrors the posture of Sentry / Cal.com / Supabase / Plausible — credible OSS core + preserved commercial freedom for a future hosted layer. Self-hosters and internal-enterprise deployments are completely unaffected. Owner answer: "Yes."

## 2026-04-23 (session 6 · platform-plan decision 4) · In-house serving system, not MLServer / BentoML

- **Decision:** Platform owns its inference serving. Each deployed Pipeline becomes a `deployments` row with an `endpoint_slug`; `DeploymentRegistry` loads the pickle into the FastAPI process memory and a single catch-all route `POST /api/v1/deployments/{slug}/predict` serves inference. Per-deployment auth modes: `workspace` (JWT), `api-key` (`X-PyCaret-Key` header), `public` (rate-limited, opt-in). Per-deployment metrics: inference count, p50/p95 latency, error rate.
- **Alternatives:** MLServer (V2 protocol, production-grade but heavier dep surface); BentoML (own DSL, lock-in); Seldon-Core (K8s-only); no serving (force users to roll their own).
- **Why:** Owning the serving surface means end-to-end UX consistency and no third-party dep to reason about. V1 is deliberately simple (single-process, in-memory pipeline load); isolation / autoscaling come later. Target users — teams under ~20 — don't need Seldon complexity. Owner answer: "lets build a in house serving system rather than using MLServer or BentoML. no need."

## 2026-04-23 (session 6 · platform-plan decision 3) · Pipelines are workspace-scoped and shareable across projects

- **Decision:** `Pipeline` is a workspace-level object (not project-scoped). Projects reference pipelines via a many-to-many `pipeline_project_links` table. Workspace gets a top-level "Pipelines" screen; Project experiment view has a "Use an existing Pipeline" selector; Deployment is a workspace-level action.
- **Alternatives:** Project-scoped only (simpler, but blocks reuse across related projects); per-user scoping (unnecessary for v1).
- **Why:** Model-registry pattern. A team often has one pipeline ("churn model v2") that multiple projects consume. Owner answer: "Yes" to "do we expose Pipelines as a first-class shareable object across projects?"

## 2026-04-23 (session 6 · platform-plan decision 2) · v1 data-source connectors = CSV upload, S3, Postgres

- **Decision:** v1 ships three connectors — CSV upload (via UI), S3 (read-only: list + sample + load CSV/Parquet), Postgres (read-only: list tables + load). A `DataSourceConnector` ABC is in place from v1 so Snowflake / Google Sheets / MySQL can land later without core changes.
- **Alternatives:** CSV only v1 (too limited given imminent AWS deployment); ship all of Snowflake / BigQuery / GSheets v1 (scope creep).
- **Why:** AWS is the immediate deployment target, so S3 is non-negotiable. Postgres is the most common internal-DB source for analyst workflows. CSV upload covers everything else for quick testing. Owner answer: "for connectors for now lets build few. once everything work locally i will immediately test it by deploying this on AWS."

## 2026-04-23 (session 6 · platform-plan decision 1) · Run notebooks are first-class artifacts

- **Decision:** Every Run persists an artifact bundle: `run.ipynb` (executable, generated from config + event stream), `fitted_pipeline.pkl`, `leaderboard.json`, `events.jsonl`, `preview.html` (pre-rendered). Artifacts are immutable per Run, downloadable, shareable via signed URL, previewable in-app without download. Storage: local disk v1; S3-backed when deployed.
- **Alternatives:** Event-stream replay only (doesn't give users a tangible notebook they can send to a colleague); static HTML only (loses reproducibility).
- **Why:** Users reach for notebooks for sharing, debugging, and reproducibility. A modern SaaS stores these as first-class objects — not just logs. Owner answer: "do what is expected from a modern SaaS."

---

## 2026-04-23 (session 3) · Functional API deleted wholesale — PyCaret 4.0 is OOP-only

- **Decision:** All 5 `pycaret/*/functional.py` files (~11,300 LOC across 145 module-level functions) were deleted. The canonical 4.0 API is `pycaret.tasks.{Task}Experiment(...)`. `set_current_experiment` / `get_current_experiment` / the `ContextVar` state machinery (`pycaret/core/state.py`) were also deleted.
- **Alternatives:** Keep functional as a thin shim layer; preserve 3.x call shape via a wrapper that constructs an `Experiment` internally; provide a deprecation cycle.
- **Why:** The user said it plainly: "nobody will migrate 3→4. 4 in my mind is totally new thing. I really would like to get rid of 90% tech debt now." The functional layer was pure duplication — every function forwarded kwargs to an OOP method while re-declaring the docstring. Keeping it meant carrying 11,300 LOC of pass-through code and an entire class of drift-bugs between `functional.py` and `oop.py` signatures. The OOP cost is exactly one extra line per script; in exchange users get a typed object they can inspect, clone, pickle, pass around, and — critically — use from a React UI / LLM agent without caring about "which experiment is implicitly current."
- **Knock-on deletions:** 41 functional-API-coupled test files (replaced by 4 OOP-native files with 100% pass rate), 6 collapsed task-module `__init__.py`s, the `_CURRENT_EXPERIMENT` reset fixture in `conftest.py`.

## 2026-04-23 (session 3) · `TSForecastingExperiment` → `TimeSeriesExperiment`

- **Decision:** The 3.x class `TSForecastingExperiment` is renamed to `TimeSeriesExperiment` in the 4.0 public API. The old name is *not* aliased — importing it raises `ImportError`.
- **Alternatives:** Keep the 3.x name; add an alias for compat.
- **Why:** 4.0 is a clean break (no migration expected). `TimeSeriesExperiment` matches the task's module name (`pycaret.time_series`) and the pattern of the other 4 task classes. The legacy class `TSForecastingExperiment` still exists inside `pycaret/time_series/forecasting/oop.py` as the delegation target.

## 2026-04-23 (session 3) · Split `Experiment` into `SupervisedExperiment` + `UnsupervisedExperiment`

- **Decision:** Supervised-only verbs (`compare_models`, `tune_model`, `ensemble_model`, `blend_models`, `stack_models`, `calibrate_model`, `finalize_model`, `interpret_model`, `automl`, `get_leaderboard`) moved from the `Experiment` base to a `SupervisedExperiment` subclass. `UnsupervisedExperiment` is the sibling that adds `assign_model`. Task subclasses inherit from the appropriate intermediate.
- **Alternatives:** Keep all verbs on `Experiment` and have unsupervised tasks override with `NotImplementedError`; use a class-level `_supports` registry.
- **Why:** Static typing clarity. A user inspecting `ClusteringExperiment` via IDE autocomplete should see only verbs that work. `NotImplementedError`-at-call-time is a worse UX; discovery in the type system is strictly better.

## 2026-04-22 (session 2) · Engine architecture = `Experiment(BaseEstimator)` + delegation to legacy god-class during migration

- **Decision:** The PyCaret 4.0 engine core is a single `Experiment` class that subclasses `sklearn.base.BaseEstimator`. Task subclasses in `pycaret.tasks.*` pre-configure it for classification/regression/clustering/anomaly/time-series. The legacy `_SupervisedExperiment` god-class is retained as `self._legacy` and every verb delegates to it during the multi-session migration; each verb is progressively rewritten on top of `sklearn.pipeline.Pipeline` + `sklearn.model_selection` and the delegation call is replaced in place.
- **Alternatives:** (a) rewrite every verb at once (too big to land in one session without breaking the golden path); (b) keep functional-only API (rejected — user said revamp); (c) use composition rather than subclassing for `Experiment` (rejected — `BaseEstimator` subclassing gives us clone, repr, get_params, and `__sklearn_tags__` for free).
- **Why:** This pattern lets the notebook golden path keep working at every intermediate commit while the new architecture absorbs responsibilities one at a time. Users/agents who adopt `pycaret.tasks.ClassificationExperiment` today get a proper sklearn-compatible object that returns typed results and emits events — while the internals are still the 3.x implementation underneath.

## 2026-04-22 (session 2) · Event-stream logger in-process, not a tracker adapter

- **Decision:** `pycaret.logging` emits structured `Event` dataclasses through a `BaseLogger` hook surface with `subscribe(callback)` for fan-out. Default `MemoryLogger` keeps events in a thread-safe list and optionally tees to a JSONL file. mlflow/comet/wandb/dagshub stay cut (session 1); if someone wants to tee events to an external tracker in 4.1 they subclass `BaseLogger`.
- **Alternatives:** Python `logging` module with a custom formatter (text-oriented, loses structure); OpenTelemetry traces (heavy dep, overkill); re-add mlflow as a soft extra (explicitly on the kill list).
- **Why:** The React UI plus LLM agents both want structured, subscribable events — not log strings. A dataclass-based stream is the minimum viable surface that works for both consumers.

## 2026-04-22 (session 2) · Every verb returns a typed dataclass, not bare DataFrame / model

- **Decision:** `compare_models` returns `CompareResult(best, models, leaderboard, ranked_ids, events)`. `create_model` returns `CreateResult(pipeline, model_id, metrics, params, events)`. Etc. Notebook users who wrote `best = compare_models()` can reach `best = compare_models().best` or iterate the `CompareResult` directly (it implements `__iter__` / `__getitem__` for drop-in compat with `top3 = compare_models(n_select=3)` list-indexing).
- **Alternatives:** Continue returning bare lists of sklearn estimators; mutate `exp.pull()` as the only way to get metrics.
- **Why:** The UI/agent surface wants a single object whose fields are all independently useful. Breaking the `compare_models() -> list` convention is the least-change path that still gives us structured returns.

## 2026-04-22 · tbats and statsforecast demoted from `timeseries` extra

- **Decision:** Both packages were removed from the `timeseries` extra in `pyproject.toml`. BATS/TBATS model containers in `pycaret/containers/models/time_series.py` now try-import their sktime wrappers and mark themselves `inactive=False` silently if the underlying package is missing.
- **Alternatives:** Pin `numpy<2` in the extras (regresses modernity); keep statsforecast and ship a C-compiler dependency.
- **Why:**
  - `tbats` declares `numpy<2` at runtime, which is incompatible with the NumPy 2.x modernization. Users who specifically want BATS/TBATS can `pip install tbats` manually (and accept the numpy downgrade) — the container code will then light up automatically.
  - `statsforecast` has no prebuilt wheel for Python 3.14 on Windows. It isn't imported anywhere in pycaret source — it was only referenced by container id strings.

## 2026-04-22 · Strip mlflow/boto3 imports from tests rather than skip-gate them

- **Decision:** In `tests/test_{classification,regression,clustering,anomaly}.py`, delete the `MlflowClient`-based test methods outright. In `tests/test_persistence.py`, replace the file with a stub comment (all tests in it were S3/boto3-specific). Delete `tests/test_clustering_engines.py` (sklearn-intelex-only).
- **Alternatives:** Wrap each mlflow/boto3 test in `pytest.importorskip()`.
- **Why:** mlflow and boto3 are on the 4.0 kill list. Skipping would leave dead test code referencing dead features. Clean delete keeps the suite honest about what 4.0 actually ships.

## 2026-04-22 · Python / sklearn floor = 3.11 / sklearn 1.7 (transitional)

- **Decision:** `requires-python = ">=3.11"`; `scikit-learn>=1.7,<1.8`; primary dev = **Python 3.13**. CI matrix: 3.11 / 3.12 / 3.13.
- **Alternatives:** 3.10 floor; pin sklearn to 1.8 and drop `timeseries` extra.
- **Why:** Two real-world constraints discovered during Phase 0:
  - `sktime` (the `timeseries` extra) requires `scikit-learn<1.8`, so a core requirement of `>=1.8` makes the `timeseries` extra unresolvable. Pin is transitional — when sktime declares sklearn 1.8 support, we bump.
  - Python 3.14 introduces PEP 649 deferred annotations, which breaks joblib + cloudpickle pickling (see `thinking/2026-04-22_python314_pep649_blocker.md`). 3.14 stays in the classifiers as aspirational; dev and CI settle on 3.13.

## 2026-04-22 · Python / sklearn initial target (superseded same day)

- **Originally decided:** `requires-python = ">=3.11"`, `scikit-learn>=1.8`, primary dev = 3.14.
- **Superseded by the entry above** after Phase 0 smoke testing surfaced the sktime cap and the 3.14/PEP-649 blocker.

## 2026-04-22 · Build backend = hatchling; env + lock = uv

- **Decision:** Move from `setuptools` backend to `hatchling`; single source of truth is `pyproject.toml`; lockfile = `uv.lock` committed; `setup.cfg` and `MANIFEST.in` removed.
- **Alternatives:** Keep setuptools (minimal churn); `uv_build` backend (too new).
- **Why:** User asked for uv. Hatchling is uv's recommended partner, widely adopted, and eliminates the legacy `setup.cfg` dual-config pattern that's half-broken today.

## 2026-04-22 · Break backward compatibility freely except for the notebook golden path

- **Decision:** Any internal API is fair game. The only stable surface between 3.x and 4.0 is: `setup`, `create_model`, `compare_models`, `tune_model`, `plot_model`, `predict_model`, `save_model`, `load_model`, `finalize_model`, `blend_models`, `stack_models`, `ensemble_model`, `interpret_model` — per module (classification/regression/clustering/anomaly/time_series).
- **Alternatives:** Deprecation cycle with warnings.
- **Why:** 3.x has been unmaintained for ~3 years; there is no active deprecation story to respect. Deprecation shims would reintroduce the tech debt we're removing.

## 2026-04-22 · Cut mlflow/comet/wandb/dagshub; build a lean internal logger

- **Decision:** Remove the entire `pycaret/loggers/` package of external trackers. Introduce `pycaret/logging/` — file + in-memory logger with a JSON event stream, designed to be consumed by the forthcoming React UI and by LLM agents.
- **Alternatives:** Keep mlflow behind an extra.
- **Why:** The user is building the React UI on top and wants the engine to own its event stream. External trackers are out of scope for 4.0; re-add as thin adapters in 4.1 if someone needs them.

## 2026-04-22 · Cut parallel (fugue/dask/ray/distributed) entirely — no replacement

- **Decision:** Delete `pycaret/parallel/`, `pycaret/internal/parallel/`, `parallel_backend` arguments, and all `*_parallel` tests. No replacement.
- **Alternatives:** Hide behind an optional extra.
- **Why:** User: "nobody uses that anyways". Keeping it alive across the sklearn 1.8 upgrade is meaningful cost for ~zero benefit.

## 2026-04-22 · Cut yellowbrick; rewrite plots in Plotly from scratch

- **Decision:** Remove yellowbrick dep, `patches/yellowbrick.py`, `plots/yellowbrick.py`, and the 16 inline yellowbrick imports in `tabular_experiment.py`. Rewrite each plot as a Plotly function in a new `pycaret/plots/` module.
- **Alternatives:** Vendor yellowbrick.
- **Why:** Yellowbrick has not kept pace with sklearn — it's a compat blocker for the 1.8 migration. Plotly rewrites look better, match the React UI design system, and remove a dep with its own dep chain (matplotlib).

## 2026-04-22 · Cut deploy/app/api/dashboard/drift/fairness helpers from the engine

- **Decision:** Remove `create_api`, `create_app`, `create_docker`, `dashboard`, `check_drift`, `check_fairness`, `eda`, `convert_model`, `deploy_model`. Corresponding tests deleted.
- **Alternatives:** Move to separate `pycaret-extras` package.
- **Why:** These pulled in fastapi, uvicorn, gradio, docker, boto3, evidently, fairlearn, ydata-profiling, explainerdashboard, m2cgen — ~10 heavy deps for features that are either UI-duplicated or niche. If anything comes back, it goes in a separate package so core stays lean.

## 2026-12-06 · Text classification on CPU: multilingual-e5-small int8 ONNX, and the `tokenizers` dependency

- **Decision:** Text columns are embedded with `intfloat/multilingual-e5-small` (MIT, 384 dimensions, Spanish and English among ~100 languages), as the int8 ONNX conversion `Xenova/multilingual-e5-small` pinned at commit `761b726d...` (model sha256 `f80102d3...`, tokenizer sha256 `0b44a9d7...`, fetched with `ADD --checksum`, baked in `/opt/models/text`, manifest in `infra/models/text/`). Runs with onnxruntime inside a bounded child process; the derived numeric table goes through the normal tabular ranking. New runtime dependency: `tokenizers>=0.20` (Apache-2.0, Rust wheel, already in `uv.lock` through the engine), imported only by the child process.
- **Alternatives:** paraphrase-multilingual-MiniLM-L12-v2 (older, weaker on classification); LaBSE (larger); sentence-transformers/torch (1-2 GB, kill-listed for the API image); a pure Python XLM-R tokenizer (the precompiled normaliser charsmap cannot be reproduced exactly).
- **Why:** CPU only, small image (+120 MB), permissive licence, exact tokenization. The Xenova repo states no licence of its own (a conversion of the MIT upstream); the MIT text ships next to the files.
