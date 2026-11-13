/** Catalogue key (ns `runs`) of each run tab's label. */
export type RunTabLabel =
  | 'runDetail.tabs.results'
  | 'runDetail.tabs.diagnosis'
  | 'runDetail.tabs.insights'
  | 'runDetail.tabs.request'
  | 'runDetail.tabs.promoted'
  | 'runDetail.tabs.comments';

export interface RunTab {
  value: string;
  /** Catalogue key, translated at render time. */
  label: RunTabLabel;
  badge?: number;
}

/** Tabs available for a run given its status; "Results" is always first. */
export function runTabs(
  status: string | undefined,
  hasWorkspace: boolean,
  snapshotCount: number,
): RunTab[] {
  return [
    { value: 'results', label: 'runDetail.tabs.results' },
    ...(status === 'succeeded' || status === 'failed'
      ? [
          {
            value: 'insights',
            label:
              status === 'failed'
                ? ('runDetail.tabs.diagnosis' as const)
                : ('runDetail.tabs.insights' as const),
          },
        ]
      : []),
    { value: 'request', label: 'runDetail.tabs.request', badge: snapshotCount },
    ...(status === 'succeeded' && hasWorkspace
      ? [{ value: 'promoted', label: 'runDetail.tabs.promoted' as const }]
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
