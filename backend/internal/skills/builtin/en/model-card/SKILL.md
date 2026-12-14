---
name: model-card
description: "Document a model in a card: purpose, training data, metrics per segment, limits, risks, intended use and owner. Use it when delivering a model or reviewing one."
metadata:
  category: data
  builtin: "true"
---
# Model card

## When to use it
To put in writing what a model does, what it was trained on and where it must not be used.

## Steps
1. Describe the purpose, the intended use, the unintended uses, the version and the person responsible.
2. Summarise the training and evaluation data: origin, period, size, splits and exclusions.
3. Report the overall metrics and those per relevant segment, with the evaluation method and the comparison against a baseline.
4. State the limits, the known biases or risks, the monitoring conditions (drift, retraining) and the plan if the model fails.

## Quality criteria
- Metrics cite the dataset and the method used to compute them.
- Limits and unintended uses are written clearly.
- There is an owner and a review date.

## Limits
Leave the card as a draft for review by the person responsible for the model. Do not invent metrics or declare the model fair or safe: report only what was measured.
