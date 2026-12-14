---
name: owner-preferences
description: How the owner of the mymlflow/PyCaret Studio project likes to work and communicate
metadata:
  node_type: memory
  type: user
  originSessionId: e217320b-6c73-4e7d-a6c1-bc37b6208905
  modified: 2026-11-12T01:29:14.247Z
---

- Writes in Spanish; reply in Spanish. Code, comments, commits and UI copy in English.
- Wants work parallelised across many small agents ("con agentes en paralelo"), and to be kept informed briefly.
- 2026-11-12: complained the pace was too slow ("duras una eternidad"); chose "more parallel" over dropping reviews. Keep reviews, but run more agents at once and let agents run 2-3 test files concurrently; don't serialise work behind merges when worktrees allow it.
- 2026-11-13: asked to protect token usage with smaller models (hit 5-hour limits twice with ~20 parallel Opus agents). Dispatch subagents with model sonnet by default (reviews, merges, test shards, bounded fixes), haiku for mechanical work; Opus only for genuinely complex tasks, and say so first. 2026-11-15 refinement: "sonnets para lo pequeño y opus pa lo grande" — Sonnet for small/bounded tasks, Opus for big ones (security fixes, multi-file features); still wants many agents in parallel.
- Prefers seeing things: mockups in the browser, the app running on localhost and being logged in/navigated to the right screen (not left at the login page).
- Visual taste: modern, Azure-ML-inspired but not copied, Geist font, line icons (no emojis), labeled navigation, compact pages without giant scrolls.
- Product calls they made: no Google/GitHub/Microsoft sign-in; (2026-11-21 reversal) DO want email identity verification before opening public sign-up, SMTP via Hostinger Mail, fold_groups/GroupKFold support, off-host backups deferred; users must be able to deploy anywhere (Docker/AWS/Azure/GCP/K8s) plus download the raw model; every hyperparameter needs a "?" tooltip (what / range / effect).

- 2026-11-23: very frustrated by confusing UI and by finished work not being deployed. Wants column-first pipeline editing, every step clickable, always knowing where they are (done: ColumnBoard + FlowBar). Deploy finished work promptly, don't let it pile up behind more polish; tab icon must be only the iPhone icon (use new file names, browsers cache icons).

Related: [[studio-v2-effort]]
- 2026-11-30: "usa agentes menos caros para las tareas más simples": Haiku for mechanical work (running/reading tests, small copy/test fixes, simple visual checks, merges), Sonnet only for building features and security reviews, Opus only when truly needed and announced first. Weekly limits were hit twice (11-24, 11-29).
