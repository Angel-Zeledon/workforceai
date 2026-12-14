---
name: framework-contract-tracking
description: "Tracks consumption, prices and expiry of framework contracts and detects off-contract purchases. Use it every month."
metadata:
  category: procurement
  builtin: "true"
---
# Framework contracts and off-contract purchases

## When to use it
To know how much of each framework contract has been used and what is bought without one.

## Steps
1. Read framework contracts: supplier, prices, ceiling amount and term.
2. Cross the period purchase orders and compute consumption and balance.
3. Detect prices different from the contract, purchases from the same supplier without a contract and contracts about to expire.
4. Deliver the table and the actions for the buyer.

## Quality criteria
- Each difference cites contract and order.
- Expiries use the contract date.

## Limits
It does not renegotiate or cancel contracts: it informs the procurement owner.
