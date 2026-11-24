/**
 * The last preflight of the open pipeline. `PreflightPanel` writes it; the
 * Models step and the Train button only read it, so they need no extra props.
 */
import { create } from 'zustand';
import type { PreflightIssue } from '@/api/preflight';

interface PreflightState {
  /** Issues per algorithm of the catalogue (its defaults on this data). */
  suitability: Record<string, PreflightIssue[]>;
  /** Problems that refuse the run. */
  blocks: number;
  set: (next: { suitability: Record<string, PreflightIssue[]>; blocks: number }) => void;
  clear: () => void;
}

const EMPTY = { suitability: {}, blocks: 0 };

export const usePreflightStore = create<PreflightState>((set) => ({
  ...EMPTY,
  set: (next) => set(next),
  clear: () => set(EMPTY),
}));
