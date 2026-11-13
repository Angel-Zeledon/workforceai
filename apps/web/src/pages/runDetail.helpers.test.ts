import { describe, expect, it } from 'vitest';
import { effectiveRunTab, runTabs } from './runDetail.helpers';

describe('run detail tabs', () => {
  it('defaults to Diagnosis for failed runs, Results otherwise', () => {
    const failed = runTabs('failed', true, 3);
    expect(failed.map((t) => t.label)).toEqual([
      'runDetail.tabs.results',
      'runDetail.tabs.diagnosis',
      'runDetail.tabs.request',
    ]);
    expect(effectiveRunTab(null, failed, 'failed')).toBe('insights');
    expect(effectiveRunTab(null, runTabs('running', true, 0), 'running')).toBe('results');
    expect(effectiveRunTab(null, runTabs(undefined, false, 0), undefined)).toBe('results');
  });

  it('follows the run once it loads as failed (no user choice yet)', () => {
    expect(effectiveRunTab(null, runTabs(undefined, false, 0), undefined)).toBe('results');
    expect(effectiveRunTab(null, runTabs('failed', true, 0), 'failed')).toBe('insights');
  });

  it('ignores a stale user tab that no longer exists', () => {
    const tabs = runTabs('running', true, 2);
    expect(effectiveRunTab('promoted', tabs, 'running')).toBe('results');
    expect(effectiveRunTab('request', tabs, 'running')).toBe('request');
  });
});
