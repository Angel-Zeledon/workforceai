# Design: evidence-based confidence for Label & extract (llmconf, BA-P11)

Branch feat/studio-v2-llmconf (from INT20 1a8672bb). Extends `llm_extract` (core/runner/api) and `LabelExtractPanel`.

## Problem
The "confidence" was the number the model says about itself (poorly calibrated, 80-100% even when wrong). Businesses acted on rows marked confident; 20 preview rows give a +-20 point margin.

## How real teams do it
Rule-based validation of the output, a second independent annotator (self-consistency / two-pass agreement) to flag disputed items, and a human review sample to measure real accuracy per confidence bucket (calibration table), as in labeling tools (Label Studio, Prodigy, Snorkel-style QA).

## What we build
- Band per row, never a number: `high` = all checks passed AND second reading agreed; `medium` = checks passed, not cross-checked; `low` = a check failed / undetermined / model hesitated / readings differ; `none` = empty text. The model's own number is kept internally and can only lower a band (`model_hesitant`, below the old floor 0.5).
- (b) Deterministic checks: allowed label/enum, type coercion (`invalid_value:<field>`), extracted text must appear in the text the model read (case/space-insensitive), numbers among the numbers written (decimal point or comma), dates need their day and year written (`not_in_text:<field>`). Checked against the masked text actually sent.
- (a) Agreement: second pass variant "b" (other wording, labels/fields/examples and items in reverse order). The secondary provider does not exist (router has one active setting per workspace) and the provider call takes no temperature, so independence comes from the prompt. Share = `agreement_fraction` at start; default all rows when rows_with_text <= `extract_agreement_auto_rows` (500) else `extract_agreement_sample` (20%); rows already failing a check are skipped; stable random subset (hash of job id) so resume does not repeat or reshuffle. A second pass with no answer counts as "not checked", not as disagreement.
- Cost: preview estimate adds `agreement_tokens_full`; UI shows extra tokens for the chosen share and total before start and suggests the budget. Second-pass tokens go through the same budget / daily cap / pause-resume path (one `run_pass` for both passes).
- (c) Review: queue = every low row + random sample (50 per band, `extract_review_sample`) of high and medium, stable shuffle; only rows in the queue can be reviewed (keeps the sample honest). Verdict right / wrong with the right answer (label from the user's list, or typed field values coerced). Stored in new `llm_extract_jobs.reviews` (JSON, migration a7d3e5f1b2c4). Calibration per band = reviewed, correct, accuracy, 95% Wilson interval; UI sentence "rows marked High were right 94% of the time in 50 reviewed (between 84% and 98%)". Corrections win in the export.
- Output / export: dataset version columns `<p>label|fields`, `<p>confidence_band`, `<p>reasons`, `<p>reviewed`, `<p>undetermined`; `GET /extract-jobs/{id}/export.csv` rebuilds them with reviews applied (the dataset version is not rewritten after review).
- Safety unchanged: the model proposes, our code validates, humans decide; reviewing makes no LLM call; demo accounts blocked (writes under /llm/), viewers cannot review.

## Not built
- Calibrating the threshold with a ground-truth column beyond the existing preview accuracy; per-field bands; a second provider; isotonic recalibration; rewriting the dataset version after reviews; MCP tool.

## Open questions
- Medium is shown when no second reading ran; owner may prefer to force a minimum cross-check share.
