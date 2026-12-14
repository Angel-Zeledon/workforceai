---
name: schema-change-impact
description: "Prepare a schema change with its impact analysis: what changes, who consumes it, compatibility, migration, tests and rollback plan. Use it before renaming, dropping or changing the type of a column."
metadata:
  category: data
  builtin: "true"
---
# Schema change with impact analysis

## When to use it
To present a change to a table with what it breaks and how it is done safely.

## Steps
1. Describe the exact change: table, columns, types and the reason for the change.
2. List who consumes it (queries, dashboards, models, other tables, teams) according to the available information and mark what could not be verified.
3. Classify compatibility: breaks nothing, breaks some consumers or breaks all of them, and propose the migration plan and the notice dates.
4. Add the prior tests, the proposed window and the rollback plan.

## Quality criteria
- Every known consumer appears with its impact and its owner.
- The rollback plan is concrete, not an intention.
- Unverified consumers are declared as an open risk.

## Limits
Leave the change as a request for review by the data owner and the change board. Do not run statements that modify the schema and do not invent consumers that do not appear in the available information.
