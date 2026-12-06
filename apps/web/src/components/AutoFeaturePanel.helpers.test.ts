import { describe, expect, it } from 'vitest';
import type { AutoFeCandidateResult, AutoFeJob, AutoFeResult, PipelineSpecStep } from '@/api/types';
import {
  appendKept,
  canKeep,
  explanationValues,
  formatGain,
  helpfulIds,
  isActive,
  latestFor,
  onnxBlocked,
  progressPercent,
  supportsAutoFe,
} from './AutoFeaturePanel.helpers';

function cand(
  id: string,
  status: AutoFeCandidateResult['status'],
  gain: number | null,
  onnx = true,
): AutoFeCandidateResult {
  return {
    candidate: {
      id,
      kind: 'ratio',
      title: 'ratio',
      columns: ['a', 'b'],
      steps: [],
      new_columns: ['a_div_b'],
      onnx_supported: onnx,
      onnx_reason: onnx ? null : 'no',
      params: { a: 'a', b: 'b' },
    },
    status,
    gain,
    score: gain === null ? null : 0.8 + gain,
    fold_gains: gain === null ? [] : [gain, gain, gain],
    better_folds: 3,
    explanation_code: 'gain_helps',
    explanation: 'x',
    error: null,
  };
}

const RESULT: AutoFeResult = {
  task: 'classification',
  metric: 'roc_auc',
  baseline_score: 0.8,
  baseline_std: 0.01,
  candidates: [cand('c1', 'helps', 0.03), cand('c2', 'neutral', 0.0), cand('c3', 'helps', 0.02, false)],
  combined_ids: ['c1', 'c3'],
  combined_gain: 0.04,
  rows_used: 300,
  rows_total: 300,
  elapsed_seconds: 3,
  stopped_early: false,
  notes: [],
  feature_columns: ['a', 'b'],
};

describe('AutoFeaturePanel helpers', () => {
  it('only classification and regression have a search', () => {
    expect(supportsAutoFe('classification')).toBe(true);
    expect(supportsAutoFe('regression')).toBe(true);
    for (const t of ['time_series', 'clustering', 'anomaly', null, undefined]) {
      expect(supportsAutoFe(t)).toBe(false);
    }
  });

  it('formats gains with a sign and treats tiny ones as zero', () => {
    expect(formatGain(0.0234)).toBe('+0.023');
    expect(formatGain(-0.0041)).toBe('-0.004');
    expect(formatGain(0.0001)).toBe('0.000');
    expect(formatGain(null)).toBe('-');
    expect(formatGain(Number.NaN)).toBe('-');
  });

  it('tracks active jobs and real progress only', () => {
    expect(isActive({ status: 'queued' })).toBe(true);
    expect(isActive({ status: 'running' })).toBe(true);
    expect(isActive({ status: 'succeeded' })).toBe(false);
    expect(isActive(undefined)).toBe(false);
    expect(progressPercent({ done: 3, total: 12, phase: 'candidates' })).toBe(25);
    expect(progressPercent({ done: 0, total: 0, phase: 'queued' })).toBe(0);
    expect(progressPercent({ done: 99, total: 12, phase: 'x' })).toBe(100);
  });

  it('ticks the helpful candidates by default and blocks the unmeasured ones', () => {
    expect(helpfulIds(RESULT)).toEqual(['c1', 'c3']);
    expect(helpfulIds(null)).toEqual([]);
    expect(canKeep(cand('x', 'skipped', null))).toBe(false);
    expect(canKeep(cand('x', 'failed', null))).toBe(false);
    expect(canKeep(cand('x', 'hurts', -0.1))).toBe(true);
  });

  it('names what an ONNX model cannot hold among the ticked ones', () => {
    expect(onnxBlocked(RESULT, new Set(['c1', 'c3']))).toEqual(['c3']);
    expect(onnxBlocked(RESULT, new Set(['c1']))).toEqual([]);
  });

  it('fills the explanation values from measured numbers', () => {
    expect(explanationValues(RESULT.candidates[0]!, 0.8)).toEqual({
      before: '0.800',
      after: '0.830',
      gain: '+0.030',
      better: 3,
      folds: 3,
    });
  });

  it('appends kept steps without repeating an id', () => {
    const have: PipelineSpecStep[] = [
      { id: 's1', type: 'standard_scaler', columns: ['a'], params: {}, enabled: true },
    ];
    const kept: PipelineSpecStep[] = [
      { id: 's1', type: 'x', columns: [], params: {}, enabled: true },
      { id: 'n1', type: 'numeric_combination', columns: ['a', 'b'], params: {}, enabled: true },
    ];
    expect(appendKept(have, kept).map((s) => s.id)).toEqual(['s1', 'n1']);
  });

  it('picks up the latest search of this dataset and target after a reload', () => {
    const job = (id: string, ds: string, target: string) =>
      ({ id, data_source_id: ds, target, status: 'succeeded' }) as AutoFeJob;
    const jobs = [job('j3', 'd2', 'y'), job('j2', 'd1', 'z'), job('j1', 'd1', 'y')];
    expect(latestFor(jobs, 'd1', 'y')?.id).toBe('j1');
    expect(latestFor(jobs, 'd9', 'y')).toBeNull();
    expect(latestFor(undefined, 'd1', 'y')).toBeNull();
    expect(latestFor(jobs, null, 'y')).toBeNull();
  });
});
