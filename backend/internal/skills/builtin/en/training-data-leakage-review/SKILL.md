---
name: training-data-leakage-review
description: "Review data leakage in a training set: variables that contain the future or the target, duplicates across splits, splits without time order and preprocessing done before splitting."
metadata:
  category: data
  builtin: "true"
---
# Training data leakage review

## When to use it
To check that a model's metrics are not inflated by information that will not exist when it is used.

## Steps
1. State the target being predicted, the moment the prediction will be made and the source of each variable.
2. Review each variable: would its value exist at that moment? Mark those that contain the target, derive from it or are recorded afterwards.
3. Review the splits: duplicates or repeated entities between training and test, time order and whether preprocessing (scaling, imputation, selection) was fitted before splitting.
4. Conclude with the leakage risks found, their likely effect on the metrics and how to fix them.

## Quality criteria
- Each suspicious variable cites why it could leak information.
- A confirmed leak is kept apart from a suspicion.
- The proposed fixes can be verified by evaluating again.

## Limits
Work read-only on the shared data and code. Leave the result as a report for the person responsible for the model; do not retrain or change variables.
