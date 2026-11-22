/** Spec for a "retrain" schedule: re-run the selected experiment's comparison
 *  plan on that experiment's own data source (never a built-in sample). */
export function buildRetrainSpec(experiment: {
  data_source_id: string | null;
}): Record<string, unknown> {
  const spec: Record<string, unknown> = { plan: "compare" };
  if (experiment.data_source_id)
    spec.data_source_id = experiment.data_source_id;
  return spec;
}
