/** Catalogue keys (ns `monitoring`) for the server's `drift_status` buckets. */
export const DRIFT_STATUS_LABEL: Partial<
  Record<string, 'reports.status.none' | 'reports.status.mild' | 'reports.status.moderate' | 'reports.status.severe'>
> = {
  none: 'reports.status.none',
  mild: 'reports.status.mild',
  moderate: 'reports.status.moderate',
  severe: 'reports.status.severe',
};
