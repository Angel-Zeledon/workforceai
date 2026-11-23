/**
 * Sees the browser's Back / Forward before the router does. The router listens
 * on the same window and leaves the page as soon as it is called, so a page's
 * own listener would come too late: this one is added when the app starts
 * (imported by `main.tsx`), and a page that must ask first plugs into it.
 */

type PopHandler = (event: PopStateEvent) => void;

let current: PopHandler | null = null;

window.addEventListener('popstate', (event) => current?.(event), { capture: true });

export function setPopHandler(handler: PopHandler): void {
  current = handler;
}

/** Only the handler's own page removes it. */
export function clearPopHandler(handler: PopHandler): void {
  if (current === handler) current = null;
}
