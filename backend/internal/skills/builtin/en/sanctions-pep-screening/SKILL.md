---
name: sanctions-pep-screening
description: "Checks a customer or supplier against the lists the company loads and never states 'no matches' if there is no list. Use it on onboarding and renewals."
metadata:
  category: compliance
  builtin: "true"
---
# Sanctions and PEP screening

## When to use it
When onboarding or renewing a customer, supplier or payee.

## Steps
1. Verify which sanctions and PEP lists are loaded and their update date.
2. If there are no lists, say screening was not possible and whom to notify.
3. Check name, id and country with exact and approximate matches.
4. Deliver the matches with a confidence level for human review.

## Quality criteria
- It cites list and date of each match.
- It never writes "no matches" without a current list.

## Limits
A match is not a conclusion: a compliance person reviews it.
