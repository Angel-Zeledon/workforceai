---
name: fiscal-id-validation
description: "Checks tax id, regime, postal code and CFDI use (Mexico) or NIF, CIF, NIE and VIES (Spain) for customers and suppliers. Use it on onboarding and before invoicing."
metadata:
  category: finance
  builtin: "true"
---
# Tax identifier validation

## When to use it
When creating or updating a customer or supplier, and before issuing or receiving an invoice.

## Steps
1. Take the onboarding data: legal name, tax id, regime, postal code and intended use.
2. Check the format and check digit for the country; for companies versus individuals tell the tax id lengths apart.
3. Check consistency: regime with CFDI use, postal code with tax address, name as it appears on the registration certificate.
4. List what could not be checked without an official lookup (tax authority list, VIES) and who must do it.
5. Return a traffic light per record: correct, review or invalid, with the reason.

## Quality criteria
- It distinguishes "valid format" from "exists in the official register".
- It never invents missing data.
- Every alert cites the field and the rule.

## Limits
A format check is not a lookup at the tax authority or VIES, and it always says so. It does not change the customer or supplier master. Review doubtful cases with your tax advisor.
