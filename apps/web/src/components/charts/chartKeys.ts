/** Same query key as the model page's own chart, so a chart is fetched once. */
export function trialChartKey(runId: string, trialId: string, kind: string) {
  return ['runs', runId, 'trials', trialId, 'plots', kind] as const;
}
