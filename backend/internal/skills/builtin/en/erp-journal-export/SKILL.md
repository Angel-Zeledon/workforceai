---
name: erp-journal-export
description: "Prepares journal entries in the import layout of CONTPAQi, Aspel, SAP or NetSuite from invoices or statements. Use it to load entries in batches."
metadata:
  category: finance
  builtin: "true"
---
# Journal entries in ERP format

## When to use it
When entries must be loaded into the accounting system without keying them one by one.

## Steps
1. Confirm the target system, the chart of accounts and the period; use the company template if there is one.
2. Create one entry per document with expense, input VAT, withholding and supplier or bank accounts, per the chart.
3. Check that each entry balances (debits equal credits) and that no account is outside the chart.
4. Deliver the file in the system layout and a review sheet with the entry, its source and the criterion used.

## Quality criteria
- All entries balance and use chart accounts.
- Each line points to its source voucher.
- Assumed accounts are labelled as assumed.

## Limits
It only prepares the file: it does not import or post it. Posting is done by an authorized person, separate from the preparer. It does not decide tax treatment: review with your advisor.
