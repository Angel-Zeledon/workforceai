---
name: cash-position-daily
description: "Computes the day cash position from statements, with the balance verified per account and currency. Use it every morning."
metadata:
  category: finance
  builtin: "true"
---
# Daily cash position

## When to use it
Every business day, to know how much cash there is per account and currency before deciding payments.

## Steps
1. Take the previous day statements of each account, in whatever format they arrive.
2. Verify that the closing balance matches the movements and note accounts without a statement.
3. Sum by currency and entity, separating available, held and in-transit balances when the statement distinguishes them.
4. Add the payments and collections already scheduled for today and show the projected position.

## Quality criteria
- Accounts without a statement show as "no data", never as zero.
- Every figure cites its statement.
- Currencies are not mixed without a stated exchange rate.

## Limits
It reports the position; it does not move money or suggest investments. Balances are the bank ones, not an estimate.
