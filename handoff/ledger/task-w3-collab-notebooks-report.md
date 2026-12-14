# Report: wave 3 package `collab-notebooks` (2026-12-14)

Branch `feat/w3-collab-notebooks`, worktree `.worktrees/w3-collab-notebooks`. Base `feat/studio-v2-int22` (e96d35a25). Decision: `decisions-2026-12-13.md` #2.

## What was built

- **Relay (backend, `services/api/pycaret_server/collab/`, `api/notebook_collab.py`).**
  - A WebSocket room per notebook. Auth is a 60 s HMAC ticket (the notebook-proxy ticket helper, purpose `collab`) sent in the first frame, never in the URL.
  - The server orders, stores and forwards CRDT updates as opaque bytes, so no CRDT library runs on the server and Python gets no new dependency.
  - Per-room lock: each peer sees the same order, and a sequence number N means "you have applied everything up to N".
  - Persistence: append-only `collab_updates` plus `collab_docs` (epoch, next seq, snapshot seq, size). Compaction is client-driven: the server hints on an ack, a client that applied everything up to `upto` sends its full state, and the log prefix becomes one snapshot row. A reset (restore) bumps the epoch, so stale clients start over.
  - Reconnect: the hello carries `since` and `epoch`, and only the missing updates come back. Offline edits are kept and sent whole after reconnecting (Yjs ignores what the server has).
  - Seeding: exactly one editor gets `seed: true` for an empty document (a lease that passes on if the seeder leaves), so a notebook is never seeded twice.
  - Presence: name, colour and role are assigned by the server. Cursor / cell / typing is ephemeral, validated and rate limited.
  - Access is rechecked every 30 s. A revoked user is disconnected, a downgrade applies live, and viewers' updates are refused with `collab_read_only`.
- **Permissions.** `collab/access.py`: project role, lowered (never raised) by `perms.service.level_of(..., "notebook", ...)` through a `try` import of `perm-coherence`. Without that package the project role alone decides. The central RBAC covers the REST routes (tag `notebook-collab`); the socket authorises itself.
- **Browser notebooks (JupyterLite).**
  - `notebook-bridge/collab.js` is a feature-checked adapter on JupyterLab's shared notebook model. New bridge requests are `cells-read|apply|watch|mark`; new page events are `cells-changed|cursor`. `bridgeClient.ts` validates everything the (untrusted) page reports.
  - `collab/bridgeSync.ts` mirrors the page's cells with a shared Yjs document. Operations pushed to the page carry the text they expect (`from`), so a cell the person just typed in is never overwritten. The page's own changes are rebased onto text that arrived meanwhile. Joiners wait for the shared copy before the page is changed.
  - Cells others are in get a coloured tag with the person's name (in the page). A "Live co-editing" toggle sits in the notebook editor. While on, the plain autosave and Save are replaced by versions of the shared document.
- **Any notebook, including server notebooks.** The page `/workspaces/:ws/projects/:p/notebooks/:id/live` ("Co-edit live" in the list) shows the shared cells: text bound to the CRDT with caret preservation, add / move / retype / delete, per-cell presence tags.
- **Comments on cells** (own table `collab_comments`; mentions through the existing resolver, inbox through `activity.emit`).
  - Threads with replies, resolve and reopen, edit by the author, delete by the author or a workspace admin.
  - A comment follows the cell id and keeps the cell's first line as a quote.
  - Open windows are told to refresh.
- **Versions.**
  - `POST .../collab/snapshot` records a notebook version (source `collab`, deduplicated by hash).
  - The oldest editor autosaves after a quiet spell.
  - `POST .../collab/restore` restores a version, resets the log and sends every window back to start from it. Both are audited. The existing versions drawer is reused (it gained an optional `restoreFn`).
- **Evaluation caps** (PlanLimits, PlanLimitsRead, Usage rows): `max_collab_editors` 3 (extra editors join read only, `you.capped`), `max_collab_docs` 5, `max_collab_comments` 200, `max_collab_doc_bytes` 2 MB. Coded 402 / 413 errors with no upgrade wording. Usage rows `collab_docs` and `collab_comments`.
- **Off by default** (`PYCARET_COLLAB_ENABLED`). `/auth/config.collab_enabled` hides the buttons when it is off. Install knobs: `collab_max_peers_per_room` 8, `collab_max_rooms` 50, `collab_max_frame_bytes`, `collab_max_doc_bytes`, `collab_compact_after`, `collab_recheck_seconds`, `collab_autosave_seconds`.
- **Cross-cutting.**
  - en + es UI, 10 "(?)" help entries (`workspace.collab*`), 18 coded errors (6 socket-only, in `_error_codes.EXTRA`), tag `notebook-collab` in OpenAPI and authz, docs guide `guides/live-notebook-editing` (en + es, nav entry), nginx WebSocket location, `Dockerfile.notebooks` copies `collab.js`.

## Migration

`0400a4b39118`, `down_revision = c56ac0cde771` (head of int22 after the merge; it was `18ee2bef8677` before). Note: the brief said "single head on your base": on int22b the head is `18ee2bef8677` (pred_sink), not agents-ship's `0d0593f1f307`. The integrator keeps it linear or adds the wave merge migration.

## Dependencies (for an ADR; the owner decides the `docs/revamp` entry)

| Package | License | Where |
|---|---|---|
| `yjs` ^13.6 | MIT | `apps/web` |
| `lib0` | MIT | transitive of yjs |
| `isomorphic.js` | MIT | transitive of yjs |

No Python dependency. `package-lock.json` gained only these three entries (49 lines).

## Seams and limits

- **perm-coherence** (`feat/w2-perm-coherence`, not on this base): coded against `perms.service.level_of/EDITOR/VIEWER` behind a `try`. Its central path rules already map `/notebooks/{id}/...` to kind `notebook`, so the REST routes are covered once merged. A test pins "a grant can only lower".
- **One API worker.** Rooms live in one process. With several workers, two people on one notebook can land in different rooms (the log is shared, so a reconnect always catches up). `status` reports the room counts. A Redis fan-out is the follow-up if this ever needs scaling.
- **JupyterLite wiring is not verified in a real browser.** The adapter is unit-tested against a fake of JupyterLab's shared model (`cells`, `insertCell`, `deleteCell`, `moveCell`, `changed`, `getId`, `getSource`, `updateSource`). Those names come from the `@jupyter/ydoc` API as I know it, and every call is feature-checked. Whether the real page behaves must be confirmed in prod (open one browser notebook in two sessions). Remote caret positions inside the page's editor are shown as a coloured per-cell tag, not as a caret.
- **A page's own edit racing an incoming edit on the same span** within about 200 ms is combined best-effort (`rebaseSplice`). Edits between people are exact (Yjs). A cell move is delete plus insert, so a concurrent edit of the moved cell can be lost.
- **Server notebooks:** the live view edits the document (cells and text). Running cells stays in JupyterLab / jobs; a saved version is what a notebook job runs. A running JupyterLab session does not receive live edits.
- **Not done from §16:** comments on every registry kind through the entity registry, and the notebook AI assistant (DS-33). They were not in the task I was given; DS-25 is closed only for notebooks.

## Matrix rows

- DS-34 Real-time notebook co-editing: ABSENT to REAL (pending the prod browser check above).
- DS-25 Collaboration (comments, mentions): PARTIAL; notebook cells now covered. Datasets, dashboards, queries, agents, prompts and DAGs are still not (registry-kind comments).
- DS-33 AI assistant inside notebooks: still ABSENT.

## Tests (Docker, `handoff/testrig`)

**Python, `w3-collab-2`:** 180 passed, 0 failed (`test_collab_notebooks.py`, `test_error_codes`, `test_authz_routes`, `test_leader_lock` incl. single-head check, `test_billing`, `test_notebook_management_api`). An earlier run (`w3-collab-1`) had one failing test (usage rows only exist with billing on); the test was rewritten.

**Web: pending: integrated web build.** Per owner, no node Docker runs. Written but not run: vitest `collab/{textdiff,model,provider,bridgeSync}.test.ts`, `components/collab/collab.test.tsx`, `notebooks/collabBridge.test.ts`; typecheck, eslint and the i18n / help coverage tests (en/es parity, tips <= 320 chars) have not been run either.

Merge: `feat/studio-v2-int22` merged (commit 7cf1a5dbe); conflicts only in append-only files (`errors.json`, `help/workspace.json`, `_error_codes.EXTRA`, release notes) and one line of `Notebooks.tsx`, resolved by keeping both. The Python run above was before this merge; it was not rerun.
