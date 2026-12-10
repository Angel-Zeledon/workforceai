# LLMCONF report: submitted llmconf-py1 and llmconf-ci1, awaiting controller

Branch feat/studio-v2-llmconf, commit c71aeaa8 (from INT20 1a8672bb). Design: design-llmconf.md. Nothing was run locally; no results exist yet, expect small first-run fixes.

## Finding BA-P11 -> change
- Self-reported confidence is no longer shown or exported. Rows get a band (high / medium / low; none = no text) from evidence; the model's number stays internal and can only lower a band (`model_hesitant`).
- (b) Checks (core.py): allowed label/enum, type coercion (`invalid_value:<f>`), extracted text/number/date must appear in the text sent (`not_in_text:<f>`).
- (a) Agreement: second pass variant "b" (other wording, reversed labels/fields/items), `agreement_fraction` at start (default all rows up to 500 rows with text, else 20%), stable random subset, resumable, tokens counted in budget / daily cap; preview estimate and UI show extra tokens before starting. No secondary provider exists and providers take no temperature, so independence is by prompt.
- (c) Review: queue (all low rows + 50 random per high/medium band), right/wrong + right answer, undo, observed accuracy per band with Wilson 95% interval ("High was right 94% in 50 reviewed (84-98%)"), shown in the job card and review panel. Export CSV with band, reasons, reviewed flag, corrections applied.
- Output columns: `<p>label|fields`, `<p>confidence_band`, `<p>reasons`, `<p>reviewed`, `<p>undetermined` (BREAKING rename of `<p>confidence`).
- Migration a7d3e5f1b2c4 (llm_extract_jobs.reviews, down f1a3c5e7b9d2). 5 new error codes en+es. Docs en+es updated, help texts, release-notes block, tests: test_llm_confidence.py (new), test_llm_extract.py (updated), labelExtract.helpers.test.ts.

## Submitted
- llmconf-py1: test_llm_confidence.py, test_llm_extract.py, test_error_codes.py, test_public_api.py
- llmconf-ci1: ALL

## Not done / risks
- No component vitest for ExtractReviewPanel (only helper tests); possible eslint/tsc fixes.
- Review of viewer role (extract_review_read_only) is untested (viewers cannot see jobs anyway).
- Dataset version is not rewritten after reviews; use export.csv.
- Concurrent migrations from other wave-9 branches may also chain on f1a3c5e7b9d2.

## Owner decisions
- "Medium" when no second reading ran; High requires cross-check. Default cross-checks all rows on small data (extra cost ~ one more pass).
- Old checkpointed jobs load (reasons from old `r`), old output columns are replaced on export.
