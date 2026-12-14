---
name: atypical-payments-review
description: "Detects repeated payments, off-hours payments, payments to new accounts or round amounts. Use it on statements and payment proposals."
metadata:
  category: finance
  builtin: "true"
---
# Atypical payments review

## When to use it
When reviewing bank movements or a payment proposal before release.

## Steps
1. Take the period movements and the payee history of the last months.
2. Flag repeated payments to the same payee and amount, payments to an account seen for the first time, unusual round amounts and movements outside usual hours.
3. Flag payments near the approval limit and split payments that together exceed it.
4. Order the findings by amount and explain in one sentence why each drew attention.

## Quality criteria
- They are signals, not accusations: the wording makes it clear.
- Each finding cites date, amount and payee.
- It states how many movements were reviewed.

## Limits
It does not block or reverse payments. It hands the list to the responsible person, who decides what to verify.
