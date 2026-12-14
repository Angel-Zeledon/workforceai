export declare const MAX_OPS: number;
export declare const MAX_CELLS: number;
export declare const MAX_SOURCE: number;
export declare function readCells(model: unknown): { id: string; type: 'code' | 'markdown' | 'raw'; source: string }[];
export declare function cleanOp(op: unknown): Record<string, unknown> | null;
export declare function applyOps(
  model: unknown,
  ops: unknown[],
): { applied: number; skipped: number; failed: number[] };
export interface CollabAdapterOptions {
  open: (file: string) => { model: any; widget?: any } | null;
  emit: (type: string, fields: object) => void;
  debounceMs?: number;
  cursorMs?: number;
  document?: Document;
}
export declare function createCollabAdapter(opts: CollabAdapterOptions): {
  read: (file: string) => { id: string; type: 'code' | 'markdown' | 'raw'; source: string }[] | null;
  apply: (file: string, ops: unknown) => { applied: number; skipped: number; failed: number[] } | null;
  watch: (file: string, on: boolean) => boolean;
  mark: (file: string, marks: unknown) => boolean;
  stop: () => void;
};
