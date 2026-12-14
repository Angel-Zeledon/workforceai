---
name: data-quality-review
description: "Review the quality of a dataset: completeness, uniqueness, validity, consistency and freshness, with prioritised findings. Use it before other teams consume a table or a source."
metadata:
  category: data
  builtin: "true"
---
# Dataset quality review

## When to use it
To know whether a table or source can be trusted before it is used or published.

## Steps
1. Identify the dataset: owner, grain, what it is used for and which decision it feeds.
2. Check the quality dimensions: completeness (blanks), uniqueness (duplicates and key), validity (format and ranges), consistency (across tables or sources), freshness (last load against what is expected) and volume (change against history).
3. For each finding state the column, how many records it affects according to the available data, its severity and the likely impact on whoever consumes it.
4. Propose recurring checks: the rule, the threshold, who gets the alert and what to do with doubtful records.

## Quality criteria
- Each finding cites a column and evidence; no conclusion without data.
- Severity is justified by how the dataset is used, not by the number of rows.
- The proposed checks can be automated and have a person in charge.

## Limits
Work read-only: do not fix, delete or reload data. Leave the report as a draft for the person responsible for the dataset. Do not invent record counts that are not known.
