---
name: bank-statement-import
description: "Normalizes CSV, XLSX, MT940, CAMT.053 or Norma 43 statements into one table and verifies the balance. Use it before reconciling."
metadata:
  category: finance
  builtin: "true"
---
# Bank statement import

## When to use it
When a bank statement arrives and must be put in the company standard layout.

## Steps
1. Identify the format and the account (bank, currency, period) from the file; ask if unsure.
2. Map columns to date, reference, description, debit, credit and balance, and remember the mapping per account.
3. Recompute the closing balance as opening plus credits minus debits and compare it with the statement.
4. Flag lines without a date, amounts with two signs, dates outside the period and repeated movements.
5. Deliver the normalized table, the balance check result and the doubtful rows.

## Quality criteria
- The computed balance equals the statement balance or the exact difference is shown.
- No line is dropped without saying so.
- Dates keep the bank format and the stated time zone.

## Limits
It only reads and orders: it does not reconcile, move money or change the original file. If the balance does not match, it stops and says so.
