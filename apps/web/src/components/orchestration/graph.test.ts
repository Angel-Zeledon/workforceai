import { describe, expect, it } from 'vitest';
import type { PipelineDefinition, PipelineStep } from '@/api/orchestrationTypes';
import {
  addStep,
  connect,
  disconnect,
  emptySpec,
  foldStatus,
  graphToSpec,
  hasCycle,
  layoutLayers,
  paramText,
  parseParam,
  removeStep,
  specToGraph,
  statusTone,
  uniqueStepId,
  updateStep,
  validateLocal,
  wouldCycle,
  NODE_H,
  NODE_W,
  GAP_X,
} from './graph';
import { starterSpec } from './starter';

const s = (id: string, needs: string[] = [], type = 'validate'): PipelineStep => ({ id, type, needs, params: {} });

describe('layoutLayers', () => {
  it('puts a step one layer after its deepest dependency', () => {
    const l = layoutLayers([s('a'), s('b', ['a']), s('c', ['a']), s('d', ['b', 'c'])]);
    expect(l.layers).toEqual([['a'], ['b', 'c'], ['d']]);
    const d = l.nodes.find((n) => n.id === 'd')!;
    expect(d.x).toBeGreaterThan(l.nodes.find((n) => n.id === 'b')!.x);
    expect(l.edges).toHaveLength(4);
  });

  it('lays out siblings in rows and sizes the canvas', () => {
    const l = layoutLayers([s('a'), s('b'), s('c')]);
    expect(l.layers).toEqual([['a', 'b', 'c']]);
    expect(l.nodes.map((n) => n.row)).toEqual([0, 1, 2]);
    expect(l.height).toBeGreaterThan(3 * NODE_H);
    expect(l.width).toBeGreaterThanOrEqual(NODE_W);
  });

  it('uses the longest chain, not the shortest', () => {
    const l = layoutLayers([s('a'), s('b', ['a']), s('c', ['b', 'a'])]);
    expect(l.layers).toEqual([['a'], ['b'], ['c']]);
    expect(l.width).toBeGreaterThan(3 * NODE_W + 2 * GAP_X);
  });

  it('survives a cycle and an unknown need without throwing', () => {
    expect(() => layoutLayers([s('a', ['b']), s('b', ['a']), s('c', ['zzz'])])).not.toThrow();
    expect(layoutLayers([]).nodes).toEqual([]);
  });
});

describe('edits', () => {
  const base: PipelineDefinition = { ...emptySpec('p'), steps: [s('a'), s('b', ['a'])] };

  it('addStep makes unique ids', () => {
    let spec = addStep(base, 'train');
    spec = addStep(spec, 'train');
    expect(spec.steps.map((x) => x.id)).toEqual(['a', 'b', 'train', 'train_2']);
    expect(uniqueStepId(spec.steps, 'Data Load!')).toMatch(/^[a-z][a-z0-9_]*$/);
  });

  it('removeStep drops the links to the removed step', () => {
    const spec = removeStep(base, 'a');
    expect(spec.steps.map((x) => x.id)).toEqual(['b']);
    expect(spec.steps[0].needs).toEqual([]);
  });

  it('connect adds a link, refuses a cycle, disconnect removes it', () => {
    const three: PipelineDefinition = { ...base, steps: [...base.steps, s('c')] };
    const linked = connect(three, 'b', 'c');
    expect(linked.steps.find((x) => x.id === 'c')!.needs).toEqual(['b']);
    expect(connect(linked, 'c', 'a')).toBe(linked);
    expect(disconnect(linked, 'b', 'c').steps.find((x) => x.id === 'c')!.needs).toEqual([]);
    expect(wouldCycle(linked.steps, 'a', 'a')).toBe(true);
    expect(wouldCycle(linked.steps, 'c', 'a')).toBe(true);
    expect(wouldCycle(linked.steps, 'a', 'c')).toBe(false);
  });

  it('renaming a step follows the links that point at it', () => {
    const spec = updateStep(base, 'a', { id: 'load' });
    expect(spec.steps.find((x) => x.id === 'b')!.needs).toEqual(['load']);
  });

  it('specToGraph / graphToSpec round trip and keep the step fields', () => {
    const spec = starterSpec('x');
    const g = specToGraph(spec);
    expect(g.nodes).toHaveLength(spec.steps.length);
    const back = graphToSpec(spec, g);
    expect(back).toEqual(spec);
    const cut = graphToSpec(spec, { nodes: g.nodes, edges: g.edges.filter((e) => e.to !== 'gate') });
    expect(cut.steps.find((x) => x.id === 'gate')!.needs).toEqual([]);
    expect(cut.steps.find((x) => x.id === 'register')!.when).toBe('{{ steps.gate.output.passed }}');
  });
});

describe('validateLocal', () => {
  it('reports duplicates, unknown needs, unknown types and cycles with server codes', () => {
    const issues = validateLocal(
      { ...emptySpec('p'), steps: [s('a', ['b']), s('b', ['a']), s('a'), s('c', ['nope'], 'weird')] },
      { knownTypes: ['validate'] },
    );
    const codes = issues.map((i) => i.code);
    expect(codes).toContain('pipeline_duplicate_step');
    expect(codes).toContain('pipeline_unknown_need');
    expect(codes).toContain('pipeline_unknown_step_type');
    expect(codes).toContain('pipeline_cycle');
  });

  it('flags a bad id and the step cap, and accepts the starter', () => {
    expect(validateLocal({ ...emptySpec('p'), steps: [s('Bad Id')] }).map((i) => i.code)).toContain('pipeline_invalid_spec');
    expect(validateLocal({ ...emptySpec('p'), steps: [s('a'), s('b')] }, { maxSteps: 1 }).map((i) => i.code)).toContain(
      'pipeline_too_many_steps',
    );
    expect(validateLocal(starterSpec('ok'))).toEqual([]);
  });

  it('hasCycle', () => {
    expect(hasCycle([s('a', ['b']), s('b', ['a'])])).toBe(true);
    expect(hasCycle([s('a'), s('b', ['a'])])).toBe(false);
  });
});

describe('status and params', () => {
  it('maps status to a tone and folds fan-out instances', () => {
    expect(statusTone('failed')).toBe('danger');
    expect(statusTone('cached')).toBe('success');
    expect(statusTone('waiting')).toBe('warn');
    expect(statusTone(undefined)).toBe('neutral');
    expect(foldStatus(['succeeded', 'failed', 'running'])).toBe('failed');
    expect(foldStatus(['succeeded', 'running'])).toBe('running');
    expect(foldStatus(['succeeded', 'cached'])).toBe('succeeded');
    expect(foldStatus([])).toBeUndefined();
  });

  it('paramText / parseParam', () => {
    expect(paramText('x')).toBe('x');
    expect(paramText(3)).toBe('3');
    expect(paramText(undefined)).toBe('');
    expect(parseParam('0.8', 'number')).toBe(0.8);
    expect(parseParam('abc', 'number')).toBe('abc');
    expect(parseParam('true', 'boolean')).toBe(true);
    expect(parseParam('[1,2]', 'list')).toEqual([1, 2]);
    expect(parseParam('{{ params.x }}', 'number')).toBe('{{ params.x }}');
    expect(parseParam('  ', 'string')).toBeUndefined();
  });
});
