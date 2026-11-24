/** Rules for an endpoint slug (mirrors `_SLUG_RE` in `api/deployments.py`). */

export const SLUG_RE = /^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$/;

export type SlugProblem = 'short' | 'long' | 'edge' | 'chars';

/** What is wrong with a typed slug, or null when it is acceptable (or empty). */
export function slugProblem(slug: string): SlugProblem | null {
  if (!slug || SLUG_RE.test(slug)) return null;
  if (/[^a-z0-9-]/.test(slug)) return 'chars';
  if (slug.length > 64) return 'long';
  if (/^-|-$/.test(slug)) return 'edge';
  return 'short';
}

/** Typing helper: lowercase, and turn spaces, dots and underscores into dashes. */
export function normalizeSlugInput(raw: string): string {
  return raw.toLowerCase().replace(/[\s_.]+/g, '-');
}

/** `iris` -> `iris-2` -> `iris-3`, kept within 64 characters. */
export function nextFreeSlug(slug: string): string {
  const m = /^(.*?)-(\d+)$/.exec(slug);
  const base = m ? m[1]! : slug;
  const n = m ? Number(m[2]) + 1 : 2;
  const suffix = `-${n}`;
  return `${base.slice(0, 64 - suffix.length).replace(/-+$/, '')}${suffix}`;
}
