---
name: price-floor-check
description: "Checks a quote price against the current price list and the floor price. Use it before sending a quote."
metadata:
  category: sales
  builtin: "true"
---
# Price list and floor check

## When to use it
When building a quote or approving a discount.

## Steps
1. Take the products, quantities and prices of the quote.
2. Compare each price with the list valid on that date and with the floor.
3. Flag anything under the floor or on an expired list and compute the margin.
4. State whether discount approval is needed.

## Quality criteria
- It cites the list and its validity.
- It never shows a price under the floor as approved.

## Limits
It does not change prices or approve discounts: the owner of the matrix does.
