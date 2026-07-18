/**
 * `PipelineSpec.dataset_id` points at a `Dataset` snapshot row, not a
 * `DataSource` directly — but the editor needs the raw `DataSource.id`
 * to profile columns and to execute (`PipelineSpecExecuteRequest.data_source_id`).
 * There is no `GET /datasets/:id` endpoint to resolve one from the other.
 * See design doc §2.2 for the full reasoning.
 *
 * Fast path: remember the mapping in `localStorage` the moment we
 * create a spec (we already know the `DataSource` then). Fallback: scan
 * the workspace's data sources and find which one's `Dataset` list
 * contains the target id — used when opening a spec whose mapping isn't
 * cached locally (e.g. after a `localStorage` clear, or a different
 * browser).
 */

import { dataSourcesApi, datasetsApi } from './endpoints';

const KEY_PREFIX = 'pipeline-studio:dataset-to-source:';

function storageKey(datasetId: string): string {
  return `${KEY_PREFIX}${datasetId}`;
}

/** Best-effort — `localStorage` can throw in private-browsing contexts. */
export function rememberDataSourceForDataset(datasetId: string, dataSourceId: string): void {
  try {
    localStorage.setItem(storageKey(datasetId), dataSourceId);
  } catch {
    // Non-fatal: worst case, the next open falls back to the scan below.
  }
}

export function getCachedDataSourceForDataset(datasetId: string): string | null {
  try {
    return localStorage.getItem(storageKey(datasetId));
  } catch {
    return null;
  }
}

/** Resolve a `dataset_id` back to its owning `DataSource.id`. Returns
 *  `null` if no data source in the workspace owns that dataset (e.g. it
 *  was deleted). */
export async function resolveDataSourceForDataset(
  datasetId: string,
  workspaceId: string,
): Promise<string | null> {
  const cached = getCachedDataSourceForDataset(datasetId);
  if (cached) return cached;

  const sources = await dataSourcesApi.list(workspaceId);
  for (const source of sources) {
    const datasets = await datasetsApi.list(source.id);
    if (datasets.some((d) => d.id === datasetId)) {
      rememberDataSourceForDataset(datasetId, source.id);
      return source.id;
    }
  }
  return null;
}
