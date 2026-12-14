# task td2 report: batch D2 (Spanish translation)

Status: done. 10 of 10 pages translated to apps/site/content/docs/es/guides/.
Branch: feat/studio-v2-td2 in worktree ..\sv2-td2. Commits: 3b2ea54f (data), 26197347 (pipelines, runs), 57e1f5b7 (improve, registry, notebooks), afa49086 (ai-advisor). Not pushed or merged.

Pages: data/add-data, data/connections, data/explore, pipelines/pipeline-studio, pipelines/templates-and-wizard, runs/read-a-run, runs/improve-a-model, models/registry, notebooks-and-analyses, ai-advisor.

Method: Haiku translation guide (spec section 9). Each file stamped with `node scripts/i18n.mjs stamp`. Links kept as English slugs. Anchors use github-slugger form for es headings. UI labels taken from apps/web/src/i18n/locales/es/{data,studio,models,runs}.json where a key existed. Labels with no es key (Connections & secrets, some Plots tabs) were translated by hand and may differ from the app.
Not verified: no build run (per brief). Backend error strings in tables kept in English as literal server output.
i18n status after stamping: no stale D2 pages.
