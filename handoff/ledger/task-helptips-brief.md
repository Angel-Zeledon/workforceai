# HELPTIPS + UNHANDLED MISTAKES, one agent per area (owner, 2026-11-23)
Owner: "I love how the UI turned out; I'd like a (?) in many places that shows a definition on hover. Also keep looking for
mistakes the user can make that we don't handle yet, and show the right correction."

Part 1 - "(?)" definitions. Use `HelpTip` / `WithHelp` (apps/web/src/components/ui/HelpTip.tsx; entries in
apps/web/src/i18n/locales/{en,es}/help/<area>.json with title, body (<= 320 chars), optional example). Put one right after the
visible label wherever a person who is not a data scientist could wonder "what is this / what happens if I change it": page
titles, section headings, table column headers, metrics, statuses, settings, options, buttons with consequences, empty states.
Plain words, one idea, concrete (say what it means for them); es is natural Spanish, not a calque. Don't duplicate a "?" that
already exists on the same label (hyperparameters, step params have one). Not on self-evident things (Name, Delete, Cancel),
never more than one per label, never inside another button/link (invalid HTML), don't break column widths or phone layout.
Shared ML words (accuracy, F1, AUC, overfitting, cross-validation, target, leakage, PSI, drift, ...) go to help/terms.json:
only area DATA adds terms about data, STUDIO about training/validation, RUNS about metrics, DEPLOY about serving/monitoring;
reuse an existing terms.* entry if present; if you need one owned by another area, put it in your own file instead.
No raw English in es. Existing pseudo-locale "no raw literals" tests and a11y tests must keep passing (accessible names
collide: prefer scoping queries over changing meaning).

Part 2 - Unhandled user mistakes. Walk every form, action, URL and state of your area as a careless user: empty/too
long/duplicate/special-character input, wrong type/range, wrong file, deleted/renamed things still referenced, stale tab or
expired session, double click, going back, no permission, no data yet, offline/500/timeout, huge lists, unsupported
combinations of options, actions in the wrong order. For each unhandled case: prevent it up front when possible (disable with the
reason written next to it), else show a message saying what went wrong AND what to do, ideally a button that does it (en+es), using
coded API errors (PyCaretError/ApiError code + params, errors.json, CODED_RAISES; see test_error_codes.py). No raw exception text,
no English-only server text in es, no silent failure, no infinite spinner, no native confirm(). Check the server also
rejects it (never 500). Fix with a test each; rank by likelihood; do the top 10-20. List what you leave.

Rules: worktree given in your prompt; never push; no bare git stash; apps/web/node_modules is a junction (never delete, never npm
install). Edit only your area's files plus your help/<area>.json and errors.json keys (append at the end of their block).
Python: C:\Users\Jahir\Documents\mymlflow\pycaret\.worktrees\sv2-bf2\.venv\Scripts\python.exe with
PYTHONPATH=<wt>\packages\engine;<wt>\services\api (prove imports once). Machine is very low on memory and shared by ~9 agents: one heavy command
at a time, single test files (`npx vitest run <file> --pool=forks --poolOptions.forks.singleFork`), check free RAM first, wait if < 1.2 GB.
Run touched tests, i18n.test.tsx, HelpTip.test.tsx, tsc -b --noEmit, eslint/ruff on touched files. Small commits ending with:
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_014Zif8pEUwJ6TBcJz4vANnG
Report <ledger>/task-<name>-report.md. Final message short: counts of tips, mistakes fixed (one line each), left over, not verified.
