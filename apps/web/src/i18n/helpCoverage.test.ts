import { describe, expect, it } from 'vitest';
import { en, es } from '@/i18n/resources';

type Entry = Record<string, unknown>;
const sources = import.meta.glob(['/src/**/*.{ts,tsx}', '!/src/**/*.test.{ts,tsx}'], {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>;

const AREAS = Object.keys(en.help);
const AREA_RE = AREAS.join('|');
/** `<HelpTip id="a.b">`, `<WithHelp id="a.b">`, `help="a.b"`, `help: 'a.b'`, `helpId: 'a.b'`. */
const USE_RE = new RegExp(
  `(?:<(?:HelpTip|WithHelp)\\s+id=|\\bhelp(?:Id)?(?:=|:\\s*)\\{?\\s*)['"]((?:${AREA_RE})\\.[A-Za-z0-9_]+)['"]`,
  'g',
);

function usedIds(): Map<string, string> {
  const out = new Map<string, string>();
  for (const [file, text] of Object.entries(sources)) {
    for (const m of text.matchAll(USE_RE)) out.set(m[1], file);
  }
  return out;
}

function lookup(cat: Record<string, Record<string, Entry>>, id: string): Entry | undefined {
  const [area, key] = id.split('.');
  return cat[area]?.[key];
}

describe('help tips coverage', () => {
  const ids = usedIds();

  it('finds the tips used in the code', () => {
    expect(ids.size).toBeGreaterThan(100);
  });

  it.each(['en', 'es'] as const)('every HelpTip id used in code has a %s title and body', (lang) => {
    const cat = { en, es }[lang].help as unknown as Record<string, Record<string, Entry>>;
    const missing: string[] = [];
    for (const [id, file] of ids) {
      const e = lookup(cat, id);
      if (!e || typeof e.title !== 'string' || typeof e.body !== 'string') missing.push(`${id} (${file})`);
    }
    expect(missing).toEqual([]);
  });

  it.each(['en', 'es'] as const)('every %s tip text is at most 320 characters', (lang) => {
    const cat = { en, es }[lang].help as unknown as Record<string, Record<string, Entry>>;
    const long: string[] = [];
    for (const [area, entries] of Object.entries(cat)) {
      for (const [key, e] of Object.entries(entries)) {
        for (const field of ['body', 'example'] as const) {
          const v = e[field];
          if (typeof v === 'string' && v.length > 320) long.push(`${lang} ${area}.${key}.${field} (${v.length})`);
        }
      }
    }
    expect(long).toEqual([]);
  });

  it('en and es have the same tips and no plural suffix keys', () => {
    for (const area of AREAS) {
      const a = Object.keys((en.help as Record<string, object>)[area]).sort();
      const b = Object.keys((es.help as Record<string, object>)[area]).sort();
      expect(b, `es help/${area} keys`).toEqual(a);
      expect(b.filter((k) => /_(one|many|other|few|zero|two)$/.test(k)), `es help/${area}`).toEqual([]);
    }
  });
});
