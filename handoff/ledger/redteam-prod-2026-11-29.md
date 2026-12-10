# Red team against production (app.mlflow.es), 2026-11-29

Scope: two dedicated test accounts (qa-redteam-{a,b}-71bb1b@example.com, created verified in DB; DELETE at the end), low volume, no load tests (shared VPS). Scripts: scratchpad rt/rt1.py, rt2.py, rt3.py (session scratchpad).

Prod version tested: 20fa74ef (+ LLM endpoints enabled).

## Results
Pass 1 (80 checks): anonymous access 401 everywhere; forged JWTs (alg none, bad signature, garbage) 401; B -> A: 40 read/write probes on workspace, members, projects, data sources, pipelines, runs, trials, downloads, report, plots, impact, promote, deployments, rollback, retrain settings, predict, batch, LLM providers, upload, use-case: all 403/404; A's resources intact; B API key cannot reach A; LLM gateway needs 'llm' scope; LLM provider probe SSRF: metadata IP, loopback (v4/v6/decimal/hex), private ranges, docker names, nip.io rebinding, file://, gopher:// all 422; 100k name 422; 5k api key 422; CORS does not trust other origins; login brute force -> 429 after 4.
Pass 1b (13): exports/batch/LLM provider/upload into A with valid bodies 403/404; binary junk CSV 422; 5000-deep JSON 422; 20k braces 422; 2 MB password 401; traversal file name stored under a UUID path.
Pass 2 (11): refresh token single-use and dead after logout; forgot-password/login/signup do not reveal existing emails; reset tokens refused + rate limited; MCP needs an API key; run events websocket 403 without token; free plan concurrent run cap enforced.

## Findings
1. FIXED in int7 2fc21081 (not yet deployed): no Content-Security-Policy on the app HTML. Added script-src 'self' https://sdk.onvopay.com; object-src 'none'; base-uri 'self'; frame-ancestors 'self'; theme script moved out of inline.
2. LOW (open): data source detail returns its internal storage path (config.path file:///data/artifacts/...) to members. No access impact; hide or keep as is.
3. INFO: validation (400/422) runs before authorization on a few routes (unknown export format, missing body fields): no data leak.
4. MEDIUM (found in code review, not exercised on prod to avoid a DoS on the shared VPS): chart rendering (GET /runs/{r}/trials/{t}/plots/{kind}) holds a DB session (pool 5+10) for the whole render; many concurrent uncached renders by one scripted user could exhaust the pool. Fix in CHARTS branch (release session, 2 s slot wait, per-user cap) -> ships with charts.
5. SHARE review (pre-release) CHANGES: token in logs, render-in-request DoS, row-level charts in public images, misleading copy -> fix round.
6. MEDIUM (confirmed on prod 2026-11-30, 1 request): unauthenticated multipart uploads are read and spooled before auth (FastAPI parses the form before dependencies): a 5 MB body to /data-sources/upload was received and then answered 401. Cap is nginx 70 MB; many parallel requests could fill tmp disk / burn CPU. Fix: UPLOADAUTH (reject before reading the body).
