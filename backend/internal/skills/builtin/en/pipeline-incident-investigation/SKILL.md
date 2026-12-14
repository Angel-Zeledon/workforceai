---
name: pipeline-incident-investigation
description: "Investigate a data pipeline incident: symptom, time window, affected tables and consumers, probable cause and next step. Use it when a load fails, runs late or delivers wrong data."
metadata:
  category: data
  builtin: "true"
---
# Pipeline incident investigation

## When to use it
To organise the investigation of a load that failed, arrived late or delivered wrong data.

## Steps
1. Describe the symptom: what was expected, what happened, since when and who noticed it.
2. Narrow the time window and list the tables, dashboards and people that consume that data.
3. Walk the pipeline from source to destination and note at each stage the evidence (records, counts, times, messages) that confirms or rules out a cause.
4. Propose the most probable cause, the next verification step, who must be told and how the affected data would be corrected.

## Quality criteria
- Every ruled-out or probable cause carries its evidence.
- What is known is kept apart from what is assumed.
- The scope (which data and which consumers) and the next owner are clear.

## Limits
Investigate read-only: do not restart loads, correct or delete data. Leave corrective actions as a proposal for the on-call person or the owner of the pipeline.
