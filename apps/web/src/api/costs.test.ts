import { describe, expect, it } from 'vitest';
import { costsApi, formatMoney, periodStart, reproApi } from '@/api/costs';
import { barWidth } from '@/pages/Costs';
import { formatSeeds, isReproPending, shortHash } from '@/components/RunReproCard';
import type { Reproduction } from '@/api/costs';

describe('costs helpers', () => {
  it('starts a month period on the 1st (UTC) and day periods N days back', () => {
    const now = new Date('2026-12-09T15:30:00Z');
    expect(periodStart('month', now)).toBe('2026-12-01T00:00:00.000Z');
    expect(periodStart('days30', now)).toBe('2026-11-09T15:30:00.000Z');
    expect(periodStart('days90', now)).toBe('2026-09-10T15:30:00.000Z');
  });

  it('formats money with the currency code and more decimals for tiny amounts', () => {
    expect(formatMoney(0, 'EUR')).toMatch(/0[.,]00 EUR$/);
    expect(formatMoney(1234.5, 'USD')).toMatch(/1.?234[.,]50 USD$/);
    expect(formatMoney(0.0042, 'USD')).toMatch(/0[.,]0042 USD$/);
  });

  it('clamps the budget bar', () => {
    expect(barWidth(-5)).toBe(0);
    expect(barWidth(Number.NaN)).toBe(0);
    expect(barWidth(42.5)).toBe(42.5);
    expect(barWidth(250)).toBe(100);
  });

  it('builds the CSV url without empty params', () => {
    expect(costsApi.csvUrl('w1', {})).toBe('/workspaces/w1/costs/export.csv');
    expect(costsApi.csvUrl('w1', { start: '2026-12-01T00:00:00.000Z' })).toContain('?start=2026-12-01');
  });

  it('builds environment urls per format', () => {
    expect(reproApi.environmentUrl('r1', 'conda')).toBe('/runs/r1/environment?format=conda');
  });
});

describe('repro helpers', () => {
  it('shortens hashes and drops the sha256 prefix', () => {
    expect(shortHash('sha256:' + 'ab'.repeat(32), 8)).toBe('abababab');
    expect(shortHash(null)).toBe('');
  });

  it('formats seeds by their last key part', () => {
    expect(formatSeeds({ 'setup.session_id': 42, random_state: 7 })).toEqual(['session_id=42', 'random_state=7']);
  });

  it('knows which reproductions are still running', () => {
    const base = { id: 'x', source_run_id: 'r', new_run_id: null, rtol: 1e-6, atol: 1e-9, report: null, created_at: '' };
    expect(isReproPending({ ...base, status: 'running' } as Reproduction)).toBe(true);
    expect(isReproPending({ ...base, status: 'diverged' } as Reproduction)).toBe(false);
  });
});
