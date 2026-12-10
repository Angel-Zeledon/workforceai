# TRACKSRV sub-agent common rules (read fully)

Worktree: C:\Users\Jahir\Documents\mymlflow\pycaret\.worktrees\sv2-tracksrv (branch feat/studio-v2-tracksrv).
Always use absolute paths. Design (the contract you implement against):
C:\Users\Jahir\Documents\mymlflow\pycaret\.worktrees\studio-v2\.superpowers\sdd\2026-11-11-studio-v2\design-tracksrv.md
Repo conventions: AGENTS.md / CLAUDE.md in the worktree (`from __future__ import annotations`, absolute imports,
numpydoc short docstrings, TS strict, `@/` alias, `import type`).

LICENSING (hard): do NOT add the `mlflow` package (not even for tests); do NOT copy or adapt code, docs text or UI
from MLflow, W&B, Comet or any product. Write your own implementation from behaviour. Reading public docs to
understand a REST shape is fine; copying prose/code is not. New dependencies only if permissive AND only if the
lead approves (ask in your final report instead of adding).

TESTS AT THE END (owner rule): write thorough tests (pytest / vitest), but do NOT run pytest, tsc, vitest, eslint,
npm or uv locally (the PC has little RAM/disk) and do NOT submit VPS runs. Only cheap static checks:
- Python: `python -I -c "import ast,sys;[ast.parse(open(f,encoding='utf-8').read(),f) for f in sys.argv[1:]]" <files>`
- JSON locales: `python -I -c "import json,sys;[json.load(open(f,encoding='utf-8')) for f in sys.argv[1:]]" <files>`
- No control characters in what you wrote: grep your files for bytes < 0x20 other than \n and \t-indentation.
  Editing tools may turn "\n" inside string literals into real newlines: in Python prefer chr(10) or raw strings.

Product rules: UI bilingual en+es (both locale files, plain words, mirror keys exactly), "?" HelpTip on every new
technical term (<= 320 chars), light + dark (`dark:` variants), usable at 375 px, lucide-react icons, no emojis, no
text glyphs as icons. Spanish error keys must not end in `_many`. No "plan"/"upgrade" wording (licence model;
evaluation accounts have every feature with volume limits). Brand "mymlflow". MLflow is a trademark: refer to it
only descriptively ("compatible with clients that speak the MLflow REST protocol"); never as our feature name.
Backend: every new ApiError code needs an en and es string in apps/web/src/i18n/locales/{en,es}/errors.json
(`codes` object; placeholders may only use params the raise site sends). New REST routes get `summary`/docstring
and their tag; demo accounts blocked from writes (see services/api/pycaret_server/demo.py patterns).

Git: commit only your own files with explicit paths (`git add <paths>`; never `git add -A`/`.`), small commits,
message trailers exactly:
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_014Zif8qPh748YujVcUML2KH
Other agents commit in the same worktree concurrently: if git reports index.lock, wait a few seconds and retry.
Never push, never stash, never reset/checkout files you did not write, never touch other worktrees.
Shared files (errors.json, resources.ts, App.tsx, openapi.py, config.py): make small targeted edits; if an Edit
fails because the file changed, re-read and retry.
Final message: what you built (files), tests written, anything not done, decisions the lead must know. Keep it short.
