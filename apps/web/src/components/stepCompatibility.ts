/**
 * Which column kinds a Pipeline Studio step can run on. Mirrors the engine's
 * `TransformStep.accepted_dtypes_for` (the same rule the API enforces with a
 * 422 and the compiler applies by skipping a column), so the editor never
 * offers a step on a column the run would refuse.
 *
 * Shared helper: the step catalog, the column picker and any other editor
 * surface should go through it instead of reading `applicable_dtypes`.
 */

import type { StepCard, StepColumnDtype } from '@/api/types';

/** Column kinds a step may act on; `null` means any kind. */
export type AcceptedKinds = ReadonlySet<StepColumnDtype>;

/**
 * Kinds `card` accepts with `params`, or `null` when it takes any column.
 * Uses the server's `accepted_dtypes` when present, else derives the same
 * rule from `applicable_dtypes` (older servers). Imputation with a
 * mean/median strategy only takes numbers.
 */
export function acceptedKinds(
  card: Pick<StepCard, 'id' | 'applicable_dtypes' | 'accepted_dtypes'>,
  params?: Record<string, unknown>,
): AcceptedKinds | null {
  if (card.id === 'imputation') {
    const strategy = params?.strategy ?? 'mean';
    return new Set<StepColumnDtype>(
      strategy === 'mean' || strategy === 'median'
        ? ['numeric', 'boolean']
        : ['numeric', 'boolean', 'categorical', 'text'],
    );
  }
  const listed = card.accepted_dtypes;
  if (listed && listed.length > 0) {
    return listed.includes('any') ? null : new Set(listed);
  }
  const applicable = card.applicable_dtypes ?? ['any'];
  if (applicable.length === 0 || applicable.includes('any')) return null;
  const out = new Set<StepColumnDtype>(applicable);
  if (out.has('numeric')) out.add('boolean');
  if (out.has('categorical')) {
    out.add('text');
    out.add('boolean');
    out.add('numeric');
  }
  return out;
}

/**
 * Kinds `card` accepts under at least one setting of its parameters (for
 * imputation, the widest strategy). Used where the settings are not chosen
 * yet, so the editor never rules out a step a different setting would allow.
 */
export function acceptedKindsAnyParams(
  card: Pick<StepCard, 'id' | 'applicable_dtypes' | 'accepted_dtypes'>,
): AcceptedKinds | null {
  return acceptedKinds(card, card.id === 'imputation' ? { strategy: 'most_frequent' } : undefined);
}

/** Whether `card` can run on a column of `kind`. */
export function isKindCompatible(
  card: Pick<StepCard, 'id' | 'applicable_dtypes' | 'accepted_dtypes'>,
  kind: string,
  params?: Record<string, unknown>,
): boolean {
  const accepted = acceptedKinds(card, params);
  return accepted === null || accepted.has(kind as StepColumnDtype);
}

interface ColumnLike {
  name: string;
  kind: string;
}

/** The columns `card` can run on. */
export function compatibleColumns<C extends ColumnLike>(
  card: Pick<StepCard, 'id' | 'applicable_dtypes' | 'accepted_dtypes'>,
  columns: readonly C[],
  params?: Record<string, unknown>,
): C[] {
  return columns.filter((c) => isKindCompatible(card, c.kind, params));
}

/** The names in `selected` that `card` cannot run on. */
export function incompatibleSelection(
  card: Pick<StepCard, 'id' | 'applicable_dtypes' | 'accepted_dtypes'>,
  selected: readonly string[],
  columns: readonly ColumnLike[],
  params?: Record<string, unknown>,
): string[] {
  const kinds = new Map(columns.map((c) => [c.name, c.kind]));
  return selected.filter((name) => {
    const kind = kinds.get(name);
    return kind !== undefined && !isKindCompatible(card, kind, params);
  });
}

/**
 * Whether the step is worth offering for a dataset: it takes any column, or
 * at least one column of the dataset is compatible. With no known columns
 * every step is offered.
 */
export function isStepOffered(
  card: Pick<StepCard, 'id' | 'applicable_dtypes' | 'accepted_dtypes'>,
  columns: readonly ColumnLike[],
): boolean {
  if (columns.length === 0) return true;
  if (acceptedKinds(card) === null) return true;
  return columns.some((c) => isKindCompatible(card, c.kind));
}
