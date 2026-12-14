---
name: agreements-followup
description: "Turns minutes into agreements with owner and date, and checks overdue commitments between meetings. Use it after each meeting and before the next."
metadata:
  category: management
  builtin: "true"
---
# Agreements follow-up

## When to use it
When closing a management meeting and when preparing the next one.

## Steps
1. Extract each agreement from the minutes with its owner and date; relative dates ("by Friday") are converted to real dates.
2. Flag agreements with no owner or date and suggest whom to ask.
3. Before the next meeting list overdue agreements, those due this week and the completed ones.
4. Prepare the summary to open the meeting with what is pending.

## Quality criteria
- Each agreement cites the minutes sentence it comes from.
- It does not assign owners the minutes do not name.

## Limits
It does not send reminders on its own: it leaves the draft for a person to send.
