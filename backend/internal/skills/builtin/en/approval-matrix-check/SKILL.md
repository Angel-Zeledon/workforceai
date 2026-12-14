---
name: approval-matrix-check
description: "Determines who approves a purchase by amount and cost center and shows 'who would approve'. Use it when preparing an order."
metadata:
  category: procurement
  builtin: "true"
---
# Purchasing authority matrix

## When to use it
Before sending a requisition or purchase order for approval.

## Steps
1. Take the amount, cost center, expense type and supplier.
2. Consult the authority matrix and list the approver chain in order.
3. Check none is the requester and warn if someone appears twice.
4. Show the result before sending.

## Quality criteria
- It cites the matrix row applied.
- It never proposes the requester as approver.

## Limits
It does not approve or skip levels. If the matrix does not cover the case, it escalates to procurement.
