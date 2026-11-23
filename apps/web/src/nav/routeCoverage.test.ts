import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { LEGACY_SETTINGS_REDIRECTS, settingsPath } from '@/nav/settingsSections';
import { ROUTES } from '@/nav/routes';
import { matchRoute } from '@/nav/resolve';
import { en, es } from '@/i18n/resources';

/** Routes `App.tsx` declares that are not pages of the shell (legacy redirects, OAuth callback). */
const NOT_IN_REGISTRY = new Set(['*', '/auth/google/callback']);

const appSource = readFileSync(resolve(__dirname, '../App.tsx'), 'utf8');
/** Pages the app renders: `<Route path="..." element={...}>` that is not a `<Redirect>`. */
const appPaths = [...appSource.matchAll(/path="([^"]+)"\s+element=\{([^\n]*)/g)]
  .filter((m) => !m[2]!.includes('<Redirect'))
  .map((m) => m[1]!);

describe('route registry coverage', () => {
  it('every rendered App route is in the registry (sidebar, crumbs and title know it)', () => {
    const missing = appPaths.filter((p) => !NOT_IN_REGISTRY.has(p) && !matchRoute(p.replace(/:(\w+)/g, 'x')));
    expect(missing).toEqual([]);
  });

  it('every legacy redirect lands on a registered route', () => {
    const targets = [
      '/workspaces/w1',
      '/runs/r1',
      '/workspaces/w1/models',
      '/workspaces/w1/deployments',
      '/admin/users',
      '/account',
      ...Object.values(LEGACY_SETTINGS_REDIRECTS).map((r) => settingsPath('w1', r.section)),
    ];
    for (const t of targets) expect(matchRoute(t), t).not.toBeNull();
  });

  it('has every crumb and title key in the Spanish catalogue too', () => {
    const crumbs = (es.nav as unknown as { crumbs: Record<string, string> }).crumbs;
    const titles = (es.common as unknown as { app: { pageTitles: Record<string, string> } }).app.pageTitles;
    for (const r of ROUTES) {
      if (typeof r.crumb === 'string') expect(crumbs[r.crumb], r.id).toBeTruthy();
      expect(titles[r.title.replace('app.pageTitles.', '')], r.id).toBeTruthy();
    }
    expect(Object.keys(crumbs)).toEqual(Object.keys(en.nav.crumbs));
  });
});
