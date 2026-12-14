---
name: data-source-documentation
description: "Document a table or data source: purpose, owner, grain, columns, keys, lineage, load frequency and known uses. Use it so others understand a dataset without asking whoever built it."
metadata:
  category: data
  builtin: "true"
---
# Table or data source documentation

## When to use it
To put in writing what a table or source is and how it is used.

## Steps
1. Summarise the purpose, the owner, the source system and the load frequency.
2. State the grain (what one row represents) and the key that identifies it.
3. Describe each column: exact name, type, meaning, possible values and whether blanks are allowed.
4. Add the lineage (where it comes from and what consumes it), the known constraints and the open questions.

## Quality criteria
- Table and column names are cited exactly as they appear.
- Each column has a meaning a business person can understand.
- Whatever could not be confirmed shows up as an open question, not as a fact.

## Limits
Leave the documentation as a draft for validation by the owner of the dataset. Do not guess the meaning of a column you cannot confirm and do not query data outside your scope.
