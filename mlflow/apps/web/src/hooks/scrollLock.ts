/**
 * Reference-counted page scroll lock.
 *
 * Dialogs, the mobile "More" sheet and the event drawer all freeze the page
 * behind them. Each used to save and restore `body.style.overflow` on its own,
 * so two overlapping locks that closed in the "wrong" order left the page
 * stuck at `overflow: hidden` (the page no longer scrolled). One counter, the
 * original value restored only when the last lock is released.
 */
let locks = 0;
let saved = '';

/** Locks page scroll; call the returned function once to release. */
export function lockPageScroll(): () => void {
  if (locks === 0) {
    saved = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
  }
  locks += 1;
  let released = false;
  return () => {
    if (released) return;
    released = true;
    locks -= 1;
    if (locks === 0) document.body.style.overflow = saved;
  };
}
