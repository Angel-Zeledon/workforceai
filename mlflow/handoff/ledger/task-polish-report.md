# Polish round report (branch feat/studio-v2-polish, commit a39a4a4c)

Merged feat/studio-v2-recfix, feat/studio-v2-int5 and feat/studio-v2-int6 (all clean).

## Items
- A done (preflight skips columns already dropped by steps; test_run_preflight)
- B done (pipeline named after the case, ranking metric = case metric for classification/regression/forecast, one-row card actions; tests)
- C done (task names localised via taskPhrase)
- D done (no trophy/"best model"/"ordenados por el motor" when unranked, "Desplegar un modelo" + one-line note; anomaly plot axis/threshold labels localised via plotText.ts; tests)
- E done (one aligned "More +N" item)
- F done (localised KPI names, no raw id under title, header "..." kept with primary action, Impact tab after Summary, Tabs show overflow fade)
- G done (plain step names, no module paths/ids; technical class name only in expandable detail; diagram and Pipeline tab)
- H done (coinciding reference labels merged, mergeLabels)
- I done (report button accessible name starts with visible text)
- J done (sticky Download column borders as inset shadows, z-index, both themes; visual not browser-checked)
- K done (RMSSE definition en+es)
- L done (AI button icon-only on desktop, label on hover/focus, content right padding; visual not browser-checked)
- M done (>=100 shows 2 decimals)
- N done (coded date-column error first; stale tests updated)
- O done (text among numbers: new choice drop_text_target for regression and forecast, allowlisted, popped before engine, validated; fix also in ts_preflight)
- P done (plain parameter names for fix buttons)
- Q done (Data-step button for blocking issues)
- R done (execute defaults to the pipeline dataset; coded 400 without; MCP start_training_run does not use this route)
- S done (name without recipe when the chip is shown; full text kept elsewhere)
- T done (card titles wrap)
- U done, with a limit: Models step says "igual que la base: ya escala" only when column kinds + steps prove it (baseAlreadyScales, conservative: any doubt keeps the old text); results/detail note switches to "base already scales" from the fitted auto_scale stage (empty columns), which is certain. The engine's recipe_scaling_added note itself is unchanged.

## Final verification on a39a4a4c (VPS)
- vpsci ALL: TSC=0, ESLINT=0, 189 files / 1701 tests passed.
- vpspy (brief files + test_recipes_api.py): 29 + 60 (3 skipped) + 14 + 15 + 51 + 7 + 36 + 15 = 227 passed, 3 skipped, 0 failed.

## Not verified
Visual items (J, L, T, tab fade) not checked in a real browser; U's pre-fit decision is only as good as the profile column kinds.
