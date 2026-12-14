import { describe, expect, it } from 'vitest';
import { NAV_GROUPS, ROUTES, groupOfSection, routeById } from '@/nav/routes';
import { cleanPersonas, isGroupOpen, navLayoutFor, PERSONA_PRESETS, PERSONAS } from '@/nav/personas';
import { AREAS, PLACEHOLDER_AREAS } from '@/nav/areas';
import { MOVED_MODEL_TABS, MOVED_SETTINGS_SECTIONS, movedSettingsTarget, SETTINGS_GROUPS, SETTINGS_SECTIONS } from '@/nav/settingsSections';
import { matchRoute } from '@/nav/resolve';
import { pushRecent } from '@/state/uiState';
import { en, es } from '@/i18n/resources';

describe('persona presets', () => {
  it('no persona: default order, every group open, generic mobile tabs', () => {
    const l = navLayoutFor([]);
    expect(l.order).toEqual(NAV_GROUPS.map((g) => g.id));
    expect([...l.open].sort()).toEqual(NAV_GROUPS.map((g) => g.id).sort());
    expect(l.mobile).toHaveLength(3);
  });

  it.each([
    ['de', ['home', 'data', 'automate']],
    ['ds', ['home', 'build', 'data']],
    ['da', ['home', 'analyze', 'data']],
    ['mle', ['home', 'ship', 'automate']],
    ['ae', ['home', 'ai', 'ship']],
  ] as const)('%s puts its groups first and opens only those', (p, first) => {
    const l = navLayoutFor([p]);
    expect(l.order.slice(0, first.length)).toEqual(first);
    expect(l.order).toHaveLength(NAV_GROUPS.length);
    expect([...l.open].sort()).toEqual([...first].sort());
    expect(l.mobile).toEqual(PERSONA_PRESETS[p].mobile);
  });

  it('multi-select: the primary decides mobile, the others add their groups', () => {
    const l = navLayoutFor(['da', 'ds']);
    expect(l.order.slice(0, 4)).toEqual(['home', 'analyze', 'data', 'build']);
    expect(l.open.has('build')).toBe(true);
    expect(l.open.has('ai')).toBe(false);
    expect(l.mobile).toEqual(PERSONA_PRESETS.da.mobile);
  });

  it('never hides a group: closed groups are still in the order', () => {
    for (const p of PERSONAS) expect(new Set(navLayoutFor([p]).order).size).toBe(NAV_GROUPS.length);
  });

  it('the group of the current page is always open; a manual choice beats the preset', () => {
    const l = navLayoutFor(['ae']);
    expect(isGroupOpen('data', l, {}, undefined)).toBe(false);
    expect(isGroupOpen('data', l, {}, 'data')).toBe(true);
    expect(isGroupOpen('data', l, { data: true }, undefined)).toBe(true);
    expect(isGroupOpen('ai', l, { ai: false }, undefined)).toBe(false);
    expect(isGroupOpen('ai', l, { ai: false }, 'ai')).toBe(true);
  });

  it('cleans stored values', () => {
    expect(cleanPersonas(['da', 'ceo', 'da', 3, 'ae'])).toEqual(['da', 'ae']);
    expect(cleanPersonas(null)).toEqual([]);
  });

  it('has a name and a blurb per persona in en and es', () => {
    const esNav = es.nav as unknown as typeof en.nav;
    for (const p of PERSONAS) {
      expect(en.nav.personas.names[p]).toBeTruthy();
      expect(esNav.personas.names[p]).toBeTruthy();
      expect(esNav.personas.blurbs[p]).toBeTruthy();
    }
  });
});

describe('information architecture', () => {
  it('every section a route highlights belongs to one group (or is settings/account/admin)', () => {
    for (const r of ROUTES) {
      if (!r.section || ['settings', 'account', 'admin'].includes(r.section)) continue;
      expect(groupOfSection(r.section), r.id).toBeDefined();
    }
  });

  it('labels every group and item in en and es', () => {
    const esNav = es.nav as unknown as typeof en.nav;
    for (const g of NAV_GROUPS) {
      expect(en.nav.groups[g.label]).toBeTruthy();
      expect(esNav.groups[g.label]).toBeTruthy();
      for (const i of g.items) {
        expect(en.nav.sections[i.label], i.label).toBeTruthy();
        expect(esNav.sections[i.label], i.label).toBeTruthy();
      }
    }
  });

  it('each former placeholder area has a route, a real nav item (INT22b: every page landed) and texts', () => {
    const esNav = es.nav as unknown as typeof en.nav;
    for (const a of PLACEHOLDER_AREAS) {
      const def = AREAS[a];
      const item = NAV_GROUPS.flatMap((g) => g.items).find((i) => i.section === def.section);
      expect(item, a).toBeTruthy();
      expect(item?.placeholder, a).toBeFalsy();
      routeById(item!.routeId);
      expect(en.nav.areas.bodies[a]).toBeTruthy();
      expect(esNav.areas.bodies[a]).toBeTruthy();
      for (const m of def.meanwhile) expect(matchRoute(`/workspaces/w1${m.to.split('?')[0]}`), m.to).not.toBeNull();
    }
  });

  it('settings keep admin sections only; moved ones land on registered pages', () => {
    expect(SETTINGS_GROUPS.flatMap((g) => g.sections).sort()).toEqual([...SETTINGS_SECTIONS].sort());
    for (const slug of ['knowledge', 'metrics', 'costs', 'automation', 'templates']) {
      expect((SETTINGS_SECTIONS as readonly string[]).includes(slug), slug).toBe(false);
    }
    for (const [slug, m] of Object.entries(MOVED_SETTINGS_SECTIONS)) {
      expect(matchRoute(`/workspaces/w1${m.to}`), slug).not.toBeNull();
      for (const sub of Object.values(m.hashes ?? {})) expect(matchRoute(`/workspaces/w1${sub}`)).not.toBeNull();
    }
    expect(movedSettingsTarget('w1', 'metrics', '#model-breadth')).toBe('/workspaces/w1/model-extensions');
    expect(movedSettingsTarget('w1', 'metrics')).toBe('/workspaces/w1/metrics');
    expect(movedSettingsTarget('w1', 'automation', '#scheduled-reports')).toBe('/workspaces/w1/subscriptions');
    expect(movedSettingsTarget('w1', 'members')).toBeUndefined();
    for (const to of Object.values(MOVED_MODEL_TABS)) expect(matchRoute(`/workspaces/w1${to}`), to).not.toBeNull();
  });
});

describe('recents', () => {
  it('newest first, deduped by path, capped', () => {
    const a = { path: '/a', label: 'A', kind: 'dataset' };
    const b = { path: '/b', label: 'B', kind: 'model' };
    expect(pushRecent([a, b], { ...b, label: 'B2' }).map((i) => i.label)).toEqual(['B2', 'A']);
    const many = Array.from({ length: 30 }, (_, i) => ({ path: `/${i}`, label: String(i), kind: 'run' }));
    expect(pushRecent(many, a, 12)).toHaveLength(12);
  });
});
