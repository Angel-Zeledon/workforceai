import { describe, expect, it } from 'vitest';
import type { GraphEdge, GraphNode } from '@/api/entities';
import { keyOf, layoutGraph } from './lineageLayout';

const n = (id: string, kind = 'run'): GraphNode => ({ kind, id, label: id });
const e = (s: string, t: string): GraphEdge => ({ source: { kind: 'run', id: s }, target: { kind: 'run', id: t }, relation: 'feeds' });

describe('layoutGraph', () => {
  it('puts sources left and what depends on them to the right', () => {
    const { nodes } = layoutGraph([n('a'), n('b'), n('c')], [e('a', 'b'), e('b', 'c')]);
    expect(Object.fromEntries(nodes.map((p) => [p.node.id, p.level]))).toEqual({ a: 0, b: 1, c: 2 });
  });

  it('uses the longest path so a join sits after both of its inputs', () => {
    const { nodes } = layoutGraph([n('a'), n('b'), n('c')], [e('a', 'b'), e('b', 'c'), e('a', 'c')]);
    expect(nodes.find((p) => p.node.id === 'c')!.level).toBe(2);
  });

  it('terminates on cycles, self loops and edges to unknown nodes', () => {
    const lay = layoutGraph([n('a'), n('b')], [e('a', 'b'), e('b', 'a'), e('a', 'a'), e('a', 'ghost')]);
    expect(lay.nodes).toHaveLength(2);
    expect(lay.positions.size).toBe(2);
  });

  it('gives every node its own row inside a level', () => {
    const { nodes } = layoutGraph([n('s'), n('x'), n('y'), n('z')], [e('s', 'x'), e('s', 'y'), e('s', 'z')]);
    const ys = nodes.filter((p) => p.level === 1).map((p) => p.y);
    expect(new Set(ys).size).toBe(3);
  });

  it('handles an empty graph', () => {
    const lay = layoutGraph([], []);
    expect(lay.nodes).toEqual([]);
    expect(lay.height).toBeGreaterThan(0);
    expect(keyOf({ kind: 'run', id: 'a' })).toBe('run:a');
  });
});
