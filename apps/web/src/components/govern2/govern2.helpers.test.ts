import { describe, expect, it } from 'vitest';
import type { ColumnLineage } from '@/api/govern2';
import {
  EMPTY_CATALOG_FORM,
  EMPTY_SINK_FORM,
  REGISTRY_EVENTS,
  CI_EVENTS,
  aliasProblem,
  buildCatalogBody,
  buildSinkBody,
  bundleFileName,
  catalogFormValid,
  columnPaths,
  isCommitSha,
  sinkFormValid,
  trustTone,
  validationTone,
} from './govern2.helpers';

describe('events', () => {
  it('lists the seven registry events and CI events are a subset', () => {
    expect(REGISTRY_EVENTS).toHaveLength(7);
    for (const e of CI_EVENTS) expect(REGISTRY_EVENTS).toContain(e);
  });
});

describe('aliasProblem', () => {
  it('flags empty, reserved and long names', () => {
    expect(aliasProblem('  ')).toBe('empty');
    expect(aliasProblem('latest')).toBe('reserved');
    expect(aliasProblem('V12')).toBe('reserved');
    expect(aliasProblem('x'.repeat(257))).toBe('long');
    expect(aliasProblem('champion')).toBeNull();
  });
});

describe('isCommitSha', () => {
  it('accepts 7 to 64 hex characters only', () => {
    expect(isCommitSha('abc1234')).toBe(true);
    expect(isCommitSha('abc123')).toBe(false);
    expect(isCommitSha('zzzzzzzz')).toBe(false);
  });
});

describe('tones', () => {
  it('maps trust and validation', () => {
    expect(trustTone('unknown')).toBe('danger');
    expect(trustTone('trusted')).toBe('success');
    expect(validationTone('requested')).toBe('warn');
    expect(validationTone('none')).toBe('neutral');
  });
});

describe('audit sink form', () => {
  it('validates per kind and builds the body', () => {
    expect(sinkFormValid(EMPTY_SINK_FORM)).toBe(false);
    const sys = { ...EMPTY_SINK_FORM, name: 'siem', host: 'log.example.com' };
    expect(sinkFormValid(sys)).toBe(true);
    expect(buildSinkBody(sys).config).toEqual({ host: 'log.example.com', port: 514, protocol: 'udp' });
    const http = { ...EMPTY_SINK_FORM, kind: 'http' as const, name: 'h', url: 'https://x.example.com/in', token: ' t ' };
    expect(buildSinkBody(http).secret).toBe('t');
    const s3 = {
      ...EMPTY_SINK_FORM,
      kind: 's3' as const,
      name: 'w',
      bucket: 'b',
      accessKeyId: 'k',
      secretAccessKey: 's',
    };
    expect(sinkFormValid(s3)).toBe(true);
    expect(buildSinkBody(s3).secret).toEqual({ access_key_id: 'k', secret_access_key: 's' });
    expect(sinkFormValid({ ...s3, retentionDays: '0' })).toBe(false);
  });
});

describe('catalog form', () => {
  it('requires https and builds config per kind', () => {
    const uc = { ...EMPTY_CATALOG_FORM, name: 'uc', host: 'https://adb.example.com', catalog: 'c', schema: 's', secret: 'tok' };
    expect(catalogFormValid(uc)).toBe(true);
    expect(catalogFormValid({ ...uc, host: 'http://adb.example.com' })).toBe(false);
    expect(buildCatalogBody(uc).config).toEqual({ host: 'https://adb.example.com', catalog: 'c', schema: 's' });
    const pv = { ...EMPTY_CATALOG_FORM, kind: 'purview' as const, name: 'p', endpoint: 'https://p.example.com', tenantId: 't', clientId: 'c', secret: 's' };
    expect(buildCatalogBody(pv).config).toEqual({ endpoint: 'https://p.example.com', tenant_id: 't', client_id: 'c' });
  });
});

describe('columnPaths', () => {
  it('follows steps to the model and marks dropped columns', () => {
    const lineage: ColumnLineage = {
      nodes: [
        { id: 'a', name: 'age', stage: 'source', dtype: 'int' },
        { id: 'b', name: 'city', stage: 'source' },
        { id: 'y', name: 'label', stage: 'source' },
        { id: 'a2', name: 'age', stage: 'derived' },
        { id: 'p', name: 'prediction', stage: 'prediction' },
      ],
      edges: [
        { source: 'a', target: 'a2', relation: 'scale' },
        { source: 'a2', target: 'p', relation: 'model_input' },
        { source: 'y', target: 'p', relation: 'target' },
      ],
      inputs: ['age'],
      dropped: ['city'],
      target: 'label',
      dataset_id: null,
      notes: [],
      truncated: false,
    };
    const rows = Object.fromEntries(columnPaths(lineage).map((r) => [r.column, r]));
    expect(rows.age).toMatchObject({ steps: ['scale'], reachesModel: true, dtype: 'int' });
    expect(rows.city).toMatchObject({ reachesModel: false });
    expect(rows.label?.isTarget).toBe(true);
  });
});

describe('bundleFileName', () => {
  it('makes a safe file name', () => {
    expect(bundleFileName('My model/1', 3)).toBe('My_model_1-v3.mlbundle.zip');
  });
});
