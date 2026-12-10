# HT-STUDIO report (branch feat/studio-v2-htstudio)

## Fixed known failing tests
- experiments.i18n.test.tsx (3): test mocks lacked `useProjectAccess` (canEdit false), the "needName" copy became "Missing: ...", and humanised server keys ("Custom flag") were not allowed.
- studio.a11y.test.tsx ExperimentConfigForm: names are the humanised keys now.

## Part 1 - "(?)" tips: 28 entries (6 in terms.json, 22 in studio.json, en + es)
terms: target, cross_validation, train_test_split, fold_strategy, group_folds, random_seed.
studio: task, pipelineData, pipelineVersion, savedVersion, pipelineTemplate, experimentTemplate, setupParams, idLikeColumn,
constantColumn, dateIndex, targetSeries, valuesColumn, columnOperations, preprocessing, modelsStage, reviewStage,
forecastSettings, useGpu, paramMode, algorithms.
Placed in: create-pipeline dialog (task, dataset, target), pipeline templates heading, quick train wizard (template, task,
target), experiment templates form (task, setup params), use-case template cards (target, algorithms, preprocessing),
column board (Values / Steps headers, target, series, date index, ID-like, constant badges), editor (version, unsaved),
Models and Review headings, validation + forecast cards, algorithm card Automatic/Manual, config form (split, preprocessing,
cross-validation sections, strategy, group column, seed, GPU).
Not added on purpose: collapsible Section headers and PreprocCard (inside buttons), page titles (heading names are asserted),
fields that already had a "?" (folds, horizon, tuning trials, hyperparameters).
Shared fix: HelpTip.tsx cast `t` to a plain function type (the TFunction overloads stopped type-checking once the id union grew).

## Part 2 - mistakes handled
1. Pipeline name blank/whitespace: server created "pipeline-studio:" -> coded 422 `pipeline_name_empty` (en+es).
2. Pipeline name > 128 chars (Postgres 500): coded 422 `pipeline_name_too_long` with max/length; cap is 100; clone default name truncated; rename allows the unchanged legacy name.
3. Name with trailing spaces slipped past the duplicate check: trimmed before the 409 check.
4. Create dialog: input maxLength 100 (duplicate, use-template dialogs too); quick train name maxLength 128; experiment template name trimmed + 128.
5. Create dialog: greyed button now says why (name / data source / target).
6. Create dialog: no data source now offers an "Upload a CSV" link; stale error cleared when reopened (reset on open).
Tests: services/api/tests/test_pipeline_name_limits.py (4 + params), PipelineStudioList.test.tsx (new case).

## Left over (ranked)
- Saving from a stale tab silently creates version N+1 on top of someone else's newer one (no "changed elsewhere" prompt).
- Switching task in the quick train wizard clears the template-filled parameters without telling the user.
- Pipeline rename through the editor has no UI; only the API path was hardened.
- Deleted dataset/data source behind an open pipeline relies on the existing generic notice.
- No Spanish pass over server `detail` text of pydantic 422s (generic status sentence is shown).
