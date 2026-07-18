import { afterEach, describe, expect, it, vi } from 'vitest';

const listDataSourcesMock = vi.fn();
const listDatasetsMock = vi.fn();

vi.mock('./endpoints', () => ({
  dataSourcesApi: { list: (id: string) => listDataSourcesMock(id) },
  datasetsApi: { list: (id: string) => listDatasetsMock(id) },
}));

import {
  getCachedDataSourceForDataset,
  rememberDataSourceForDataset,
  resolveDataSourceForDataset,
} from './pipelineDatasetResolver';

afterEach(() => {
  localStorage.clear();
  vi.clearAllMocks();
});

describe('rememberDataSourceForDataset / getCachedDataSourceForDataset', () => {
  it('round-trips through localStorage', () => {
    expect(getCachedDataSourceForDataset('ds-1')).toBeNull();
    rememberDataSourceForDataset('ds-1', 'src-1');
    expect(getCachedDataSourceForDataset('ds-1')).toBe('src-1');
  });
});

describe('resolveDataSourceForDataset', () => {
  it('returns the cached value without hitting the network', async () => {
    rememberDataSourceForDataset('ds-1', 'src-1');
    const result = await resolveDataSourceForDataset('ds-1', 'ws-1');
    expect(result).toBe('src-1');
    expect(listDataSourcesMock).not.toHaveBeenCalled();
  });

  it('scans workspace data sources and caches the match on a hit', async () => {
    listDataSourcesMock.mockResolvedValue([{ id: 'src-a' }, { id: 'src-b' }]);
    listDatasetsMock.mockImplementation((sourceId: string) =>
      Promise.resolve(sourceId === 'src-b' ? [{ id: 'ds-2' }] : [{ id: 'ds-other' }]),
    );
    const result = await resolveDataSourceForDataset('ds-2', 'ws-1');
    expect(result).toBe('src-b');
    expect(getCachedDataSourceForDataset('ds-2')).toBe('src-b');
  });

  it('returns null when no data source owns the dataset', async () => {
    listDataSourcesMock.mockResolvedValue([{ id: 'src-a' }]);
    listDatasetsMock.mockResolvedValue([{ id: 'ds-other' }]);
    const result = await resolveDataSourceForDataset('ds-missing', 'ws-1');
    expect(result).toBeNull();
  });
});
