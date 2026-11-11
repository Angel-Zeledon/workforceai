export interface RunTab {
  value: string;
  label: string;
  badge?: number;
}

/** Tabs available for a run given its status; "Results" is always first. */
export function runTabs(
  status: string | undefined,
  hasWorkspace: boolean,
  snapshotCount: number,
): RunTab[] {
  return [
    { value: 'results', label: 'Results' },
    ...(status === 'succeeded' || status === 'failed'
      ? [{ value: 'insights', label: status === 'failed' ? 'Diagnosis' : 'AI insights' }]
      : []),
    { value: 'request', label: 'Request snapshot', badge: snapshotCount },
    ...(status === 'succeeded' && hasWorkspace
      ? [{ value: 'promoted', label: 'Promoted versions' }]
      : []),
  ];
}

/**
 * The tab to show: the user's choice if it still exists, otherwise the
 * default (Diagnosis for failed runs, Results for everything else).
 */
export function effectiveRunTab(
  userTab: string | null,
  tabs: RunTab[],
  status: string | undefined,
): string {
  if (userTab && tabs.some((t) => t.value === userTab)) return userTab;
  return status === 'failed' ? 'insights' : 'results';
}
