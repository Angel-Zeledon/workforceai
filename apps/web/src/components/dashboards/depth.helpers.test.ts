import { describe, expect, it } from 'vitest';
import {
  FALLBACK_COLORS,
  TONE_COLORS,
  anchorOf,
  cleanMobile,
  columnSlug,
  columnsForSlot,
  commentCounts,
  crossChips,
  crossToParam,
  dashboardDrillLink,
  exploreLink,
  heatFill,
  heatLabel,
  isPicked,
  isStale,
  matrixRange,
  missingSlots,
  parseAnchor,
  parseCrossParam,
  phoneLayout,
  pick,
  pruneMapping,
  removeCross,
  rowsToCsv,
  scaleAlpha,
  themeColors,
  toggleCross,
  toneColor,
  tonesOf,
  withAlpha,
} from '@/components/dashboards/depth.helpers';

const SCHEMA = {
  themes: [{ id: 'ocean' as const, label: { en: 'Ocean', es: 'Océano' }, colors: ['#0369a1', '#0891b2', '#0d9488', '#38bdf8', '#1d4ed8', '#14b8a6', '#6366f1', '#0ea5e9'] }],
  tones: { good: '#111111', warn: '#222222', bad: '#333333', info: '#444444', muted: '#555555' },
};

describe('theme colours', () => {
  it('falls back to the default palette until the schema is known', () => {
    expect(themeColors(undefined)).toEqual(FALLBACK_COLORS);
    expect(themeColors({ palette: 'ocean' }, null)).toEqual(FALLBACK_COLORS);
  });

  it('uses the palette of the schema and lets the accent replace the first colour', () => {
    expect(themeColors({ palette: 'ocean' }, SCHEMA)[0]).toBe('#0369a1');
    const withAccent = themeColors({ palette: 'ocean', accent: '#ff0000' }, SCHEMA);
    expect(withAccent[0]).toBe('#ff0000');
    expect(withAccent[1]).toBe('#0891b2');
  });

  it('ignores an accent that is not a #rrggbb colour', () => {
    expect(themeColors({ palette: 'ocean', accent: 'red' }, SCHEMA)[0]).toBe('#0369a1');
  });

  it('reads tone colours from the schema, else the built-in ones', () => {
    expect(toneColor('bad', SCHEMA)).toBe('#333333');
    expect(toneColor('bad')).toBe(TONE_COLORS.bad);
  });
});

describe('conditional-format tones', () => {
  it('lists the tones present in a result, in a stable order', () => {
    expect(tonesOf({ tone: 'bad', cell_tones: [[null, 'good']], point_tones: ['warn', null] })).toEqual(['good', 'warn', 'bad']);
    expect(tonesOf({})).toEqual([]);
  });
});

describe('scales', () => {
  it('scales strength between 0.12 and 0.95 and handles a flat range', () => {
    expect(scaleAlpha(0, 0, 10)).toBeCloseTo(0.12);
    expect(scaleAlpha(10, 0, 10)).toBeCloseTo(0.95);
    expect(scaleAlpha(99, 0, 10)).toBeCloseTo(0.95);
    expect(scaleAlpha(5, 5, 5)).toBe(0.55);
    expect(scaleAlpha(Number.NaN, 0, 1)).toBe(0);
  });

  it('finds the range of a matrix, skipping empty cells', () => {
    expect(matrixRange([[1, null], [5, 3]])).toEqual({ lo: 1, hi: 5 });
    expect(matrixRange([[null]])).toBeNull();
  });

  it('colours a heat cell from the base colour and leaves empty cells uncoloured', () => {
    const range = { lo: 0, hi: 10 };
    expect(heatFill(10, range, '#2563eb')).toBe('rgba(37,99,235,0.95)');
    expect(heatFill(null, range, '#2563eb')).toBeNull();
    expect(withAlpha('#000000', 2)).toBe('rgba(0,0,0,1.00)');
  });

  it('writes retention cells with a percent sign', () => {
    expect(heatLabel(42.5, true, 'en')).toBe('42.5%');
    expect(heatLabel(1234.5, false, 'en')).toBe('1,235');
    expect(heatLabel(null, true, 'en')).toBe('');
  });
});

describe('cross filters', () => {
  it('selects a value and clears it on the second click of the same mark', () => {
    const one = toggleCross({}, 'region', 'EU', 'sales');
    expect(one).toEqual({ region: { values: ['EU'], from: 'sales' } });
    expect(toggleCross(one, 'region', 'EU', 'sales')).toEqual({});
  });

  it('replaces the value of the same column and keeps at most four columns', () => {
    const a = toggleCross({ region: { values: ['EU'], from: 'a' } }, 'region', 'US', 'b');
    expect(a.region).toEqual({ values: ['US'], from: 'b' });
    let c = {};
    for (const col of ['c1', 'c2', 'c3', 'c4', 'c5']) c = toggleCross(c, col, 'x', 'p');
    expect(Object.keys(c)).toEqual(['c2', 'c3', 'c4', 'c5']);
  });

  it('removes one column and lists chips', () => {
    const cross = { a: { values: ['1'], from: 'p' }, b: { values: ['2', '3'] } };
    expect(Object.keys(removeCross(cross, 'a'))).toEqual(['b']);
    expect(crossChips(cross)).toEqual([
      { column: 'a', values: ['1'], from: 'p' },
      { column: 'b', values: ['2', '3'], from: undefined },
    ]);
  });

  it('knows which marks are picked', () => {
    const cross = { region: { values: ['EU'], from: 'p' } };
    const click = { column: 'region', action: 'cross_filter' as const, drill: null };
    expect(isPicked(cross, click, 'EU')).toBe(true);
    expect(isPicked(cross, click, 'US')).toBe(false);
    expect(isPicked(cross, undefined, 'EU')).toBe(false);
  });

  it('round-trips a drill through the ?cross= parameter and ignores junk', () => {
    expect(parseCrossParam(crossToParam('region', 'EU'))).toEqual({ region: { values: ['EU'] } });
    expect(parseCrossParam('{"a":"x","b":["1",2,{"no":1}]}')).toEqual({ a: { values: ['x'] }, b: { values: ['1', '2'] } });
    expect(parseCrossParam('not json')).toEqual({});
    expect(parseCrossParam('[1]')).toEqual({});
    expect(parseCrossParam(null)).toEqual({});
    const many = JSON.stringify(Object.fromEntries(['a', 'b', 'c', 'd', 'e'].map((k) => [k, 'v'])));
    expect(Object.keys(parseCrossParam(many))).toHaveLength(4);
  });
});

describe('drill links', () => {
  it('opens Explore on the data source with the value as a filter', () => {
    expect(exploreLink('w1', 'ds1', 'region', 'EU')).toBe('/workspaces/w1/explore?dataset=ds1&filter=region%3AEU');
    expect(exploreLink('w1', undefined, 'region', 'a b')).toBe('/workspaces/w1/explore?filter=region%3Aa+b');
  });

  it('opens another dashboard with the clicked value as a cross filter', () => {
    const link = dashboardDrillLink('w1', 'd2', 'region', 'EU');
    expect(link.startsWith('/workspaces/w1/dashboards/d2?cross=')).toBe(true);
    const param = new URLSearchParams(link.split('?')[1]).get('cross');
    expect(parseCrossParam(param)).toEqual({ region: { values: ['EU'] } });
  });
});

describe('annotations', () => {
  it('builds and parses anchors', () => {
    expect(anchorOf('sales')).toBe('panel:sales');
    expect(anchorOf('sales', '2026-03')).toBe('panel:sales@2026-03');
    expect(parseAnchor('panel:sales@2026-03')).toEqual({ panel: 'sales', x: '2026-03' });
    expect(parseAnchor('panel:sales')).toEqual({ panel: 'sales', x: null });
    expect(parseAnchor('other')).toBeNull();
    expect(parseAnchor(null)).toBeNull();
    expect(anchorOf('p', 'x'.repeat(200))).toHaveLength(96);
  });

  it('counts comments per panel, notes included', () => {
    expect(commentCounts([{ anchor: 'panel:a' }, { anchor: 'panel:a@Mar' }, { anchor: 'panel:b' }, { anchor: null }])).toEqual({ a: 2, b: 1 });
  });
});

describe('phone layout', () => {
  const p = (id: string, mobile?: { order?: number; hide?: boolean }) => ({ id, mobile });

  it('puts numbered panels first by number, then the rest in page order', () => {
    const { visible } = phoneLayout([p('a'), p('b', { order: 2 }), p('c'), p('d', { order: 1 })]);
    expect(visible.map((x) => x.id)).toEqual(['d', 'b', 'a', 'c']);
  });

  it('splits the hidden panels off', () => {
    const { visible, hidden } = phoneLayout([p('a'), p('b', { hide: true }), p('c')]);
    expect(visible.map((x) => x.id)).toEqual(['a', 'c']);
    expect(hidden.map((x) => x.id)).toEqual(['b']);
  });

  it('cleans the mobile option', () => {
    expect(cleanMobile(null, false)).toBeUndefined();
    expect(cleanMobile(3, true)).toEqual({ order: 3, hide: true });
    expect(cleanMobile(0, false)).toBeUndefined();
    expect(cleanMobile(100, false)).toBeUndefined();
  });
});

describe('freshness', () => {
  it('is stale when over the limit or when the last refresh failed', () => {
    expect(isStale({ as_of: 'x', age_hours: 1, limit_hours: 2, stale: true, refresh_failed: false })).toBe(true);
    expect(isStale({ as_of: 'x', age_hours: 1, limit_hours: null, stale: null, refresh_failed: true })).toBe(true);
    expect(isStale({ as_of: 'x', age_hours: 1, limit_hours: null, stale: null, refresh_failed: false })).toBe(false);
    expect(isStale(undefined)).toBe(false);
  });
});

describe('csv', () => {
  it('quotes cells and defuses formulas', () => {
    expect(rowsToCsv(['a', 'b'], [['x,y', 'say "hi"'], ['=SUM(A1)', null], [1, '-2']])).toBe('a,b\r\n"x,y","say ""hi"""\r\n\'=SUM(A1),\r\n1,\'-2\r\n');
  });
});

describe('calculations', () => {
  it('slugs a column name like the server', () => {
    expect(columnSlug('Net sales')).toBe('net_sales');
    expect(columnSlug('  Orders (EU) ')).toBe('orders_eu');
    expect(columnSlug('2024 total')).toBe('c_2024_total');
  });
});

describe('templates', () => {
  const cols = [
    { name: 'amount', kind: 'numeric' },
    { name: 'region', kind: 'categorical' },
    { name: 'day', kind: 'datetime' },
  ];

  it('offers a slot only the columns of its kinds', () => {
    expect(columnsForSlot(cols, { key: 'm', kinds: ['numeric'] }).map((c) => c.name)).toEqual(['amount']);
    expect(columnsForSlot(cols, { key: 'm', kinds: ['numeric', 'datetime'] }).map((c) => c.name)).toEqual(['amount', 'day']);
    expect(columnsForSlot(cols, { key: 'm', kinds: [] })).toHaveLength(3);
  });

  it('reports the slots still unmapped and drops mappings to missing columns', () => {
    const slots = [{ key: 'm', kinds: [] }, { key: 'd', kinds: [] }];
    expect(missingSlots(slots, { m: 'amount' })).toEqual(['d']);
    expect(pruneMapping({ m: 'amount', d: 'gone' }, cols)).toEqual({ m: 'amount' });
  });

  it('picks the text of the UI language', () => {
    expect(pick({ en: 'Sales', es: 'Ventas' }, 'es-ES')).toBe('Ventas');
    expect(pick({ en: 'Sales', es: 'Ventas' }, 'en')).toBe('Sales');
    expect(pick({ en: 'Sales', es: '' }, 'es')).toBe('Sales');
    expect(pick(undefined, 'en')).toBe('');
  });
});
