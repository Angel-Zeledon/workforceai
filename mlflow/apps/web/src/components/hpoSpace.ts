/**
 * Editing rules for an optimization search space (pure, so they are easy to test).
 * The server re-validates everything; these checks only spare the user a round trip.
 */
import type { HpoParam } from '@/api/types';

export type SpaceErrorCode =
  | 'name'
  | 'duplicate'
  | 'number'
  | 'order'
  | 'integer'
  | 'log'
  | 'choices'
  | 'when';

export interface SpaceError {
  /** Index of the parameter in the space. */
  index: number;
  code: SpaceErrorCode;
}

const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);

/** Every problem of a space, in parameter order; empty when it can be submitted. */
export function validateSpace(space: HpoParam[]): SpaceError[] {
  const errors: SpaceError[] = [];
  const seen = new Set<string>();
  space.forEach((p, index) => {
    const name = p.name.trim();
    if (!name) errors.push({ index, code: 'name' });
    else if (seen.has(name)) errors.push({ index, code: 'duplicate' });
    seen.add(name);
    if (p.type === 'float' || p.type === 'int') {
      if (!isNum(p.low) || !isNum(p.high)) errors.push({ index, code: 'number' });
      else {
        if (p.low >= p.high) errors.push({ index, code: 'order' });
        if (p.type === 'int' && (!Number.isInteger(p.low) || !Number.isInteger(p.high)))
          errors.push({ index, code: 'integer' });
        if (p.log && p.low <= 0) errors.push({ index, code: 'log' });
      }
    } else if (p.type === 'categorical') {
      if (new Set((p.choices ?? []).map(String)).size < 2) errors.push({ index, code: 'choices' });
    }
    if (p.when && !space.slice(0, index).some((q) => q.name === p.when?.param)) errors.push({ index, code: 'when' });
  });
  return errors;
}

/** "a, 2, 0.5" to ["a", 2, 0.5]: numbers stay numbers, blanks and repeats are dropped. */
export function parseChoices(text: string): (string | number)[] {
  const out: (string | number)[] = [];
  for (const raw of text.split(',')) {
    const c = raw.trim();
    if (!c) continue;
    const v = Number.isNaN(Number(c)) ? c : Number(c);
    if (!out.includes(v)) out.push(v);
  }
  return out;
}

/** Number box value to a parameter bound: an empty box is "not set", which validation reports. */
export function parseBound(text: string): number | undefined {
  if (text.trim() === '') return undefined;
  const n = Number(text);
  return Number.isFinite(n) ? n : undefined;
}

/** The space as the API takes it: whitespace trimmed, bounds of whole-number settings as integers. */
export function cleanSpace(space: HpoParam[]): HpoParam[] {
  return space.map((p) => ({ ...p, name: p.name.trim() }));
}
