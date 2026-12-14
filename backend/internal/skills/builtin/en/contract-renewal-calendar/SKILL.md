---
name: contract-renewal-calendar
description: "Builds the calendar of contract expiries, renewals and notice periods with the clause cited. Use it every month."
metadata:
  category: legal
  builtin: "true"
---
# Renewals and notice calendar

## When to use it
To avoid missing an automatic renewal or a notice period.

## Steps
1. Read the contracts in the repository and extract start date, term, renewal and notice period with the clause.
2. Compute the notice deadline and the expiry date; if the contract is ambiguous, say so.
3. Order by date and flag those needing a decision in the next 120 days.
4. Prepare the reminder to the contract owner.

## Quality criteria
- Each date cites clause and page.
- Doubtful dates are flagged for review.

## Limits
A computed date does not replace reading the contract: confirm with your counsel before acting.
