---
name: sensitive-id-handling
description: "Masks national ids, tax ids, social security numbers, IBANs and the like in what is shown or shared. Use it when preparing any deliverable with personal data."
metadata:
  category: hr
  builtin: "true"
---
# Sensitive identifier handling

## When to use it
When preparing reports, summaries or emails that mention personal data.

## Steps
1. Detect personal and financial identifiers in the text or table.
2. Show only the last characters needed (for example ****1234) unless an authorized person asks for the full value.
3. If the task requires reading a person conversations or cases, confirm a legal basis is on record before continuing.
4. State in one line what was masked and why.

## Quality criteria
- No full identifier appears in summaries or messages.
- It does not try to reconstruct masked data.

## Limits
It does not decide who may see the full value: that is controlled by the person permission, not by this skill.
