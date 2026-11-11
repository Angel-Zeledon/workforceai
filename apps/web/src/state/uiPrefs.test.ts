import { beforeEach, describe, expect, it } from 'vitest';
import { useUIPrefs } from './uiPrefs';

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
