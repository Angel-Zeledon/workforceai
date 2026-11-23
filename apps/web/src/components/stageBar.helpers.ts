/**
 * Parts of the pipeline editor, in order. They are sub-steps of "Pipeline" in
 * the project flow bar, so their names never repeat that bar's.
 */
export const STAGES = ['columns', 'models', 'review'] as const;
export type StageKey = (typeof STAGES)[number];
export type StageState = 'done' | 'todo' | 'problem';

export interface StageInfo {
  state: StageState;
  /** One short line of what is in it ("5 steps"). */
  summary: string;
}

/** Part named in the URL (`?stage=`); the columns when there is none. */
export function stageFromParam(value: string | null): StageKey {
  return STAGES.find((s) => s === value) ?? 'columns';
}
