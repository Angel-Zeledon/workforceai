import { describe, expect, it } from 'vitest';
import type { LineageEdge } from '@/api/types';
import { layoutGraph } from './Lineage';

function edge(id: string, s: string, t: string): LineageEdge {
  return {
    id,
    source: { kind: 'run', id: s },
    target: { kind: 'run', id: t },
    relation: 'produced',
    metadata: null,
    created_at: null,
  };
}

describe('layoutGraph', () => {
  it('levels an acyclic graph from its sources', () => {
    const { nodes } = layoutGraph([edge('1', 'a', 'b'), edge('2', 'b', 'c')]);
    const level = Object.fromEntries(nodes.map((n) => [n.id, n.level]));
    expect(level).toEqual({ a: 0, b: 1, c: 2 });
  });

  it('terminates on a pure cycle (no zero in-degree node)', () => {
    const { nodes, positions } = layoutGraph([
      edge('1', 'a', 'b'),
      edge('2', 'b', 'c'),
      edge('3', 'c', 'a'),
    ]);
    expect(nodes).toHaveLength(3);
    expect(positions.size).toBe(3);
    for (const n of nodes) expect(n.level).toBeLessThan(3);
  });

  it('terminates on a cycle reachable from a source and on self-loops', () => {
    const { nodes } = layoutGraph([
      edge('1', 's', 'a'),
      edge('2', 'a', 'b'),
      edge('3', 'b', 'a'),
      edge('4', 'b', 'b'),
    ]);
    expect(nodes).toHaveLength(3);
    for (const n of nodes) expect(n.level).toBeLessThan(3);
  });
});
