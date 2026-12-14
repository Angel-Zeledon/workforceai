---
name: ticket-export-reader
description: "Reads Zendesk, Freshdesk, ServiceNow or CSV exports into a case table. Use it to analyze or migrate tickets."
metadata:
  category: support
  builtin: "true"
---
# Ticket export reader

## When to use it
When there is a file exported from the ticket system.

## Steps
1. Detect the source and map columns to case, state, priority, dates, channel and category.
2. Compute first response and resolution times.
3. Group the most frequent topics and the cases outside SLA.
4. Flag incomplete rows.

## Quality criteria
- It does not lose rows without saying so.
- Times use the company calendar.

## Limits
It only reads the export; it does not write to the ticket system.
