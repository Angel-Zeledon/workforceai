---
name: incident-runbook
description: "Guides an incident response with the current runbook, records the timeline and prepares the post-mortem. Use it during and after an incident."
metadata:
  category: it
  builtin: "true"
---
# Incident runbooks and on-call

## When to use it
When there is an outage or a security incident.

## Steps
1. Identify the service and find the current runbook; cite its version.
2. Keep the timeline with time, action and owner.
3. Alert the on-call person and the service owners per the runbook.
4. At close, prepare a blameless post-mortem with causes and actions.

## Quality criteria
- The timeline has time and source.
- A security incident is escalated at once.

## Limits
It does not execute actions in production: the on-call person does.
