---
name: supplier-onboarding-check
description: "Reviews documents, tax validation, sanctions and validity dates of a supplier before onboarding. Use it on every onboarding."
metadata:
  category: procurement
  builtin: "true"
---
# Supplier onboarding and evaluation

## When to use it
Before onboarding or renewing a supplier.

## Steps
1. Gather required documents and their validity (tax certificate, compliance opinion, incorporation deed, insurance).
2. Validate the tax id and cross the name with the sanctions lists the company has loaded.
3. If no list is loaded, say so: do not write "no matches".
4. Deliver a sheet with what is missing, what expires and the screening result.

## Quality criteria
- Every document has a validity date.
- It never declares "clean" without a loaded list.

## Limits
It does not onboard the supplier or change the master: someone other than the requester approves that.
