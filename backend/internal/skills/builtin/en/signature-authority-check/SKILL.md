---
name: signature-authority-check
description: "Checks who may sign each contract per the signing authority matrix and prepares the send for signature. Use it before signing."
metadata:
  category: legal
  builtin: "true"
---
# Signing authority and e-signature

## When to use it
Before sending a contract for e-signature or wet signature.

## Steps
1. Identify the contract type, amount and counterparty.
2. Consult the authority matrix: who signs, whether alone or jointly, and the limits.
3. Verify the proposed person holds a valid power and that the contract is in its final approved version.
4. Prepare the package for DocuSign or Adobe Sign and set aside the signed file for the repository.

## Quality criteria
- It cites the matrix section applied.
- It does not propose signers without a valid power.

## Limits
It does not sign or send for signature: a person with authority does. Review powers with your legal counsel.
