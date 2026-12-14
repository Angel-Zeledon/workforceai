/**
 * Smallest single splice that turns `a` into `b`: keep the common prefix and suffix, replace the middle.
 * Used both to write a typed change into a CRDT text (so only the changed span is a CRDT operation) and to
 * describe a change to the notebook page.
 */
export interface Splice {
  /** Index in the old text where the change starts. */
  start: number;
  /** Index in the old text where the replaced span ends (`end - start` characters are removed). */
  end: number;
  /** Text inserted at `start`. */
  text: string;
}

export function diffText(a: string, b: string): Splice | null {
  if (a === b) return null;
  const max = Math.min(a.length, b.length);
  let p = 0;
  while (p < max && a.charCodeAt(p) === b.charCodeAt(p)) p++;
  // Never split a surrogate pair: back off when the match ends inside one.
  if (p > 0 && p < a.length && isHigh(a.charCodeAt(p - 1))) p--;
  let s = 0;
  while (s < max - p && a.charCodeAt(a.length - 1 - s) === b.charCodeAt(b.length - 1 - s)) s++;
  if (s > 0 && isLow(a.charCodeAt(a.length - s))) s--;
  return { start: p, end: a.length - s, text: b.slice(p, b.length - s) };
}

function isHigh(c: number): boolean {
  return c >= 0xd800 && c <= 0xdbff;
}
function isLow(c: number): boolean {
  return c >= 0xdc00 && c <= 0xdfff;
}

export function applySplice(text: string, sp: Splice): string {
  return text.slice(0, sp.start) + sp.text + text.slice(sp.end);
}

/**
 * Rebase `local` (made against some text A) onto a text where `remote` (also made against A) was
 * applied first. Exact when the two spans do not touch; when they overlap the local change is
 * kept at its start, clamped into the new text (the CRDT merge between people is exact: this only
 * covers the person's own page racing a remote edit inside one short window).
 */
export function rebaseSplice(local: Splice, remote: Splice): Splice {
  const shift = remote.text.length - (remote.end - remote.start);
  if (local.end <= remote.start) return local;
  if (local.start >= remote.end) return { start: local.start + shift, end: local.end + shift, text: local.text };
  const start = Math.min(Math.max(local.start, remote.start), remote.start + remote.text.length);
  const removed = Math.max(0, Math.min(local.end, remote.end) - Math.max(local.start, remote.start));
  return { start, end: start + Math.min(removed, remote.text.length - (start - remote.start)), text: local.text };
}
