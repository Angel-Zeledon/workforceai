import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  INSTALL_SNOOZE_KEY,
  applyUpdate,
  installSnoozed,
  isIosSafari,
  promptInstall,
  snoozeInstall,
  usePwaStore,
  type BeforeInstallPromptEvent,
} from '@/pwa/pwaStore';

describe('pwaStore', () => {
  beforeEach(() => {
    localStorage.clear();
    usePwaStore.setState({ waiting: null, installEvent: null, installed: false });
  });

  it('asks the waiting worker to take over', () => {
    const postMessage = vi.fn();
    usePwaStore.getState().setWaiting({ postMessage } as unknown as ServiceWorker);
    applyUpdate();
    expect(postMessage).toHaveBeenCalledWith({ type: 'SKIP_WAITING' });
  });

  it('does nothing without a waiting worker', () => {
    expect(() => applyUpdate()).not.toThrow();
  });

  it('snoozes the install prompt for 30 days', () => {
    expect(installSnoozed()).toBe(false);
    snoozeInstall(1_000);
    expect(Number(localStorage.getItem(INSTALL_SNOOZE_KEY))).toBe(1_000 + 30 * 24 * 60 * 60 * 1000);
    expect(installSnoozed(2_000)).toBe(true);
    expect(installSnoozed(1_000 + 31 * 24 * 60 * 60 * 1000)).toBe(false);
  });

  it('recognises iPhone Safari but not Chrome on iOS or Android', () => {
    expect(isIosSafari('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1')).toBe(true);
    expect(isIosSafari('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 CriOS/120.0 Mobile/15E148 Safari/604.1')).toBe(false);
    expect(isIosSafari('Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36')).toBe(false);
  });

  it('prompts, clears the event, and snoozes after a dismissal', async () => {
    const ev = {
      prompt: vi.fn().mockResolvedValue(undefined),
      userChoice: Promise.resolve({ outcome: 'dismissed' as const }),
    } as unknown as BeforeInstallPromptEvent;
    usePwaStore.getState().setInstallEvent(ev);
    await expect(promptInstall()).resolves.toBe('dismissed');
    expect(usePwaStore.getState().installEvent).toBeNull();
    expect(installSnoozed()).toBe(true);
  });

  it('reports unavailable without an install event', async () => {
    await expect(promptInstall()).resolves.toBe('unavailable');
  });
});
