---
name: agents-by-task-save-tokens
description: Owner wants agents sized to the task to save tokens (cheap models for simple work, Opus only for hard/integration/security)
metadata:
  type: feedback
---

Owner, 2026-12-13: "recuerda usar agentes según la tarea, para ahorrar tokens". This came after the weekly usage limit stopped every agent on 2026-12-09.

**Why:** tokens and the weekly limit are the binding constraint, together with Docker capacity.

**How to apply:**
- Choose the agent's model by task: haiku for mechanical work (renames, docs and i18n fills, log triage, ledger updates); sonnet for normal feature work and fixes; opus only for integration/merges, security-sensitive code (sandboxing, auth, RLS) and cross-cutting design.
- Keep briefs short, and point agents at files instead of pasting content.
- Prefer resuming an agent with SendMessage over spawning a new one.
- Don't spawn agents for checks the controller can run with one command.
- Avoid noisy polling: one monitor per run, long timeouts.

Related: [[owner-preferences]], [[tests-in-docker]]
