# Security review: textclf (sv2-textclf, head c3b81ee1 vs main)

Scope: `git diff main...HEAD -- services packages apps/web/src`. The branch contains the merged vision branch (images/*, image_predict, image_sources); only the text parts and shared files were reviewed here (images are for the vision review).

## Embedding child (texts/embed_child.py, texts/service.py)
- Started as `python -I embed_child.py` with a fixed argv, a fresh temp cwd, and an env reduced to PATH/SYSTEMROOT/LD_LIBRARY_PATH + LANG/OMP (no server secrets). Child imports nothing of the server.
- Channel: length-prefixed JSON frames only (no pickle/multiprocessing). Parent reads at most MAX_REPLY_BYTES (8 MB), kills on oversize, and `validate_reply` checks the exact key set, `type(...) is` int/dict/str, id match, n/dim match, base64 alphabet and exact length, finiteness and unit norm before any number is used. Child error codes are mapped through a fixed set; the child never picks a status or message. Ready frame also checked (key set, dim, model sha256 = manifest).
- Limits (Linux): RLIMIT_AS (3 GB default), RLIMIT_CPU, RLIMIT_FSIZE=0, RLIMIT_CORE=0, nice 10, PDEATHSIG, Python socket stubs, `unshare(CLONE_NEWNET)` best effort. Wall-clock watchdog (`threading.Timer` -> kill) per request (60 s batch, 30 s predict), load 90 s; failed/killed child is never reused; idle reap 300 s. Model and tokenizer sha256 verified in the child against the manifest. Documented as containment, not a privilege boundary (no RLIMIT_NPROC/seccomp; netns can fail silently). Acceptable.
- No pickle anywhere in the text path (source scan test exists).

## Text never in logs / jobs
- Job errors store only exception class name (`jobs.py`) or a fixed code+sentence (`features.py:279`); `TextError` messages carry column names, not text. Predict path replaces rows by embeddings before `PredictionLog` and EU record keeping, so prediction logs hold vectors not text.
- Residual: `service.py:277` logs the child stderr tail (traceback lines, 300 chars each) at WARNING; `jobs.py:30`/`features.py:279` log `exc`/traceback. Library errors could in theory echo input (SHOULD).

## clean_text (service.py:437)
- Drops Cf/Cs/Co/Cn/Zl/Zp and non-whitespace Cc (NUL, BEL ...), maps Cc whitespace and Zs to space, collapses spaces, then cuts. The same function is used at training (`features.py:75`) and serving (`predict.py:45`), so train/serve match. Bodies with NUL are also refused earlier by RequestHygieneMiddleware. Minor: \x1c-\x1f and \x85 are dropped (joining words) rather than treated as spaces.

## Caps and authz
- Training prep: editor role (`source_for(write=True)`; strangers get 404), per-user 20/h rate limit, row/class/char/token caps, per-workspace and global embed job caps (429), stalled-job detection, 1 job at a time in the shared executor.
- Predict: max 32 rows x 2000 chars (`texts_from_rows` truncates at 8x before cleaning), tokenizer cut at 128 tokens, admission semaphore (1 + 6 queue) then 429. Members/API keys limited 120/min per user. Public forms: per-IP, per-IP-day, per-form and global limits plus monthly cap, textarea max 2000 chars.
- ONNX export refuses text classifiers (`_refuse_texts`, code `onnx_texts_not_supported`) in both export paths.

## MUST items
1. `services/api/pycaret_server/api/deployments.py:1084-1089` + `:1291` + `texts/service.py:372-376`: a public (auth_mode=public) text deployment is limited only by the generic `public-predict:{deployment}` per-IP count (60 req/min), which is unrelated to the cost of embedding (up to 32 texts x 128 tokens per request, ~seconds of CPU on a 2-thread child), and the admission semaphore is process-global (7 slots for ALL tenants and deployments, one child). One IP (or a few, or several public deployments) can hold all slots and make every other tenant's text deployment answer 429/408. Add a text-specific public limit weighted by number of texts (per IP, and per deployment/workspace), and per-deployment/workspace fairness in `admission()` (or a per-workspace slot cap). Add a test that a second deployment still gets served while the first is flooded.

## SHOULD
- Redact or lower to DEBUG the child stderr tail at `service.py:277`.
- Treat \x1c-\x1f/\x85 as spaces in `clean_text`.
- pytest for the final head (test_texts_api/service, upload_gate, error_codes) was NOT verified per the task report; run before merge.

VERDICT: FIX
