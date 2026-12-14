# WEBTESTS report

Final on feat/studio-v2-htint (c94a9178), VPS ALL: TSC=0, ESLINT=0, 174/174 files, 1607/1607 tests green.

Real bugs fixed
- Dialog/EventLogDrawer: initial focus could land on a HelpTip "?" (tooltip swallowed Escape). InfoTooltip button now has data-tooltip-trigger; Dialog INITIAL selector and drawer skip it.
- Datasets: empty state showed "Refresh now" to read-only roles.
- CommandPalette: workspace audit log offered to non-admins (now admin/superuser only; new isWorkspaceAdmin ctx + test).
- ModelCard TS error (workspace_id null), unused `_gone` in flowMemory.

Stale tests updated (product behaviour kept)
- Admin hub non-superuser = NotFound page; API-key default scope read; explicit Analyze click in AI consultant; localized 422/409/403 signup text; title brand "Mlflow"; profile link carries ?project; delete via ConfirmDialog (+ admin mock) in pagination; ColumnBoard target row only has the help button; recommendations fixture real rule id; TrainingChart test opens the fake WS; FlowBar six-steps case removed (not mounted).

Left: nothing. Note: grouped local vitest runs fail from load/leak; use VPS.
