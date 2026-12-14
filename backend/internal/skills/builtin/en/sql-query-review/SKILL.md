---
name: sql-query-review
description: "Review a read-only SQL query: correctness, join-driven duplication, filters, nulls, performance and readability. Use it before a query feeds a report or a decision."
metadata:
  category: data
  builtin: "true"
---
# SQL query review

## When to use it
To find errors and risks in a query before trusting its result.

## Steps
1. Summarise what the query is meant to answer and the level of detail of each result row.
2. Check the joins (type, keys, row multiplication), the filters (dates, statuses) and the handling of nulls and duplicates.
3. Check the aggregations and their grain, the ordering and limits, and point out obvious performance problems (unneeded columns, functions on filtered columns).
4. Deliver a list of findings by severity, each with the affected line and a suggested version.

## Quality criteria
- Each finding cites the exact part of the query.
- The effect of the error on the result is explained.
- The suggested query keeps the original meaning except for what is corrected.

## Limits
Read-only: do not run statements that modify data, only propose SELECT queries. Leave the review as a draft for whoever wrote the query.
