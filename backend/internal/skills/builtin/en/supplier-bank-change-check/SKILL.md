---
name: supplier-bank-change-check
description: "Prepares the verification of a supplier bank account change to stop fraud. Use it whenever a supplier asks to change payment details."
metadata:
  category: finance
  builtin: "true"
---
# Supplier bank account change check

## When to use it
Every time a supplier or payee asks to change their account or bank code.

## Steps
1. Record the request: who sent it, by which channel, date, current account and new account.
2. Compare the new account holder with the supplier legal name and tax id in the master.
3. Look for fraud signals: an unusual email, urgency, an account in another country or bank, a request close to a large payment.
4. Prepare the call-back script to a phone number already on file, never the one in the request, and a field to record who confirmed.
5. Leave the case as "pending verification" and notify whoever approves master data changes.

## Quality criteria
- It never uses contact data from the request to verify.
- It records every signal found.
- It never marks as verified without a person confirming.

## Limits
It does not change the account or release payments until an authorized person, other than the requester, confirms the verification.
