---
name: experiment-comparison
description: "Compare model or test experiments: configuration, data, metrics, variation between runs and which to move forward. Use it when choosing between several versions of a model or hypothesis."
metadata:
  category: data
  builtin: "true"
---
# Experiment comparison

## When to use it
To decide with evidence which experiment or version to move forward.

## Steps
1. List the experiments with their configuration, the data used, the date and who ran them.
2. Check that they are comparable: same evaluation data, same metric and same baseline.
3. Compare the metrics with their variation between runs or their confidence interval, and review cost, time and complexity.
4. Recommend which to move forward, what doubts remain and which next experiment would settle them.

## Quality criteria
- A small difference is not presented as a winner if it falls within the variation.
- Each number cites the experiment and the evaluation set.
- What is not comparable is declared.

## Limits
Leave the comparison as a recommendation for the person responsible for the model. Do not run new experiments or change configurations: propose the next step.
