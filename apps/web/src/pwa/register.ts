/**
 * Registers the service worker (production builds only) and wires the install
 * events into the store. The worker caches the app shell and static files
 * only; see public/sw.js.
 */
import { usePwaStore, type BeforeInstallPromptEvent } from '@/pwa/pwaStore';

const UPDATE_CHECK_MS = 30 * 60 * 1000;

export function registerServiceWorker(): void {
  if (typeof window === 'undefined') return;

  window.addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault(); // we show our own prompt, at a calm moment
    usePwaStore.getState().setInstallEvent(e as BeforeInstallPromptEvent);
  });
  window.addEventListener('appinstalled', () => {
    usePwaStore.getState().setInstallEvent(null);
    usePwaStore.getState().setInstalled(true);
  });

  if (!import.meta.env.PROD || !('serviceWorker' in navigator)) return;

  // Reload once when a new worker takes over (after the person chose "Reload").
  let reloading = false;
  const hadController = !!navigator.serviceWorker.controller;
  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (!hadController || reloading) return; // first install: nothing to reload
    reloading = true;
    window.location.reload();
  });

  const watch = (reg: ServiceWorkerRegistration) => {
    const check = () => {
      if (reg.waiting && navigator.serviceWorker.controller) usePwaStore.getState().setWaiting(reg.waiting);
    };
    check();
    reg.addEventListener('updatefound', () => {
      const sw = reg.installing;
      sw?.addEventListener('statechange', () => {
        if (sw.state === 'installed') check();
      });
    });
    window.setInterval(() => void reg.update().catch(() => undefined), UPDATE_CHECK_MS);
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible') void reg.update().catch(() => undefined);
    });
  };

  window.addEventListener('load', () => {
    navigator.serviceWorker
      .register('/sw.js', { scope: '/', updateViaCache: 'none' })
      .then(watch)
      .catch(() => undefined); // no worker = a normal website, nothing breaks
  });
}
