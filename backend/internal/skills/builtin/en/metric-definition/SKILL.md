---
name: metric-definition
description: "Define a business metric: name, formula, numerator, denominator, filters, grain, source, owner and edge cases. Use it so everyone computes and reads the same number."
metadata:
  category: data
  builtin: "true"
---
# Metric definition

## When to use it
To fix a single definition of a metric before it is used in a report or dashboard.

## Steps
1. Write the name, the business question it answers and the decision it supports.
2. State the exact formula: numerator, denominator, filters, exclusions, unit and time grain.
3. Indicate the data source, the refresh frequency and the person who owns the metric.
4. Document the edge cases (returns, duplicates, time zone changes), a worked example and how it compares with similar metrics.

## Quality criteria
- The formula leaves no ambiguity in period or population.
- The numeric example can be reproduced with the data of the source.
- A person owns the definition and its changes.

## Limits
Leave the definition as a draft for approval by its owner. Do not set targets or thresholds that are not in the data of the task.
