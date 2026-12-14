/**
 * postMessage protocol between the app page and the JupyterLite page.
 *
 * Shared by both sides (the app imports it through Vite, the notebook origin
 * serves the same file), so the two can never disagree about the wire format.
 * Every message is a plain object `{ ns, v, type, id?, ... }`; anything else
 * is ignored. Requests (app -> notebook) carry an `id`; the notebook answers
 * with `type: "result"` and the same `id`, or announces itself with `ready`.
 */

export const NS = 'pycaret-notebook';
/** 2: request files are named `file` (v1 used `path`, which JupyterLite's own message listener chokes on). */
export const VERSION = 2;

/** Request types the notebook page accepts from the app. */
export const REQUESTS = ['hello', 'load', 'export', 'add-file', 'cells-read', 'cells-apply', 'cells-watch', 'cells-mark'];

/** Messages the notebook page sends on its own (live co-editing): changes and the cursor. */
export const EVENTS = ['cells-changed', 'cursor'];

/** Largest request id the notebook page will echo back. */
export const MAX_ID_LEN = 64;

/** A notebook lives at the drive root with a plain name. */
export const NOTEBOOK_PATH_RE = /^[A-Za-z0-9_][A-Za-z0-9_. -]{0,99}\.ipynb$/;
/** A dataset file at the drive root: no directories, no leading dot. */
export const FILE_NAME_RE = /^[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$/;

/**
 * Size of a string in UTF-8 bytes: the unit the server counts a notebook in
 * (`.length` counts UTF-16 units and undercounts non-ASCII text up to 3x).
 * @param {string} text
 * @returns {number}
 */
export function utf8Length(text) {
  return new TextEncoder().encode(text).length;
}

/**
 * True for a well-formed envelope of this protocol and version.
 * @param {unknown} data
 * @returns {boolean}
 */
export function isEnvelope(data) {
  if (data === null || typeof data !== 'object' || Array.isArray(data)) return false;
  const d = /** @type {Record<string, unknown>} */ (data);
  return d.ns === NS && d.v === VERSION && typeof d.type === 'string';
}

/**
 * Build an envelope.
 * @param {string} type
 * @param {Record<string, unknown>} [fields]
 */
export function makeMessage(type, fields = {}) {
  return { ...fields, ns: NS, v: VERSION, type };
}
