---
name: payment-proposal
description: "Builds a payment proposal with payee list, required signatures and date, without writing to the bank. Use it before each payment run."
metadata:
  category: finance
  builtin: "true"
---
# Payment proposal

## When to use it
Before a payment run to suppliers or third-party payroll.

## Steps
1. Take the already matched and approved invoices with their due date and early payment discount.
2. Order by due date and priority, and compare the total with the day cash position.
3. Review each payee: registered account, no recent account change and no duplicate payments.
4. Determine the required signatures from the amount and the company signing authority matrix.
5. Deliver the proposal with the total, the payees, what is deferred and why.

## Quality criteria
- No payee whose account changed within the policy window passes without a flag.
- Signatures cite the authority matrix applied.
- Preparer and releaser are different people.

## Limits
It does not release, transmit to the bank or change bank data. Release is done by the people with authority, jointly where required.
