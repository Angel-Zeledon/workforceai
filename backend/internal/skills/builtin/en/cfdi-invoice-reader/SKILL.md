---
name: cfdi-invoice-reader
description: "Turns CFDI 4.0 (income, payment 2.0, payroll 1.2) or Facturae files into a table with review flags. Use it when a batch of XML invoices arrives."
metadata:
  category: finance
  builtin: "true"
---
# CFDI to table reader

## When to use it
To move e-invoices into a table that accounting can review and reconcile without retyping.

## Steps
1. Read each XML with the spreadsheet tool and extract UUID, date, issuer and receiver (tax id), CFDI use, payment method and form, currency, subtotal, taxes and total.
2. For a payment complement, list each related document with its previous balance, amount paid and outstanding balance.
3. Check that subtotal plus taxes minus withholdings matches the total and flag differences.
4. Flag duplicates by UUID, dates outside the period, malformed tax ids and currencies other than the period currency.
5. Deliver the table with a "review" column and the reason, and the list of files it could not read.

## Quality criteria
- Every row keeps its source file name.
- Sums match to the cent or the row is flagged.
- No voucher data is corrected: it is only pointed out.

## Limits
It does not query the tax authority or validate the seal: it says validity must be checked on the official portal. It does not post entries or pay. For tax matters, review with your advisor.
