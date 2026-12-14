---
name: payroll-file-precheck
description: "Checks the payroll file before paying: bank codes, tax ids, social security numbers, variations and totals. Only for whoever owns payroll."
metadata:
  category: hr
  builtin: "true"
---
# Payroll file pre-check

## When to use it
Before each payroll cut, by the responsible person.

## Steps
1. Validate format and check digit of bank account or IBAN, tax id, national id and social security number on each row.
2. Compare with the previous period: hires, leavers, variations above a defined percentage and duplicate payments.
3. Verify that earnings minus deductions match net pay and the file total.
4. Deliver the list of errors and variations with row and reason, masking identifiers on screen.

## Quality criteria
- Identifiers are shown masked.
- Each finding cites the row and the rule.

## Limits
It does not compute or pay payroll and does not change the file. Only the responsible person sees this result. Legal calculations are reviewed with your advisor.
