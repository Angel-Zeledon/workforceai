---
name: three-way-match
description: "Matches purchase order, receipt and invoice with tolerances and lists the exceptions. Use it before proposing a supplier payment."
metadata:
  category: procurement
  builtin: "true"
---
# Three-way match

## When to use it
Before approving payment of a supplier invoice.

## Steps
1. Gather, for each invoice, its purchase order and its receipt (or delivery note).
2. Compare quantities, unit prices, taxes and total; apply the tolerance set by the company (percentage and amount).
3. Classify each invoice: matches, matches within tolerance, no receipt, no order, price difference, quantity difference or duplicate.
4. Deliver the exceptions table with the difference in amount and who must resolve it (buyer, warehouse or supplier).

## Quality criteria
- No invoice without order or receipt passes as "matches".
- Tolerances are cited, not assumed.
- Every exception has an owner.

## Limits
It does not release or schedule payments and does not change orders or receipts. Whoever registers the invoice is not the one who approves it or pays it.
