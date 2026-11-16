import { beforeEach, describe, expect, it } from 'vitest';
import { initTheme, useUIPrefs } from './uiPrefs';

describe('uiPrefs persistence', () => {
  beforeEach(() => localStorage.clear());

  it('migrates a v2 blob: resets sidebarCollapsed to auto, keeps the theme', async () => {
    localStorage.setItem(
      'pycaret-ui-prefs',
      JSON.stringify({ state: { sidebarCollapsed: false, theme: 'dark' }, version: 2 }),
    );
    await useUIPrefs.persist.rehydrate();
    expect(useUIPrefs.getState().sidebarCollapsed).toBeNull();
    expect(useUIPrefs.getState().theme).toBe('dark');
  });

  it('keeps an explicit v3 choice', async () => {
    localStorage.setItem(
      'pycaret-ui-prefs',
      JSON.stringify({ state: { sidebarCollapsed: true, theme: 'light' }, version: 3 }),
    );
    await useUIPrefs.persist.rehydrate();
    expect(useUIPrefs.getState().sidebarCollapsed).toBe(true);
  });

  it('toggleSidebar from auto collapses first', () => {
    useUIPrefs.setState({ sidebarCollapsed: null });
    useUIPrefs.getState().toggleSidebar();
    expect(useUIPrefs.getState().sidebarCollapsed).toBe(true);
  });
});

describe('initTheme', () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.classList.remove('dark');
  });

  it('applies a persisted dark theme at boot instead of forcing light', async () => {
    localStorage.setItem(
      'pycaret-ui-prefs',
      JSON.stringify({ state: { sidebarCollapsed: null, theme: 'dark' }, version: 3 }),
    );
    await useUIPrefs.persist.rehydrate();
    const stop = initTheme();
    expect(useUIPrefs.getState().theme).toBe('dark');
    expect(document.documentElement.classList.contains('dark')).toBe(true);
    stop();
  });

  it('keeps the class in step with later theme changes', () => {
    useUIPrefs.setState({ theme: 'light' });
    const stop = initTheme();
    expect(document.documentElement.classList.contains('dark')).toBe(false);
    useUIPrefs.getState().setTheme('dark');
    expect(document.documentElement.classList.contains('dark')).toBe(true);
    useUIPrefs.getState().setTheme('light');
    expect(document.documentElement.classList.contains('dark')).toBe(false);
    stop();
  });
});
