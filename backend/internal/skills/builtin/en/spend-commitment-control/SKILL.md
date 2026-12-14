---
name: spend-commitment-control
description: "Controls spend commitment against each cost center budget and evaluates suppliers every month. Use it at month close."
metadata:
  category: procurement
  builtin: "true"
---
# Spend against budget by cost center

## When to use it
To see how much is committed and spent against budget.

## Steps
1. Take the cost center budget and the open orders and invoices of the period.
2. Compute budget, committed, spent and available.
3. Flag centers that would pass their cap with orders in progress and which policy applies (notify, ask approval of the excess or stop).
4. Summarize supplier performance: on-time delivery, quality and price against contract.

## Quality criteria
- Sums match the orders and invoices cited.
- It respects the cap rule chosen by the company.

## Limits
It does not release excesses or cancel orders: whoever approves the excess does.
