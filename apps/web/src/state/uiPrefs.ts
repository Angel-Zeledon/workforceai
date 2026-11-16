/**
 * UI preferences store: sidebar collapse + theme.
 *
 * Both are persisted to localStorage so the user's choice survives
 * reload. The theme has three values:
 *   - 'light': always light
 *   - 'dark':  always dark
 *   - 'system': follow `prefers-color-scheme`
 *
 * `effectiveTheme` is the resolved 'light' | 'dark' that should
 * actually be applied to the DOM. Components rarely need it — the
 * `applyEffectiveTheme()` side effect toggles the `dark` class on
 * <html> for Tailwind to pick up automatically.
 */
import { create } from 'zustand';
import { persist } from 'zustand/middleware';

export type Theme = 'light' | 'dark' | 'system';

interface UIPrefsState {
  /**
   * Sidebar collapse choice. `null` = no explicit choice yet: the shell
   * auto-collapses between the md and xl breakpoints.
   */
  sidebarCollapsed: boolean | null;
  theme: Theme;
  toggleSidebar: () => void;
  setSidebar: (collapsed: boolean) => void;
  setTheme: (theme: Theme) => void;
}

/** localStorage key of the persisted UI preferences (device-level). */
export const UI_PREFS_KEY = 'pycaret-ui-prefs';

export const useUIPrefs = create<UIPrefsState>()(
  persist(
    (set) => ({
      sidebarCollapsed: null,
      // Default to light. OS dark-mode preference was bleeding into
      // pages that aren't designed for dark surfaces yet (Setup,
      // Login). Users can flip to dark / system from the user menu
      // once those surfaces are reviewed.
      theme: 'light',
      toggleSidebar: () =>
        set((s) => ({ sidebarCollapsed: s.sidebarCollapsed === null ? true : !s.sidebarCollapsed })),
      setSidebar: (collapsed) => set({ sidebarCollapsed: collapsed }),
      setTheme: (theme) => set({ theme }),
    }),
    {
      name: UI_PREFS_KEY,
      // Bump on default-value changes so the next page load discards
      // any stale persisted state and re-reads the in-code default.
      version: 3,
      // v2 persisted a meaningless `false` (the toggle did not exist); drop
      // it so the responsive default applies.
      migrate: (persisted) => ({
        ...(persisted as object),
        sidebarCollapsed: null,
      }),
    },
  ),
);

/** Resolves a stored theme value to 'light' | 'dark' using the system setting. */
export function resolveTheme(theme: Theme): 'light' | 'dark' {
  if (theme === 'system') {
    if (typeof window === 'undefined') return 'light';
    return window.matchMedia('(prefers-color-scheme: dark)').matches
      ? 'dark'
      : 'light';
  }
  return theme;
}

/** Applies the effective theme to <html> by toggling the `dark` class. */
export function applyEffectiveTheme(theme: Theme): void {
  if (typeof document === 'undefined') return;
  const effective = resolveTheme(theme);
  document.documentElement.classList.toggle('dark', effective === 'dark');
}

/**
 * Boot-time theme wiring: apply the persisted preference now (the store has
 * already hydrated from localStorage), re-apply when the user changes it, and
 * follow the OS while it is 'system'. Returns an unsubscribe function.
 */
export function initTheme(): () => void {
  applyEffectiveTheme(useUIPrefs.getState().theme);
  const unsubscribe = useUIPrefs.subscribe((state, prev) => {
    if (state.theme !== prev.theme) applyEffectiveTheme(state.theme);
  });
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return unsubscribe;
  const media = window.matchMedia('(prefers-color-scheme: dark)');
  const onOsChange = () => {
    if (useUIPrefs.getState().theme === 'system') applyEffectiveTheme('system');
  };
  media.addEventListener('change', onOsChange);
  return () => {
    unsubscribe();
    media.removeEventListener('change', onOsChange);
  };
}
