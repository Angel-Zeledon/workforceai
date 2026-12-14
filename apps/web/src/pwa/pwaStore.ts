/**
 * PWA state shared by the registration code and the prompts: a waiting
 * service worker ("new version available") and the browser's deferred
 * install prompt. Kept in a store so the two can be tested without a browser.
 */
import { create } from 'zustand';

export const INSTALL_SNOOZE_KEY = 'pycaret.pwa.installSnoozedUntil';
const SNOOZE_MS = 30 * 24 * 60 * 60 * 1000;

/** The non-standard event Chromium fires when the app is installable. */
export interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>;
}

interface PwaState {
  /** A new service worker is installed and waiting to take over. */
  waiting: ServiceWorker | null;
  installEvent: BeforeInstallPromptEvent | null;
  installed: boolean;
  setWaiting: (w: ServiceWorker | null) => void;
  setInstallEvent: (e: BeforeInstallPromptEvent | null) => void;
  setInstalled: (v: boolean) => void;
}

export const usePwaStore = create<PwaState>()((set) => ({
  waiting: null,
  installEvent: null,
  installed: false,
  setWaiting: (waiting) => set({ waiting }),
  setInstallEvent: (installEvent) => set({ installEvent }),
  setInstalled: (installed) => set({ installed }),
}));

/** Ask the waiting worker to take over; the page reloads on `controllerchange`. */
export function applyUpdate(): void {
  usePwaStore.getState().waiting?.postMessage({ type: 'SKIP_WAITING' });
}

/** Running as an installed app (standalone window or iOS home-screen app). */
export function isStandalone(): boolean {
  if (typeof window === 'undefined') return false;
  const nav = window.navigator as Navigator & { standalone?: boolean };
  return nav.standalone === true || (typeof window.matchMedia === 'function' && window.matchMedia('(display-mode: standalone)').matches);
}

/** iPhone / iPad Safari: no install event exists, the person adds it by hand. */
export function isIosSafari(ua: string = typeof navigator === 'undefined' ? '' : navigator.userAgent): boolean {
  const ios = /iPad|iPhone|iPod/.test(ua) || (/Macintosh/.test(ua) && typeof document !== 'undefined' && 'ontouchend' in document);
  return ios && /Safari/.test(ua) && !/CriOS|FxiOS|EdgiOS/.test(ua);
}

export function installSnoozed(now: number = Date.now()): boolean {
  try {
    return Number(localStorage.getItem(INSTALL_SNOOZE_KEY) ?? 0) > now;
  } catch {
    return false;
  }
}

export function snoozeInstall(now: number = Date.now()): void {
  try {
    localStorage.setItem(INSTALL_SNOOZE_KEY, String(now + SNOOZE_MS));
  } catch {
    /* storage unavailable: it will ask again next visit */
  }
}

/** Show the browser's install dialog; clears the stored event either way. */
export async function promptInstall(): Promise<'accepted' | 'dismissed' | 'unavailable'> {
  const ev = usePwaStore.getState().installEvent;
  if (!ev) return 'unavailable';
  await ev.prompt();
  const { outcome } = await ev.userChoice;
  usePwaStore.getState().setInstallEvent(null);
  if (outcome === 'dismissed') snoozeInstall();
  return outcome;
}
