/** Column types the interface has a plain name for. */
export const KIND_KEYS = [
  'numeric',
  'categorical',
  'datetime',
  'boolean',
  'text',
  'empty',
  'other',
] as const;
export type KindKey = (typeof KIND_KEYS)[number];

export function kindKey(kind: string): KindKey {
  return KIND_KEYS.find((k) => k === kind) ?? 'other';
}
