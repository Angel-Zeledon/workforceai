import { describe, expect, it } from 'vitest';
import { computeProgress, trialsRefetchInterval, type ProgressTrial } from './useRunProgress';

const t = (
  model_id: string,
  status: ProgressTrial['status'],
  duration_ms: number | null = null,
  is_baseline = false,
): ProgressTrial => ({ model_id, status, duration_ms, is_baseline });

describe('computeProgress', () => {
  it('has null ETA before the first non-baseline trial finishes', () => {
    const p = computeProgress(
      [t('dummy', 'succeeded', 500, true), t('lr', 'running'), t('rf', 'queued')],
      'running',
    );
    expect(p.etaMs).toBeNull();
    expect(p.total).toBe(3);
    expect(p.finished).toBe(1);
  });

  it('counts k/N over user algorithms only and computes ETA', () => {
    const p = computeProgress(
      [
        t('dummy', 'succeeded', 100, true),
        t('lr', 'succeeded', 2000),
        t('rf', 'running'),
        t('xgb', 'running'),
        t('knn', 'queued'),
      ],
      'running',
    );
    expect(p.algoTotal).toBe(4);
    expect(p.algoIndex).toBe(2);
    expect(p.runningModel).toBe('rf');
    // mean 2000 * 3 remaining / 2 running
    expect(p.etaMs).toBe(3000);
  });

  it('ignores a running baseline in the ETA divisor', () => {
    const p = computeProgress(
      [t('dummy', 'running', null, true), t('lr', 'succeeded', 2000), t('rf', 'running'), t('knn', 'queued')],
      'running',
    );
    // mean 2000 * 2 user remaining (rf, knn) / 1 user running
    expect(p.etaMs).toBe(4000);
  });

  it('ignores a queued baseline in the ETA numerator', () => {
    const p = computeProgress(
      [t('dummy', 'queued', null, true), t('lr', 'succeeded', 1000), t('rf', 'running')],
      'running',
    );
    expect(p.etaMs).toBe(1000);
  });

  it('flags baseline-only running', () => {
    const p = computeProgress([t('dummy', 'running', null, true), t('lr', 'queued')], 'running');
    expect(p.baselineRunning).toBe(true);
    expect(p.runningModel).toBeNull();
    expect(p.algoIndex).toBe(1);
  });
});

describe('trialsRefetchInterval', () => {
  it('keeps polling while the run is pending, even if every trial is terminal', () => {
    expect(trialsRefetchInterval(false)).toBe(1500);
  });

  it('stops once the run is terminal, even with a stale running trial', () => {
    expect(trialsRefetchInterval(true)).toBe(false);
  });
});
