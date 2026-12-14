/**
 * Pure logic of the portal: which app was chosen last, and whether the page
 * should send the visitor straight there. No DOM access here (the storage is
 * passed in), so `node --test` covers it.
 */

export const APPS = ['office', 'labs'];
export const LAST_KEY = 'mymlflow.portal.last';
export const AUTO_KEY = 'mymlflow.portal.auto';

/** @param {unknown} v @returns {v is 'office' | 'labs'} */
export function isApp(v) {
  return typeof v === 'string' && APPS.includes(v);
}

/** Reads the saved choice; never throws (storage can be blocked). */
export function readChoice(storage) {
  try {
    const last = storage.getItem(LAST_KEY);
    return { last: isApp(last) ? last : null, auto: storage.getItem(AUTO_KEY) === '1' };
  } catch {
    return { last: null, auto: false };
  }
}

/** Saves the choice (best effort). */
export function saveLast(storage, app) {
  if (!isApp(app)) return;
  try {
    storage.setItem(LAST_KEY, app);
  } catch {
    /* storage blocked: the portal still works, it just does not remember */
  }
}

export function saveAuto(storage, auto) {
  try {
    if (auto) storage.setItem(AUTO_KEY, '1');
    else storage.removeItem(AUTO_KEY);
  } catch {
    /* ignore */
  }
}

/** True when the query string carries `choose=1` (the way back to the portal). */
export function wantsChooser(search) {
  try {
    return new URLSearchParams(search ?? '').get('choose') === '1';
  } catch {
    return false;
  }
}

/**
 * What to do on load. Redirect only when the visitor ticked "go straight
 * next time", a valid last app is saved and `?choose=1` is absent.
 * @returns {{ action: 'redirect', app: 'office' | 'labs' } | { action: 'show', last: 'office' | 'labs' | null }}
 */
export function decide({ search, last, auto }) {
  const valid = isApp(last) ? last : null;
  if (auto && valid && !wantsChooser(search)) return { action: 'redirect', app: valid };
  return { action: 'show', last: valid };
}

/** The app the highlighted "Enter" button points to: the last one used, else Office (the main product). */
export function entryApp(last) {
  return isApp(last) ? last : 'office';
}
