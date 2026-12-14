---
name: exploratory-analysis-plan
description: "Prepare an exploratory analysis: question, data, profiling, hypotheses, visualisations, bias risks and criteria to continue or stop. Use it before modelling or claiming anything about a dataset."
metadata:
  category: data
  builtin: "true"
---
# Exploratory analysis plan

## When to use it
To organise the exploration of a dataset before drawing conclusions or training a model.

## Steps
1. Write the business question, who is asking and which decision depends on the answer.
2. Describe the available data and the initial profiling: rows, period, types, blanks, duplicates, distributions and outliers.
3. List the hypotheses to test, the visualisation or test for each one and the bias risks (selection, survivorship, short period).
4. Define the criterion to continue, reframe or stop, and which data is missing to answer well.

## Quality criteria
- Each hypothesis has a concrete way to be tested with the data.
- Descriptive findings are kept apart from causal conclusions.
- The limitations of the data stay visible.

## Limits
Leave the plan as a draft for review by the person responsible for the analysis. Do not claim causality or figures that the data does not support.
