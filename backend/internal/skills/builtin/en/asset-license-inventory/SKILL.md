---
name: asset-license-inventory
description: "Reads the asset and license inventory from CSV and detects unused licenses and expiries. Use it every month."
metadata:
  category: it
  builtin: "true"
---
# Asset and license inventory

## When to use it
To control devices and licenses.

## Steps
1. Read the asset, license and assignment CSVs.
2. Cross purchased licenses against assigned ones and recent use.
3. List unused licenses, ownerless devices and warranty or contract expiries within 90 days.
4. Estimate the possible savings.

## Quality criteria
- Each finding cites row and file.
- Savings use contract prices.

## Limits
It does not cancel licenses or retire devices: it informs the owner.
